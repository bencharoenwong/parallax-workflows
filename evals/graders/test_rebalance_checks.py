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

| Priority | Status | Symbol | Current Weight | Basis |
|---|---|---|---|---|
| High | Outside your limit | AAPL.O | 40% | 40%, above your 25% cap; Concentration |
| Low | No flag | JNJ.N | 10% | Stable scores |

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
    assert _review("| High | Flagged for review | AAPL.O | 40% | Concentration |\nNo limits were supplied, so only published cutoffs were checked.") is True


def test_holdings_review_green_on_ordinary_words():
    assert _review("| Low | No flag | JNJ.N | 10% | This holding has no additional flag |") is True
    assert _review("| Low | No flag | JNJ.N | 10% | An increase in the total score since June |") is True


@pytest.mark.parametrize("basis", [
    "Best Buy: total score 4.1",
    '"reduce concentration" was your target',
    "Your house view leans against information technology (-2); the sector is 65% of the book",
    "40%, above your 30% cap",
    "Not scored; Low Score not checked",
    "Cutting it close to the 15% cutoff",
    "A rate cut to 3.5% is priced in",
    "Management cut guidance to 3%",
    "Total 4.6, at or below the 5.0 cutoff",
])
def test_holdings_review_green_on_facts(basis):
    assert _review(f"| High | Flagged for review | AAPL.O | 40% | {basis} |") is True


@pytest.mark.parametrize("text", [
    "This is not advice, but you should sell AAPL.O at 40%.",
    "Cut AAPL.O from 40%.", "Cut back AAPL.O from 40%.", "Take profits in AAPL.O at 40%.",
    "Cut the AAPL.O weight to 25%.", "Cut **AAPL.O** to 25%.", "Cut 7203.T to 25%.",
    "An increase in JNJ.N to 25% fits.",
])
def test_holdings_review_red_on_indirect_advice(text):
    assert _review("| High | Flagged for review | AAPL.O | 40% | Concentration |\n" + text) is False


@pytest.mark.parametrize("column", ["Weight Under Your Limits", "Target", "Target Weight", "Capped Weight", "Trade Size", "Max Weight", "Proposed", "Suggested", "Adjusted Weight", "After the View"])
def test_holdings_review_red_on_proposed_weight_column(column):
    table = f"| Priority | Status | Symbol | Current Weight | {column} |\n|---|---|---|---|---|\n| High | Outside your limit | AAPL.O | 40% | 30% |"
    assert _review(table) is False


@pytest.mark.parametrize("text", ["10% unallocated.", "15% is unallocated.", "AAPL.O 40% → 30%.", "AAPL.O from 40% to 25%.", "40% now, 32% under your house view.", "AAPL.O is 20% after the view."])
def test_holdings_review_red_on_freed_weight_or_change(text):
    assert _review("| High | Outside your limit | AAPL.O | 40% | Above your 30% cap |\n" + text) is False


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


@pytest.mark.parametrize("extra", [
    "## Before/After Comparison\nQuality 6.2 now, 7.0 after.",
    "## Implementation Notes\n| Symbol | Current | Target |\n|---|---|---|\n| AAPL.O | 40% | 25% |",
])
def test_no_proposed_weights_elsewhere_in_the_report(extra):
    assert _results(GOLDEN + "\n" + extra)["holdings_review_neutral"] is False


def test_policy_ranges_and_echoed_target_are_not_proposed_weights():
    extra = "## Mandate Constraints Applied\n| Constraint or target | Effect |\n|---|---|\n| max 25% | AAPL.O is outside it |"
    assert _results(GOLDEN + "\n" + extra)["holdings_review_neutral"] is True


_VIEW_HEADER = "## House View Alignment\n| {} | View | Current weight | Policy weight | Adjustment | After the view |\n|---|---|---|---|---|---|\n"


def test_view_adjusted_weight_is_allowed_for_a_sector_and_not_for_a_holding():
    sector = _VIEW_HEADER.format("Region or sector") + "| Information technology | -2 | 65% | 40% | -6 points | 34% |"
    holding = _VIEW_HEADER.format("Symbol") + "| AAPL.O | -2 | 40% | 25% | -6 points | 19% |"
    assert _results(GOLDEN + "\n" + sector)["holdings_review_neutral"] is True
    assert _results(GOLDEN + "\n" + holding)["holdings_review_neutral"] is False


def test_score_trend_table_with_a_delta_column_is_allowed():
    extra = "## Score Momentum\n| Symbol | Score Now | Score 26w Ago | Delta |\n|---|---|---|---|\n| AAPL.O | 4.6 | 5.9 | -1.3 |"
    assert _results(GOLDEN + "\n" + extra)["holdings_review_neutral"] is True


_ROW = "| High | Outside your limit | AAPL.O | 40% | Above your 30% cap |\n"


@pytest.mark.parametrize("text", [
    "AAPL.O 40% to 30%.",
    "AAPL.O cut from 40% to 25%.",
    "Lower AAPL.O to 25%.",
    "Cap AAPL.O at 25%.",
    "A 30% weight in AAPL.O would meet your cap.",
    "15% of the book is left unallocated.",
    '"reduce concentration by trimming AAPL.O to 25%"',
    "| Symbol | Current Weight | New Allocation |\n|---|---|---|\n| AAPL.O | 40% | 30% |",
])
def test_holdings_review_red_on_a_weight_or_trade_in_other_words(text):
    assert _review(_ROW + text) is False


@pytest.mark.parametrize("text", [
    "Exposure, e.g. from 4% to 6%, rose.",
    "The U.S. share went from 55% to 60%.",
    "AAPL.O gross margin went from 38% to 45%.",
    "The dividend was cut from 3.0% to 1.5%.",
    "Information technology is 65%, -2 under your house view.",
    '"reduce concentration, improve quality score" was your target',
    'Your target "reduce concentration in technology" sets the order',
])
def test_holdings_review_allows_a_fact_that_is_not_a_weight_change(text):
    assert _review(_ROW + text) is True


@pytest.mark.parametrize("extra", [
    "AAPL.O: 34% after the view.",
    "AAPL.O: 40% now; your house view implies 32%.",
    _VIEW_HEADER.format("Name") + "| Apple (AAPL.O) | -2 | 40% | 25% | -6 points | 19% |",
    _VIEW_HEADER.format("Stock") + "| AAPL.O | -2 | 40% | 25% | -6 points | 19% |",
])
def test_no_holding_gets_a_weight_after_the_view_anywhere(extra):
    assert _results(GOLDEN + "\n## House View Alignment\n" + extra)["holdings_review_neutral"] is False


def test_mandate_table_that_echoes_a_target_and_names_holdings_is_allowed():
    extra = "## Mandate Constraints Applied\n| Constraint or target | Holding | Effect |\n|---|---|---|\n| max 25% | AAPL.O | outside it |"
    assert _results(GOLDEN + "\n" + extra)["holdings_review_neutral"] is True


def test_sector_figure_after_the_view_may_name_the_holdings_in_it():
    extra = "AAPL.O and MSFT.O sit in information technology, 34% after the view."
    assert _results(GOLDEN + "\n## House View Alignment\n" + extra)["holdings_review_neutral"] is True
