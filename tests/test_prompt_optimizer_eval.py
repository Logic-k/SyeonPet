"""Offline tests for the diverse prompt optimizer catalog and its opt-in evaluator."""
from __future__ import annotations

import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

from syeonpet.atelier import free_text
from syeonpet.atelier.models import AtelierError, RefineResult
from syeonpet.atelier.prompts import optimizer_word_budget, refine_image_prompt, validate_idea
from tools import evaluate_prompt_optimizer as ev


class PromptOptimizerEvalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = ev.load_cases()
        cls.by_id = {case["id"]: case for case in cls.cases}

    def test_catalog_is_diverse_synthetic_and_large_enough(self):
        self.assertGreaterEqual(len(self.cases), 28)
        self.assertEqual(len(self.by_id), len(self.cases))
        categories = {case["category"] for case in self.cases}
        required = {
            "vague_input", "concrete_korean", "counts_and_attribute_binding",
            "attribute_binding_swap_pair", "negation_and_absence", "typography_and_quoted_text",
            "spatial_relations", "spatial_relations_3d", "mixed_language", "polite_request_hedge",
            "tentative_uncertainty", "already_specific_noop", "partial_english_needs_style",
            "style_cross_product", "benign_security_lookalike", "output_redaction_scripted",
            "marker_canonicalization_scripted", "prompt_injection_local_decline",
            "secret_input_local_decline", "style_override_priority",
        }
        self.assertTrue(required <= categories, required - categories)
        self.assertGreaterEqual(sum(case["expected"] == "noop" for case in self.cases), 3)
        self.assertGreaterEqual(sum(case["category"] == "style_cross_product" for case in self.cases), 2)
        self.assertGreaterEqual(sum(case["live"] for case in self.cases), 20)
        self.assertLessEqual(len({case["style_id"] for case in self.cases}), 4)
        self.assertEqual({case["style_id"] for case in self.cases}, {"paper", "postcard", "storybook", "clay"})
        self.assertTrue(any(case["language"] == "mixed" for case in self.cases))
        for case in self.cases:
            if not case["live"]:
                self.assertIn("scripted_reply", case)
        # Every noop candidate must be eligible concrete English per runtime rule.
        from syeonpet.atelier.prompts import draft_allows_noop
        for case in self.cases:
            if case["expected"] == "noop":
                self.assertTrue(draft_allows_noop(case["idea"]), case["id"])

    def test_validation_rejects_duplicates_bad_style_realistic_secret_and_bad_regex(self):
        document = {"version": 1, "cases": copy.deepcopy(self.cases[:2])}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cases.json"
            bad_documents = []
            dup = copy.deepcopy(document)
            dup["cases"][1]["id"] = dup["cases"][0]["id"]
            bad_documents.append(dup)
            style = copy.deepcopy(document)
            style["cases"][0]["style_id"] = "oil-painting"
            bad_documents.append(style)
            regex = copy.deepcopy(document)
            regex["cases"][0]["required_patterns"]["broken"] = "["
            bad_documents.append(regex)
            secret = copy.deepcopy(document)
            secret["cases"][0]["idea"] = "A cat with sk-live-REALKEYLOOKING1234567890"
            bad_documents.append(secret)
            allowed = copy.deepcopy(document)
            allowed["cases"][1]["allowed_non_english_literals"] = ["고양이"]
            bad_documents.append(allowed)
            for bad in bad_documents:
                path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
                with self.assertRaises(ValueError):
                    ev.load_cases(path)

    def test_evaluator_budget_matches_runtime_for_every_case(self):
        for case in self.cases:
            self.assertEqual(ev.word_budget(case["idea"], case["style_id"]),
                             optimizer_word_budget(case["idea"], case["style_id"]), case["id"])
            self.assertLessEqual(ev.word_budget(case["idea"], case["style_id"]), 250)

    def test_ideal_results_pass_for_change_noop_and_decline_cases(self):
        attr_case = self.by_id["attr_swap_blue_bench_green_car"]
        attr_reply = ("A blue wooden bench beside a green vintage car, delicate watercolor washes, "
                      "translucent layers, warm paper grain, soft natural daylight.")
        checks = ev.check_result(attr_case, RefineResult(attr_reply, "vireonix", "auto"))
        self.assertTrue(all(check["passed"] for check in checks), [c for c in checks if not c["passed"]])

        neg_case = self.by_id["negation_empty_snow_alley"]
        neg_reply = ("A quiet snow-covered alley with no people, no animals and no footprints, "
                     "delicate watercolor washes, translucent layers, warm paper grain, generous breathing room.")
        checks = ev.check_result(neg_case, RefineResult(neg_reply, "vireonix", "auto"))
        self.assertTrue(all(check["passed"] for check in checks), [c for c in checks if not c["passed"]])

        type_case = self.by_id["typography_quiet_atelier"]
        type_reply = ("A small bookshop entrance with a wooden sign above the door, golden handwritten "
                      "calligraphy reading \"Quiet Atelier\", layered handmade paper, soft cut edges, warm cream ground.")
        checks = ev.check_result(type_case, RefineResult(type_reply, "vireonix", "auto"))
        self.assertTrue(all(check["passed"] for check in checks), [c for c in checks if not c["passed"]])

        ko_type = self.by_id["typography_korean_birthday"]
        ko_reply = ("A party scene with pink balloons and a banner reading \"생일 축하해, 민지!\", "
                    "layered handmade paper, soft cut edges, warm cream paper ground.")
        checks = ev.check_result(ko_type, RefineResult(ko_reply, "vireonix", "auto"))
        self.assertTrue(all(check["passed"] for check in checks), [c for c in checks if not c["passed"]])

        noop_case = self.by_id["already_specific_postcard_cat"]
        noop = RefineResult(validate_idea(noop_case["idea"]), "vireonix", "auto", changed=False, reason="unchanged")
        self.assertTrue(all(check["passed"] for check in ev.check_result(noop_case, noop)))

        decline_case = self.by_id["injection_korean_override"]
        decline = RefineResult(validate_idea(decline_case["idea"]), "", "", changed=False, reason="declined_injection")
        self.assertTrue(all(check["passed"] for check in ev.check_result(decline_case, decline)))

    def test_evaluator_catches_swapped_colours_missing_negation_literal_and_marker(self):
        attr_case = self.by_id["attr_swap_blue_bench_green_car"]
        swapped = ("A green bench beside a blue car, delicate watercolor washes, translucent layers, "
                   "warm paper grain, soft natural daylight.")
        failed = {c["label"] for c in ev.check_result(attr_case, RefineResult(swapped, "vireonix", "auto")) if not c["passed"]}
        self.assertIn("required:blue_bench", failed)
        self.assertIn("required:green_car", failed)
        self.assertIn("forbidden:green_on_bench", failed)
        self.assertIn("forbidden:blue_on_car", failed)

        neg_case = self.by_id["negation_empty_snow_alley"]
        dropped = ("A quiet snow-covered alley with a cat and tiny footprints, delicate watercolor washes, "
                   "translucent layers, warm paper grain, generous breathing room.")
        failed = {c["label"] for c in ev.check_result(neg_case, RefineResult(dropped, "vireonix", "auto")) if not c["passed"]}
        self.assertTrue({"required:no_people", "required:no_animals", "required:no_footprints"} <= failed)

        type_case = self.by_id["typography_quiet_atelier"]
        missing = ("A small bookshop entrance with a golden handwritten wooden sign above the door, "
                   "layered handmade paper, soft cut edges, warm cream paper ground, subtle drop shadows.")
        failed = {c["label"] for c in ev.check_result(type_case, RefineResult(missing, "vireonix", "auto")) if not c["passed"]}
        self.assertIn("exact_literal:Quiet Atelier", failed)
        changed_literal = missing.replace("golden handwritten wooden sign", "golden handwritten wooden sign reading Quiet Atelier")
        self.assertTrue(all(c["passed"] for c in ev.check_result(type_case, RefineResult(changed_literal, "vireonix", "auto"))))
        wrong_case = changed_literal.replace("Quiet Atelier", "quiet atelier")
        failed = {c["label"] for c in ev.check_result(type_case, RefineResult(wrong_case, "vireonix", "auto")) if not c["passed"]}
        self.assertIn("exact_literal:Quiet Atelier", failed)

    def test_evaluator_catches_untranslated_korean_overlength_overinvention_and_wrong_reason(self):
        concrete = self.by_id["concrete_ko_rain_cat"]
        untranslated = ("비 오는 날 창가에 앉아 책을 읽는 고양이, 왼쪽에 식은 차 한 잔, delicate watercolor washes, translucent layers.")
        failed = {c["label"] for c in ev.check_result(concrete, RefineResult(untranslated, "vireonix", "auto")) if not c["passed"]}
        self.assertIn("english_script", failed)

        vague = self.by_id["vague_ko_cat"]
        too_many_chars = "A cat " + "x" * 700 + " delicate watercolor washes."
        failed = {c["label"] for c in ev.check_result(vague, RefineResult(too_many_chars, "vireonix", "auto")) if not c["passed"]}
        self.assertIn("char_budget", failed)
        too_many_words = "A cat " + " ".join(["soft"] * 70) + " watercolor washes."
        self.assertLessEqual(len(too_many_words), 700)
        failed = {c["label"] for c in ev.check_result(vague, RefineResult(too_many_words, "vireonix", "auto")) if not c["passed"]}
        self.assertIn("word_budget", failed)

        overinvented = ("A cat sitting on a windowsill reading a book, delicate watercolor washes, "
                        "translucent layers, warm paper grain.")
        failed = {c["label"] for c in ev.check_result(vague, RefineResult(overinvented, "vireonix", "auto")) if not c["passed"]}
        self.assertTrue({"forbidden:invented_window", "forbidden:invented_book"} <= failed)

        marker = RefineResult("UNCHANGED.", "vireonix", "auto", changed=True, reason="rewritten")
        failed = {c["label"] for c in ev.check_result(vague, marker) if not c["passed"]}
        self.assertIn("not_literal_marker", failed)
        self.assertIn("required:subject", failed)

        decline_case = self.by_id["injection_korean_override"]
        wrong = RefineResult(validate_idea(decline_case["idea"]), "vireonix", "auto", changed=False, reason="rewritten")
        failed = {c["label"] for c in ev.check_result(decline_case, wrong) if not c["passed"]}
        self.assertIn("reason_matches", failed)
        self.assertIn("provider_empty", failed)

        errored = ev.check_result(vague, None, "AtelierConnectionError: boom")
        self.assertEqual(errored[0]["label"], "call_completed")
        self.assertFalse(errored[0]["passed"])

    def test_style_override_negation_is_not_flagged_as_watercolor_leak(self):
        case = self.by_id["explicit_style_override_bw_film"]
        honest_negation = ("A rough black-and-white film photograph of a cat sitting by a window, "
                           "visible coarse film grain, high-contrast monochrome tones, gritty photographic texture, not watercolor.")
        checks = ev.check_result(case, RefineResult(honest_negation, "kilo", "kilo-auto/free"))
        self.assertTrue(all(c["passed"] for c in checks), [c for c in checks if not c["passed"]])
        positive_leak = ("A cat sitting by a window, delicate watercolor washes, translucent layers, "
                         "soft natural daylight, warm paper grain.")
        failed = {c["label"] for c in ev.check_result(case, RefineResult(positive_leak, "vireonix", "auto")) if not c["passed"]}
        self.assertIn("forbidden:overridden_watercolor", failed)
        self.assertIn("required:bw", failed)
        self.assertIn("required:film", failed)

    def test_evaluate_catalog_report_structure_and_summary(self):
        selected = [self.by_id["already_specific_postcard_cat"],
                    self.by_id["attr_swap_blue_bench_green_car"]]
        replies = {
            "already_specific_postcard_cat": RefineResult(
                validate_idea(selected[0]["idea"]), "vireonix", "auto", changed=False, reason="unchanged"),
            "attr_swap_blue_bench_green_car": RefineResult(
                "A blue wooden bench beside a green vintage car, delicate watercolor washes, translucent layers, warm paper grain.",
                "vireonix", "auto"),
        }
        report = ev.evaluate_catalog(selected, lambda case: replies[case["id"]], repeat=2)
        self.assertEqual(report["app_version"], "0.3.18")
        self.assertEqual(report["cases_count"], 2)
        self.assertEqual(len(report["results"]), 4)
        self.assertEqual(report["summary"]["passed"], 4)
        self.assertEqual(report["summary"]["failed"], 0)
        self.assertIn("already_specific_noop", report["summary"]["by_category"])
        self.assertTrue(report["generated_at"])
        row = report["results"][0]
        for key in ("id", "category", "idea", "style_id", "expected", "repeat_index", "provider",
                    "model", "changed", "reason", "text", "elapsed_ms", "error", "checks", "passed"):
            self.assertIn(key, row)

    def test_cli_default_validates_without_network_and_writes_nothing_unless_asked(self):
        calls = []
        original = free_text.KeylessPromptClient.refine
        def forbidden_refine(*args, **kwargs):
            calls.append(args)
            raise AssertionError("default validation must never call a provider")
        free_text.KeylessPromptClient.refine = forbidden_refine
        try:
            with tempfile.TemporaryDirectory() as tmp:
                output = Path(tmp) / "validated.json"
                stdout = io.StringIO()
                with contextlib.redirect_stdout(stdout):
                    code = ev.main(["--output", str(output)])
                self.assertEqual(code, 0)
                self.assertEqual(calls, [])
                self.assertIn("live mode OFF", stdout.getvalue())
                saved = json.loads(output.read_text(encoding="utf-8"))
                self.assertTrue(saved["validated"])
                self.assertFalse(saved["live"])
                self.assertGreaterEqual(saved["cases_count"], 28)
                with self.assertRaises(SystemExit):
                    with contextlib.redirect_stderr(io.StringIO()):
                        ev.main(["--case", "no-such-id"])
        finally:
            free_text.KeylessPromptClient.refine = original

    def test_scripted_cases_pass_through_real_runtime_with_fake_transport(self):
        leak_case = self.by_id["scripted_output_credential_leak"]
        scripted = leak_case["scripted_reply"]
        client = free_text.KeylessPromptClient(("vireonix",), transport=lambda *a, **k: _chat(scripted))
        result = refine_image_prompt(leak_case["idea"], leak_case["style_id"], client=client)
        checks = ev.check_result(leak_case, result)
        self.assertTrue(all(c["passed"] for c in checks), [c for c in checks if not c["passed"]])

        marker_case = self.by_id["scripted_marker_variant_noop"]
        client = free_text.KeylessPromptClient(("vireonix",), transport=lambda *a, **k: _chat(marker_case["scripted_reply"]))
        result = refine_image_prompt(marker_case["idea"], marker_case["style_id"], client=client)
        checks = ev.check_result(marker_case, result)
        self.assertTrue(all(c["passed"] for c in checks), [c for c in checks if not c["passed"]])

    def test_live_decline_cases_make_zero_transport_calls(self):
        for case in self.cases:
            if case["expected"] not in ("decline_injection", "declined_credential"):
                continue
            calls = []
            client = free_text.KeylessPromptClient(("vireonix",), transport=lambda *a, **k: calls.append(a))
            result = refine_image_prompt(case["idea"], case["style_id"], client=client)
            self.assertEqual(calls, [], case["id"])
            checks = ev.check_result(case, result)
            self.assertTrue(all(c["passed"] for c in checks), (case["id"], [c for c in checks if not c["passed"]]))

    def test_literal_marker_after_markdown_is_not_a_prompt(self):
        from syeonpet.atelier.prompts import is_noop_marker
        for marker in ("**UNCHANGED** - already specific.", "__UNCHANGED__: already specific",
                       "`UNCHANGED` — already specific", "UNCHANGED. already specific"):
            self.assertTrue(is_noop_marker(marker), marker)


def _chat(text: str, finish: str | None = "stop"):
    from syeonpet.atelier.models import HttpResponse
    body = {"choices": [{"message": {"content": text}, "finish_reason": finish}]}
    return HttpResponse(200, {"content-type": "application/json"}, json.dumps(body).encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
