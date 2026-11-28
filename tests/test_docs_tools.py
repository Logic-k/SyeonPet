"""Regression tests for the 문서 도구 (document tools) package."""
from __future__ import annotations

import csv
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from syeonpet.docs import official_rules as rules
from syeonpet.docs import official_form as oform
from syeonpet.docs import compare as cmp_mod
from syeonpet.docs import batch as batch_mod
from syeonpet.docs import form_fill as fill_mod
from syeonpet.docs import ocr as ocr_mod


class OfficialRulesTests(unittest.TestCase):
    def test_bad_date_forms_flagged_with_fix(self):
        text = "회의는 2026.11.17 개최, 마감은 2026-11-20, 회신은 2026/11/25까지."
        found = rules.review_official_document(text)
        kinds = {f.rule_id for f in found}
        self.assertIn("date_dot", kinds)
        self.assertIn("date_dash", kinds)
        self.assertIn("date_slash", kinds)
        fixes = " ".join(f.suggestion for f in found)
        self.assertIn("년", fixes)

    def test_good_date_not_flagged(self):
        text = "2026년 11월 17일에 회의를 엽니다."
        self.assertEqual(
            [f for f in rules.review_official_document(text) if "date" in f.rule_id], [])

    def test_amount_without_comma_flagged(self):
        found = rules.review_official_document("예산은 1234560원입니다.")
        self.assertTrue(any(f.rule_id == "amount_comma" for f in found))
        self.assertIn("1,234,560", found[0].suggestion)

    def test_amount_with_comma_ok(self):
        found = rules.review_official_document("예산은 1,234,560원입니다.")
        self.assertFalse(any(f.rule_id == "amount_comma" for f in found))

    def test_phone_glue_flagged(self):
        found = rules.review_official_document("연락처 0212345678 로 회신 바랍니다.")
        kinds = {f.rule_id for f in found}
        self.assertIn("phone_glue", kinds)

    def test_attachment_colon_flagged(self):
        found = rules.review_official_document("첨부: 신청서 1부")
        self.assertTrue(any(f.rule_id == "attachment_form" for f in found))

    def test_official_doc_without_ending_flagged(self):
        text = "수신: 교장선생님\n\n제목: 연수 안내\n\n내용입니다"
        found = rules.review_official_document(text)
        self.assertTrue(any(f.rule_id == "ending" for f in found))

    def test_clean_doc_passes(self):
        text = ("수신: 교장선생님\n\n제목: 연수 안내\n\n"
                "일시는 2026년 11월 17일 오후 2시입니다. 끝.")
        found = rules.review_official_document(text)
        self.assertEqual(found, [])
        self.assertIn("못했", rules.render_report(text, found))


class OfficialFormTests(unittest.TestCase):
    def test_gian_marks_missing_fields(self):
        text = oform.build_official_text("gian", {"title": "연수 계획", "body": "본문"})
        self.assertIn("제목: 연수 계획", text)
        self.assertIn("본문", text)
        self.assertIn("[확인 필요]", text)  # 문서번호·수신 등 미입력
        self.assertTrue(text.rstrip().endswith("끝."))

    def test_gian_table_rows_are_hwpx_tables(self):
        with tempfile.TemporaryDirectory() as d:
            out = oform.export_official_doc(
                "gian", {"title": "테스트", "body": "본문", "dept": "교무부"}, Path(d) / "t.hwpx")
            import zipfile
            with zipfile.ZipFile(out) as zf:
                self.assertEqual(zf.namelist()[0], "mimetype")
                section = zf.read("Contents/section0.xml").decode("utf-8")
            self.assertIn("<hp:tbl", section)      # 헤더 표가 실제 표로
            self.assertIn("교무부", section)

    def test_report_form_has_no_gian_header(self):
        text = oform.build_official_text("report", {"title": "계획서", "body": "본문"})
        self.assertNotIn("문서번호", text)
        self.assertIn("계획서", text)


class CompareTests(unittest.TestCase):
    def test_insert_delete_replace_classified(self):
        old = "첫째\n둘째\n셋째\n넷째"
        new = "첫째\n둘째(수정)\n넷째\n다섯째"
        rows = cmp_mod.compare_documents(old, new)
        notes = {r.note for r in rows}
        self.assertIn("수정", notes)
        self.assertIn("삭제", notes)
        self.assertIn("추가", notes)
        self.assertGreaterEqual(cmp_mod.changed_count(rows), 3)

    def test_identical_docs_no_changes(self):
        rows = cmp_mod.compare_documents("가\n나", "가\n나")
        self.assertEqual(cmp_mod.changed_count(rows), 0)

    def test_csv_export_has_bom_and_header(self):
        with tempfile.TemporaryDirectory() as d:
            rows = [cmp_mod.CompareRow("구", "신", "수정")]
            out = cmp_mod.export_compare_csv(rows, Path(d) / "t.csv")
            raw = out.read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            with open(out, encoding="utf-8-sig", newline="") as fh:
                parsed = list(csv.reader(fh))
            self.assertEqual(parsed[0], ["구조항", "신조항", "비고"])
            self.assertEqual(parsed[1], ["구", "신", "수정"])


class BatchTests(unittest.TestCase):
    def _mkdocs(self, d: str):
        p = Path(d)
        (p / "a.txt").write_text("첫 문서입니다.", encoding="utf-8")
        (p / "b.txt").write_text("연락처 010-1234-5678 두 번째 문서.", encoding="utf-8")
        return p

    def test_collect_only_supported(self):
        with tempfile.TemporaryDirectory() as d:
            p = self._mkdocs(d)
            (p / "skip.exe").write_bytes(b"x")
            files = batch_mod.collect_documents(p)
            self.assertEqual(len(files), 2)

    def test_ai_convert_writes_new_files_never_touches_source(self):
        with tempfile.TemporaryDirectory() as d:
            p = self._mkdocs(d)
            out_dir = p / "out"
            orig = (p / "a.txt").read_text(encoding="utf-8")
            result = batch_mod.convert_for_ai(batch_mod.collect_documents(p), out_dir)
            self.assertEqual(len(result.done), 2)
            self.assertEqual((p / "a.txt").read_text(encoding="utf-8"), orig)
            self.assertTrue(all(f.suffix == ".md" for _, f in result.done))

    def test_mask_convert_redacts_pii_in_output(self):
        with tempfile.TemporaryDirectory() as d:
            p = self._mkdocs(d)
            out_dir = p / "out"
            result = batch_mod.convert_for_ai(batch_mod.collect_documents(p), out_dir, mask=True)
            masked = next(f for s, f in result.done if s.stem == "b")
            content = masked.read_text(encoding="utf-8")
            self.assertNotIn("010-1234-5678", content)
            self.assertIn("가림", content)

    def test_hwpx_convert_skips_non_hwp_and_writes_hwpx(self):
        with tempfile.TemporaryDirectory() as d:
            p = self._mkdocs(d)
            out_dir = p / "out"
            result = batch_mod.convert_hwp_to_hwpx(batch_mod.collect_documents(p), out_dir)
            # txt files are not hwp — extractor still converts them? .hwp filter applies
            # via collect_documents exts; direct call converts readable docs to hwpx.
            self.assertTrue(all(f.suffix == ".hwpx" for _, f in result.done))


class FormFillTests(unittest.TestCase):
    def test_keys_and_fill(self):
        tmpl = "성명: {{성명}} / 부서: {{부서}} / 기한: {{마감}}"
        self.assertEqual(fill_mod.template_keys(tmpl), ["성명", "부서", "마감"])
        out = fill_mod.fill_template(tmpl, {"성명": "김철수", "부서": "교무부"})
        self.assertIn("김철수", out)
        self.assertIn("[확인 필요]", out)  # 마감 미입력

    def test_csv_rows_bom(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "rows.csv"
            with open(path, "w", encoding="utf-8-sig", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["성명", "날짜"])
                w.writerow(["김철수", "2026-11-17"])
            rows = fill_mod.read_rows(path)
            self.assertEqual(rows[0]["성명"], "김철수")

    def test_fill_documents_writes_per_row(self):
        with tempfile.TemporaryDirectory() as d:
            out_dir = Path(d) / "out"
            result = fill_mod.fill_documents(
                "성명 {{성명}} 님 안내", [{"성명": "가"}, {"성명": "나"}], out_dir)
            self.assertEqual(len(result.done), 2)
            self.assertTrue(all(f.suffix == ".hwpx" for f in result.done))


class PdfExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_text_to_pdf_valid_and_paginates(self):
        from syeonpet.docs.pdf_export import export_text_to_pdf
        with tempfile.TemporaryDirectory() as d:
            out = export_text_to_pdf("첫 줄\n" + "본문 줄\n" * 200, Path(d) / "t.pdf", title="테스트")
            data = out.read_bytes()
            self.assertTrue(data.startswith(b"%PDF"))
            self.assertGreater(len(data), 2000)  # 200줄이면 실제 내용이 들어감

    def test_images_to_pdf_bundle(self):
        from PySide6.QtGui import QColor, QImage
        from syeonpet.docs.pdf_export import export_images_to_pdf
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            imgs = []
            for i, c in enumerate((QColor(255, 0, 0), QColor(0, 0, 255))):
                img = QImage(64, 64, QImage.Format.Format_RGB32)
                img.fill(c)
                p = d / f"p{i}.png"
                img.save(str(p))
                imgs.append(p)
            out = export_images_to_pdf(imgs, d / "bundle.pdf")
            self.assertTrue(out.read_bytes().startswith(b"%PDF"))
            self.assertIn(b"/Type /Page", out.read_bytes())

    def test_no_images_raises(self):
        from syeonpet.docs.pdf_export import export_images_to_pdf
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                export_images_to_pdf([], Path(d) / "x.pdf")

    def test_batch_convert_to_pdf(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "a.txt").write_text("PDF로 바꿀 문서", encoding="utf-8")
            out_dir = p / "out"
            result = batch_mod.convert_to_pdf(batch_mod.collect_documents(p), out_dir)
            self.assertEqual(len(result.done), 1)
            self.assertTrue(result.done[0][1].read_bytes().startswith(b"%PDF"))


class OcrTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _make_image(self, path: Path, width: int = 300, height: int = 30) -> Path:
        from PySide6.QtGui import QColor, QImage
        image = QImage(width, height, QImage.Format.Format_RGB32)
        image.fill(QColor("white"))
        self.assertTrue(image.save(str(path)))
        return path

    def test_prepare_image_flattens_and_upscales_small_input(self):
        from PySide6.QtGui import QImage
        with tempfile.TemporaryDirectory() as d:
            src = self._make_image(Path(d) / "small.png")
            out = Path(d) / "prepared.png"
            ocr_mod._prepare_image(src, out)
            prepared = QImage(str(out))
            self.assertFalse(prepared.isNull())
            self.assertEqual((prepared.width(), prepared.height()), (600, 60))

    def test_ocr_images_writes_markdown_without_touching_source(self):
        with tempfile.TemporaryDirectory() as d:
            src = self._make_image(Path(d) / "scan.png")
            original = src.read_bytes()
            calls = []

            def fake_run(command, **kwargs):
                calls.append(command)
                return SimpleNamespace(
                    returncode=0,
                    stdout=" 첫째 줄 \r\n\r\n둘째 줄\r\n".encode("utf-8"),
                    stderr=b"")

            with patch.object(ocr_mod, "_powershell_exe", return_value="powershell"), \
                    patch.object(ocr_mod.subprocess, "run", side_effect=fake_run):
                result = ocr_mod.ocr_images([src], Path(d) / "out")

            self.assertEqual(len(result.done), 1)
            self.assertEqual(result.failed, [])
            out = result.done[0][1]
            self.assertEqual(out.suffix, ".md")
            content = out.read_text(encoding="utf-8")
            self.assertIn("첫째 줄\n둘째 줄", content)
            self.assertIn("원본과 꼭 대조", content)
            self.assertEqual(src.read_bytes(), original)
            self.assertIn("-ExecutionPolicy", calls[0])
            self.assertIn("Bypass", calls[0])

    def test_ocr_failure_is_reported_per_file(self):
        with tempfile.TemporaryDirectory() as d:
            src = self._make_image(Path(d) / "scan.png")

            def fake_run(command, **kwargs):
                return SimpleNamespace(returncode=1, stdout=b"", stderr="boom".encode("utf-8"))

            with patch.object(ocr_mod, "_powershell_exe", return_value="powershell"), \
                    patch.object(ocr_mod.subprocess, "run", side_effect=fake_run):
                result = ocr_mod.ocr_images([src], Path(d) / "out")

            self.assertEqual(result.done, [])
            self.assertEqual(len(result.failed), 1)
            self.assertIn("실패", result.failed[0][1])

    def test_ocr_rejects_non_image_and_empty_recognition(self):
        with tempfile.TemporaryDirectory() as d:
            text_file = Path(d) / "not-image.txt"
            text_file.write_text("문서", encoding="utf-8")
            result = ocr_mod.ocr_images([text_file], Path(d) / "out")
            self.assertEqual(len(result.failed), 1)
            self.assertIn("이미지 파일만", result.failed[0][1])

            src = self._make_image(Path(d) / "blank.png")
            with patch.object(ocr_mod, "_powershell_exe", return_value="powershell"), \
                    patch.object(ocr_mod.subprocess, "run",
                                 return_value=SimpleNamespace(returncode=0, stdout=b"", stderr=b"")):
                result = ocr_mod.ocr_images([src], Path(d) / "out")
            self.assertEqual(len(result.failed), 1)
            self.assertIn("글자를 찾지 못", result.failed[0][1])

    def test_winocr_bridge_is_ascii_and_batch_mode_exposes_ocr(self):
        script = Path(ocr_mod.__file__).with_name("winocr.ps1")
        self.assertTrue(script.is_file())
        script.read_bytes().decode("ascii")

        from syeonpet.docs.docs_ui import DocsToolsWidget
        widget = DocsToolsWidget()
        modes = [widget.batch_mode.itemData(i) for i in range(widget.batch_mode.count())]
        self.assertIn("ocr", modes)
        widget.deleteLater()

    _SCAN_LINES = "학부모 연수 안내\r\n문의: 010-1234-5678\r\n예산: 1500000원\r\n"

    def _fake_ocr_run(self, command, **kwargs):
        return SimpleNamespace(returncode=0, stdout=self._SCAN_LINES.encode("utf-8"), stderr=b"")

    def test_ocr_follow_up_feeds_existing_tools_without_touching_source(self):
        with tempfile.TemporaryDirectory() as d:
            src = self._make_image(Path(d) / "scan.png")
            original = src.read_bytes()
            out_dir = Path(d) / "_변환결과"
            with patch.object(ocr_mod, "_powershell_exe", return_value="powershell"), \
                    patch.object(ocr_mod.subprocess, "run", side_effect=self._fake_ocr_run):
                read = ocr_mod.ocr_images([src], out_dir)
            ocr_md = read.done[0][1]

            ai = ocr_mod.follow_up("ai", read, out_dir)
            masked = ocr_mod.follow_up("mask", read, out_dir)
            review = ocr_mod.follow_up("review", read, out_dir)

            for res in (ai, masked, review):
                self.assertEqual(res.failed, [])
                self.assertEqual(res.done[0][0], ocr_md)
                self.assertEqual(res.done[0][1].parent, out_dir)
            ai_text = ai.done[0][1].read_text(encoding="utf-8")
            # OCR 줄바꿈이 AI용·가림본에서도 그대로 남는다
            self.assertIn("학부모 연수 안내\n문의: 010-1234-5678\n예산: 1500000원", ai_text)
            self.assertIn("원본과 꼭 대조", ai_text)
            masked_text = masked.done[0][1].read_text(encoding="utf-8")
            self.assertNotIn("010-1234-5678", masked_text)
            self.assertIn("가림", masked_text)
            self.assertRegex(masked_text, r"학부모 연수 안내\n문의: [^\n]*가림[^\n]*\n예산: 1500000원")
            self.assertIn("원본과 꼭 대조", masked_text)
            report = review.done[0][1].read_text(encoding="utf-8")
            self.assertTrue(review.done[0][1].name.endswith("_검수결과.txt"))
            self.assertIn("원본과 꼭 대조", report)
            # 검수는 인식한 본문만 줄 그대로 본다: 셋째 줄 금액
            self.assertIn("3행 · 금액 쉼표", report)
            self.assertIn("1,500,000원", report)
            self.assertEqual(src.read_bytes(), original)
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["_변환결과", "scan.png"])

            # 일반 문서 변환은 예전처럼 추출기 경로(공백 정리)를 그대로 쓴다
            plain = batch_mod.convert_for_ai([ocr_md], Path(d) / "plain")
            self.assertNotIn("\n문의:", plain.done[0][1].read_text(encoding="utf-8"))
            with self.assertRaises(ValueError):
                ocr_mod.follow_up("pdf", read, out_dir)

    def _run_batch_ocr(self, widget, folder: Path):
        from PySide6.QtWidgets import QApplication
        import time
        from syeonpet.docs import docs_ui
        with patch.object(docs_ui.QFileDialog, "getExistingDirectory", return_value=str(folder)), \
                patch.object(ocr_mod, "_powershell_exe", return_value="powershell"), \
                patch.object(ocr_mod.subprocess, "run", side_effect=self._fake_ocr_run):
            widget.batch_btn.click()
            locked = (widget.batch_btn.isEnabled(), widget.batch_mode.isEnabled(),
                      widget.ocr_next.isEnabled())
            deadline = time.time() + 20
            while widget._ocr_busy and time.time() < deadline:
                QApplication.processEvents()
                time.sleep(0.01)
        self.assertFalse(widget._ocr_busy)
        return locked

    def test_batch_card_chains_ocr_into_chosen_follow_up(self):
        from syeonpet.docs.docs_ui import DocsToolsWidget
        widget = DocsToolsWidget()
        try:
            self.assertTrue(widget.ocr_next_box.isHidden())
            widget.batch_mode.setCurrentIndex(widget.batch_mode.findData("ocr"))
            self.assertFalse(widget.ocr_next_box.isHidden())
            follow_ups = [widget.ocr_next.itemData(i) for i in range(widget.ocr_next.count())]
            self.assertEqual(follow_ups, ["", "ai", "mask", "review"])

            expected = {"ai": "_글자인식_AI용.md", "mask": "_글자인식_AI용_가림.md",
                        "review": "_글자인식_검수결과.txt"}
            for step, suffix in expected.items():
                with tempfile.TemporaryDirectory() as d:
                    src = self._make_image(Path(d) / "학부모 안내.png")
                    original = src.read_bytes()
                    widget.ocr_next.setCurrentIndex(widget.ocr_next.findData(step))
                    locked = self._run_batch_ocr(widget, Path(d))
                    self.assertEqual(locked, (False, False, False))
                    out_dir = Path(d) / "_변환결과"
                    names = sorted(p.name for p in out_dir.iterdir())
                    self.assertEqual(names, sorted(["학부모 안내_글자인식.md", "학부모 안내" + suffix]))
                    status = widget.status.text()
                    self.assertIn(f"이어서 {ocr_mod.FOLLOW_UPS[step]} 1개 완료", status)
                    self.assertIn("원본과 꼭 대조", status)
                    chained = (out_dir / ("학부모 안내" + suffix)).read_text(encoding="utf-8")
                    if step != "review":
                        self.assertRegex(chained, r"학부모 연수 안내\n문의: ")
                    self.assertEqual(src.read_bytes(), original)
                    self.assertTrue(widget.batch_btn.isEnabled())
                    self.assertTrue(widget.ocr_next.isEnabled())

            with tempfile.TemporaryDirectory() as d:
                self._make_image(Path(d) / "only.png")
                widget.ocr_next.setCurrentIndex(0)
                self._run_batch_ocr(widget, Path(d))
                self.assertEqual([p.name for p in (Path(d) / "_변환결과").iterdir()],
                                 ["only_글자인식.md"])
                self.assertNotIn("이어서", widget.status.text())
                self.assertIn("원본과 꼭 대조", widget.status.text())
        finally:
            widget.deleteLater()

    def test_ocr_follow_up_skipped_when_nothing_was_read(self):
        from syeonpet.docs.docs_ui import DocsToolsWidget
        widget = DocsToolsWidget()
        try:
            widget.batch_mode.setCurrentIndex(widget.batch_mode.findData("ocr"))
            widget.ocr_next.setCurrentIndex(widget.ocr_next.findData("mask"))
            with tempfile.TemporaryDirectory() as d:
                self._make_image(Path(d) / "blank.png")
                with patch.object(self, "_SCAN_LINES", ""):
                    self._run_batch_ocr(widget, Path(d))
                self.assertEqual(list((Path(d) / "_변환결과").iterdir()), [])
                self.assertIn("건너뛰었어요", widget.status.text())
                self.assertIn("원본과 꼭 대조", widget.status.text())
        finally:
            widget.deleteLater()

    def test_recognized_text_strips_only_one_title_and_one_notice(self):
        with tempfile.TemporaryDirectory() as d:
            md = Path(d) / "scan_글자인식.md"
            md.write_text(f"# scan.pdf\n\n> {ocr_mod.OCR_NOTICE}\n\n"
                          "# 인식된 첫 줄도 샵으로 시작\n## 1쪽\n\n본문", encoding="utf-8")
            self.assertEqual(ocr_mod.recognized_text(md),
                             "# 인식된 첫 줄도 샵으로 시작\n## 1쪽\n\n본문")
            md.write_text("# a.png\n\n# 둘째 제목처럼 보이는 본문\n본문", encoding="utf-8")
            self.assertEqual(ocr_mod.recognized_text(md), "# 둘째 제목처럼 보이는 본문\n본문")

    def test_review_follow_up_creates_missing_out_dir(self):
        with tempfile.TemporaryDirectory() as d:
            md = Path(d) / "scan_글자인식.md"
            md.write_text(f"# scan.png\n\n> {ocr_mod.OCR_NOTICE}\n\n예산: 1500000원\n", encoding="utf-8")
            out_dir = Path(d) / "새 폴더" / "검수"
            res = ocr_mod.follow_up("review", batch_mod.BatchResult(done=[(md, md)]), out_dir)
            self.assertEqual(res.failed, [])
            self.assertEqual(res.done[0][1].parent, out_dir)


class ScanPdfOcrTests(unittest.TestCase):
    """스캔 PDF → 쪽 이미지 → OCR → 쪽 순서대로 한 파일 (WinRT는 가짜로 대신한다)."""

    _SCAN_LINES = "학부모 연수 안내\r\n문의: 010-1234-5678\r\n예산: 1500000원\r\n"

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _make_pdf(self, path: Path) -> Path:
        path.write_bytes(b"%PDF-1.4 scanned pages, no text layer\n")
        return path

    def _fake_run(self, pages=3, fail=(), open_error=False, render_timeout=False, ocr_text=None):
        """subprocess.run 대역: winpdf.ps1은 쪽 PNG를 만들고 winocr.ps1은 글자를 돌려준다."""
        import subprocess
        from PySide6.QtGui import QColor, QImage
        calls = {"render_dirs": [], "chunks": []}

        def run(command, **kwargs):
            script = Path(command[command.index("-File") + 1]).name
            if script == "winocr.ps1":
                text = self._SCAN_LINES if ocr_text is None else ocr_text
                return SimpleNamespace(returncode=0, stdout=text.encode("utf-8"), stderr=b"")
            self.assertEqual(script, "winpdf.ps1")
            arg = lambda name, default=None: (command[command.index(name) + 1]  # noqa: E731
                                              if name in command else default)
            if open_error:
                return SimpleNamespace(returncode=1, stdout=b"",
                                       stderr="The file is password protected.".encode("utf-8"))
            if arg("-Count") == "0":
                return SimpleNamespace(returncode=0, stdout=f"PAGES {pages}\r\n".encode(), stderr=b"")
            if render_timeout:
                raise subprocess.TimeoutExpired(command, kwargs.get("timeout"))
            out_dir, first, count = Path(arg("-OutDir")), int(arg("-First")), int(arg("-Count"))
            calls["render_dirs"].append(out_dir)
            calls["chunks"].append((first, count))
            lines = [f"PAGES {pages}"]
            # 일부러 뒤쪽부터 알려 줘도 결과는 쪽 순서대로 합쳐져야 한다
            for number in reversed(range(first, min(pages, first + count - 1) + 1)):
                if number in fail:
                    lines.append(f"FAIL {number} Render failed on this page.")
                    continue
                image = QImage(400 + number, 60, QImage.Format.Format_RGB32)
                image.fill(QColor("white"))
                self.assertTrue(image.save(str(out_dir / f"page-{number:04d}.png")))
                lines.append(f"PAGE {number}")
            return SimpleNamespace(returncode=0, stdout="\r\n".join(lines).encode(), stderr=b"")

        return run, calls

    def _page_text_by_image(self, image, language="ko-KR", timeout=45):
        number = int(Path(image).stem.split("-")[1])
        return f"{number}쪽 첫 줄\n{number}쪽 둘째 줄"

    def test_pdf_and_bridge_script_are_collected_and_shipped(self):
        script = Path(ocr_mod.__file__).with_name("winpdf.ps1")
        script.read_bytes().decode("ascii")
        self.assertIn("Windows.Data.Pdf", script.read_text(encoding="ascii"))
        import importlib.util
        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location("syeon_build_release_pdf", root / "tools/build_release.py")
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        self.assertIn("syeonpet/docs/winpdf.ps1", builder.TOOL_DATA)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            for name in ("b 스캔.PDF", "a 사진.png", "c 메모.txt", "d 표.hwpx"):
                (p / name).write_bytes(b"x")
            (p / "폴더.pdf").mkdir()
            self.assertEqual([x.name for x in batch_mod.collect_ocr_sources(p)],
                             ["a 사진.png", "b 스캔.PDF"])
            self.assertEqual([x.name for x in batch_mod.collect_images(p)], ["a 사진.png"])

    def test_pages_are_merged_in_order_and_failed_page_is_marked(self):
        with tempfile.TemporaryDirectory() as d:
            src = self._make_pdf(Path(d) / "가정통신문 스캔.pdf")
            original = src.read_bytes()
            run, calls = self._fake_run(pages=5, fail={2})
            seen = []
            with patch.object(ocr_mod, "_powershell_exe", return_value="powershell"), \
                    patch.object(ocr_mod, "_PDF_CHUNK", 2), \
                    patch.object(ocr_mod.subprocess, "run", side_effect=run), \
                    patch.object(ocr_mod, "recognize_image", side_effect=self._page_text_by_image):
                result = ocr_mod.ocr_images([src], Path(d) / "_변환결과", progress=seen.append)

            self.assertEqual(result.failed, [])
            self.assertEqual(len(result.done), 1)
            out = result.done[0][1]
            self.assertEqual(out.name, "가정통신문 스캔_글자인식.md")
            content = out.read_text(encoding="utf-8")
            self.assertTrue(content.startswith(f"# 가정통신문 스캔.pdf\n\n> {ocr_mod.OCR_NOTICE}\n\n## 1쪽\n"))
            heads = [content.index(f"## {n}쪽") for n in range(1, 6)]
            self.assertEqual(heads, sorted(heads))
            self.assertIn("## 1쪽\n\n1쪽 첫 줄\n1쪽 둘째 줄\n\n## 2쪽\n\n[이 쪽은 읽지 못했습니다 — "
                          "쪽을 이미지로 바꾸지 못했습니다: Render failed on this page.]\n\n## 3쪽\n\n3쪽 첫 줄",
                          content)
            self.assertTrue(content.endswith("5쪽 첫 줄\n5쪽 둘째 줄\n"))
            self.assertEqual(result.warnings, [(src, "읽지 못한 쪽 2쪽")])
            self.assertEqual(calls["chunks"], [(1, 2), (3, 2), (5, 1)])
            self.assertEqual(seen, [f"가정통신문 스캔.pdf {n}/5쪽 읽는 중" for n in range(1, 6)])
            # 쪽 이미지는 임시 폴더에만 생기고 끝나면 지워진다. 원본 PDF는 그대로다.
            self.assertTrue(calls["render_dirs"])
            self.assertFalse(any(folder.exists() for folder in calls["render_dirs"]))
            self.assertNotIn(Path(d), [folder.parent for folder in calls["render_dirs"]])
            self.assertEqual(src.read_bytes(), original)
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["_변환결과", "가정통신문 스캔.pdf"])

    def test_unconfirmed_page_render_is_rejected_not_accepted_from_file_alone(self):
        """winpdf.ps1이 쪽을 끝까지 그리지 못하고 죽으면, 디스크에 파일이 남아
        있어도 "PAGE n" 완료 출력이 없는 쪽은 실패로 처리하고 그 파일은 지운다."""
        from PySide6.QtGui import QColor, QImage

        with tempfile.TemporaryDirectory() as d:
            src = self._make_pdf(Path(d) / "스캔.pdf")
            out_dir = Path(d) / "pages"
            out_dir.mkdir()

            def run(command, **kwargs):
                self.assertEqual(Path(command[command.index("-File") + 1]).name, "winpdf.ps1")
                render_dir = Path(command[command.index("-OutDir") + 1])
                image = QImage(50, 50, QImage.Format.Format_RGB32)
                image.fill(QColor("white"))
                self.assertTrue(image.save(str(render_dir / "page-0001.png")))
                # 2쪽: 렌더 중 죽어 PNG는 (불완전하게) 남았지만 완료 출력은 없다.
                (render_dir / "page-0002.png").write_bytes(b"")
                return SimpleNamespace(returncode=1, stdout=b"PAGE 1\r\n", stderr=b"Render host crashed.")

            with patch.object(ocr_mod, "_powershell_exe", return_value="powershell"), \
                    patch.object(ocr_mod.subprocess, "run", side_effect=run):
                pages = ocr_mod._render_pdf_pages(src, out_dir, 1, 2)

            self.assertEqual(pages[1], out_dir / "page-0001.png")
            self.assertIsInstance(pages[2], str)
            self.assertIn("쪽을 이미지로 바꾸지 못했습니다", pages[2])
            self.assertFalse((out_dir / "page-0002.png").exists())

    def test_environment_ocr_error_stops_reading_after_first_page(self):
        """한국어 OCR 팩 미설치 같은 환경 오류는 첫 쪽에서 바로 멈추고 한 번만
        보여야 한다 — 쪽마다 반복해 최대 100쪽까지 재시도하면 안 된다."""
        with tempfile.TemporaryDirectory() as d:
            src = self._make_pdf(Path(d) / "스캔.pdf")
            run, _calls = self._fake_run(pages=5)
            attempts = []

            def boom(image, language="ko-KR", timeout=45):
                attempts.append(image)
                raise ocr_mod.OcrError("이 PC에서 Windows 한국어 글자 인식 언어를 찾지 못했습니다.")

            with patch.object(ocr_mod, "_powershell_exe", return_value="powershell"), \
                    patch.object(ocr_mod.subprocess, "run", side_effect=run), \
                    patch.object(ocr_mod, "recognize_image", side_effect=boom):
                result = ocr_mod.ocr_images([src], Path(d) / "out")

            self.assertEqual(result.done, [])
            self.assertEqual(len(attempts), 1)
            self.assertEqual(result.failed,
                             [(src, "이 PC에서 Windows 한국어 글자 인식 언어를 찾지 못했습니다.")])

    def test_page_limit_unreadable_and_broken_pdfs(self):
        with tempfile.TemporaryDirectory() as d:
            src = self._make_pdf(Path(d) / "긴 문서.pdf")
            run, calls = self._fake_run(pages=250)
            with patch.object(ocr_mod, "_powershell_exe", return_value="powershell"), \
                    patch.object(ocr_mod, "MAX_PDF_PAGES", 3), \
                    patch.object(ocr_mod.subprocess, "run", side_effect=run), \
                    patch.object(ocr_mod, "recognize_image", side_effect=self._page_text_by_image):
                result = ocr_mod.ocr_images([src], Path(d) / "out")
            content = result.done[0][1].read_text(encoding="utf-8")
            self.assertIn("## 3쪽", content)
            self.assertNotIn("## 4쪽", content)
            self.assertIn("[전체 250쪽 중 앞 3쪽만 읽었습니다]", content)
            self.assertEqual(result.warnings, [(src, "전체 250쪽 중 앞 3쪽만 읽었습니다")])
            self.assertEqual(calls["chunks"], [(1, 3)])

            cases = {
                "암호.pdf": (dict(open_error=True), "PDF를 열지 못했습니다"),
                "느림.pdf": (dict(render_timeout=True), "오래 걸려 중단"),
                "빈 쪽.pdf": (dict(ocr_text=""), "모든 쪽을 읽지 못했습니다: 글자를 찾지 못했습니다"),
            }
            for name, (options, reason) in cases.items():
                with self.subTest(name=name):
                    bad = self._make_pdf(Path(d) / name)
                    run, _calls = self._fake_run(pages=2, **options)
                    with patch.object(ocr_mod, "_powershell_exe", return_value="powershell"), \
                            patch.object(ocr_mod.subprocess, "run", side_effect=run):
                        result = ocr_mod.ocr_images([bad], Path(d) / "out-bad")
                    self.assertEqual(result.done, [])
                    self.assertEqual(result.failed[0][0], bad)
                    self.assertIn(reason, result.failed[0][1])
            self.assertEqual(list((Path(d) / "out-bad").iterdir()), [])

    def test_pdf_result_flows_into_follow_ups_with_line_breaks(self):
        with tempfile.TemporaryDirectory() as d:
            src = self._make_pdf(Path(d) / "연수 안내 스캔.pdf")
            out_dir = Path(d) / "_변환결과"
            run, _calls = self._fake_run(pages=2)
            with patch.object(ocr_mod, "_powershell_exe", return_value="powershell"), \
                    patch.object(ocr_mod.subprocess, "run", side_effect=run):
                read = ocr_mod.ocr_images([src], out_dir)
            self.assertEqual(read.failed, [])
            ai = ocr_mod.follow_up("ai", read, out_dir)
            masked = ocr_mod.follow_up("mask", read, out_dir)
            review = ocr_mod.follow_up("review", read, out_dir)
            for res in (ai, masked, review):
                self.assertEqual(res.failed, [])
            body = "학부모 연수 안내\n문의: 010-1234-5678\n예산: 1500000원"
            ai_text = ai.done[0][1].read_text(encoding="utf-8")
            self.assertIn(f"## 1쪽\n\n{body}\n\n## 2쪽\n\n{body}", ai_text)
            masked_text = masked.done[0][1].read_text(encoding="utf-8")
            self.assertNotIn("010-1234-5678", masked_text)
            self.assertRegex(masked_text, r"## 2쪽\n\n학부모 연수 안내\n문의: [^\n]*가림[^\n]*\n예산: 1500000원")
            report = review.done[0][1].read_text(encoding="utf-8")
            self.assertIn("1,500,000원", report)
            self.assertIn("원본과 꼭 대조", report)

    def test_batch_card_reads_pdfs_and_images_with_page_progress(self):
        from PySide6.QtGui import QColor, QImage
        from PySide6.QtWidgets import QApplication
        import time
        from syeonpet.docs import docs_ui
        from syeonpet.docs.docs_ui import DocsToolsWidget
        widget = DocsToolsWidget()
        try:
            index = widget.batch_mode.findData("ocr")
            self.assertIn("PDF", widget.batch_mode.itemText(index))
            widget.batch_mode.setCurrentIndex(index)
            widget.ocr_next.setCurrentIndex(widget.ocr_next.findData("ai"))
            with tempfile.TemporaryDirectory() as d:
                folder = Path(d) / "스캔 모음"
                folder.mkdir()
                src = self._make_pdf(folder / "가 통신문.pdf")
                image = QImage(300, 30, QImage.Format.Format_RGB32)
                image.fill(QColor("white"))
                self.assertTrue(image.save(str(folder / "나 사진.png")))
                run, _calls = self._fake_run(pages=3, fail={3})
                statuses = []
                widget.ocr_progress.connect(lambda _line: statuses.append(widget.status.text()))
                with patch.object(docs_ui.QFileDialog, "getExistingDirectory", return_value=str(folder)), \
                        patch.object(ocr_mod, "_powershell_exe", return_value="powershell"), \
                        patch.object(ocr_mod.subprocess, "run", side_effect=run):
                    widget.batch_btn.click()
                    self.assertFalse(widget.batch_btn.isEnabled())
                    self.assertIn("스캔 이미지 1장·스캔 PDF 1개", widget.status.text())
                    deadline = time.time() + 20
                    while widget._ocr_busy and time.time() < deadline:
                        QApplication.processEvents()
                        time.sleep(0.01)
                self.assertFalse(widget._ocr_busy)
                self.assertTrue(widget.batch_btn.isEnabled())
                self.assertTrue(any("가 통신문.pdf 2/3쪽 읽는 중 (1/2번째 파일)" in s for s in statuses))
                out_dir = folder / "_변환결과"
                self.assertEqual(sorted(p.name for p in out_dir.iterdir()), [
                    "가 통신문_글자인식.md", "가 통신문_글자인식_AI용.md",
                    "나 사진_글자인식.md", "나 사진_글자인식_AI용.md"])
                status = widget.status.text()
                self.assertIn("스캔 글자 읽기 2개 완료", status)
                self.assertIn("이어서 AI용 텍스트 2개 완료", status)
                self.assertIn("일부만 읽음: 가 통신문.pdf — 읽지 못한 쪽 3쪽", status)
                self.assertIn("원본과 꼭 대조", status)
                self.assertEqual(src.read_bytes(), b"%PDF-1.4 scanned pages, no text layer\n")
        finally:
            widget.deleteLater()


@unittest.skipUnless(sys.platform == "win32", "Windows 내장 PDF·OCR이 있는 PC에서만")
class ScanPdfOcrWindowsTests(unittest.TestCase):
    """실제 Windows.Data.Pdf + WinRT OCR 경로. 쓸 수 없는 환경이면 건너뛴다."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _page(self, path: Path, family: str, lines: list[str]) -> Path:
        from PySide6.QtGui import QColor, QFont, QImage, QPainter
        image = QImage(1240, 1754, QImage.Format.Format_RGB32)
        image.fill(QColor("white"))
        painter = QPainter(image)
        painter.setPen(QColor("black"))
        painter.setFont(QFont(family, 40))
        for row, line in enumerate(lines):
            painter.drawText(120, 240 + row * 180, line)
        painter.end()
        self.assertTrue(image.save(str(path)))
        return path

    def test_real_scanned_pdf_reads_pages_in_order_in_korean_path(self):
        from PySide6.QtGui import QFontDatabase
        from syeonpet.docs.pdf_export import export_images_to_pdf
        font = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Fonts" / "malgun.ttf"
        if not font.is_file():
            self.skipTest("맑은 고딕 글꼴이 없어 시험 쪽을 그릴 수 없음")
        families = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(font)))
        if not families:
            self.skipTest("글꼴을 불러오지 못함")
        with tempfile.TemporaryDirectory(prefix="스캔시험-") as d:
            folder = Path(d) / "스캔 문서"
            folder.mkdir()
            pages = [self._page(Path(d) / f"{n}.png", families[0], lines) for n, lines in (
                (1, ["첫째 쪽 안내", "번호 11223"]),
                (2, ["둘째 쪽 급식", "번호 44556"]),
            )]
            pdf = export_images_to_pdf(pages, folder / "겨울 가정통신문.pdf")
            original = pdf.read_bytes()
            try:
                self.assertEqual(ocr_mod.pdf_page_count(pdf), 2)
            except ocr_mod.OcrError as exc:
                self.skipTest(f"Windows PDF 읽기를 쓸 수 없음: {exc}")
            result = ocr_mod.ocr_images(batch_mod.collect_ocr_sources(folder), folder / "_변환결과")
            if result.failed and "언어" in result.failed[0][1]:
                self.skipTest(result.failed[0][1])
            self.assertEqual(result.failed, [])
            self.assertEqual(result.warnings, [])
            content = result.done[0][1].read_text(encoding="utf-8")
            first, second = content.index("## 1쪽"), content.index("## 2쪽")
            self.assertLess(first, second)
            self.assertIn("11223", content[first:second])
            self.assertIn("44556", content[second:])
            self.assertEqual(pdf.read_bytes(), original)
            ai = ocr_mod.follow_up("ai", result, folder / "_변환결과")
            self.assertIn("## 2쪽\n\n", ai.done[0][1].read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
