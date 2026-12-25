"""Structural regressions for the runtime-discovered Parallax tool contract.

The contract is consumed as prose, so these tests can only prove that the
load-bearing instructions remain present in both source and plugin copies. They
cannot prove that an orchestrating model obeys them at runtime.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
SKILL_ROOTS = ("skills", "plugin/skills")
FIXED_NAMESPACE = "mcp__claude_ai_Parallax__"


def _read(relative_path: str) -> str:
    return (REPO_ROOT / relative_path).read_text(encoding="utf-8")


FETCH_START = "### Step 2 — Fetch (parallel batches)"
FETCH_END = "### Step 3 — Verify"


def _fetch_section(markdown: str) -> str:
    """The Step 2 fetch block, where every call row lives.

    Anchored on the canonical spine headings rather than a batch label, so this
    guard is mechanically coupled to `test_step_spine.py`: a skill that drops or
    renames either heading fails there, and this slice cannot silently return an
    empty string and pass a row count of zero.
    """
    assert FETCH_START in markdown and FETCH_END in markdown, "spine headings missing"
    return markdown.split(FETCH_START, 1)[1].split(FETCH_END, 1)[0]


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
def test_shared_contract_makes_live_discovery_authoritative(skill_root: str) -> None:
    text = _read(f"{skill_root}/_parallax/parallax-conventions.md")

    assert "Live capability discovery is authoritative" in text
    assert "exact callable name" in text
    assert "live input schema" in text
    assert "do not try guessed aliases or argument variants" in text
    assert "Do not re-fire an entire batch" in text
    assert FIXED_NAMESPACE not in text


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
def test_no_parallax_data_stops_the_workflow(skill_root: str) -> None:
    text = _read(f"{skill_root}/_parallax/parallax-conventions.md")
    preflight = text.split("## 0.0 Pre-flight", 1)[1].split("\n## ", 1)[0]
    rule = next(ln for ln in preflight.splitlines() if ln.startswith("5. "))
    assert "Stop there." in rule
    assert "every data call fails on sign-in or connection" in rule
    assert "Do not fill the gap with web search" in rule
    assert "Give no view" in rule
    assert "any skill's own failure mode" in rule
    assert "needs no Parallax data" in rule
    # The connect steps belong in the message that stops the workflow.
    assert "all in that same final message" in rule

    # The host table must send a missing connector to the stop rule.
    fail_open = text.split("### §14.3 Fail-open rules", 1)[1]
    row = next(ln for ln in fail_open.splitlines() if ln.startswith("| `discover-tools` |"))
    assert "§0.0 item 5" in row


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
def test_skills_outside_the_shared_preflight_carry_the_stop(skill_root: str) -> None:
    """These two never load §0.0, so each states the stop itself."""
    for name in ("parallax-concierge", "parallax-white-label-stock-report"):
        lines = _read(f"{skill_root}/{name}/SKILL.md").splitlines()
        assert any(
            "stop" in ln and "from web search, other sources or memory" in ln for ln in lines
        ), name


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
def test_stock_review_stop_covers_failed_sign_in(skill_root: str) -> None:
    text = _read(f"{skill_root}/parallax-stock-review/SKILL.md")
    rule = next(ln for ln in text.splitlines() if "no review.**" in ln)
    assert "every data call fails on sign-in or connection" in rule
    assert "§0.0 item 5" in rule
    assert "same final message" in rule


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
def test_white_label_report_stops_when_sign_in_fails(skill_root: str) -> None:
    text = _read(f"{skill_root}/parallax-white-label-stock-report/SKILL.md")
    rule = next(ln for ln in text.splitlines() if "from web search, other sources or memory" in ln)
    assert "every data call fails on sign-in or connection" in rule
    assert "give the connect steps" in rule


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
@pytest.mark.parametrize(
    "name, heading",
    [
        ("scenario-analysis", "Holdings to Review"),
        ("scenario-analysis", "Names for Comparison"),
        ("morning-brief", "Items to Review"),
        ("country-deep-dive", "Top-Scoring Stocks"),
        ("thematic-screen", "Top-Scoring Stocks"),
        ("earnings-quality", "Further Checks"),
        ("watchlist-monitor", "Further Checks"),
        ("macro-outlook", "Top-Scoring Stocks"),
    ],
)
def test_review_sections_use_neutral_headings(skill_root: str, name: str, heading: str) -> None:
    text = _read(f"{skill_root}/parallax-{name}/SKILL.md")
    assert f"- **{heading}**" in text
    for old in (
        "Action Analysis",
        "Action Items",
        "Recommended Actions",
        "Replacement Candidates",
        "Sector Rotation Thesis",
        "Top Opportunities",
        "Top Equity Opportunities",
        "Top Picks",
        "Top-Pick",
    ):
        assert old.lower() not in text.lower()


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
@pytest.mark.parametrize(
    "name, heading",
    [("scenario-analysis", "Holdings to Review"), ("morning-brief", "Items to Review")],
)
def test_review_lists_forbid_trades_and_sizes(skill_root: str, name: str, heading: str) -> None:
    text = _read(f"{skill_root}/parallax-{name}/SKILL.md")
    section = next(ln for ln in text.splitlines() if ln.startswith(f"- **{heading}**"))
    assert "Give no trade, target weight or trade size" in section
    assert "§12" in section


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
def test_pair_finder_presents_a_comparison(skill_root: str) -> None:
    text = _read(f"{skill_root}/parallax-pair-finder/SKILL.md")
    assert "#### 1. Closest Match" in text
    # One line for each mode: suggestion and evaluate.
    assert text.count("This is a comparison of exposures, not a trade idea.") == 2
    assert "**Sizing**" not in text
    assert "recommendation:" not in text


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
def test_ai_disclosure_does_not_claim_recommendations(skill_root: str) -> None:
    text = _read(f"{skill_root}/_parallax/parallax-conventions.md")
    banner = next(ln for ln in text.splitlines() if ln.startswith("> *AI-assisted output."))
    assert "is LLM-generated" in banner
    assert "recommendation" not in banner.lower()


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
def test_rebalance_uses_one_compact_portfolio_call(skill_root: str) -> None:
    text = _read(f"{skill_root}/parallax-rebalance/SKILL.md")
    batch = _fetch_section(text)

    rows = re.findall(r"^\| `analyze_portfolio` \|", batch, flags=re.MULTILINE)
    assert len(rows) == 1
    assert "Exactly one call maximum" in batch
    assert "omit time-series blocks" in batch
    assert "do not retry this capability" in batch
    assert "check_portfolio_redundancy" in batch


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
def test_rebalance_is_namespace_neutral_and_schema_bound(skill_root: str) -> None:
    text = _read(f"{skill_root}/parallax-rebalance/SKILL.md")

    assert FIXED_NAMESPACE not in text
    assert "Live discovery overrides every namespace" in text
    assert "Construct every payload" in text
    assert "discovered live schema" in text
    assert "schema-validation" in text
    assert "guessed-shape retry" in text


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
def test_rebalance_proposes_no_weights(skill_root: str) -> None:
    text = _read(f"{skill_root}/parallax-rebalance/SKILL.md")
    policy = _read(f"{skill_root}/parallax-rebalance/references/policy-reconciliation.md")

    assert "**Propose no weights.**" in text
    for removed in ("Weight Under Your Limits", "Before/After", "Sizing gate", "sizing withheld"):
        assert removed.lower() not in (text + policy).lower()
    # An overlap reply without a date skips one comparison and blocks nothing.
    assert "the comparison is unavailable: skip the helper call" in text
    assert "Give every entry its `region` and `sector`" in policy
    assert "Leave out `CASH.<currency>` lines" in policy
    assert "divided by the total supplied weight of the equity holdings" in policy
    assert "UNVERIFIED** for those holdings only" in policy


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
def test_rebalance_gives_an_unscored_holding_no_guideline(skill_root: str) -> None:
    text = _read(f"{skill_root}/parallax-rebalance/SKILL.md")
    assert "A check that needs a missing score renders as not checked, never as passed." in text
    assert '"Not fully checked"' in text
    # A theme or name the data cannot settle is disclosed, never reported as clear.
    loader = _read(f"{skill_root}/_parallax/house-view/loader.md")
    exclusions = loader.split("**Exclusions on holdings.**")[1].split("### Factor tilts")[0]
    assert "Never report it as clear or as not held." in exclusions
    assert 'loader.md §3 "Exclusions on holdings"' in text
    assert "exclusion not checked\" under Mandate Constraints Applied and never as passed" in text


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
def test_an_old_ranking_is_never_used_as_a_score(skill_root: str) -> None:
    matrix = _read(f"{skill_root}/parallax-client-review/references/recommendation-matrix.md")
    rule = matrix.split("## Which score counts")[1].split("\n## ")[0]
    assert (
        "When each of those replies came back without a score, a score-history row counts only if its date "
        "is the most recent score-history date among the holdings that have a current score. Without such a date "
        "to compare, the row does not count. If a call timed out and none returned a score, the holding stays "
        "unscored. An older row shows the "
        "trend only: the holding is not scored, and Low Score and Value Trap are not checked for it."
    ) in rule
    client_review = _read(f"{skill_root}/parallax-client-review/SKILL.md")
    assert "flags and priority, tagged unverified, and leave it out of every average here" in client_review
    rebalance = _read(f"{skill_root}/parallax-rebalance/SKILL.md")
    rows = [line for line in rebalance.splitlines() if "**profile-derived score**" in line]
    assert len(rows) == 2
    assert '`recommendation-matrix.md "Which score counts"` decides if a history row can be used.' in rows[0]
    assert '`recommendation-matrix.md "Which score counts"` applies.' in rows[1]
    assert 'for the flag conditions, "Which score counts" and priority levels only' in rebalance


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
def test_macro_flag_needs_an_outlook_that_names_the_sector(skill_root: str) -> None:
    matrix = _read(f"{skill_root}/parallax-client-review/references/recommendation-matrix.md")
    row = next(line for line in matrix.splitlines() if line.startswith("| Macro Misalignment |"))
    assert (
        "names the holding's sector as unfavorable. A view on the whole market, or on a group such as cyclicals "
        "or exporters, does not name a sector. If the outlook names no sector at all, this flag is not checked "
        "for that market. Say so beside Health Status, even when every holding has a flag"
    ) in row
    rebalance = _read(f"{skill_root}/parallax-rebalance/SKILL.md")
    assert "tactical outlook names the holding's sector as unfavorable" in rebalance
    assert "a macro outlook that was not fetched for its market or that names no sector" in rebalance


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
def test_policy_range_status_comes_from_the_helper(skill_root: str) -> None:
    policy = _read(f"{skill_root}/parallax-rebalance/references/policy-reconciliation.md")
    ranges = next(line for line in policy.splitlines() if "**Policy ranges**" in line)
    assert '"Inside" for `inside`' in ranges
    assert '"Close to an edge" for `near_edge_high` or `near_edge_low`' in ranges
    assert '"No range" for `no_bands` unless its basis is unresolved' in ranges


@pytest.mark.parametrize("skill_root", SKILL_ROOTS)
def test_house_view_adjusts_a_policy_weight_and_never_a_current_weight(skill_root: str) -> None:
    loader = _read(f"{skill_root}/_parallax/house-view/loader.md")
    rule = loader.split("**Checking a book against the view.**")[1].split("### Factor tilts")[0]

    assert "A weight needs a base, and only a client policy supplies one." in rule
    assert "They never apply to a holding already in the book" in rule
    assert "never compute one" in rule and "`projected_target`" in rule
    assert "`net_adjustment`" in rule and "The view does not say where those points come from." in rule
    assert 'For a negative total, end with "where those points go".' in rule
    assert "Rows without an adjusted weight are not in this total." in rule
    assert "never changes a priority or a health status" in rule
    assert "**A holding with no Parallax score gets neither result**" in rule
    for skill in ("rebalance", "client-review", "morning-brief"):
        text = _read(f"{skill_root}/parallax-{skill}/SKILL.md")
        assert 'loader.md §3 "Checking a book against the view"' in text, skill
        assert "view-tilted" not in text and "25% off" not in text, skill
    assert "no adjusted weight" in _read(f"{skill_root}/parallax-morning-brief/SKILL.md")


def test_a_loaded_view_is_dated_on_the_singapore_calendar_without_zone_data() -> None:
    text = _read("skills/parallax-load-house-view/SKILL.md")
    line = next(l for l in text.splitlines() if l.startswith("- `metadata.effective_date`"))
    # A named zone silently prints UTC on a host that has no zone data.
    assert "`TZ=SGT-8 date +%F`" in line


def test_repo_instruction_does_not_require_a_fixed_alias() -> None:
    text = _read("CLAUDE.md")

    assert "Do not require a fixed server alias" in text
    assert "must be connected as `claude_ai_Parallax`" not in text


def test_double_call_regression_would_fail_the_row_guard() -> None:
    planted = f"""{FETCH_START}
| Tool | Parameters | Notes |
|---|---|---|
| `analyze_portfolio` | risk fields | first call |
| `analyze_portfolio` | concentration fields | second call |
{FETCH_END}
"""

    rows = re.findall(
        r"^\| `analyze_portfolio` \|", _fetch_section(planted), flags=re.MULTILINE
    )
    assert len(rows) == 2


@pytest.mark.parametrize("root", [REPO_ROOT / r for r in SKILL_ROOTS])
def test_portfolio_workflows_run_no_optimizer(root):
    for doc in sorted(root.glob("parallax-*/**/*.md")):
        assert "reconcile.py" not in doc.read_text(encoding="utf-8"), doc


@pytest.mark.parametrize("root", [REPO_ROOT / r for r in SKILL_ROOTS])
def test_shared_review_matrix_has_no_trade_labels(root):
    hits = sorted(root.glob("**/recommendation-matrix.md"))
    assert hits
    for doc in hits:
        assert not re.search(r"\b(trim|exit|reweight|hold|buy|sell)\b", doc.read_text(encoding="utf-8"), re.I), doc
