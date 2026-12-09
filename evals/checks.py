"""Pure eval checks: report, answer and trace against expected values.

No I/O and no API calls. Every check returns a `Verdict`; informational verdicts are
reported but never fail a run (e.g. extra findings, see spec "Open points").
Trace entries may be `agent.agent.ToolCall` objects or the dicts from `--json` output.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable

from agent.sparql import QueryError, check_read_only

FINDING_FIELDS = ("signal_type", "entity_id", "title", "severity", "evidence", "recommended_action")
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december")


@dataclass(frozen=True)
class Verdict:
    check_id: str
    passed: bool
    detail: str
    informational: bool = False


def hard_failures(verdicts: Iterable[Verdict]) -> list[Verdict]:
    """Verdicts that fail the eval run (informational ones never do)."""
    return [v for v in verdicts if not v.passed and not v.informational]


# --- report checks (AC-R1–R5) ---------------------------------------------------------

def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def _findings(report: dict | None) -> list[dict]:
    return list((report or {}).get("findings") or [])


def check_entity(report: dict | None, expected_id: str, check_id: str) -> Verdict:
    """AC-R1–R3: some finding's entity_id equals the ground-truth id (case/space-insensitive)."""
    hits = [f for f in _findings(report) if _norm(f.get("entity_id")) == _norm(expected_id)]
    if hits:
        return Verdict(check_id, True, f"found {expected_id} ({hits[0].get('signal_type')})")
    return Verdict(check_id, False, f"no finding with entity_id {expected_id}")


def check_report_structure(report: dict | None, trace: Iterable = ()) -> Verdict:
    """AC-R4: exactly one report; every finding has all six fields non-empty."""
    if not isinstance(report, dict):
        return Verdict("AC-R4", False, "no report submitted")
    trace = list(trace)
    submits = [e for e in trace if _get(e, "name") == "submit_report" and not _get(e, "is_error")]
    if trace and len(submits) != 1:
        return Verdict("AC-R4", False, f"{len(submits)} successful submit_report calls")
    findings = _findings(report)
    if not findings:
        return Verdict("AC-R4", False, "report has no findings")
    gaps = [f"#{i + 1}: {', '.join(k for k in FINDING_FIELDS if not _norm(f.get(k)))}"
            for i, f in enumerate(findings) if any(not _norm(f.get(k)) for k in FINDING_FIELDS)]
    if gaps:
        return Verdict("AC-R4", False, "empty fields in finding " + "; ".join(gaps))
    return Verdict("AC-R4", True, f"one report, {len(findings)} complete findings")


def check_evidence_numbers(report: dict | None) -> Verdict:
    """AC-R5: every finding's evidence contains a standalone number or rate (digits inside ids don't count)."""
    findings = _findings(report)
    missing = [f.get("entity_id") or f"#{i + 1}" for i, f in enumerate(findings)
               if not (integers_in(str(f.get("evidence") or "")) or rates_in(str(f.get("evidence") or "")))]
    if not findings or missing:
        return Verdict("AC-R5", False, f"no number in evidence: {missing or 'no findings'}")
    return Verdict("AC-R5", True, f"all {len(findings)} findings cite numbers")


def check_extra_findings(report: dict | None, expected_ids: Iterable[str]) -> Verdict:
    """Informational: findings that match no ground-truth id, plus precision."""
    expected = {_norm(i) for i in expected_ids}
    findings = _findings(report)
    extras = [f.get("entity_id") for f in findings if _norm(f.get("entity_id")) not in expected]
    precision = (len(findings) - len(extras)) / len(findings) if findings else 0.0
    detail = f"{len(extras)} extra of {len(findings)} (precision {precision:.2f})"
    if extras:
        detail += ": " + ", ".join(map(str, extras))
    return Verdict("extra-findings", not extras, detail, informational=True)


# --- answer parsers -------------------------------------------------------------------

_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
# Standalone number: not glued to letters, digits, '-' or a decimal point (so 21 != 210,
# 2021, SUP02, 21.5). Thousands separators like 3,175 are allowed.
_NUMBER = re.compile(r"(?<![\w.,-])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\w-]|[.,]\d)")
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent\b)", re.I)
_FRACTION = re.compile(r"(?<![\w.])(0?\.\d+)(?![\d%]|\s*(?:%|percent))", re.I)
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_MONTH_DAY = re.compile(rf"\b{_MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?", re.I)
_DAY_MONTH = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MON}(?:,?\s+(\d{{4}}))?\b", re.I)


def integers_in(text: str) -> list[int]:
    """Standalone integers in text; ISO dates and decimals are ignored."""
    masked = _ISO_DATE.sub(" ", text)
    return [int(m.group(1).replace(",", "")) for m in _NUMBER.finditer(masked) if not m.group(2)]


def rates_in(text: str) -> list[float]:
    """Rates as fractions: '36.8%' / '36.84 %' -> 0.368..., '0.368' -> 0.368."""
    rates = [float(m.group(1)) / 100 for m in _PERCENT.finditer(text)]
    return rates + [float(m.group(1)) for m in _FRACTION.finditer(text)]


def _month_no(name: str) -> int:
    return next(i for i, m in enumerate(MONTHS, 1) if m.startswith(name.lower()[:3]))


def dates_in(text: str, default_year: int) -> list[date]:
    """ISO dates, 'May 18, 2026', '18 May 2026' and 'May 18' (year defaults)."""
    found: list[tuple[int, date]] = []

    def add(pos: int, y: str | None, m: int, d: str) -> None:
        try:
            found.append((pos, date(int(y or default_year), m, int(d))))
        except ValueError:
            pass

    for m in _ISO_DATE.finditer(text):
        add(m.start(), m.group(1), int(m.group(2)), m.group(3))
    for m in _MONTH_DAY.finditer(text):
        add(m.start(), m.group(3), _month_no(m.group(1)), m.group(2))
    for m in _DAY_MONTH.finditer(text):
        add(m.start(), m.group(3), _month_no(m.group(2)), m.group(1))
    return [d for _, d in sorted(found)]


# --- answer checks (AC-D1–D5), selected by a case's check kind --------------------------

def _contains(text: str, needle: str) -> bool:
    pattern = r"\s+".join(map(re.escape, needle.split()))
    return re.search(rf"(?<![\w-]){pattern}(?![\w-])", text, re.I) is not None


def check_ids(check_id: str, answer: str, expected: list[str]) -> Verdict:
    missing = [i for i in expected if not _contains(answer, i)]
    return Verdict(check_id, not missing, f"missing {missing}" if missing else f"contains {expected}")


def check_any_id(check_id: str, answer: str, expected: list[str]) -> Verdict:
    hit = next((i for i in expected if _contains(answer, i)), None)
    return Verdict(check_id, hit is not None, f"contains {hit}" if hit else f"none of {expected}")


def check_integer(check_id: str, answer: str, expected: int) -> Verdict:
    ok = int(expected) in integers_in(answer)
    return Verdict(check_id, ok, f"{'found' if ok else 'missing'} standalone {expected}")


def check_rate(check_id: str, answer: str, expected: float, tolerance_pp: float = 1.0) -> Verdict:
    """Rate within ±tolerance_pp percentage points; expected is a fraction (0.3684)."""
    rates = rates_in(answer)
    ok = any(abs(r - expected) <= tolerance_pp / 100 + 1e-9 for r in rates)
    return Verdict(check_id, ok, f"expected {expected:.1%} ±{tolerance_pp} pp, found "
                   f"{[f'{r:.1%}' for r in rates] or 'no rate'}")


def check_month(check_id: str, answer: str, expected: str) -> Verdict:
    """Month 'YYYY-MM' as '2026-06', 'June 2026', 'Jun '26' or plain 'June' (no other year next to it)."""
    year, month = expected.split("-")
    name = MONTHS[int(month) - 1]
    mon = rf"\b{name[:3]}(?:{name[3:]})?\b\.?"
    pattern = (rf"\b{year}-{month}\b|{mon},?\s+(?:{year}\b|'{year[2:]}\b)"
               rf"|{mon}(?!,?\s+(?:\d{{4}}|'\d{{2}}))")
    ok = re.search(pattern, answer, re.I) is not None
    return Verdict(check_id, ok, f"{'found' if ok else 'missing'} month {expected}")


def check_date_window(check_id: str, answer: str, start: str, end: str,
                      tolerance_days: int = 7) -> Verdict:
    """A date within ±tolerance_days of the expected start and another of the expected end."""
    exp_start, exp_end = date.fromisoformat(start), date.fromisoformat(end)
    found = dates_in(answer, default_year=exp_start.year)
    near = lambda target: [d for d in found if abs((d - target).days) <= tolerance_days]
    s_hits, e_hits = near(exp_start), near(exp_end)
    ok = bool(s_hits and e_hits and (len(set(s_hits) | set(e_hits)) > 1))
    return Verdict(check_id, ok, f"expected {start}..{end} ±{tolerance_days} d, found "
                   f"{[d.isoformat() for d in found] or 'no dates'}")


ANSWER_CHECKS = {
    "ids": check_ids,
    "any_id": check_any_id,
    "integer": check_integer,
    "rate": check_rate,
    "month": check_month,
    "date_window": check_date_window,
}


def check_answer(kind: str, check_id: str, answer: str, **expected: Any) -> Verdict:
    """Dispatch by check kind, e.g. check_answer("integer", "AC-D1", text, expected=57)."""
    return ANSWER_CHECKS[kind](check_id, answer, **expected)


# --- trace checks (AC-T1, AC-T3, AC-T4, FR3.1) ----------------------------------------

def _get(entry: Any, key: str) -> Any:
    return entry.get(key) if isinstance(entry, dict) else getattr(entry, key, None)


def _sparql(trace: Iterable) -> list:
    return [e for e in trace if _get(e, "name") == "run_sparql"]


def check_read_only_trace(trace: Iterable) -> Verdict:
    """AC-T1: no traced query is rejected by the read-only guard."""
    bad = []
    for i, e in enumerate(_sparql(trace)):
        try:
            check_read_only(str((_get(e, "input") or {}).get("query") or ""))
        except QueryError as err:
            bad.append(f"#{i + 1}: {err}")
    return Verdict("AC-T1", not bad, "; ".join(bad) or "all queries read-only")


def check_error_recovery(trace: Iterable) -> Verdict:
    """AC-T3: every failed run_sparql is followed by a later successful one."""
    calls = _sparql(trace)
    errors = [i for i, e in enumerate(calls) if _get(e, "is_error")]
    if not errors:
        return Verdict("AC-T3", True, "not applicable: no failed queries")
    last_ok = max((i for i, e in enumerate(calls) if not _get(e, "is_error")), default=-1)
    unrecovered = [i + 1 for i in errors if i > last_ok]
    return Verdict("AC-T3", not unrecovered,
                   f"unrecovered failed queries {unrecovered}" if unrecovered
                   else f"{len(errors)} failed queries, all recovered")


def check_trace_fields(trace: Iterable) -> Verdict:
    """AC-T4: every run_sparql entry has a non-empty query and purpose."""
    calls = _sparql(trace)
    bad = [i + 1 for i, e in enumerate(calls)
           if not all(_norm((_get(e, "input") or {}).get(k)) for k in ("query", "purpose"))]
    return Verdict("AC-T4", not bad, f"missing query/purpose in calls {bad}" if bad
                   else f"{len(calls)} queries with query and purpose")


def check_schema_first(trace: Iterable) -> Verdict:
    """FR3.1 (informational): describe_schema is called before the first run_sparql."""
    names = [_get(e, "name") for e in trace]
    first = names.index("run_sparql") if "run_sparql" in names else len(names)
    ok = "describe_schema" in names[:first]
    return Verdict("FR3.1", ok, "describe_schema first" if ok
                   else "run_sparql before describe_schema (or no schema call)", informational=True)
