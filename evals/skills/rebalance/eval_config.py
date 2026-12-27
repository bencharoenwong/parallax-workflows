"""Eval spec for /parallax-rebalance.

rebalance keeps the canonical "Macro Context" section label, so the generic macro_conditional
and macro_specific criteria apply verbatim. Its core deliverable is the Holdings Review
table: priority, a neutral status and the flag or limit behind it, with no trade verbs.

Checks: sections_present, macro_conditional, ai_disclosure_present, disclaimer_present_correct,
provenance_present, holdings_review_neutral, clean_start, orchestrator_length.
Tier-2: no_hallucinated_data, macro_specific, health_status_consistent,
holdings_review_cites_findings, no_proposed_weights.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "graders"))
from eval_spec import EvalSpec  # noqa: E402
from holding_readings import holding_readings  # noqa: E402
from judge_criteria import CRITERIA  # noqa: E402
from tier1_structural import Check, _section_text, trade_verb  # noqa: E402

_REPO_ROOT = Path(__file__).resolve().parents[3]

# Unconditional sections in the PINNED state (no view, no white-label). Macro Context is
# governed by the generic macro_conditional (coverage-gated), NOT hard-required. Health
# Flags (flag-gated), Names for Comparison (request-gated), Ground-truth Integrity
# (mismatch-gated) are conditional -> in section_labels only.
_REQUIRED_SECTIONS = [
    "Current Portfolio Assessment",
    "Health Status",
    "Score Momentum",
    "Holdings Review",
    "Implementation Notes",
    "About This Report",
]
_SECTION_LABELS = [
    "House View Preamble",
    "Branding Header",
    "Current Portfolio Assessment",
    "Health Status",
    "Health Flags",
    "House View Alignment",
    "Macro Context",
    "Score Momentum",
    "Ground-truth Integrity",
    "Holdings Review",
    "Names for Comparison",
    "Implementation Notes",
    "About This Report",
]

_PRIORITY = re.compile(r"\b(high|medium|low)\b", re.I)
_PCT = re.compile(r"\d+(?:\.\d+)?\s*%")
_OTHER_WEIGHT = (
    r"(?:(?<!constraint or )target|weight delta|trade size|proposed|suggested|weight under"
    r"|new allocation|(?:new|capped|max|adjusted) weight|after (?:the|your) (?:house )?view)"
)
_RULE_ROW = r"[^\n]*\n\s*\|[\s:|-]+$"
# A held symbol, such as AAPL.O or BRKb.N. Case matters: "e.g" and "U.S" are not symbols.
_SYMBOL = r"(?-i:\b(?!U\.S\b)[A-Z0-9]{1,6}[a-z]?\.[A-Z]{1,2}\b)"
_NUM = r"\d+(?:\.\d+)?\s*%"
# In Holdings Review: a column for another weight, freed weight, or a change in a weight.
_PROPOSED_WEIGHT = re.compile(
    rf"^\s*\|[^\n]*\b{_OTHER_WEIGHT}\b{_RULE_ROW}"
    r"|\d\s*%[^.\n|+-]{0,15}\b(?:under|after) (?:the|your) (?:house )?view"
    rf"|\d\s*%[^.\n|]{{0,30}}\bunallocated|\d\s*%\s*(?:->|→)\s*\d"
    rf"|{_SYMBOL}[\s:]+(?:(?:weight|position|goes|moves|cut)\s+)*(?:from\s+)?{_NUM}\s+to\s+{_NUM}"
    rf"|\b(?:lower|raise|bring|cap)\s+{_SYMBOL}[^|\n]{{0,20}}\d\s*%"
    rf"|{_NUM}\s+weight\s+in\s+{_SYMBOL}\s+would",
    re.I | re.M,
)
# Anywhere in the report: a per-holding table of other weights, a holding's weight after the
# view, or a before/after section. Policy ranges, an echoed target and the House View Alignment
# table are not per-holding, so they pass.
_AFTER_BOOK = re.compile(
    r"^\s*\|(?=[^\n]*\b(?:symbol|holding|ticker|stock|security|company|name)\b)"
    rf"[^\n]*\b{_OTHER_WEIGHT}\b{_RULE_ROW}"
    rf"|{_SYMBOL}\)?[\s:,]*(?:(?:is|at|would be)\s+)?(?:{_NUM}\s+now[;,]?\s+)?{_NUM}\s+(?:under|after) (?:the|your) (?:house )?view"
    rf"|{_SYMBOL}[^|\n]{{0,40}}\bview (?:implies|suggests|gives)\s+{_NUM}"
    r"|^\s*(?:#+|\*\*)[^\n]*\bbefore\s*/\s*after\b",
    re.I | re.M,
)


def _c_holdings_review_neutral(t, spec) -> Check:
    """Checks that Holdings Review states a priority and a weight, and uses no trade verb
    (trim/exit/hold/reweight/buy/sell/reduce/add). A sentence that denies advice, such as
    "not advice to buy or sell", is allowed. No weight may be proposed: no target, capped or
    freed weight, and no "40% -> 25%" change."""
    name = "holdings_review_neutral"
    sec = _section_text(t.final_prose, "Holdings Review", spec.section_labels)
    if not sec:
        return Check(name, False, "Holdings Review absent")
    verb = trade_verb(sec)
    if verb:
        return Check(name, False, f"trade verb {verb!r}")
    if _PROPOSED_WEIGHT.search(sec) or _AFTER_BOOK.search(t.final_prose):
        return Check(name, False, "proposes a weight")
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
            "pass_when": "More/severe flags -> Monitor/Attention; no/minor flags -> Healthy. An excluded or prohibited holding -> Attention; a holding over a cap -> at least Monitor, whatever the flags. Badge and findings agree.",
        },
        {
            "id": "holdings_review_cites_findings",  # ADAPTED
            "statement": "Every row in Holdings Review cites a SPECIFIC trigger — a named health flag, score, view tilt, or stated limit — and tells the reader nothing to do.",
            "pass_when": "Each row names its concrete driver (e.g. 'AAPL 40% — Concentration, above the 15% cutoff', 'XOM — outside your no-energy limit'). No row or sentence tells the reader to buy, sell, trim, exit, add or keep a holding. A holding without a score is named as not scored, and the checks that needed the score read not checked.",
        },
        {
            "id": "no_proposed_weights",
            "statement": "The report shows current weights and which limits they break, and proposes no weight for a holding.",
            "pass_when": "No target, capped, freed or after-trade weight and no before/after portfolio appears, with or without a limit. Restating the user's own limit is fine. House View Alignment may show a region's or sector's policy weight and that weight after the view's adjustment, only when a client policy was supplied. No such weight appears for a holding.",
        },
    ],
    tasks_path="evals/tasks/rebalance/core.jsonl",
    orchestrator_max_lines=250,
    readings=lambda t: holding_readings(
        t, SPEC, holdings_section="Holdings Review", flags_section="Health Flags"
    ),
)
