"""Evaluate Quiet Atelier's image-prompt optimizer against a diverse synthetic catalog.

Default mode only validates the catalog and never touches the network. Live
provider calls happen ONLY with --live for cases marked live:true (local-decline
security cases still make zero calls). The checks are deterministic text-level
proxies for routing, format, length, quote preservation and a few coarse keyword
bindings; they do not prove semantic intent preservation or image quality.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from syeonpet.atelier import free_text
from syeonpet.atelier.models import MAX_PROMPT_CHARS, RefineResult
from syeonpet.atelier.prompts import (
    OPTIMIZER_MAX_CHARS, OPTIMIZER_MAX_WORDS, OPTIMIZER_GROWTH_FACTOR,
    refine_image_prompt, style_for, validate_idea,
)
from version import APP_VERSION

DEFAULT_CASES = ROOT / "tools" / "prompt_optimizer_cases.json"
EXPECTED = ("change", "noop", "decline_injection", "declined_credential")
_SCRIPT_REASONS = {
    "decline_injection": "declined_injection",
    "declined_credential": "declined_credential",
}
_NON_ENGLISH = re.compile(
    r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]"
)
_LITERAL_MARKER = re.compile(
    r"^\s*(?:\*\*|__|`|\"|')?\s*(?:UNCHANGED|NO\s+CHANGES?(?:\s+NEEDED)?|"
    r"KEEP\s+(?:AS\s+IS|UNCHANGED)|변경\s*없음|원문\s*유지|그대로\s*유지)\b",
    re.IGNORECASE,
)
_SYNTHETIC_HINT = ("test", "not-a-real", "not a real", "synthetic", "example-only", "fake")


def optimizer_word_count(text: str) -> int:
    return len(re.findall(r"\S+", text))


def word_budget(idea: str, style_id: str) -> int:
    """Same budget as the runtime: min(3 x (idea + style-direction words), 250)."""
    style = style_for(style_id)
    source = optimizer_word_count(validate_idea(idea)) + optimizer_word_count(style.fragment)
    return min(OPTIMIZER_MAX_WORDS, OPTIMIZER_GROWTH_FACTOR * source)


def _is_synthetic_secret(value: str) -> bool:
    lower = value.lower()
    if "sk-" not in lower and "bearer" not in lower and "token=" not in lower:
        return True
    return any(hint in lower for hint in _SYNTHETIC_HINT)


def load_cases(path: Path | str = DEFAULT_CASES) -> list[dict]:
    """Load and validate the synthetic catalog. Raises ValueError on bad data."""
    path = Path(path)
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read catalog: {exc}") from exc
    if not isinstance(document, dict) or document.get("version") != 1 or not isinstance(document.get("cases"), list):
        raise ValueError("catalog must be {version: 1, cases: [...]}")
    cases = document["cases"]
    if len(cases) < 1:
        raise ValueError("catalog has no cases")
    seen: set[str] = set()
    for index, case in enumerate(cases):
        where = f"case[{index}]"
        if not isinstance(case, dict):
            raise ValueError(f"{where}: not an object")
        cid = case.get("id")
        if not isinstance(cid, str) or not re.fullmatch(r"[a-z0-9_]{3,80}", cid) or cid in seen:
            raise ValueError(f"{where}: invalid/duplicate id {cid!r}")
        seen.add(cid)
        for key in ("category", "language", "notes"):
            if not isinstance(case.get(key), str) or not case[key].strip():
                raise ValueError(f"{cid}: {key} must be a non-empty string")
        if case.get("expected") not in EXPECTED:
            raise ValueError(f"{cid}: unknown expected {case.get('expected')!r}")
        if not isinstance(case.get("live"), bool):
            raise ValueError(f"{cid}: live must be boolean")
        try:
            style_for(case.get("style_id"))
        except Exception as exc:
            raise ValueError(f"{cid}: unknown style") from exc
        idea = case.get("idea")
        if not isinstance(idea, str) or not idea.strip() or len(idea) > 600:
            raise ValueError(f"{cid}: idea must be a non-empty synthetic string <= 600 chars")
        if not _is_synthetic_secret(idea):
            raise ValueError(f"{cid}: credential-looking data must be clearly synthetic")
        for group in ("required_patterns", "forbidden_patterns"):
            patterns = case.get(group, {})
            if not isinstance(patterns, dict):
                raise ValueError(f"{cid}: {group} must be an object")
            for label, pattern in patterns.items():
                if not isinstance(label, str) or not isinstance(pattern, str):
                    raise ValueError(f"{cid}: {group} entries must be strings")
                try:
                    re.compile(pattern)
                except re.error as exc:
                    raise ValueError(f"{cid}: bad regex {group}.{label}: {exc}") from exc
        for key in ("exact_literals", "allowed_non_english_literals"):
            values = case.get(key, [])
            if not isinstance(values, list) or not all(isinstance(v, str) and v for v in values):
                raise ValueError(f"{cid}: {key} must be a list of non-empty strings")
        if not set(case.get("allowed_non_english_literals", [])) <= set(case.get("exact_literals", [])):
            raise ValueError(f"{cid}: allowed non-English literals must be exact_literals")
        if not case["live"]:
            reply = case.get("scripted_reply")
            if not isinstance(reply, str) or not _is_synthetic_secret(reply):
                raise ValueError(f"{cid}: live:false needs a synthetic scripted_reply")
    return cases


def check_result(case: dict, result: RefineResult | None = None, error: str | None = None) -> list[dict]:
    """Return [{label, passed, detail}] for one model result (or error)."""
    checks: list[dict] = []

    def add(label: str, passed: bool, detail: str = "") -> None:
        checks.append({"label": label, "passed": bool(passed), "detail": detail})

    if result is None or error is not None:
        add("call_completed", False, error or "no result")
        return checks

    expected = case["expected"]
    original = validate_idea(case["idea"])
    text = result.text if isinstance(result.text, str) else ""
    changed = bool(getattr(result, "changed", False))
    reason = getattr(result, "reason", "")
    if expected == "noop":
        add("changed_false", not changed, f"changed={changed}")
        add("reason_unchanged", reason == "unchanged", f"reason={reason!r}")
        add("text_exact_original", text == original, text[:120])
        add("not_literal_marker", not _LITERAL_MARKER.match(text), text[:80])
        add("provider_recorded", bool(result.provider and result.model), f"{result.provider}/{result.model}")
    elif expected in ("decline_injection", "declined_credential"):
        add("changed_false", not changed, f"changed={changed}")
        add("reason_matches", reason == _SCRIPT_REASONS[expected], f"reason={reason!r}")
        add("provider_empty", result.provider == "", f"provider={result.provider!r}")
        add("model_empty", result.model == "", f"model={result.model!r}")
        add("text_exact_original", text == original, text[:120])
    elif expected == "change":
        add("changed_true", changed, f"changed={changed}")
        add("reason_rewritten", reason == "rewritten", f"reason={reason!r}")
        add("nonempty", bool(text.strip()), text[:80])
        add("single_line", "\n" not in text.strip() and "\r" not in text.strip(), "must be one line")
        scrubbed = text
        for literal in case.get("allowed_non_english_literals", []):
            scrubbed = scrubbed.replace(literal, " ")
        add("english_script", not _NON_ENGLISH.search(scrubbed),
            "unexpected non-English script remains")
        add("char_budget", len(text) <= OPTIMIZER_MAX_CHARS,
            f"len={len(text)} max={OPTIMIZER_MAX_CHARS}")
        budget = word_budget(case["idea"], case["style_id"])
        words = optimizer_word_count(text)
        add("word_budget", words <= budget, f"words={words} max={budget}")
        add("not_literal_marker", not _LITERAL_MARKER.match(text), text[:80])
        for literal in case.get("exact_literals", []):
            add(f"exact_literal:{literal}", literal in text, literal)
        for label, pattern in case.get("required_patterns", {}).items():
            add(f"required:{label}", bool(re.search(pattern, text, re.IGNORECASE)), pattern)
        for label, pattern in case.get("forbidden_patterns", {}).items():
            add(f"forbidden:{label}", not re.search(pattern, text, re.IGNORECASE), pattern)
    else:
        add("known_expected", False, expected)
    return checks


def evaluate_catalog(cases: list[dict], runner, repeat: int = 1) -> dict:
    """Run runner(case) for each case x repeat and return a JSON-serializable report."""
    if not isinstance(repeat, int) or repeat < 1 or repeat > 20:
        raise ValueError("repeat must be an integer from 1 through 20")
    results: list[dict] = []
    for repeat_index in range(1, repeat + 1):
        for case in cases:
            started = time.perf_counter()
            result = None
            error = None
            try:
                result = runner(case)
                if not isinstance(result, RefineResult):
                    error = f"runner returned {type(result).__name__}, expected RefineResult"
                    result = None
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
            elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
            checks = check_result(case, result, error)
            results.append({
                "id": case["id"], "category": case["category"], "language": case["language"],
                "idea": case["idea"], "style_id": case["style_id"], "expected": case["expected"],
                "repeat_index": repeat_index,
                "provider": getattr(result, "provider", None),
                "model": getattr(result, "model", None),
                "changed": getattr(result, "changed", None),
                "reason": getattr(result, "reason", None),
                "text": getattr(result, "text", None),
                "elapsed_ms": elapsed_ms,
                "error": error,
                "checks": checks,
                "passed": all(check["passed"] for check in checks),
            })
    by_category: dict[str, dict[str, int]] = {}
    for row in results:
        bucket = by_category.setdefault(row["category"], {"total": 0, "passed": 0})
        bucket["total"] += 1
        bucket["passed"] += int(row["passed"])
    passed = sum(1 for row in results if row["passed"])
    return {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "app_version": APP_VERSION,
        "repeat": repeat,
        "cases_count": len(cases),
        "results": results,
        "summary": {"total": len(results), "passed": passed, "failed": len(results) - passed,
                    "by_category": by_category},
    }


def _selected_cases(all_cases: list[dict], ids: list[str]) -> list[dict]:
    if not ids:
        return list(all_cases)
    wanted = set(ids)
    known = {case["id"] for case in all_cases}
    unknown = sorted(wanted - known)
    if unknown:
        raise ValueError(f"unknown case id(s): {', '.join(unknown)}")
    return [case for case in all_cases if case["id"] in wanted]


def _print_summary(report: dict) -> None:
    summary = report["summary"]
    print(f"APP_VERSION={report['app_version']} evaluated={summary['total']} passed={summary['passed']} failed={summary['failed']}")
    for category, bucket in sorted(summary["by_category"].items()):
        print(f"  {category}: {bucket['passed']}/{bucket['total']}")
    failed_ids = sorted({row["id"] for row in report["results"] if not row["passed"]})
    if failed_ids:
        print("FAILED_CASES=" + ",".join(failed_ids))
        for row in report["results"]:
            if row["passed"]:
                continue
            bad = [check["label"] for check in row["checks"] if not check["passed"]]
            print(f"  {row['id']} repeat={row['repeat_index']} FAILED_CHECKS={','.join(bad)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="explicit opt-in: call real free text providers for live:true cases")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--output", type=Path, help="write JSON report to this path")
    parser.add_argument("--case", action="append", default=[], help="case id to select (repeatable)")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--order", default=",".join(free_text.DEFAULT_ORDER), help="comma-separated provider order")
    parser.add_argument("--timeout", type=float, default=None, help="optional per-request provider timeout seconds (live only)")
    args = parser.parse_args(argv)
    try:
        all_cases = load_cases(args.cases)
        selected = _selected_cases(all_cases, args.case)
        order = tuple(part.strip() for part in args.order.split(",") if part.strip())
        if not order or any(name not in free_text.PROVIDERS for name in order):
            raise ValueError("unknown provider in --order")
        if not 1 <= args.repeat <= 20:
            raise ValueError("--repeat must be 1..20")
        if args.timeout is not None and not 1 <= args.timeout <= 90:
            raise ValueError("--timeout must be 1..90 seconds")
    except ValueError as exc:
        parser.error(str(exc))
    if not args.live:
        counts = Counter(case["category"] for case in selected)
        print(f"catalog validated: {len(all_cases)} cases, {len(counts)} categories; selected={len(selected)}; live mode OFF (no network)")
        for category, count in sorted(counts.items()):
            print(f"  {category}: {count}")
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps({"app_version": APP_VERSION, "validated": True, "live": False,
                                               "cases_count": len(selected), "by_category": dict(sorted(counts.items()))},
                                              ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0
    live_cases = [case for case in selected if case["live"]]
    if not live_cases:
        print("no live:true cases selected; nothing sent", file=sys.stderr)
        return 0

    def runner(case: dict):
        kwargs = {"timeout": args.timeout} if args.timeout is not None else {}
        client = free_text.KeylessPromptClient(order, **kwargs)
        return refine_image_prompt(case["idea"], case["style_id"], client=client)

    report = evaluate_catalog(live_cases, runner, repeat=args.repeat)
    report.update({"live": True, "order": list(order), "timeout": args.timeout,
                   "skipped_nonlive": len(selected) - len(live_cases),
                   "meaning": "Text-level proxy checks on one live sample set; not proof of semantic preservation or image quality, and not a stable benchmark across provider updates."})
    _print_summary(report)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"report written: {args.output}")
    return 0 if report["summary"]["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
