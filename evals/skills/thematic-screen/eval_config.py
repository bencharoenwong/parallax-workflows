"""Eval spec for /parallax-thematic-screen.

DRAFT. One live rollout so far (2026-12-16, the client_safe --against task): all
checks passed. That run built only the theme universe and stated the omission in
its footer. Live rollouts are manual and cost Parallax credits. The
pure-function tests in evals/graders/test_thematic_screen_checks.py run in CI.

Skill-specific check:
- client_safe_omits_against: SKILL.md omits the "Thesis Works Against" section
  when the resolved audience mode is client_safe, even with --against. Only the
  prompt enforces this, so this check is its regression case. The grader sees
  only the transcript, not the task's `audience=` argument, so it reads the
  mode from the output. Either client_safe marker counts: the §13.4 footer line
  `Audience mode: client-safe`, or the Plain-Language Summary section, which
  renders only under client_safe. Known gap: a client_safe run that drops both
  markers cannot be told apart from internal_analyst, and passes. A leak is the
  section label at the start of a line (after heading, bullet, quote, table or
  number decoration), a heading that contains it, or the against-query line. A
  line that states the omission ("not rendered", "omitted") is no leak.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "graders"))
from eval_spec import EvalSpec  # noqa: E402
from judge_criteria import CRITERIA  # noqa: E402
from tier1_structural import Check, _section_present  # noqa: E402

_REPO_ROOT = Path(__file__).resolve().parents[3]

# Sections every run renders. Conditional sections (House View Preamble, Branding
# Header, Macro Context, Plain-Language Summary, Thesis Works Against) are only
# in _SECTION_LABELS, so section-text boundaries resolve.
_REQUIRED_SECTIONS = [
    "Theme",
    "Universe Built",
    "Top-Scoring Stocks",
    "Comparison Matrix",
    "Financial Snapshot",
    "Implementation Notes",
    "About This Report",
]
_SECTION_LABELS = [
    "House View Preamble",
    "Branding Header",
    "Theme",
    "Macro Context",
    "Plain-Language Summary",
    "Universe Built",
    "Top-Scoring Stocks",
    "Thesis Works Against",
    "Comparison Matrix",
    "Financial Snapshot",
    "Implementation Notes",
    "About This Report",
]

# conventions §13.4: the client_safe footer line.
_CLIENT_SAFE_MARKER = re.compile(r"Audience mode:\s*client[-_ ]safe", re.I)
# The first line of the against section (SKILL.md Output Format).
_AGAINST_QUERY_LINE = re.compile(r"^[\s>*_-]*Query sent \(against\)", re.I | re.M)
_AGAINST_LABEL = "thesis works against"
# Leading decoration a rendered label can carry: heading marks, blockquote,
# bullets, table pipes, emphasis, and a list or section number.
_LEAD = re.compile(r"^(?:[\s#>*_|+-]|\d+[.)]|section\s+\d+\s*:)*", re.I)
# A line or the line after it that states the section was left out.
_OMISSION = re.compile(r"\b(?:not rendered|omitted|not shown|suppressed)\b", re.I)


def _against_section_lines(prose: str) -> list[int]:
    """Line numbers where the against section renders: the label at the start of
    a line after decoration, or anywhere in a markdown heading. A line that, with
    the next nonblank line, states the omission is a footer note, not a leak."""
    lines = prose.splitlines()
    hits = []
    for i, line in enumerate(lines):
        low = line.lower()
        if _AGAINST_LABEL not in low:
            continue
        rest = _LEAD.sub("", low, count=1)
        heading = line.lstrip().startswith("#")
        if not (rest.startswith(_AGAINST_LABEL) or heading):
            continue
        nxt = next((ln for ln in lines[i + 1:] if ln.strip()), "")
        if _OMISSION.search(line) or (rest.rstrip(" :*_") == _AGAINST_LABEL and _OMISSION.search(nxt)):
            continue
        hits.append(i)
    return hits


def _c_client_safe_omits_against(t, spec) -> Check:
    """Under client_safe, no "Thesis Works Against" section and no against-query
    line. A run with neither client_safe marker passes: the section is allowed
    there."""
    prose = t.final_prose or ""
    client_safe = bool(_CLIENT_SAFE_MARKER.search(prose)) or _section_present(
        prose, "Plain-Language Summary"
    )
    if not client_safe:
        return Check("client_safe_omits_against", True, "no client_safe marker; not applicable")
    leaked = []
    if _against_section_lines(prose):
        leaked.append("section")
    if _AGAINST_QUERY_LINE.search(prose):
        leaked.append("against_query_line")
    return Check("client_safe_omits_against", not leaked, f"client_safe_leaks={leaked}")


SPEC = EvalSpec(
    name="thematic-screen",
    command="/parallax-thematic-screen",
    skill_md_path=_REPO_ROOT / "skills" / "parallax-thematic-screen" / "SKILL.md",
    required_sections=_REQUIRED_SECTIONS,
    section_labels=_SECTION_LABELS,
    check_ids=[
        "sections_present",
        "ai_disclosure_present",
        "disclaimer_present_correct",
        "orchestrator_length",
        "client_safe_omits_against",
    ],
    tier2_criteria=CRITERIA,
    tasks_path="evals/tasks/thematic-screen/core.jsonl",
    orchestrator_max_lines=250,
    extra_checks={"client_safe_omits_against": _c_client_safe_omits_against},
)
