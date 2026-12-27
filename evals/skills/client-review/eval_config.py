"""Eval spec for /parallax-client-review.

client-review is adviser-facing and lists holdings for review with a priority
(High/Medium/Low) and a neutral status, with no trade verbs. Macro is folded
inside Factor Analysis rather than rendered as a standalone section, so it uses a
skill-specific check (macro_in_factor_analysis) instead of the generic macro_conditional.

Checks: sections_present, macro_in_factor_analysis, ai_disclosure_present,
disclaimer_present_correct, provenance_present, holdings_for_review_neutral,
clean_start, orchestrator_length.
Tier-2: no_hallucinated_data, health_status_consistent, holdings_for_review_cite_findings,
suitability_tailored_to_client.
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

# Unconditional sections in the PINNED eval state (no active house view, no
# white-label client). Conditional sections (House View Preamble, Branding Header,
# Ground-truth Integrity, House View Alignment) are intentionally NOT required.
_REQUIRED_SECTIONS = [
    "Portfolio Summary",
    "Health Status",
    "Factor Analysis",
    "Concentration & Redundancy",
    "Per-Holding Analysis",
    "Suitability Assessment",
    "Holdings for Review",
    "About This Report",
]
_SECTION_LABELS = [
    "House View Preamble",
    "Branding Header",
    "Ground-truth Integrity",
    "Portfolio Summary",
    "Health Status",
    "Performance vs Benchmark",
    "Factor Analysis",
    "Concentration & Redundancy",
    "House View Alignment",
    "Per-Holding Analysis",
    "Suitability Assessment",
    "Holdings for Review",
    "Appendix: Methodology",
    "About This Report",
]

# Priority labels (references/recommendation-matrix.md).
_PRIORITY = re.compile(r"\b(high|medium|low)\b", re.I)
_STATUS = re.compile(r"flagged for [\w-]+ review|no threshold breach|not fully checked", re.I)
# Macro / regime terms that should surface in Factor Analysis when macro ran.
_MACRO_TERMS = re.compile(
    r"\b(macro|regime|tactical|stagflation|inflation|rate cut|rate hike|"
    r"cpi|fomc|outlook|tilt|overweight|underweight)\b",
    re.I,
)


def _c_macro_in_factor_analysis(t, spec) -> Check:
    """Checks that Factor Analysis contains macro/regime terms when macro_analyst was called.
    Passes vacuously if macro_analyst was not called."""
    called = t.called("macro_analyst")
    if not called:
        return Check(
            "macro_in_factor_analysis", True, "macro_analyst not called (vacuous)"
        )
    fa = _section_text(t.final_prose, "Factor Analysis", spec.section_labels)
    ok = _MACRO_TERMS.search(fa) is not None
    return Check("macro_in_factor_analysis", ok, f"macro_called=True macro_in_FA={ok}")


def _c_holdings_for_review_neutral(t, spec) -> Check:
    """Checks that Holdings for Review has a priority and a neutral status, and no trade verb."""
    name = "holdings_for_review_neutral"
    text = _section_text(t.final_prose, "Holdings for Review", spec.section_labels)
    if not text:
        return Check(name, False, "Holdings for Review absent")
    verb = trade_verb(text)
    has_p, has_s = bool(_PRIORITY.search(text)), bool(_STATUS.search(text))
    return Check(name, has_p and has_s and not verb, f"priority={has_p} status={has_s} trade_verb={verb!r}")


# Scaffold tokens that must NOT open the response; headers that legitimately may.
# Pinned state = no view, no white-label, so the report opens with the title or the
# first rendered section (Portfolio Summary).
_LEAK_START = re.compile(
    r"(?i)^\s*(?:\*\*)?(step\b|batch\b|all data\b|quick comp|cross-valid|"
    r"verified-holdings|white-?label\b|config_not_found|composing\b|drill-?down\b|"
    r"holdings? (loaded|parsed)|tool (search|loading))"
)
# Require a heading marker (#) OR bold (**) before the keyword: a clean report opens
# with a '# Title' or '## Section' (or bold-only) header, never bare prose. This blocks
# the false-pass where scaffold narration begins with a section keyword, e.g.
# "client portfolio review loading holdings..." (no marker).
_OK_START = re.compile(
    r"(?i)^\s*(?:#{1,4}\s*.*\b|\*\*\s*)"
    r"(client portfolio review|portfolio review|portfolio summary)\b"
)
_HR_OR_BLANK = re.compile(r"^[-*_ ]{0,}$|^[-*_ ]{3,}$")


def _c_clean_start(t, spec) -> Check:
    """Checks that the output begins with the rendered report title or the Portfolio Summary
    section, not with internal scaffold (step/batch announcements, config-probe results).
    Leading blank/horizontal-rule lines are skipped."""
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
    return Check("clean_start", ok, f"first_line={first.strip()[:70]!r}")


_NO_HALLUC = next(c for c in CRITERIA if c["id"] == "no_hallucinated_data")  # COPIED

SPEC = EvalSpec(
    name="client-review",
    command="/parallax-client-review",
    rollout_prefix="client-review",
    skill_md_path=_REPO_ROOT / "skills" / "parallax-client-review" / "SKILL.md",
    required_sections=_REQUIRED_SECTIONS,
    section_labels=_SECTION_LABELS,
    check_ids=[
        "sections_present",  # COPIED
        "macro_in_factor_analysis",  # ADAPTED (from macro_conditional)
        "ai_disclosure_present",  # COPIED (§9.2 "AI-assisted output")
        "disclaimer_present_correct",  # COPIED (§9.1 "not investment advice")
        "provenance_present",  # COPIED
        "holdings_for_review_neutral",  # NEW
        "clean_start",  # NEW
        "orchestrator_length",  # COPIED
    ],
    extra_checks={
        "macro_in_factor_analysis": _c_macro_in_factor_analysis,
        "holdings_for_review_neutral": _c_holdings_for_review_neutral,
        "clean_start": _c_clean_start,
    },
    tier2_criteria=[
        _NO_HALLUC,  # COPIED (generic)
        {
            "id": "health_status_consistent",  # COPIED
            "statement": "The Health Status badge (Healthy/Monitor/Attention) is consistent with the number and severity of health flags surfaced in Concentration & Redundancy and Per-Holding Analysis.",
            "pass_when": "More/severe flags -> Monitor/Attention; no/minor flags -> Healthy. An excluded or prohibited holding -> Attention, whatever the flags. Badge and findings agree.",
        },
        {
            "id": "holdings_for_review_cite_findings",
            "statement": "Every entry in Holdings for Review cites a SPECIFIC finding (a named health flag, factor score, concentration figure, redundant pair, or macro misalignment) — not generic advice.",
            "pass_when": "Each entry names the concrete trigger (e.g. 'NVDA — flagged for partial-position review: 15% weight + Low Score 4.2'); no entry reads as boilerplate like 'consider diversifying', and none tells the reader to trade.",
        },
        {
            "id": "suitability_tailored_to_client",
            "statement": "The Suitability Assessment uses only explicitly supplied client context and keeps missing goal/risk/horizon dimensions unassessed, separate from mandate diagnostics and house-view alignment.",
            "pass_when": "When client context is supplied, discuss alignment only for those dimensions and identify material unknowns. Holdings-only input says goal alignment not assessed; audience, holdings and house-view alignment never manufacture objectives. Supplied policy supports its stated constraints only. An overall suitability verdict without sufficient client context FAILS; an honest unassessed state PASSES.",
        },
    ],
    tasks_path="evals/tasks/client-review/core.jsonl",
    orchestrator_max_lines=250,
    readings=lambda t: holding_readings(
        t, SPEC, holdings_section="Holdings for Review"
    ),
)
