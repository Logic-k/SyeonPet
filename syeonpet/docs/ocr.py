"""스캔·사진 이미지에서 글자를 읽는 Windows 로컬 OCR.

Windows에 내장된 WinRT OCR을 PowerShell로 호출한다. 네트워크나 외부 AI
서비스는 쓰지 않으며, 원본 이미지도 바꾸지 않는다.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from syeonpet.docs.batch import BatchResult, _out_name
from syeonpet.docs.pdf_export import is_image_file

_SCRIPT = Path(__file__).with_name("winocr.ps1")
_MAX_OCR_DIMENSION = 9000  # WinRT 한계 10000보다 약간 낮게 둔다.
OCR_NOTICE = "Windows 글자 인식 결과입니다. 틀린 글자가 있을 수 있으니 원본과 꼭 대조해 주세요."
# 글자를 읽은 뒤 같은 _변환결과 폴더에서 이어서 할 수 있는 일
FOLLOW_UPS = {
    "ai": "AI용 텍스트",
    "mask": "개인정보 가림본",
    "review": "공문서 표기 검수 보고서",
}


class OcrError(RuntimeError):
    """Windows OCR 실행 실패."""


def _powershell_exe() -> str:
    exe = shutil.which("powershell") or shutil.which("powershell.exe")
    if exe:
        return exe
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    candidate = Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if candidate.is_file():
        return str(candidate)
    raise OcrError("Windows PowerShell을 찾지 못해 글자 인식을 시작할 수 없습니다.")


def _prepare_image(src: Path, out: Path) -> None:
    """OCR이 읽기 쉽게 알파를 없애고 너무 작거나 큰 이미지 크기만 조정한다."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QImageReader, QPainter

    reader = QImageReader(str(src))
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        raise ValueError("이미지를 읽지 못했습니다.")

    if image.hasAlphaChannel():
        flat = QImage(image.size(), QImage.Format.Format_RGB32)
        flat.fill(QColor("white"))
        painter = QPainter(flat)
        painter.drawImage(0, 0, image)
        painter.end()
        image = flat
    elif image.format() != QImage.Format.Format_RGB32:
        image = image.convertToFormat(QImage.Format.Format_RGB32)

    width, height = image.width(), image.height()
    longest = max(width, height)
    shortest = min(width, height)
    scale = 1.0
    if longest > _MAX_OCR_DIMENSION:
        scale = _MAX_OCR_DIMENSION / longest
    elif longest < 1400:
        scale = min(2.0, 1400 / longest)
    if shortest * scale < 60:
        scale = max(scale, 60 / shortest)
    scale = min(scale, _MAX_OCR_DIMENSION / longest)
    if abs(scale - 1.0) > 0.01:
        image = image.scaled(
            max(1, round(width * scale)), max(1, round(height * scale)),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation)

    if not image.save(str(out), "PNG"):
        raise OcrError("글자 인식용 임시 이미지를 만들지 못했습니다.")


def _decode(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


def recognize_image(src: str | Path, language: str = "ko-KR", timeout: int = 45) -> str:
    """Read text lines from one image with Windows OCR. Returns ``""`` if no text."""
    src = Path(src)
    if not src.is_file():
        raise FileNotFoundError("이미지 파일을 찾지 못했습니다.")
    if not is_image_file(src):
        raise ValueError("글자 인식은 이미지 파일만 할 수 있습니다.")
    if not _SCRIPT.is_file():
        raise OcrError("글자 인식 도구 파일이 빠져 있습니다.")

    with tempfile.TemporaryDirectory(prefix="syeon-ocr-") as temporary:
        prepared = Path(temporary) / "ocr-input.png"
        _prepare_image(src, prepared)
        command = [
            _powershell_exe(), "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(_SCRIPT), "-Path", str(prepared), "-Language", language,
        ]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            completed = subprocess.run(
                command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=timeout, creationflags=flags, check=False)
        except subprocess.TimeoutExpired as exc:
            raise OcrError("글자 인식이 오래 걸려 중단했습니다.") from exc
        except OSError as exc:
            raise OcrError("Windows 글자 인식기를 시작하지 못했습니다.") from exc

    if completed.returncode != 0:
        detail = next((ln.strip() for ln in _decode(completed.stderr).splitlines() if ln.strip()), "")
        if "No OCR engine" in detail or "not installed" in detail:
            raise OcrError("이 PC에서 Windows 한국어 글자 인식 언어를 찾지 못했습니다. Windows 언어 설정에서 한국어 OCR 설치를 확인해 주세요.")
        raise OcrError(f"Windows 글자 인식에 실패했습니다.{(' ' + detail[:120]) if detail else ''}")
    lines = [ln.strip() for ln in _decode(completed.stdout).replace("\r\n", "\n").split("\n")]
    return "\n".join(ln for ln in lines if ln)


def ocr_images(image_paths: list[str | Path], out_dir: str | Path,
               language: str = "ko-KR") -> BatchResult:
    """OCR each image into a new markdown file; sources are never modified."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    result = BatchResult()
    for item in image_paths:
        src = Path(item)
        try:
            text = recognize_image(src, language=language)
        except Exception as exc:  # noqa: BLE001
            result.failed.append((src, str(exc)))
            continue
        if not text.strip():
            result.failed.append((src, "이미지에서 글자를 찾지 못했습니다"))
            continue
        out = _out_name(src, out_dir, "_글자인식", ".md")
        content = (f"# {src.name}\n\n"
                   f"> {OCR_NOTICE}\n\n"
                   + text + "\n")
        try:
            out.write_text(content, encoding="utf-8")
        except OSError as exc:
            result.failed.append((src, f"결과를 저장하지 못했습니다: {exc}"))
            continue
        result.done.append((src, out))
    return result



def recognized_text(ocr_md: str | Path) -> str:
    """Body of an ``ocr_images`` output file, without its title and notice lines."""
    lines = Path(ocr_md).read_text(encoding="utf-8").splitlines()
    while lines and (not lines[0].strip() or lines[0].startswith("# ")
                     or lines[0].startswith(f"> {OCR_NOTICE}")):
        lines.pop(0)
    return "\n".join(lines).strip()


def follow_up(step: str, ocr_result: BatchResult, out_dir: str | Path) -> BatchResult:
    """Feed the OCR text files into an existing tool; results land in ``out_dir``.

    Only the OCR outputs are read, so the scanned images stay untouched.
    """
    from syeonpet.docs import official_rules as rules
    from syeonpet.docs.batch import convert_for_ai

    out_dir = Path(out_dir)
    sources = [out for _src, out in ocr_result.done]
    if step in ("ai", "mask"):
        return convert_for_ai(sources, out_dir, mask=(step == "mask"), keep_lines=True)
    if step != "review":
        raise ValueError(f"알 수 없는 이어서 할 일입니다: {step}")
    result = BatchResult()
    for md in sources:
        try:
            text = recognized_text(md)
            report = rules.render_report(text, rules.review_official_document(text))
            out = _out_name(md, out_dir, "_검수결과", ".txt")
            out.write_text("※ 글자 인식(OCR) 결과를 검수했습니다. 인식 오류 때문에 생긴 지적일 수 있으니 "
                           "원본과 꼭 대조해 주세요.\n\n" + report + "\n", encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            result.failed.append((md, str(exc)))
            continue
        result.done.append((md, out))
    return result
