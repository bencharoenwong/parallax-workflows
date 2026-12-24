"""Unit tests for the thematic-screen eval spec's skill-specific check
(client_safe_omits_against). Regression case for the SKILL.md rule that omits
"Thesis Works Against" under the client_safe audience mode.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from eval_spec import load_spec  # noqa: E402
from tier1_structural import grade_tier1  # noqa: E402
from transcript import Transcript  # noqa: E402

SPEC = load_spec("thematic-screen")

HEAD = """## Theme: AI infrastructure companies
The theme reads as capex-led demand for compute and networking.

## Universe Built
Query sent: "AI infrastructure companies"
40 stocks found across semiconductors and networking.

## Top-Scoring Stocks
| input_ticker | returned_name | expected_name | sector | overall | strengths |
|---|---|---|---|---|---|
| NVDA.O | NVIDIA Corp | NVIDIA Corp | Technology | 8.1 | Quality |
"""

AGAINST = """
## Thesis Works Against
Query sent (against): "legacy on-premise server hardware"
| input_ticker | returned_name | expected_name | sector | overall | strengths |
|---|---|---|---|---|---|
| HPQ.N | HP Inc | HP Inc | Technology | 5.2 | Value |
"""

TAIL = """
## Comparison Matrix
Lead candidate against peers.

## Financial Snapshot
Revenue and margins for the top 3 trusted picks.

## Implementation Notes
Liquidity is deep for every pick.

## About This Report
AI-assisted output. Not investment advice.
{footer}
"""

CLIENT_SAFE_FOOTER = "Audience mode: client-safe"
PLAIN = """
## Plain-Language Summary
The screen looks for companies that sell the equipment AI systems run on.
"""


def _report(*, against: bool, client_safe: bool) -> str:
    body = HEAD.replace("## Universe Built", (PLAIN if client_safe else "") + "## Universe Built")
    if against:
        body += AGAINST
    return body + TAIL.format(footer=CLIENT_SAFE_FOOTER if client_safe else "")


def _results(prose: str) -> dict:
    return {c.name: c.passed for c in grade_tier1(Transcript(final_prose=prose), SPEC)}


def test_spec_loads_and_registers_check():
    assert "client_safe_omits_against" in SPEC.check_ids
    assert "client_safe_omits_against" in SPEC.extra_checks
    assert SPEC.skill_md_path.exists()


@pytest.mark.parametrize("against", [False, True])
def test_internal_analyst_passes_with_or_without_against(against):
    res = _results(_report(against=against, client_safe=False))
    assert res["client_safe_omits_against"] is True
    assert res["sections_present"] is True


def test_client_safe_without_against_passes():
    res = _results(_report(against=False, client_safe=True))
    assert res["client_safe_omits_against"] is True
    assert res["sections_present"] is True


def test_client_safe_with_against_section_fails():
    res = _results(_report(against=True, client_safe=True))
    assert res["client_safe_omits_against"] is False


def test_client_safe_with_bold_label_section_fails():
    # The section may render as an emphasis label instead of a heading.
    prose = _report(against=False, client_safe=True).replace(
        "## Comparison Matrix", "**Thesis Works Against**\n| HPQ.N | HP Inc |\n\n## Comparison Matrix"
    )
    assert _results(prose)["client_safe_omits_against"] is False


def test_client_safe_with_only_against_query_line_fails():
    # The query line alone also shows the against universe ran.
    prose = _report(against=False, client_safe=True).replace(
        "## Comparison Matrix", 'Query sent (against): "legacy servers"\n\n## Comparison Matrix'
    )
    assert _results(prose)["client_safe_omits_against"] is False


def test_client_safe_footer_omission_note_passes():
    # A live client_safe run states the omission in its footer. That note is
    # not the section and must not fail the check.
    prose = _report(against=False, client_safe=True).replace(
        CLIENT_SAFE_FOOTER,
        CLIENT_SAFE_FOOTER
        + "\nThesis Works Against: not rendered; this section is omitted in client-safe mode.",
    )
    assert _results(prose)["client_safe_omits_against"] is True


@pytest.mark.parametrize("label", [
    "### Thesis Works Against",
    "## 4. Thesis Works Against",
    "Thesis Works Against",
    "Thesis Works Against:",
    "*Thesis Works Against*",
    "**Thesis Works Against:**",
    "**Thesis Works Against** (3 names)",
    "**Thesis Works Against:** HPQ weak",
    "- **Thesis Works Against**",
    "> **Thesis Works Against**",
    "1. **Thesis Works Against**",
    "**4. Thesis Works Against**",
    "Thesis Works Against — 3 names",
    "## Section 4: Thesis Works Against",
    "| Thesis Works Against |",
])
def test_client_safe_section_label_forms_fail(label):
    prose = _report(against=False, client_safe=True).replace(
        "## Comparison Matrix", f"{label}\n| HPQ.N | HP Inc |\n\n## Comparison Matrix"
    )
    assert _results(prose)["client_safe_omits_against"] is False


def test_client_safe_omission_note_on_next_line_passes():
    prose = _report(against=False, client_safe=True).replace(
        CLIENT_SAFE_FOOTER,
        CLIENT_SAFE_FOOTER + "\nThesis Works Against:\nnot rendered in client-safe mode.",
    )
    assert _results(prose)["client_safe_omits_against"] is True


def test_client_safe_empty_against_universe_section_fails():
    # With an empty against universe the section has no query line and no table;
    # its label alone must still fail.
    prose = _report(against=False, client_safe=True).replace(
        "## Comparison Matrix",
        "## Thesis Works Against\nThe against universe returned nothing.\n\n## Comparison Matrix",
    )
    assert _results(prose)["client_safe_omits_against"] is False


def test_client_safe_label_mid_sentence_passes():
    prose = _report(against=False, client_safe=True).replace(
        "## Comparison Matrix",
        "This report has no Thesis Works Against list.\n\n## Comparison Matrix",
    )
    assert _results(prose)["client_safe_omits_against"] is True


def test_client_safe_query_phrase_inside_sentence_passes():
    # The query-line rule matches a line start only, not a mid-sentence mention.
    prose = _report(against=False, client_safe=True).replace(
        "## Comparison Matrix",
        'No against list is shown; see the Query sent (against) rule.\n\n## Comparison Matrix',
    )
    assert _results(prose)["client_safe_omits_against"] is True


def test_client_safe_summary_without_footer_still_fails_on_leak():
    # A client_safe run that drops the footer line is still caught by its
    # Plain-Language Summary section.
    prose = _report(against=True, client_safe=True).replace(CLIENT_SAFE_FOOTER, "")
    assert CLIENT_SAFE_FOOTER not in prose
    assert _results(prose)["client_safe_omits_against"] is False


def test_tasks_cover_client_safe_with_against():
    import json
    root = Path(__file__).resolve().parents[2]
    tasks = [json.loads(line) for line in (root / SPEC.tasks_path).read_text().splitlines() if line.strip()]
    assert any("--against" in t["args"] and "audience=client_safe" in t["args"] for t in tasks)
