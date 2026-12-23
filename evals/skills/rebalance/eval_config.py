"""Eval spec for /parallax-rebalance.

rebalance keeps the canonical "Macro Context" section label, so the generic macro_conditional
and macro_specific criteria apply verbatim. Its core deliverable is the Holdings Review
table: priority, a neutral status and the flag or limit behind it, with no trade verbs.

Checks: sections_present, macro_conditional, ai_disclosure_present, disclaimer_present_correct,
provenance_present, holdings_review_neutral, clean_start, orchestrator_length.
Tier-2: no_hallucinated_data, macro_specific, health_status_consistent,
holdings_review_cites_findings, before_after_consistent.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "graders"))
from eval_spec import EvalSpec  # noqa: E402
from judge_criteria import CRITERIA  # noqa: E402
from tier1_structural import Check, _section_text, trade_verb  # noqa: E402

_REPO_ROOT = Path(__file__).resolve().parents[3]

# Unconditional sections in the PINNED state (no view, no white-label). Macro Context is
# governed by the generic macro_conditional (coverage-gated), NOT hard-required. Health
# Flags (flag-gated), Names for Comparison (request-gated), Ground-truth Integrity
# (mismatch-gated) are conditional -> in section_labels only.
# "Before/After" (not "Before/After Comparison"): the skill renders the header as
# "Before/After Comparison" OR "Before / After" — the 2-token prefix matches both
# (token-prefix matching; "Comparison" is an optional trailing word that drifts 2/6).
_REQUIRED_SECTIONS = [
    "Current Portfolio Assessment",
    "Health Status",
    "Score Momentum",
    "Holdings Review",
    "Before/After",
    "Implementation Notes",
    "About This Report",
]
_SECTION_LABELS = [
    "House View Preamble",
    "Branding Header",
    "Current Portfolio Assessment",
    "Health Status",
    "Health Flags",
    "Macro Context",
    "Score Momentum",
    "Ground-truth Integrity",
    "Holdings Review",
    "Names for Comparison",
    "Before/After",
    "Implementation Notes",
    "About This Report",
]

_PRIORITY = re.compile(r"\b(high|medium|low)\b", re.I)
_PCT = re.compile(r"\d+(?:\.\d+)?\s*%")


def _c_holdings_review_neutral(t, spec) -> Check:
    """Checks that Holdings Review states a priority and a weight, and uses no trade verb
    (trim/exit/hold/reweight/buy/sell/reduce/add). A sentence that denies advice, such as
    "not advice to buy or sell", is allowed. Sizing withheld may show no weight column."""
    name = "holdings_review_neutral"
    sec = _section_text(t.final_prose, "Holdings Review", spec.section_labels)
    if not sec:
        return Check(name, False, "Holdings Review absent")
    verb = trade_verb(sec)
    if verb:
        return Check(name, False, f"trade verb {verb!r}")
    if re.search(r"sizing withheld", sec, re.I):
        reason = re.search(r"sizing withheld\s*[—:-]\s*(?:unverified|infeasible|conflict|missing|unavailable|constraint|identity|coverage|coefficient|solver|invalid|original|mismatch)", sec, re.I)
        weights = re.search(r"(?im)^\s*\|.*\b(target|delta|trade size|weight under)\b", sec)
        arrow = re.search(r"\d+(?:\.\d+)?%\s*(?:->|→)\s*\d", sec)
        return Check(name, bool(reason) and not (weights or arrow),
                     "sizing withheld needs a reason and no weights")
    has_p, has_w = bool(_PRIORITY.search(sec)), bool(_PCT.search(sec))
    return Check(name, has_p and has_w, f"priority={has_p} weight_pct={has_w}")


# Scaffold tokens that must NOT open the response; headers/titles that legitimately may.
_LEAK_START = re.compile(
    r"(?i)^\s*(?:\*\*)?(step\b|batch\b|all data\b|quick comp|cross-valid|"
    r"verified-holdings|white-?label\b|branding state|config_not_found|composing\b|"
    r"no active (house )?view|audit log|pre-?flight|drift check|build_stock_universe|"
    r"replacement (candidate|pool)|get_(news|assessment|telemetry|peer|score|company)|"
    r"analyze_portfolio|tool (search|loading)|holdings? (loaded|parsed|scored))"
)
_OK_START = re.compile(
    r"(?i)^\s*(?:#{1,4}\s*.*\b|\*\*\s*)"
    r"(portfolio rebalance|rebalance|current portfolio (assessment)?)\b"
)
_HR_OR_BLANK = re.compile(r"^[-*_ ]{0,}$|^[-*_ ]{3,}$")


def _c_clean_start(t, spec) -> Check:
    """Checks that the output begins with the rendered report title or the Current Portfolio
    Assessment section, not with internal scaffold (step/batch announcements, tool/probe
    status, config-probes, audit-log). Leading blank/horizontal-rule lines are skipped.
    """
    first = ""
    for line in t.final_prose.splitlines():
        s = line.strip()
        if _HR_OR_BLANK.fullmatch(s):
            continue
        first = s
        break
    if _LEAK_START.search(first):
        ok = False
    elif _OK_START.search(first):
        ok = True
    else:
        ok = False
    return Check("clean_start", ok, f"first_line={first[:70]!r}")


_NO_HALLUC = next(c for c in CRITERIA if c["id"] == "no_hallucinated_data")  # COPIED
_MACRO_SPECIFIC = next(
    c for c in CRITERIA if c["id"] == "macro_specific"
)  # COPIED (canonical Macro Context)

SPEC = EvalSpec(
    name="rebalance",
    command="/parallax-rebalance",
    rollout_prefix="rebalance",
    skill_md_path=_REPO_ROOT / "skills" / "parallax-rebalance" / "SKILL.md",
    required_sections=_REQUIRED_SECTIONS,
    section_labels=_SECTION_LABELS,
    check_ids=[
        "sections_present",  # COPIED
        "macro_conditional",  # COPIED
        "ai_disclosure_present",  # COPIED (§9.2)
        "disclaimer_present_correct",  # COPIED (§9.1)
        "provenance_present",  # COPIED
        "holdings_review_neutral",  # NEW
        "clean_start",  # NEW
        "orchestrator_length",  # COPIED
    ],
    extra_checks={
        "holdings_review_neutral": _c_holdings_review_neutral,
        "clean_start": _c_clean_start,
    },
    tier2_criteria=[
        _NO_HALLUC,  # COPIED (generic)
        _MACRO_SPECIFIC,  # COPIED (generic)
        {
            "id": "health_status_consistent",  # COPIED
            "statement": "The Health Status badge (Healthy/Monitor/Attention) is consistent with the number and severity of flags in the Health Flags table.",
            "pass_when": "More/severe flags -> Monitor/Attention; no/minor flags -> Healthy. Badge and flags agree.",
        },
        {
            "id": "holdings_review_cites_findings",  # ADAPTED
            "statement": "Every row in Holdings Review cites a SPECIFIC trigger — a named health flag, score, view tilt, or stated limit — and tells the reader nothing to do.",
            "pass_when": "Each row names its concrete driver (e.g. 'AAPL 40% — Concentration, above the 15% cutoff', 'XOM — outside your no-energy limit'). No row or sentence tells the reader to buy, sell, trim, exit, add or keep a holding. If a limit was supplied and sizing is blocked, the failed prerequisite is named and no weights render.",
        },
        {
            "id": "before_after_consistent",
            "statement": "Weights other than current weights appear only when the user supplied a limit, and the Before/After Comparison follows from those weights.",
            "pass_when": "No limit supplied: no weight under limits and no after-book, and the report says so. Limit supplied and verified: capped or excluded holdings show the cap or 0%, unallocated weight is stated and not assigned to any name, and score changes follow from the weights shown. Limit supplied but evidence missing or infeasible: sizing withheld with the reason and no after-book.",
        },
    ],
    tasks_path="evals/tasks/rebalance/core.jsonl",
    orchestrator_max_lines=250,
)
