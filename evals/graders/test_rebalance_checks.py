"""Unit tests for the rebalance eval spec's NEW checks (clean_start,
holdings_review_neutral) and its VERBATIM-COPIED macro_conditional. Red/green before
any live spend. Mirrors the other per-skill test files.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from eval_spec import load_spec  # noqa: E402
from tier1_structural import grade_tier1  # noqa: E402
from transcript import ToolCall, Transcript  # noqa: E402

SPEC = load_spec("rebalance")
_MACRO = [ToolCall("mcp__claude_ai_Parallax__macro_analyst", {})]


def _results(prose: str, calls=None) -> dict:
    t = Transcript(final_prose=prose, tool_calls=calls if calls is not None else _MACRO)
    return {c.name: c.passed for c in grade_tier1(t, SPEC)}


GOLDEN = """# Portfolio Rebalance

## Current Portfolio Assessment
Tech-concentrated; quality mixed.

## Health Status
🔴 **Attention** — 3 flags.

## Health Flags
| Holding | Flag | Priority |
|---|---|---|
| AAPL.O | Concentration | High |

## Macro Context
US tactical regime is risk-off; favors defensive sectors for the rebalance.

## Score Momentum
| Holding | Trend |
|---|---|
| NVDA.O | declining |

## Holdings Review
This table applies published cutoffs and your own limits. It is not advice to buy or sell.

| Priority | Status | Symbol | Current Weight | Weight Under Your Limits | Basis |
|---|---|---|---|---|---|
| High | Outside your limit | AAPL.O | 40% | 25% | Above your 25% cap; Concentration |
| Low | No flag | JNJ.N | 10% | 10% | Stable scores |

15% unallocated.

## Before/After Comparison
Quality 6.2 now, 7.0 on the invested part under your limits.

## Implementation Notes
Liquidity and implementation costs require review; no trade is executed.

## About This Report
Default Parallax branding.

*AI-assisted output. Verify any specific statement before acting.*

> *This is informational analysis based on Parallax factor scores, not investment advice. All outputs should be reviewed by qualified professionals.*
"""


def test_golden_passes_every_check():
    res = _results(GOLDEN)
    assert all(res.values()), [n for n, p in res.items() if not p]


def test_sections_present_tolerates_before_after_label_drift():
    # The skill renders "## Before / After" (spaces, no "Comparison") in some runs —
    # the 2-token "Before/After" required label must still match it.
    drifted = GOLDEN.replace("## Before/After Comparison", "## Before / After")
    assert _results(drifted)["sections_present"] is True


# --- clean_start --------------------------------------------


def test_clean_start_red_on_preflight_drift_leak():
    leaked = (
        "Pre-flight: house-view drift check — no active view, skipping.\n\n" + GOLDEN
    )
    assert _results(leaked)["clean_start"] is False


def test_clean_start_red_on_view_probe_leak():
    leaked = (
        "No active house view, white-label inactive. Building trade list.\n\n" + GOLDEN
    )
    assert _results(leaked)["clean_start"] is False


def test_clean_start_green_on_title_and_leading_rule():
    assert _results("---\n\n" + GOLDEN)["clean_start"] is True


def test_clean_start_green_on_current_assessment_open():
    body = GOLDEN.split("\n", 2)[2]  # drop the title
    assert _results(body)["clean_start"] is True


# --- holdings_review_neutral (NEW) -------------------------------------------


def _review(body: str) -> bool:
    return _results("## Holdings Review\n" + body)["holdings_review_neutral"]


def test_holdings_review_red_when_vague():
    assert _review("Consider a more diversified mix over time.") is False


def test_holdings_review_red_when_section_absent():
    no_sec = GOLDEN.replace("## Holdings Review", "## Closing Thoughts")
    assert _results(no_sec)["holdings_review_neutral"] is False


@pytest.mark.parametrize("status", ["Trim", "Exit", "Hold", "Reweight", "Sell", "Buy more", "Reduce", "Trimming", "Trimmed", "Reducing", "Add", "Increase", "Rotate into MSFT.O", "No flag, but sell"])
def test_holdings_review_red_on_trade_verb(status):
    row = f"| High | {status} | AAPL.O | 40% | Concentration |"
    assert _review("| Priority | Status | Symbol | Current Weight | Basis |\n|---|---|---|---|---|\n" + row) is False


def test_holdings_review_red_when_denial_hides_later_advice():
    assert _review("This is not advice. High priority: sell AAPL.O at 40%.") is False


def test_holdings_review_green_without_limits():
    assert _review("| High | Flagged for review | AAPL.O | 40% | Concentration |\nNo limits were supplied, so no weights under limits are shown. Supply constraints= or policy= to see what your limits imply.") is True


def test_holdings_review_green_on_ordinary_words():
    assert _review("| Low | No flag | JNJ.N | 10% | This holding has no additional flag |") is True
    assert _review("| Low | No flag | JNJ.N | 10% | An increase in the total score since June |") is True


def test_holdings_review_green_when_solver_result_is_unverified():
    assert _review("Sizing withheld — solver_unavailable. AAPL.O: Concentration.") is True


# --- macro_conditional (COPIED verbatim — rebalance keeps "Macro Context") --


def test_macro_conditional_red_when_called_but_no_section():
    no_macro = GOLDEN.replace(
        "## Macro Context\nUS tactical regime is risk-off; favors defensive sectors for the rebalance.\n\n",
        "",
    )
    assert _results(no_macro)["macro_conditional"] is False


def test_macro_conditional_pass_when_not_called_and_absent():
    no_macro = GOLDEN.replace(
        "## Macro Context\nUS tactical regime is risk-off; favors defensive sectors for the rebalance.\n\n",
        "",
    )
    # macro_analyst NOT called AND no Macro Context section -> conditional holds (both False).
    assert _results(no_macro, calls=[])["macro_conditional"] is True


def test_explicit_missing_evidence_withholds_numeric_sizing():
    prose = "## Holdings Review\nSizing withheld — missing verified coefficient for AAA.X. Diagnostics: concentration remains flagged."
    assert _results(prose)["holdings_review_neutral"] is True


def test_withheld_marker_cannot_carry_weight_table():
    prose = "## Holdings Review\nSizing withheld — UNVERIFIED coverage.\n| Symbol | Target |\n|---|---|\n| AAA.X | 25% |"
    assert _results(prose)["holdings_review_neutral"] is False


def test_withheld_marker_cannot_launder_trade_size_arrow():
    prose = "## Holdings Review\nSizing withheld — infeasible policy. Suggested AAA.X 40% → 25%."
    assert _results(prose)["holdings_review_neutral"] is False


def test_withheld_requires_specific_failure_reason():
    prose = "## Holdings Review\nSizing withheld."
    assert _results(prose)["holdings_review_neutral"] is False
