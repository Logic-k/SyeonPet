"""스캔·사진 이미지와 스캔 PDF에서 글자를 읽는 Windows 로컬 OCR.

Windows에 내장된 WinRT OCR을 PowerShell로 호출한다. 스캔 PDF는 내장
Windows.Data.Pdf로 쪽마다 임시 이미지를 만든 뒤 같은 OCR로 읽는다.
네트워크나 외부 AI 서비스는 쓰지 않으며, 원본 파일도 바꾸지 않는다.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Callable

from syeonpet.docs.batch import BatchResult, _out_name, is_pdf_file
from syeonpet.docs.pdf_export import is_image_file

_SCRIPT = Path(__file__).with_name("winocr.ps1")
_PDF_SCRIPT = Path(__file__).with_name("winpdf.ps1")
_MAX_OCR_DIMENSION = 9000  # WinRT 한계 10000보다 약간 낮게 둔다.
MAX_PDF_PAGES = 100  # 한 PDF에서 읽는 최대 쪽 수
_PDF_PAGE_SHORT_SIDE = 2000  # 쪽 이미지의 짧은 변(px): A4 세로면 폭 약 2000px
_PDF_CHUNK = 10  # 한 번에 이미지로 바꾸는 쪽 수
_PDF_SECONDS_PER_PAGE = 15  # 쪽 이미지화 시간 제한: 묶음마다 30초 + 쪽당 15초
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


def _first_error_line(completed) -> str:
    return next((ln.strip() for ln in _decode(completed.stderr).splitlines() if ln.strip()), "")


def _run_script(script: Path, args: list[str], timeout: float, timeout_message: str):
    command = [_powershell_exe(), "-NoProfile", "-ExecutionPolicy", "Bypass",
               "-File", str(script), *args]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return subprocess.run(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=timeout, creationflags=flags, check=False)
    except subprocess.TimeoutExpired as exc:
        raise OcrError(timeout_message) from exc
    except OSError as exc:
        raise OcrError("Windows 글자 인식기를 시작하지 못했습니다.") from exc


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
        completed = _run_script(_SCRIPT, ["-Path", str(prepared), "-Language", language],
                                timeout, "글자 인식이 오래 걸려 중단했습니다.")

    if completed.returncode != 0:
        detail = _first_error_line(completed)
        if "No OCR engine" in detail or "not installed" in detail:
            raise OcrError("이 PC에서 Windows 한국어 글자 인식 언어를 찾지 못했습니다. Windows 언어 설정에서 한국어 OCR 설치를 확인해 주세요.")
        raise OcrError(f"Windows 글자 인식에 실패했습니다.{(' ' + detail[:120]) if detail else ''}")
    lines = [ln.strip() for ln in _decode(completed.stdout).replace("\r\n", "\n").split("\n")]
    return "\n".join(ln for ln in lines if ln)


def _script_lines(completed) -> list[str]:
    return [ln.strip() for ln in _decode(completed.stdout).splitlines() if ln.strip()]


def pdf_page_count(src: str | Path) -> int:
    """Number of pages in a PDF, read with the built-in Windows PDF reader."""
    src = Path(src)
    if not src.is_file():
        raise FileNotFoundError("PDF 파일을 찾지 못했습니다.")
    if not _PDF_SCRIPT.is_file():
        raise OcrError("PDF 쪽 이미지화 도구 파일이 빠져 있습니다.")
    completed = _run_script(_PDF_SCRIPT, ["-Path", str(src), "-Count", "0"], 60,
                            "PDF를 여는 데 오래 걸려 중단했습니다.")
    if completed.returncode != 0:
        detail = _first_error_line(completed)
        raise OcrError("PDF를 열지 못했습니다. 암호가 걸렸거나 손상된 파일일 수 있습니다."
                       + (f" {detail[:120]}" if detail else ""))
    for line in _script_lines(completed):
        if line.startswith("PAGES "):
            return int(line.split()[1])
    raise OcrError("PDF 쪽 수를 알아내지 못했습니다.")


def _render_pdf_pages(src: Path, out_dir: Path, first: int, count: int) -> dict[int, Path | str]:
    """Render pages ``first..first+count-1`` to PNG; each page maps to its image or a reason."""
    reason = "쪽을 이미지로 바꾸지 못했습니다"
    try:
        completed = _run_script(
            _PDF_SCRIPT,
            ["-Path", str(src), "-OutDir", str(out_dir), "-First", str(first),
             "-Count", str(count), "-Short", str(_PDF_PAGE_SHORT_SIDE),
             "-MaxSide", str(_MAX_OCR_DIMENSION)],
            30 + _PDF_SECONDS_PER_PAGE * count, "쪽을 이미지로 바꾸는 데 오래 걸려 중단했습니다.")
    except OcrError as exc:
        lines, reason = [], str(exc)
    else:
        lines = _script_lines(completed)
        detail = _first_error_line(completed) if completed.returncode != 0 else ""
        if detail:
            reason += f": {detail[:120]}"
    succeeded: set[int] = set()
    failed: dict[int, str] = {}
    for line in lines:
        if line.startswith("PAGE "):
            try:
                succeeded.add(int(line.split()[1]))
            except (IndexError, ValueError):
                continue
        elif line.startswith("FAIL "):
            _tag, number, *why = line.split(" ", 2)
            failed[int(number)] = ("쪽을 이미지로 바꾸지 못했습니다"
                                   + (f": {why[0][:120]}" if why else ""))
    pages: dict[int, Path | str] = {}
    for number in range(first, first + count):
        image = out_dir / f"page-{number:04d}.png"
        if number in succeeded and number not in failed and image.is_file():
            pages[number] = image
        else:
            if image.is_file():
                image.unlink(missing_ok=True)
            pages[number] = failed.get(number, reason)
    return pages


def ocr_pdf(src: str | Path, language: str = "ko-KR",
            progress: Callable[[int, int], None] | None = None
            ) -> tuple[int, list[tuple[int, str, str]]]:
    """OCR a scanned PDF page by page.

    Returns ``(total_pages, pages)`` with each page as ``(number, text, error)``.
    A page whose own recognition fails carries its reason and the remaining
    pages are still read; an environment error (``OcrError``, e.g. a missing
    OCR language pack) instead stops reading immediately and propagates.
    Only the first ``MAX_PDF_PAGES`` pages are read. Page images live in a
    temporary folder that is removed afterwards; the PDF is never modified.
    """
    src = Path(src)
    total = pdf_page_count(src)
    if total <= 0:
        raise OcrError("PDF에 쪽이 없습니다.")
    wanted = min(total, MAX_PDF_PAGES)
    pages: list[tuple[int, str, str]] = []
    with tempfile.TemporaryDirectory(prefix="syeon-pdf-", ignore_cleanup_errors=True) as temporary:
        folder = Path(temporary)
        for first in range(1, wanted + 1, _PDF_CHUNK):
            count = min(_PDF_CHUNK, wanted - first + 1)
            for number, image in sorted(_render_pdf_pages(src, folder, first, count).items()):
                if progress is not None:
                    progress(number, wanted)
                if isinstance(image, str):
                    pages.append((number, "", image))
                    continue
                try:
                    text = recognize_image(image, language=language)
                except OcrError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    pages.append((number, "", str(exc)))
                else:
                    pages.append((number, text, "" if text.strip() else "글자를 찾지 못했습니다"))
                finally:
                    image.unlink(missing_ok=True)
    return total, pages


def _pdf_body(total: int, pages: list[tuple[int, str, str]]) -> str:
    parts = [f"## {number}쪽\n\n" + (f"[이 쪽은 읽지 못했습니다 — {error}]" if error else text)
             for number, text, error in pages]
    if total > len(pages):
        parts.append(f"[전체 {total}쪽 중 앞 {len(pages)}쪽만 읽었습니다]")
    return "\n\n".join(parts)


def _read_pdf(src: Path, language: str, result: BatchResult,
              progress: Callable[[str], None] | None, where: str) -> str:
    def page_progress(number: int, wanted: int):
        if progress is not None:
            progress(f"{src.name} {number}/{wanted}쪽 읽는 중{where}")

    total, pages = ocr_pdf(src, language=language, progress=page_progress)
    if not any(not error for _n, _t, error in pages):
        reasons = {error for _n, _t, error in pages}
        raise OcrError("모든 쪽을 읽지 못했습니다" + (f": {reasons.pop()}" if len(reasons) == 1 else ""))
    missed = [f"{number}쪽" for number, _t, error in pages if error]
    if missed:
        result.warnings.append((src, "읽지 못한 쪽 " + ", ".join(missed)))
    if total > len(pages):
        result.warnings.append((src, f"전체 {total}쪽 중 앞 {len(pages)}쪽만 읽었습니다"))
    return _pdf_body(total, pages)


def ocr_images(image_paths: list[str | Path], out_dir: str | Path,
               language: str = "ko-KR",
               progress: Callable[[str], None] | None = None) -> BatchResult:
    """OCR each image or scanned PDF into a new markdown file; sources are never modified.

    A PDF becomes one file with a ``## N쪽`` heading per page, in page order.
    Pages that could not be read are marked in place and listed in
    ``result.warnings``. ``progress`` receives short status lines as work runs.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    result = BatchResult()
    items = [Path(item) for item in image_paths]
    for index, src in enumerate(items, 1):
        where = f" ({index}/{len(items)}번째 파일)" if len(items) > 1 else ""
        try:
            if is_pdf_file(src):
                text = _read_pdf(src, language, result, progress, where)
            else:
                if progress is not None:
                    progress(f"{src.name} 읽는 중{where}")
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
    """Body of an ``ocr_images`` output file, without its title and notice lines.

    Only the one title line and then the one notice line are removed, so a
    recognized line starting with ``# `` and the PDF ``## N쪽`` headings stay.
    """
    lines = Path(ocr_md).read_text(encoding="utf-8").splitlines()
    for header in ("# ", f"> {OCR_NOTICE}"):
        while lines and not lines[0].strip():
            lines.pop(0)
        if lines and lines[0].startswith(header):
            lines.pop(0)
    return "\n".join(lines).strip()


def follow_up(step: str, ocr_result: BatchResult, out_dir: str | Path) -> BatchResult:
    """Feed the OCR text files into an existing tool; results land in ``out_dir``.

    Only the OCR outputs are read, so the scanned images and PDFs stay untouched.
    """
    from syeonpet.docs import official_rules as rules
    from syeonpet.docs.batch import convert_for_ai

    out_dir = Path(out_dir)
    sources = [out for _src, out in ocr_result.done]
    if step in ("ai", "mask"):
        return convert_for_ai(sources, out_dir, mask=(step == "mask"), keep_lines=True)
    if step != "review":
        raise ValueError(f"알 수 없는 이어서 할 일입니다: {step}")
    out_dir.mkdir(parents=True, exist_ok=True)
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
