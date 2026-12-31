"""Cloudflare Workers AI image generation with a user's own free allocation.

The model is fixed to FLUX.1 schnell. No paid model, automatic fallback to a
paid provider, developer key, proxy or local inference exists in this module.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import struct
import threading

from PySide6.QtGui import QImage

from .models import (AtelierError, DEFAULT_STEPS, GeneratedImage, IMAGE_MODEL,
                      MAX_IMAGE_BYTES, MAX_PROMPT_CHARS, MAX_RESPONSE_BYTES, MAX_STEPS)
from .transport import Transport, post_json

ACCOUNT_ID_RE = re.compile(r"[0-9a-fA-F]{32}")
API_TOKEN_RE = re.compile(r"[A-Za-z0-9_.\-]{20,512}")
_ENDPOINT = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/" + IMAGE_MODEL


def validate_account_id(value: str) -> str:
    if not isinstance(value, str) or not ACCOUNT_ID_RE.fullmatch(value.strip()):
        raise AtelierError("Cloudflare Account ID는 32자리 영문·숫자여야 해요.")
    return value.strip()


def validate_api_token(value: str) -> str:
    if not isinstance(value, str) or not API_TOKEN_RE.fullmatch(value.strip()):
        raise AtelierError("Cloudflare API 토큰 형식을 확인해 주세요.")
    return value.strip()


def _media_type(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _decodable_image(data: bytes) -> bool:
    """A magic prefix is not enough: the body must be a complete image.

    The worker saves only a GeneratedImage the UI can decode, so corrupt or
    truncated responses become a safe AtelierError before any file is written.
    """
    if not data:
        return False
    image = QImage.fromData(data)
    return not image.isNull() and image.width() > 0 and image.height() > 0


def _container_complete(data: bytes, media_type: str) -> bool:
    """Check the end-of-image structure Qt's decoder may not require.

    Qt can render a JPEG whose EOI marker was cut off, and can decode some
    streams with a damaged tail.  Cloudflare responses must still be complete
    containers before they are saved or shown.
    """
    if media_type == "image/jpeg":
        return data.endswith(b"\xff\xd9")
    if media_type == "image/png":
        return data.endswith(b"\x00\x00\x00\x00IEND\xae\x42\x60\x82")
    if media_type == "image/webp":
        if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
            return False
        declared = struct.unpack("<I", data[4:8])[0] + 8
        return declared == len(data)
    return False


class _JpegStructureError(Exception):
    """The JPEG marker/scan structure is incomplete or unsupported."""


class _JpegMarkerEncountered(Exception):
    """The entropy reader reached a marker instead of another data byte."""


class _JpegBitReader:
    """MSB-first entropy reader with byte stuffing and marker awareness."""

    __slots__ = ("data", "pos", "bit_buffer", "bit_count", "pending_marker")

    def __init__(self, data: bytes, pos: int):
        self.data = data
        self.pos = pos
        self.bit_buffer = 0
        self.bit_count = 0
        self.pending_marker = None

    def _read_byte(self) -> int:
        data = self.data
        if self.pending_marker is not None:
            raise _JpegMarkerEncountered
        if self.pos >= len(data):
            raise _JpegStructureError("entropy data ended")
        byte = data[self.pos]
        self.pos += 1
        if byte != 0xFF:
            return byte
        # Fill bytes may precede a marker; FF00 is a stuffed data FF.
        while self.pos < len(data) and data[self.pos] == 0xFF:
            self.pos += 1
        if self.pos >= len(data):
            raise _JpegStructureError("entropy data ended")
        marker = data[self.pos]
        if marker == 0x00:
            self.pos += 1
            return 0xFF
        # Leave pos on the marker code so the caller can consume it.
        self.pending_marker = marker
        raise _JpegMarkerEncountered

    def read_bits(self, count: int) -> int:
        while self.bit_count < count:
            self.bit_buffer = (self.bit_buffer << 8) | self._read_byte()
            self.bit_count += 8
        self.bit_count -= count
        value = (self.bit_buffer >> self.bit_count) & ((1 << count) - 1)
        self.bit_buffer &= (1 << self.bit_count) - 1
        return value

    def skip_bits(self, count: int) -> None:
        while count > 0:
            chunk = min(count, 16)
            self.read_bits(chunk)
            count -= chunk

    def align(self) -> None:
        self.bit_buffer = 0
        self.bit_count = 0

    def read_marker(self) -> int:
        if self.pending_marker is not None:
            marker = self.pending_marker
            self.pending_marker = None
            self.pos += 1
            return marker
        data = self.data
        if self.pos >= len(data) or data[self.pos] != 0xFF:
            raise _JpegStructureError("expected marker")
        while self.pos < len(data) and data[self.pos] == 0xFF:
            self.pos += 1
        if self.pos >= len(data):
            raise _JpegStructureError("expected marker")
        marker = data[self.pos]
        self.pos += 1
        if marker == 0x00:
            raise _JpegStructureError("unexpected stuffed byte")
        return marker


class _JpegHuffman:
    """Canonical JPEG Huffman table with a 16-bit look-ahead decoder."""

    __slots__ = ("table",)

    def __init__(self, counts, symbols):
        table = [-1] * 65536
        code = 0
        index = 0
        for length in range(1, 17):
            for _ in range(counts[length - 1]):
                if index >= len(symbols) or code >= (1 << length):
                    raise _JpegStructureError("bad Huffman table")
                symbol = symbols[index]
                index += 1
                start = code << (16 - length)
                span = 1 << (16 - length)
                table[start:start + span] = [symbol | (length << 8)] * span
                code += 1
            code <<= 1
        if index != len(symbols):
            raise _JpegStructureError("bad Huffman table")
        self.table = table

    def decode(self, reader: _JpegBitReader) -> int:
        while reader.bit_count < 16:
            try:
                byte = reader._read_byte()
            except _JpegMarkerEncountered:
                break
            reader.bit_buffer = (reader.bit_buffer << 8) | byte
            reader.bit_count += 8
        if reader.bit_count <= 0:
            raise _JpegStructureError("missing Huffman code")
        available = min(reader.bit_count, 16)
        bits = reader.bit_buffer & ((1 << reader.bit_count) - 1)
        if reader.bit_count >= 16:
            index = bits >> (reader.bit_count - 16)
        else:
            index = bits << (16 - reader.bit_count)
        entry = self.table[index]
        if entry < 0:
            raise _JpegStructureError("undefined Huffman code")
        length = entry >> 8
        if length > available:
            raise _JpegStructureError("truncated Huffman code")
        reader.bit_count -= length
        reader.bit_buffer &= (1 << reader.bit_count) - 1
        return entry & 0xFF


_SUPPORTED_SOF = frozenset({0xC0, 0xC1})       # baseline / extended sequential
_UNSUPPORTED_SOF = frozenset({
    0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
})


class _JpegStructure:
    """Validate JPEG markers and count sequential-scan MCUs.

    Qt happily decodes a JPEG whose entropy stream stops early, and an EOI
    appended after the cut makes the container look complete.  Counting the
    Huffman-coded MCUs in every sequential scan and comparing them with the
    frame's dimensions closes that gap without restoring coefficient values.
    """

    def __init__(self, data: bytes):
        self.data = data
        self.pos = 2
        self.frame = None
        self.tables = {}
        self.restart_interval = 0
        self.scanned = set()
        self.saw_scan = False

    def complete(self) -> bool:
        data = self.data
        if len(data) < 4 or data[:2] != b"\xff\xd8":
            return False
        marker = self._next_marker()
        while True:
            if marker == 0xD9:  # EOI
                return (self.frame is not None and self.saw_scan
                        and self.scanned == set(self.frame["components"])
                        and self.pos == len(data))
            if marker == 0xDA:  # SOS
                self.saw_scan = True
                marker = self._scan()
                continue
            if marker in _SUPPORTED_SOF:
                self._frame_header()
            elif marker in _UNSUPPORTED_SOF or marker in (0xC8, 0xCC, 0xDE, 0xDF):
                # Progressive, arithmetic, lossless and hierarchical JPEG.
                return False
            elif marker == 0xC4:  # DHT
                self._define_huffman_tables()
            elif marker == 0xDD:  # DRI
                payload = self._segment()
                if len(payload) != 2:
                    return False
                self.restart_interval = int.from_bytes(payload, "big")
            elif marker == 0x01:  # TEM
                pass
            elif 0x02 <= marker <= 0xBF or marker in (0x00, 0xD8) or 0xD0 <= marker <= 0xD7:
                return False
            else:
                self._skip_segment()
            marker = self._next_marker()

    def _next_marker(self) -> int:
        data = self.data
        if self.pos >= len(data) or data[self.pos] != 0xFF:
            raise _JpegStructureError("expected marker")
        while self.pos < len(data) and data[self.pos] == 0xFF:
            self.pos += 1
        if self.pos >= len(data):
            raise _JpegStructureError("expected marker")
        marker = data[self.pos]
        self.pos += 1
        if marker == 0x00:
            raise _JpegStructureError("unexpected stuffed byte")
        return marker

    def _segment(self) -> bytes:
        if self.pos + 2 > len(self.data):
            raise _JpegStructureError("short segment")
        length = int.from_bytes(self.data[self.pos:self.pos + 2], "big")
        if length < 2 or self.pos + length > len(self.data):
            raise _JpegStructureError("bad segment length")
        payload = self.data[self.pos + 2:self.pos + length]
        self.pos += length
        return payload

    def _skip_segment(self) -> None:
        self._segment()

    def _frame_header(self) -> None:
        if self.frame is not None:
            raise _JpegStructureError("duplicate frame")
        payload = self._segment()
        if len(payload) < 6:
            raise _JpegStructureError("short frame")
        precision = payload[0]
        height = int.from_bytes(payload[1:3], "big")
        width = int.from_bytes(payload[3:5], "big")
        count = payload[5]
        if (precision not in (8, 12) or width <= 0 or height <= 0
                or not 1 <= count <= 4 or len(payload) != 6 + 3 * count):
            raise _JpegStructureError("unsupported frame")
        components = {}
        order = []
        for index in range(count):
            component_id = payload[6 + index * 3]
            sampling = payload[7 + index * 3]
            table = payload[8 + index * 3]
            horizontal, vertical = sampling >> 4, sampling & 15
            if (component_id in components or table > 3
                    or not 1 <= horizontal <= 4 or not 1 <= vertical <= 4):
                raise _JpegStructureError("bad component")
            components[component_id] = {
                "h": horizontal, "v": vertical, "table": table,
            }
            order.append(component_id)
        self.frame = {
            "precision": precision,
            "height": height,
            "width": width,
            "components": components,
            "order": order,
            "hmax": max(component["h"] for component in components.values()),
            "vmax": max(component["v"] for component in components.values()),
        }

    def _define_huffman_tables(self) -> None:
        payload = self._segment()
        offset = 0
        while offset < len(payload):
            if offset + 17 > len(payload):
                raise _JpegStructureError("short Huffman table")
            class_and_id = payload[offset]
            offset += 1
            table_class, table_id = class_and_id >> 4, class_and_id & 15
            if table_class > 1 or table_id > 3:
                raise _JpegStructureError("bad Huffman table id")
            counts = payload[offset:offset + 16]
            offset += 16
            total = sum(counts)
            if offset + total > len(payload):
                raise _JpegStructureError("short Huffman symbols")
            symbols = payload[offset:offset + total]
            offset += total
            self.tables[(table_class, table_id)] = _JpegHuffman(counts, symbols)

    def _scan(self) -> int:
        if self.frame is None:
            raise _JpegStructureError("scan before frame")
        payload = self._segment()
        if len(payload) < 1:
            raise _JpegStructureError("short scan")
        count = payload[0]
        if not 1 <= count <= 4 or len(payload) != 1 + 2 * count + 3:
            raise _JpegStructureError("bad scan header")
        frame = self.frame
        scan_components = []
        seen = set()
        for index in range(count):
            component_id = payload[1 + index * 2]
            table_ids = payload[2 + index * 2]
            if component_id in seen or component_id not in frame["components"]:
                raise _JpegStructureError("bad scan component")
            seen.add(component_id)
            dc_id, ac_id = table_ids >> 4, table_ids & 15
            if dc_id > 3 or ac_id > 3:
                raise _JpegStructureError("bad scan table")
            scan_components.append((component_id, frame["components"][component_id],
                                    dc_id, ac_id))
        spectral_start = payload[1 + 2 * count]
        spectral_end = payload[2 + 2 * count]
        approximation = payload[3 + 2 * count]
        if spectral_start != 0 or spectral_end != 63 or approximation != 0:
            # Progressive/refining scans are intentionally unsupported.
            raise _JpegStructureError("unsupported scan")
        for component_id, _component, dc_id, ac_id in scan_components:
            if component_id in self.scanned:
                raise _JpegStructureError("duplicate scan component")
            if (0, dc_id) not in self.tables or (1, ac_id) not in self.tables:
                raise _JpegStructureError("missing scan table")
        self.scanned.update(seen)

        if count == 1:
            _component_id, component, _dc_id, _ac_id = scan_components[0]
            width = (frame["width"] * component["h"] + frame["hmax"] - 1) // frame["hmax"]
            height = (frame["height"] * component["v"] + frame["vmax"] - 1) // frame["vmax"]
            expected = ((width + 7) // 8) * ((height + 7) // 8)
            blocks_per_mcu = 1
        else:
            mcu_width = (frame["width"] + 8 * frame["hmax"] - 1) // (8 * frame["hmax"])
            mcu_height = (frame["height"] + 8 * frame["vmax"] - 1) // (8 * frame["vmax"])
            expected = mcu_width * mcu_height
            blocks_per_mcu = sum(
                component["h"] * component["v"]
                for _cid, component, _dc, _ac in scan_components)
        if expected <= 0 or expected * max(1, blocks_per_mcu) > len(self.data) * 8:
            raise _JpegStructureError("implausible MCU count")

        reader = _JpegBitReader(self.data, self.pos)
        mcu_count = 0
        restart_index = 0
        while mcu_count < expected:
            if self.restart_interval:
                target = min(expected, mcu_count + self.restart_interval)
            else:
                target = expected
            while mcu_count < target:
                for _cid, component, dc_id, ac_id in scan_components:
                    blocks = 1 if count == 1 else component["h"] * component["v"]
                    for _ in range(blocks):
                        self._block(reader, dc_id, ac_id)
                mcu_count += 1
            if mcu_count < expected:
                reader.align()
                if reader.read_marker() != 0xD0 + (restart_index & 7):
                    raise _JpegStructureError("bad restart marker")
                restart_index += 1
        reader.align()
        marker = reader.read_marker()
        self.pos = reader.pos
        return marker

    def _block(self, reader: _JpegBitReader, dc_id: int, ac_id: int) -> None:
        category = self.tables[(0, dc_id)].decode(reader)
        if category > 16:
            raise _JpegStructureError("bad DC category")
        if category:
            reader.skip_bits(category)
        coefficients = 1
        ac_table = self.tables[(1, ac_id)]
        while coefficients < 64:
            symbol = ac_table.decode(reader)
            run, size = symbol >> 4, symbol & 15
            if size == 0:
                if run == 0:
                    return  # end of block
                if run != 15:
                    raise _JpegStructureError("bad AC symbol")
                coefficients += 16
                continue
            coefficients += run + 1
            if coefficients > 64:
                raise _JpegStructureError("bad AC run")
            reader.skip_bits(size)
        if coefficients != 64:
            raise _JpegStructureError("bad block")


def _jpeg_structure_complete(data: bytes) -> bool:
    """True only for a complete baseline/extended-sequential JPEG stream."""
    try:
        return _JpegStructure(data).complete()
    except Exception:
        return False


class CloudflareImageClient:
    """One bounded text-to-image request using a user's account credentials."""

    def __init__(self, account_id: str, api_token: str, *,
                 transport: Transport = post_json, timeout: float = 95.0):
        self.account_id = validate_account_id(account_id)
        self._api_token = validate_api_token(api_token)
        self.transport = transport
        self.timeout = max(5.0, min(float(timeout), 150.0))

    def __repr__(self) -> str:
        return "CloudflareImageClient(account_id=..., api_token=<protected>)"

    def generate(self, prompt: str, *, steps: int = DEFAULT_STEPS,
                 cancel: threading.Event | None = None) -> GeneratedImage:
        if not isinstance(prompt, str):
            raise AtelierError("이미지 프롬프트가 비어 있어요.")
        prompt = re.sub(r"\s+", " ", prompt).strip()
        if not prompt:
            raise AtelierError("만들고 싶은 장면을 적어 주세요.")
        if len(prompt) > MAX_PROMPT_CHARS:
            raise AtelierError(f"이미지 프롬프트는 {MAX_PROMPT_CHARS}자 이내여야 해요.")
        if type(steps) is not int or not 1 <= steps <= MAX_STEPS:
            raise AtelierError("이미지 생성 단계는 1~8 사이여야 해요.")
        if cancel is not None and cancel.is_set():
            raise AtelierError("요청을 취소했어요.")
        headers = {"Authorization": "Bearer " + self._api_token}
        response = self.transport(
            _ENDPOINT.format(account=self.account_id),
            {"prompt": prompt, "steps": steps}, headers=headers,
            timeout=self.timeout, cancel=cancel, max_response=MAX_RESPONSE_BYTES,
        )
        if response.status != 200:
            if response.status in (401, 403):
                raise AtelierError("Cloudflare 연결 정보가 올바르지 않거나 권한이 없어요. 무료 이미지 연결을 다시 확인해 주세요.")
            if response.status == 429:
                raise AtelierError("오늘의 무료 AI 사용량을 다 썼을 수 있어요. Cloudflare 무료 배분은 한국 시간 오전 9시에 초기화돼요.")
            if response.status in (400, 413, 422):
                raise AtelierError("프롬프트가 이미지 모델에 맞지 않아요. 문장을 조금 바꿔 다시 시도해 주세요.")
            if response.status >= 500:
                raise AtelierError("Cloudflare가 잠시 응답하지 않아요. 프롬프트를 보관했으니 잠시 후 다시 시도해 주세요.")
            raise AtelierError("무료 이미지를 만들지 못했어요. 잠시 후 다시 시도해 주세요.")
        try:
            value = json.loads(response.body.decode("utf-8"))
            if not isinstance(value, dict) or value.get("success") is not True:
                raise AtelierError("Cloudflare가 이미지를 만들지 못했어요. 연결과 무료 한도를 확인해 주세요.")
            result = value["result"]
            encoded = result["image"] if isinstance(result, dict) else result
            if not isinstance(encoded, str) or not encoded:
                raise AtelierError("이미지 응답을 읽지 못했어요.")
            compact = re.sub(rb"\s+", b"", encoded.encode("ascii"))
            if len(compact) > (MAX_IMAGE_BYTES * 4 // 3) + 8:
                raise AtelierError("생성된 이미지가 너무 커서 저장할 수 없어요.")
            data = base64.b64decode(compact, validate=True)
        except AtelierError:
            raise
        except (KeyError, TypeError, ValueError, UnicodeError, binascii.Error) as exc:
            raise AtelierError("이미지 응답을 읽지 못했어요.") from exc
        media_type = _media_type(data)
        if len(data) > MAX_IMAGE_BYTES or media_type is None:
            raise AtelierError("생성된 파일이 지원하는 이미지 형식이 아니거나 너무 커요.")
        if not _container_complete(data, media_type):
            raise AtelierError("이미지 응답을 읽지 못했어요. 받은 이미지 파일이 손상됐을 수 있어요.")
        if media_type == "image/jpeg" and not _jpeg_structure_complete(data):
            raise AtelierError("이미지 응답을 읽지 못했어요. 받은 이미지 파일이 손상됐을 수 있어요.")
        if not _decodable_image(data):
            raise AtelierError("이미지 응답을 읽지 못했어요. 받은 이미지 파일이 손상됐을 수 있어요.")
        if cancel is not None and cancel.is_set():
            raise AtelierError("요청을 취소했어요.")
        return GeneratedImage(data=data, media_type=media_type, steps=steps)
