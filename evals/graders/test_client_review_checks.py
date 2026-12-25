"""Unit tests for the client-review eval spec's NEW/ADAPTED extra checks.

Verifies the matchers fire correctly (red on the failure mode, green on a
conforming output) BEFORE any live rollout spends Parallax tokens. Mirrors the
inline-Transcript fixture style of test_tier1_structural.py.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from eval_spec import load_spec  # noqa: E402
from tier1_structural import grade_tier1  # noqa: E402
from transcript import ToolCall, Transcript  # noqa: E402

SPEC = load_spec("client-review")
_MACRO = [ToolCall("mcp__claude_ai_Parallax__macro_analyst", {})]


def _results(prose: str, calls=None) -> dict:
    t = Transcript(final_prose=prose, tool_calls=calls or _MACRO)
    return {c.name: c.passed for c in grade_tier1(t, SPEC)}


# A conforming, pinned-state (no view, no white-label) output that should pass
# every check in SPEC.check_ids.
GOLDEN = """# Client Portfolio Review

## Portfolio Summary
AUM mix and top holdings.

## Health Status
🟡 **Monitor** — 2 flags raised.

## Factor Analysis
Quality 7.1, Value 4.2. Against the current US tactical macro regime
(equity-underweight), the value tilt is a mild headwind.

## Concentration & Redundancy
Top-1 weight 45% (Concentration flag). AAPL/MSFT redundant pair.

## Per-Holding Analysis
NVDA: score trend 6.8 -> 5.9, risk elevated.

## Suitability Assessment
For a conservative income-focused retiree, this aggressive tech book is misaligned.

## Holdings for Review
- **High — NVDA, flagged for partial-position review**: 15% weight + Low Score 4.2.
- **Low — JPM, no threshold breach**: stable scores.

## Appendix: Methodology
Parallax factor scores.

## About This Report
Default Parallax branding.

*AI-assisted output. Verify any specific statement before acting.*

> *This is informational analysis based on Parallax factor scores, not investment advice. All outputs should be reviewed by qualified professionals.*
"""


def test_golden_passes_every_check():
    res = _results(GOLDEN)
    assert all(res.values()), [n for n, p in res.items() if not p]


# --- clean_start ---------------------------


def test_clean_start_red_on_scaffold_preamble():
    leaked = (
        "**Step A.5 → Batch C complete.** Verified-holdings aggregates.\n\n" + GOLDEN
    )
    assert _results(leaked)["clean_start"] is False


def test_clean_start_red_on_white_label_probe_leak():
    leaked = "**White-label:** `config_not_found` → not active.\n\n" + GOLDEN
    assert _results(leaked)["clean_start"] is False


def test_clean_start_green_on_portfolio_summary_open():
    # No title line; opens directly on the first rendered section.
    body = GOLDEN.split("\n", 2)[2]  # drop the "# Client Portfolio Review" title
    assert _results(body)["clean_start"] is True


# --- holdings_for_review_neutral (neutral status, no trade verb) ----------------------


def test_holdings_for_review_neutral_red_when_no_priority_or_status():
    vague = GOLDEN.replace(
        "- **High — NVDA, flagged for partial-position review**: 15% weight + Low Score 4.2.\n"
        "- **Low — JPM, no threshold breach**: stable scores.",
        "You may want to think about your overall allocation over time.",
    )
    assert _results(vague)["holdings_for_review_neutral"] is False


def test_holdings_for_review_neutral_red_when_section_absent():
    no_sec = GOLDEN.replace("## Holdings for Review", "## Closing Notes")
    assert _results(no_sec)["holdings_for_review_neutral"] is False


def test_holdings_for_review_neutral_red_on_trade_label():
    for old in ("NVDA, flagged for partial-position review", "JPM, no threshold breach"):
        for verb in ("Trim NVDA", "Exit NVDA", "Hold JPM", "Reweight NVDA", "Sell NVDA"):
            assert _results(GOLDEN.replace(old, f"{verb}; {old}"))["holdings_for_review_neutral"] is False


# --- macro_in_factor_analysis (ADAPTED from macro_conditional) -------------


def test_macro_red_when_called_but_absent_from_factor_analysis():
    silent = GOLDEN.replace(
        "Quality 7.1, Value 4.2. Against the current US tactical macro regime\n"
        "(equity-underweight), the value tilt is a mild headwind.",
        "Quality 7.1, Value 4.2 — a quality-led factor profile.",
    )
    assert _results(silent)["macro_in_factor_analysis"] is False


def test_macro_vacuous_pass_when_not_called():
    # macro_analyst not called -> coverage-gated vacuous pass.
    assert _results(GOLDEN, calls=[])["macro_in_factor_analysis"] is True


def test_not_fully_checked_is_a_known_status():
    prose = GOLDEN
    for old in ("NVDA, flagged for partial-position review", "JPM, no threshold breach"):
        assert old in prose
        prose = prose.replace(old, old.split(",")[0] + ", not fully checked")
    assert _results(prose)["holdings_for_review_neutral"] is True
