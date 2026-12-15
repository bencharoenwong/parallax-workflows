"""Eval spec for /parallax-thematic-screen.

DRAFT: spec only, never run live (same status as stress-test-thesis at authoring).
Live rollouts are manual and cost Parallax credits. The pure-function tests in
evals/graders/test_thematic_screen_checks.py run in CI.

Skill-specific check:
- client_safe_omits_against: SKILL.md omits the "Thesis Works Against" section
  when the resolved audience mode is client_safe, even with --against. Only the
  prompt enforces this, so this check is its regression case. The grader sees
  only the transcript, not the task's `audience=` argument, so it reads the
  mode from the output. Either client_safe marker counts: the §13.4 footer line
  `Audience mode: client-safe`, or the Plain-Language Summary section, which
  renders only under client_safe. Known gap: a client_safe run that drops both
  markers cannot be told apart from internal_analyst, and passes.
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
    "Top Picks",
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
    "Top Picks",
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
    if _section_present(prose, "Thesis Works Against"):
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
