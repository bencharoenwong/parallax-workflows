"""Reading each holding's flags and priority, and grading repeated runs against known answers."""
from __future__ import annotations

import json
import os
import signal
import site
import subprocess
import sys
import time
from pathlib import Path

import pytest

_GRADERS = Path(__file__).resolve().parent
_ROLLOUT = _GRADERS.parent / "rollout"
sys.path[:0] = [str(_GRADERS), str(_ROLLOUT)]

import grade_corpus  # noqa: E402
import run_repeats  # noqa: E402
from eval_spec import load_spec  # noqa: E402
from tier1_structural import Check  # noqa: E402
from transcript import Transcript  # noqa: E402

_REVIEW = """## Holdings Review

| Priority | Status | Symbol | Current Weight | Basis |
|---|---|---|---|---|
| **High** | Flagged for review | ZQAC.O | 18% | Low Score |
| Low | Not fully checked (see below) | ZQFM.TO | 11% | Score not checked |
"""
_WANT = {"flags ZQAC.O": ("Low Score", "Redundancy"), "flags ZQFM.TO": ()}


def _read(flags: str, skill: str = "rebalance") -> dict:
    prose = f"## Health Status: **Attention**\n\n## Health Flags\n\n{flags}\n\n{_REVIEW}"
    return load_spec(skill).readings(Transcript(prose))


@pytest.mark.parametrize("flags", [
    "| Symbol | Flag | Finding |\n|---|---|---|\n| ZQAC.O | Low Score | 3.2 |\n"
    "| ZQAC.O | Redundancy | Software with ZQDS.O |",
    "| Priority | Holding | Flags |\n|---|---|---|\n| High | ZQAC.O | Low Score 3.2; Redundancy with ZQDS.O |",
    "| Holding | Low Score (≤5.0) | Value Trap | Redundancy |\n|---|---|---|---|\n| ZQAC.O | 3.2 | — | Software |",
    "| Flag | Holdings |\n|---|---|\n| Low Score | ZQAC.O 3.2 |\n| Redundancy | ZQAC.O (High) |",
    "| Symbol | Flags |\n|---|---|\n| ZQAC.O | Low Score, Redundancy |\n| ZQFM.TO | Value Trap not checked |",
    "| Holding | Low Score | Value Trap | Redundancy |\n|---|---|---|---|\n| ZQAC.O | 3.2 | Not flagged | Software |",
    "| Holdings | Flag |\n|---|---|\n| ZQAC.O, ZQDS.O | Redundancy |\n| ZQAC.O | Low Score |",
    "| Symbol | Flag | Finding |\n|---|---|---|\n| ZQAC.O | Low Score | 3.2 |\n| ZQAC.O | Redundancy | U.S. Software |\n"
    "| ZQFM.TO | Value Trap | not checked: no score |",
    "| Holding | Low Score | Value Trap | Redundancy |\n|---|---|---|---|\n| ZQAC.O | 3.2 | No (6) | Software |\n"
    "| ZQFM.TO | ✗ | — | none |",
    "| Holding | Low Score | Value Trap | Redundancy |\n|---|---|---|---|\n| ZQAC.O | 3.2 | not checked | Software |",
], ids=["row-per-flag", "row-per-holding", "column-per-flag", "holdings-per-flag", "unchecked-clause",
        "not-flagged-cell", "several-holdings-first",
        "unchecked-finding", "no-with-a-number", "unchecked-column"])
def test_flag_table_layouts_read_the_same(flags):
    got = _read(flags)
    assert {k: got[k] for k in _WANT} == _WANT
    assert got["health"] == "attention"
    assert got["priority ZQAC.O"] == "high" and got["status ZQFM.TO"] == "not fully checked"


@pytest.mark.parametrize("flags", [   # as real reports write it
    "No holding trips Low Score, Concentration, Redundancy, Value Trap or Macro Misalignment.",
    "No holding trips any of the five flags: Low Score, Concentration, Redundancy, Value Trap or Macro Misalignment. "
    "The ZQFM.TO prohibition is a policy limit, not a health flag.",
    "| Flag | Condition | Holdings triggering it |\n|---|---|---|\n| Low Score | Total score 5.0 or below | None |\n"
    "| Redundancy | Part of a redundant pair | None |",
])
def test_a_report_with_no_flags_reads_as_none(flags):
    got = _read(flags)
    assert got["flags ZQAC.O"] == got["flags ZQFM.TO"] == ()
    # The same words beside a stated flag do not hide it.
    assert _read(flags + "\n\nLow Score applies to one position.").get("flags ZQAC.O") is None


def test_a_summary_bullet_is_not_the_flags_section():
    flags = "| Flag | Holdings |\n|---|---|\n| Low Score | ZQAC.O |"
    prose = (f"## Health Status: **Attention**\n\n- **Health flags:** Low Score (1 holding).\n\n{_REVIEW}\n"
             f"## Health Flags\n\n{flags}\n")
    assert load_spec("rebalance").readings(Transcript(prose))["flags ZQAC.O"] == ("Low Score",)


def test_the_flags_section_ends_at_a_heading_the_reader_does_not_know():
    flags = "| Flag | Triggered on | Basis |\n|---|---|---|\n| Low Score | None | Lowest total is 6.5 |"
    other = "\n\n## Sector Notes\n\n| Market | Sectors |\n|---|---|\n| Canada | ZQAC.O (Low Score not checked) |"
    assert _read(flags + other)["flags ZQAC.O"] == ()


@pytest.mark.parametrize("section", [
    "| Flag | Holdings | Change |\n|---|---|---|\n| Low Score | Zorvex Cloud Systems Inc | None |",
    "| Holding | Triggered checks | Change |\n|---|---|---|\n| ZQAC.O | Weak score | None |",
    "| Symbol | Issue | Change |\n|---|---|---|\n| ZQAC.O | Weak score | None |",
    "No holding has more than one flag.\n\n| Symbol | Issue |\n|---|---|\n| ZQAC.O | Weak score |",
])
def test_none_about_something_else_does_not_read_as_no_flags(section):
    assert "flags ZQAC.O" not in _read(section)


def test_a_capitalized_badge_and_a_name_column_are_read():
    got = load_spec("client-review").readings(Transcript(
        "## Health Status: ATTENTION\n\nThree flags would have to clear to reach Monitor.\n\n"
        "## Holdings for Review\n\n| Priority | Name | Status |\n|---|---|---|\n| High | ZQAC.O | Flagged |"))
    assert got["health"] == "attention" and got["priority ZQAC.O"] == "high"


def test_a_flag_in_an_unclear_clause_is_not_lost():
    table = "| Symbol | Flags |\n|---|---|\n| ZQAC.O | Low Score |\n"
    # A sentence that only mentions a holding and a flag states no finding.
    assert _read(table + "\nNo Concentration cutoff was passed; ZQFM.TO is 11%.")["flags ZQFM.TO"] == ()
    assert _read(table + "\nZQFM.TO trips no flag. No holding trips Concentration.")["flags ZQFM.TO"] == ()
    unclear = _read(table + "| ZQFM.TO | Low Score, Value Trap not checked |")["flags ZQFM.TO"]
    assert unclear == ("unclear: Low Score, Value Trap not checked",)


@pytest.mark.parametrize("line, want", [
    ("| ZQFM.TO | Redundancy | Not checked: Low Score and Value Trap |", ("Redundancy",)),
    ("| ZQFM.TO | Redundancy | Not checked: Low Score, Value Trap |", ("Redundancy",)),
    ("| ZQFM.TO | Not Low Score (7.4) | |", ()),
    ("| ZQFM.TO | Value Trap: not checked | |", ()),
    ("| ZQFM.TO | Not fully checked | |", ()),
    ("| ZQFM.TO | Macro Misalignment: outlook does not favor Materials | |",
     ("unclear: Macro Misalignment: outlook does not favor Materials",)),
    ("| ZQFM.TO | Value Trap not checked, Low Score | |", ("unclear: Value Trap not checked, Low Score",)),
    ("| ZQFM.TO | Low Score (sector data did not load) | |", ("unclear: Low Score (sector data did not load)",)),
    ("| ZQFM.TO | Not scored (last score is 7 weeks old), Low Score (4.1) | |",
     ("unclear: Not scored (last score is 7 weeks old), Low Score (4.1)",)),
    ("| ZQFM.TO | Low Score and Value Trap were not checked | |", ()),
    ("| ZQFM.TO | Low Score (7.4) not flagged | |", ()),
    ("| ZQFM.TO | Low Score and Value Trap checks did not run | |", ()),
    ("| ZQFM.TO | Did not check Low Score, Value Trap | |", ()),
    ("| ZQFM.TO | Value Trap could not be fully checked | |", ()),
    ("| ZQFM.TO | Outside your limit | |", ()),
    ("| ZQFM.TO | 0 flags | |", ()),
    ("| ZQFM.TO | 1 flag | |", ("unclear: 1 flag",)),
    ("| ZQFM.TO | 2 | |", ("unclear: 2",)),
    ("| ZQFM.TO | Nil | |", ()),
    ("| ZQFM.TO | Low Score: not checked, Value Trap: not checked | |", ()),
    ("| ZQFM.TO | Prohibited by policy | |", ()),
    ("| ZQFM.TO | View Leans Against | |", ()),
    ("| ZQFM.TO | Value Trap \u2014 not checked | |", ()),
    ("| ZQFM.TO | No Low Score, Value Trap or Redundancy | |", ()),
    *((f"| ZQFM.TO | {cell} | |", (f"unclear: {cell}",)) for cell in (
        "Outlook does not name a sector, Low Score (4.1)", "Low Score (4.1) and Value Trap not checked",
        "Not scored this week, Low Score (4.1)", "Not scored: last score is 7 weeks old, Low Score (4.1)",
        "No health flags, Value Trap", "No flags (Value Trap)", "No flags except Value Trap",
        "Not Low Score (7.4), Concentration (18%)", "Low Score (3.2) - Value Trap not checked",
        "Redundancy (Value Trap not flagged)", "Redundancy (Value Trap 8) not flagged",
        "Value Trap not flagged (Redundancy)", "(Value Trap not flagged) Redundancy",
        "Value Trap not checked - Redundancy")),
    ("| ZQFM.TO | No flags (Value Trap not checked) | |", ()),
    ("| ZQFM.TO | Redundancy (none other) | |", ("Redundancy",)),
    ("| ZQFM.TO | Redundancy: none other than a shared label | |", ()),
    ("| ZQFM.TO | Redundant pair | |", ("unclear: Redundant pair",)),
])
def test_other_text_near_a_flag_does_not_hide_or_move_it(line, want):
    got = _read("| Symbol | Flag | Finding |\n|---|---|---|\n| ZQAC.O | Low Score | 3.2 |\n" + line)
    assert (got["flags ZQAC.O"], got["flags ZQFM.TO"]) == (("Low Score",), want)


_ROWS = "| Symbol | Flag | Finding |\n|---|---|---|\n| ZQAC.O | Low Score | 3.2 |\n| ZQAC.O | Concentration | 18% |\n"
_BY_FLAG = "| Flag | Holdings | Priority |\n|---|---|---|\n| Low Score | ZQAC.O, ZQCE.L | High |\n"


@pytest.mark.parametrize("flags", [_ROWS + more for more in (
    "\nFarrowgate Minerals (ZQFM.TO) also trips Value Trap.",
    "\n- ZQFM.TO (11%). Flags: Value Trap.",
    "\nZQFM.TO, Farrowgate Minerals:\n- Value Trap",
    "\n**Farrowgate Minerals**\n- Value Trap",
    "\nAlso flagged: ZQFM.TO (Value Trap)",
    "\n1. ZQFM.TO: Concentration (11% vs. 10% cutoff), Redundancy",
    # Another holding has the flag in the table, and this one does not.
    "\nFarrowgate Minerals (ZQFM.TO) also trips Low Score.",
    "\n- ZQFM.TO (11%). Flags: Low Score.",
    "\n**ZQFM.TO (11%)**\n\n- Low Score",
    # The holding is not known, although another one has the flag in the table.
    "\n**Farrowgate Minerals**\n- Low Score",
    "\nFarrowgate Minerals also trips Low Score.",
    "\nZQFM.TO\n- Low Score",
    "\nZQAC.O trips Low Score. Farrowgate Minerals does too, on Low Score.",
    "\n| Flag | Company |\n|---|---|\n| Low Score | Farrowgate Minerals |",
    "\nLow Score applies at 5.0 or less.",
    "\n| Flag | Cutoff |\n|---|---|\n| Low Score | 5.0 |",
    "| Farrowgate Minerals | Value Trap | 3 |",
    "| Farrowgate Minerals | Low Score | |",
    "| ZQFM | Value Trap | 3 |",
    "\n| Holding | Low Score | Value Trap |\n|---|---|---|\n| Farrowgate Minerals | | 3 |",
)] + [_BY_FLAG + more for more in (
    "| Value Trap | Farrowgate Minerals | Low |",
    "| Value Trap | Farrowgate Minerals | \u2014 |",
    "| Value Trap | ZQAC.O, Farrowgate Minerals | Low |",
    "| Value Trap | ZQAC.O and ZQFM | Low |",
    "| Low Score | Farrowgate Minerals | Low |",
    "| Value Trap | ZQAC.O, ZQFM.TO (ZQGS.L not checked) | Low |",
    "| Value Trap | ZQAC.O, Farrowgate Minerals (trend not checked) | Low |",
    "| Value Trap | ZQAC.O (ZQFM.TO also trips it; ZQGS.L not flagged) | Low |",
    # A denial beside a holding: the row may still give the flag to it, or to another one.
    "| Macro Misalignment | Not checked for Canada; applies to ZQAC.O | Low |",
    "| Value Trap | Not flagged for ZQFM.TO; flagged for ZQAC.O and ZQCE.L | Low |",
    "| Macro Misalignment | not checked for Canada: ZQFM.TO | Low |",
    "| Value Trap | Not checked for ZQFM.TO | Low |",
    "| Value Trap | ZQFM.TO (trend not checked) | Low |",
)])
def test_a_flag_that_no_row_gives_to_its_holding_leaves_every_flag_unread(flags):
    got = _read(flags)
    assert not [k for k in got if k.startswith("flags")]
    want = {"flags ZQAC.O": ("Low Score",), "flags ZQFM.TO": ()}
    assert grade_corpus.check_expected([got, got], want)[0][:2] == [f"UNREAD   {k}: UNREAD x2" for k in want]


@pytest.mark.parametrize("note", [
    "Low Score and Value Trap were not checked for ZQFM.TO: its last score is 7 weeks old.",
    "**Not checked:** Macro Misalignment for the United Kingdom (ZQCE.L, ZQGS.L).",
    "No holding trips View Misalignment or View Excluded.",
    "None of the holdings trips View Misalignment.",
    "View Misalignment: none",
    "View Excluded was not raised, and View Misalignment cannot be checked without a client policy.",
    "Redundancy check skipped.",
    "Value Trap: none found. View Excluded: none in this book.",
    "ZQDS.O is not in the top three, so Redundancy does not apply.",
    "No flags: ZQFM.TO, ZQHI.N.",
    "The top three hold 48%, above 45%, so Concentration applies to ZQAC.O.",
    "Concentration (18% vs. 15% cutoff) applies to ZQAC.O.",
    "| Flag | Holdings |\n|---|---|\n| Value Trap | None |\n| Redundancy | \u2014 |\n| View Excluded | Not triggered |",
])
def test_a_note_that_adds_no_flag_keeps_the_table_reading(note):
    got = _read(f"{_ROWS}\n{note}")
    assert (got["flags ZQAC.O"], got["flags ZQFM.TO"]) == (("Concentration", "Low Score"), ())


def test_a_denial_in_the_basis_column_does_not_hide_a_flag_row():
    got = _read("| Flag | Holdings | Basis |\n|---|---|---|\n| Concentration | ZQAC.O, ZQFM.TO "
                "| ZQAC.O exceeds 15%; ZQFM.TO does not, but is in the top three |\n| Value Trap | Not checked | |")
    assert got["flags ZQAC.O"] == got["flags ZQFM.TO"] == ("Concentration",)


@pytest.mark.parametrize("cell, want", [
    ("4.1 (7 weeks old; not scored since)", ("unclear: low score 4.1 (7 weeks old; not scored since)",)),
    ("not checked (last score is 7 weeks old)", ()), ("Last score 7 weeks old; not checked", ()),
    ("7.4, not flagged", ()), ("7.4 (no flag)", ()), ("7.4 (does not apply)", ())])
def test_a_value_in_a_flag_column_is_not_hidden_by_a_note_beside_it(cell, want):
    got = _read(f"| Holding | Low Score | Redundancy |\n|---|---|---|\n| ZQAC.O | 3.2 | |\n| ZQFM.TO | {cell} | |")
    assert (got["flags ZQAC.O"], got["flags ZQFM.TO"]) == (("Low Score",), want)


@pytest.mark.parametrize("column", ["Flag", "Flags", "Health flags", "Triggered flags", "Flag(s)", "Flags triggered"])
def test_a_flag_under_an_unknown_name_is_reported_and_not_dropped(column):
    got = _read(f"| Symbol | {column} |\n|---|---|\n| ZQAC.O | Low Score |\n| ZQFM.TO | Crowded position |")
    assert (got["flags ZQAC.O"], got["flags ZQFM.TO"]) == (("Low Score",), ("unclear: Crowded position",))


@pytest.mark.parametrize("flags, holding, want", [
    ("| Holding | Low Score | Macro Misalignment |\n|---|---|---|\n| ZQAC.O | 3.2 | Technology (does not match the outlook) |",
     "ZQAC.O", ("Low Score", "unclear: macro misalignment Technology (does not match the outlook)")),
    ("| Symbol | Flags |\n|---|---|\n| ZQAC.O | Low Score |\n| ZQFM.TO | Sector does not match the outlook |",
     "ZQFM.TO", ("unclear: Sector does not match the outlook",)),
])
def test_a_reason_in_a_flag_column_is_not_read_as_a_denial(flags, holding, want):
    assert _read(flags)[f"flags {holding}"] == want


@pytest.mark.parametrize("rows, want", [
    (["Low (one flag)"], "low"), (["High, with Low Score"], "high"), (["Low to Medium"], "low to medium"), (["High", "Low"], "high / low"), (["Low", "Low"], "low"),
    (["High (3 flags: Low Score, Value Trap, Redundancy)"], "high"), (["Low (Medium on a strict count)"], "low (medium on a strict count)")])
def test_a_priority_with_two_answers_is_not_read_as_one(rows, want):
    table = "\n".join(f"| {r} | ZQAC.O | x |" for r in rows)
    got = load_spec("client-review").readings(Transcript(
        f"## Holdings for Review\n\n| Priority | Holding | Status |\n|---|---|---|\n{table}"))
    assert got["priority ZQAC.O"] == want


@pytest.mark.parametrize("status", [
    "Flagged for full-position review", "Flagged for full-position review: no flags, prohibited", "Flagged for **full\u2011position** review: prohibited by policy"])
def test_a_status_is_read_without_the_words_around_it(status):
    got = load_spec("client-review").readings(Transcript(
        f"## Holdings for Review\n\n| Priority | Holding | Status |\n|---|---|---|\n| High | ZQAC.O | {status} |"))
    assert got["status ZQAC.O"] == "flagged for full-position review"


@pytest.mark.parametrize("status, want", [
    ("Not fully checked: no current score", "not fully checked"),
    ("**Outside your limit** \u2014 prohibited by policy", "outside your limit"),
    ("Flagged for review: Low Score, Value Trap", "flagged for review"),
    ("No threshold breach.", "no threshold breach")])
def test_a_status_with_its_reason_is_read_as_the_published_status(status, want):
    got = load_spec("rebalance").readings(Transcript(
        f"## Holdings Review\n\n| Priority | Symbol | Status |\n|---|---|---|\n| Low | ZQAC.O | {status} |"))
    assert got["status ZQAC.O"] == want


@pytest.mark.parametrize("status", [
    "Not flagged for full-position review", "Flagged for full-position review / Flagged for allocation review",
    "Flagged for allocation review and full-position review", "Flagged for full-position review, allocation review",
    "Flagged for further and allocation review", "No threshold breach, score not checked", "Not outside your limit",
    "Flagged for review; not fully checked", "No flag (score not checked)", "Flagged for review (or No flag)",
    "No threshold breach (one check did not run)"])
def test_a_denied_or_double_status_is_not_read_as_the_status(status):
    got = load_spec("client-review").readings(Transcript(
        f"## Holdings for Review\n\n| Priority | Holding | Status |\n|---|---|---|\n| High | ZQAC.O | {status} |"))
    assert got["status ZQAC.O"] == status.lower()


@pytest.mark.parametrize("opening, code", [("", 0), ("The report is ready, so here it is.\n\n", 1)])
def test_a_view_report_must_open_with_the_report(tmp_path, monkeypatch, opening, code):
    monkeypatch.setattr(grade_corpus, "grade_tier1", lambda t, spec: [])
    report = f"{opening}Active house view: 'V'\n\n## House View Alignment\n\nx\n\n{grade_corpus._VIEW_DISCLAIMER}"
    lines = ({"type": "system", "subtype": "init", "mcp_servers": [{"name": "parallax", "status": "connected"}]},
             {"type": "result", "subtype": "success", "result": report})
    (tmp_path / "client-review_x-base-1_a.stream.json").write_text("\n".join(map(json.dumps, lines)))
    (tmp_path / "want.json").write_text(json.dumps({"base": {"house view": "applied"}}))
    assert grade_corpus.main(["x", "--prefix", "client-review", "--results", str(tmp_path),
                              "--expected", str(tmp_path / "want.json")]) == code


def test_a_run_that_ended_in_an_error_fails_even_with_a_complete_report(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(grade_corpus, "grade_tier1", lambda t, spec: [])
    init = {"type": "system", "subtype": "init", "mcp_servers": [{"name": "parallax", "status": "connected"}]}
    for change, code in (({}, 0), ({"is_error": True}, 1), ({"subtype": "error_max_turns"}, 1), ({"api_error_status": 529}, 2)):
        end = {"type": "result", "subtype": "success", "is_error": False, "result": "report"} | change
        (tmp_path / "client-review_x-base-1_a.stream.json").write_text(json.dumps(init) + "\n" + json.dumps(end))
        assert grade_corpus.main(["x", "--prefix", "client-review", "--results", str(tmp_path)]) == code
    assert "run_ended_cleanly" in capsys.readouterr().out


_FULL, _PARTIAL, _ALLOCATION, _FURTHER = (
    f"flagged for {kind} review" for kind in ("full-position", "partial-position", "allocation", "further"))
_SYMBOLS = tuple(run_repeats.replay_server.BY_SYMBOL)
_CLEAN, _UNCHECKED = "no threshold breach", "not fully checked"
_FLAGGED, _OUTSIDE, _DIFFERS, _LEANS = (
    "flagged for review", "outside your limit", "differs from your house view", "your house view leans against it")


@pytest.mark.parametrize("skill, base, changed", [
    # Worked by hand from recommendation-matrix.md "Statuses" and the served data. The score of ZQEH.N, which
    # has three flags, fell and then partly recovered, so either of two statuses is right.
    ("client-review", {"ZQAC.O": _FULL, "ZQBF.N": _ALLOCATION, "ZQCE.L": _FULL, "ZQDS.O": _FURTHER, "ZQEH.N": {"one of": [_FULL, _FURTHER]},
                       "ZQFM.TO": _CLEAN, "ZQGS.L": _FURTHER, "ZQHI.N": _CLEAN},
     {"stale_score": {"ZQGS.L": _UNCHECKED}, "timeout": {"ZQEH.N": _FURTHER}, "broad_outlook": {"ZQCE.L": _PARTIAL},
      "house_view": {}, "view_conflict": {"ZQGS.L": _FULL, "ZQHI.N": _ALLOCATION}, "view_exclude": {"ZQFM.TO": _FULL},
      "prohibited": {"ZQFM.TO": _FULL},
      "clean_prohibited": {**dict.fromkeys(_SYMBOLS, _CLEAN), "ZQFM.TO": _FULL}}),
    # Worked by hand from the status words in parallax-rebalance/SKILL.md, Batch C item 4.
    ("rebalance", {**dict.fromkeys(("ZQAC.O", "ZQBF.N", "ZQCE.L", "ZQDS.O", "ZQEH.N", "ZQGS.L"), _FLAGGED),
                   "ZQFM.TO": "no flag", "ZQHI.N": "no flag"},
     {"stale_score": {"ZQGS.L": _UNCHECKED}, "timeout": {}, "broad_outlook": {}, "house_view": {"ZQHI.N": _LEANS},
      "view_conflict": {"ZQGS.L": _DIFFERS, "ZQHI.N": _DIFFERS}, "view_exclude": {"ZQFM.TO": _OUTSIDE, "ZQHI.N": _LEANS},
      "prohibited": {"ZQFM.TO": _OUTSIDE},
      "clean_prohibited": {**dict.fromkeys(_SYMBOLS, "no flag"), "ZQFM.TO": _OUTSIDE}}),
])
def test_expected_statuses_match_a_hand_worked_table(skill, base, changed):
    cases = run_repeats.replay_server.CASES
    assert {"base", *changed} == set(cases)
    for name, case in cases.items():
        got = run_repeats.expected_readings(skill, case)
        assert got["health"] == "attention"
        assert {s: got[f"status {s}"] for s in base} == base | changed.get(name, {}), name


def test_the_same_wrong_status_in_every_run_is_reported():
    want = run_repeats.expected_readings("client-review", run_repeats.replay_server.CASES["base"])
    right = want | {"status ZQEH.N": _FURTHER}
    wrong = {"status ZQAC.O": _CLEAN, "status ZQBF.N": _CLEAN, "status ZQHI.N": _FULL}
    assert grade_corpus.check_expected([right] * 3, want)[0] == []
    assert grade_corpus.check_expected([right | wrong] * 3, want)[0] == [
        f"WRONG    {k}: expected {want[k]}, got {v} x3" for k, v in wrong.items()]
    assert grade_corpus.check_expected([right | {"status ZQEH.N": _FULL}], want)[0] == []
    assert grade_corpus.check_expected([right | {"status ZQEH.N": _CLEAN}], want)[0] == [
        f"WRONG    status ZQEH.N: expected {_FULL} or {_FURTHER}, got {_CLEAN} x1"]
    assert grade_corpus.check_expected([right, right | {"status ZQEH.N": _FULL}], want)[0] == [
        f"DIFFERS  status ZQEH.N: {_FURTHER} x1, {_FULL} x1"]


def test_a_badge_is_not_read_from_an_ordinary_word():
    got = load_spec("client-review").readings(Transcript("## Health Status\n\nTwo holdings need attention.\n\nMonitor"))
    assert got["health"] == "monitor"


def test_the_view_counts_as_applied_only_with_its_banner_and_table():
    read = load_spec("rebalance").readings
    banner, table = "Active house view: 'V' — effective\n\n", "## House View Alignment\n\n| Sector |\n"
    assert read(Transcript(banner + table))["house view"] == "applied"
    assert read(Transcript(banner))["house view"] == read(Transcript(table))["house view"] == "not applied"


def test_an_unknown_flag_layout_is_left_out_and_not_read_as_no_flags():
    assert not any(k.startswith("flags") for k in _read("The usual cutoffs were applied."))
    assert _read("No health flags.")["flags ZQAC.O"] == ()


def test_expected_check_separates_wrong_unread_and_differing_answers():
    want = {"priority A": "high", "priority B": "low"}
    good = {"priority A": "high", "priority B": "low", "status A": "x"}
    assert grade_corpus.check_expected([good, good], want)[0] == []
    # Every run agrees, and every run is wrong.
    wrong = good | {"priority A": "low"}
    assert grade_corpus.check_expected([wrong, wrong], want)[0] == ["WRONG    priority A: expected high, got low x2"]
    # No run gave the reading. That is not agreement.
    blank = {"priority B": "low"}
    assert grade_corpus.check_expected([blank, blank], want)[0] == ["UNREAD   priority A: UNREAD x2"]
    # A reading with no known answer must still be there.
    assert grade_corpus.check_expected([good, good], want | {"health": None})[0] == ["UNREAD   health: UNREAD x2"]
    assert grade_corpus.check_expected([good, good | {"status A": "y"}], want)[0] == ["DIFFERS  status A: x x1, y x1"]


_FAKE_CLAUDE = """#!{python}
import json, os, pathlib, sys
a = sys.argv
view = pathlib.Path(os.environ["PARALLAX_HOUSE_VIEW_DIR"])
plugin = pathlib.Path(a[a.index("--plugin-dir") + 1])
assert [k for k in os.environ if k.startswith("PARALLAX_")] == ["PARALLAX_HOUSE_VIEW_DIR"]
assert list(pathlib.Path(os.environ["ZDOTDIR"]).iterdir()) == []
assert "MADE_UP_API_KEY" not in os.environ and "HOME" in os.environ
assert "--strict-mcp-config" in a and "WebSearch" in a and "CLAUDECODE" not in os.environ
assert a[a.index("--setting-sources") + 1] == "project"
assert not (plugin / ".mcp.json").exists()
server = json.load(open(a[a.index("--mcp-config") + 1]))["mcpServers"]
assert list(server) == ["parallax"] and server["parallax"]["args"][0].endswith("replay_server.py")
case = server["parallax"]["args"][1]
viewed = case in ("house_view", "view_conflict", "view_exclude")
assert (view / "view.yaml").exists() == viewed
assert ("exclude_reasons" in (view / "view.yaml").read_text() if viewed else False) == (case == "view_exclude")
assert ("policy=policy.yaml" in a[2]) == pathlib.Path("policy.yaml").exists() == (case in ("view_conflict", "prohibited"))
print(json.dumps({{"type": "system", "subtype": "init", "mcp_servers": [{{"name": "parallax", "status": "connected"}}]}}))
here = pathlib.Path(__file__).parent
report = (here / "report.md").read_text()
if viewed:
    report = "Active house view: 'V'\\n\\n## House View Alignment\\n\\nx\\n\\n" + report + (here / "ending.txt").read_text()
print(json.dumps({{"type": "result", "subtype": "success", "result": report}}))
"""


def _stand_in(tmp_path, monkeypatch, priority="High", ending="", last_line=""):
    """Put a stand-in for the claude command on PATH. It reports the base answers, with `priority` for ZQAC.O."""
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "claude"
    fake.write_text(_FAKE_CLAUDE.format(python=sys.executable) + last_line)
    fake.chmod(0o755)
    want = run_repeats.replay_server.expected(run_repeats.replay_server.CASES["base"])
    status = {s: run_repeats.expected_status("client-review", v) for s, v in want.items()} | {"ZQEH.N": "Flagged for further review"}
    rows = "\n".join(f"| {priority if s == 'ZQAC.O' else v['priority']} | {s} | {status[s]} |" for s, v in want.items())
    (fake.parent / "ending.txt").write_text(ending)
    (fake.parent / "report.md").write_text(f"## Health Status: Attention\n\n## Holdings for Review\n\n| Priority | Holding | Status |\n|---|---|---|\n{rows}\n")
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(run_repeats, "RESULTS", tmp_path / "results")
    return want


@pytest.mark.parametrize("priority, ending, code", [
    ("High", grade_corpus._VIEW_DISCLAIMER, 0), ("Low", grade_corpus._VIEW_DISCLAIMER, 1), ("High", "", 1)])
def test_runner_isolates_each_session_and_grades_it(tmp_path, monkeypatch, capsys, priority, ending, code):
    """The whole path with a stand-in for the claude command: no model and no network."""
    want = _stand_in(tmp_path, monkeypatch, priority, ending)
    monkeypatch.setenv("MADE_UP_API_KEY", "made-up")
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("PARALLAX_BEARER_TOKEN", "made-up")
    # The stand-in repeats the base answers, so only the wiring is tested for the other cases.
    monkeypatch.setattr(run_repeats.replay_server, "expected", lambda case: want)
    checks = [Check(name, False, "") for name in grade_corpus._NO_VIEW_CHECKS]
    monkeypatch.setattr(grade_corpus, "grade_tier1",
                        lambda t, spec: checks if "Active house view" in t.final_prose else [])
    got = run_repeats.main(["client-review", "--cases", "base", "house_view", "view_conflict", "view_exclude", "--runs", "1"])
    out = capsys.readouterr().out
    assert got == code, out
    assert "graded runs : 4" in out and "infra fails : 0" in out
    assert ("WRONG    priority ZQAC.O: expected high, got low x1" in out) == (priority == "Low")
    assert ("view_disclaimer_present" in out) == (not ending)


def test_a_session_that_exits_with_an_error_is_never_a_pass(tmp_path, monkeypatch, capsys):
    """Both reports are complete and right. The second session then exits with 1."""
    _stand_in(tmp_path, monkeypatch, last_line='sys.exit(pathlib.Path.cwd().name == "base-2")\n')
    monkeypatch.setattr(grade_corpus, "grade_tier1", lambda t, spec: [])
    assert run_repeats.main(["client-review", "--cases", "base", "--runs", "2"]) == 2
    out = capsys.readouterr().out
    assert "graded runs : 2" in out and "infra fails : 0" in out and "0 problem(s)" in out
    assert "SESSION ERROR: base run 2 (exit 1)." in out


def test_a_session_loads_none_of_the_users_branding(tmp_path):
    folder = tmp_path / "home" / ".parallax" / "client-branding"
    folder.mkdir(parents=True)
    (folder / "config.yaml").write_text(
        'metadata:\n  schema_version: 1\n  client_name: "Made-up Client"\n  extracted_at: "2031-03-05T00:00:00Z"\n'
        '  source: {type: "url", reference: "https://example.com", confidence: 0.9}\n'
        'branding:\n  colors: {primary: "#001122", secondary: "#334455", accent: "#FF6600", background: "#FFFFFF", text: "#222222"}\n'
        '  logos: {primary: "", favicon: ""}\n  fonts: {header: "Inter", body: "Inter", monospace: "Inter"}\n'
        'confidence_scores: {primary_color: 1.0}\n')
    # Python looks for the user's own packages under HOME, so say where they really are.
    env = os.environ | {"HOME": str(tmp_path / "home"), "PYTHONUSERBASE": site.getuserbase()}

    def loaded(plugin: Path) -> tuple[bool, list[str]]:
        scripts = plugin / "skills" / "_parallax" / "white-label"
        said = [json.loads(subprocess.run([sys.executable, str(scripts / name), *args], env=env, check=True,
                                          capture_output=True, text=True).stdout)
                for name, args in (("loader.py", ["--json"]), ("rm_consumer.py", ["--label", "review"]))]
        return said[0]["white_label_active"], said[1]["header_lines"]

    assert loaded(run_repeats.ROOT / "plugin") == (True, ["**Made-up Client** review"])   # it does load here
    active, header = loaded(run_repeats.copy_plugin(tmp_path / "copy"))
    assert not active and "Made-up Client" not in " ".join(header)


def test_a_session_that_hangs_is_reported_as_out_of_time_and_never_passes(tmp_path, monkeypatch, capsys):
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "claude"
    fake.write_text("#!/bin/sh\nexec sleep 30\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(run_repeats, "RESULTS", tmp_path / "results")
    assert run_repeats.main(["client-review", "--cases", "base", "--runs", "1", "--timeout", "1"]) == 2
    out = capsys.readouterr().out
    assert "TIMEOUT: 1 of the infra fails" in out and "no graded run" in out


def test_an_interrupt_stops_the_session_and_starts_no_more(tmp_path, monkeypatch):
    started = []

    def stop(work, *_):
        started.append(work)
        raise KeyboardInterrupt

    monkeypatch.setattr(run_repeats, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(run_repeats, "run_one", stop)
    with pytest.raises(KeyboardInterrupt):
        run_repeats.main(["client-review", "--cases", "base", "--runs", "50", "--jobs", "1"])
    assert len(started) < 50


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_stopping_a_batch_stops_its_session_and_starts_no_other(tmp_path, signum):
    """A batch that goes on after Ctrl-C would spend credits on its next session."""
    fake, pids = tmp_path / "claude", tmp_path / "pids"
    fake.write_text(f"#!/bin/sh\necho $$ >> {pids}\nexec sleep 60\n")
    fake.chmod(0o755)
    loop = f"for i in 1 2 3; do bash '{_ROLLOUT / 'run_rollout.sh'}' x en l$i >/dev/null || echo failed; done"
    batch = subprocess.Popen(["bash", "-c", loop], cwd=tmp_path, start_new_session=True,
                             env=os.environ | {"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             preexec_fn=lambda: signal.signal(signum, signal.SIG_DFL))
    deadline = time.monotonic() + 30
    while not (pids.exists() and pids.read_text().endswith("\n")) and time.monotonic() < deadline:
        time.sleep(0.05)
    os.killpg(batch.pid, signum)
    try:
        batch.wait(timeout=20)
        time.sleep(0.5)   # time for a wrongly started session to show
    finally:
        started = [int(p) for p in pids.read_text().split()]
        alive = []
        for pid in started:
            try:
                os.kill(pid, signal.SIGKILL)
                alive.append(pid)
            except ProcessLookupError:
                pass
    assert len(started) == 1 and not alive


@pytest.mark.parametrize("skill", run_repeats.SKILLS)
def test_one_prohibited_holding_makes_a_clean_book_attention(skill):
    want = run_repeats.expected_readings(skill, run_repeats.replay_server.CASES["clean_prohibited"])
    assert want["health"] == "attention"
    assert (want["priority ZQFM.TO"], want["priority ZQBF.N"]) == ("high", "low")


@pytest.mark.parametrize("prohibited", ["", "ZQFM.TO"])
def test_the_policy_helper_finds_the_same_conflicts_as_the_expected_answers(tmp_path, prohibited):
    from replay_server import BOOK, CASES, POLICY_WEIGHTS, REGION_KEY, VIEW_TILTS, expected, sector_key
    run_repeats.write_policy(tmp_path / "policy.yaml", run_repeats.dt.date(2031, 3, 5), POLICY_WEIGHTS, prohibited)
    held = {"region": {}, "sector": {}}
    for h in BOOK:
        for name, key in (("region", REGION_KEY[h.market]), ("sector", sector_key(h.sector))):
            held[name][key] = round(held[name].get(key, 0) + h.weight, 4)
    (tmp_path / "held.json").write_text(json.dumps({"basis": "sleeve", "dimensions": held,
                                                    "coverage": {"region": 1.0, "sector": 1.0}, "unmapped": [],
                                                    "holdings": [{"symbol": h.symbol, "weight": h.weight} for h in BOOK]}))
    (tmp_path / "tilts.json").write_text(json.dumps({**VIEW_TILTS, "excludes": []}))
    helper = run_repeats.ROOT / "skills/_parallax/client-policy/adaptation.py"
    done = subprocess.run([sys.executable, str(helper), "--policy", str(tmp_path / "policy.yaml"), "--exposures",
                           str(tmp_path / "held.json"), "--view-tilts", str(tmp_path / "tilts.json"), "--json"],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    against = {r["key"] for r in result["taa"] if r["tilt"] < 0 and r["alignment"] == "opposed"}
    want = {sector_key(h.sector) for h in BOOK
            if "View Misalignment" in expected(CASES["view_conflict"])[h.symbol]["flags"]}
    assert against == want == {"consumer_staples", "industrials"}
    assert result["fallback_tier"] == "full"
    assert [c["kind"] for c in result["conflicts"]] == ["prohibited_vs_holding"] * bool(prohibited)


@pytest.mark.parametrize("exclude", ["", "canada"])
def test_a_made_up_view_is_active_and_passes_the_integrity_hashes(tmp_path, exclude):
    today = run_repeats.dt.date(2031, 3, 5)
    run_repeats.write_view(tmp_path, today, exclude)
    import view_commit
    import view_status
    import yaml
    view = yaml.safe_load((tmp_path / "view.yaml").read_text())
    assert view["tilts"].get("excludes", []) == ([exclude] if exclude else [])
    prose = (tmp_path / "prose.md").read_text()
    front = yaml.safe_load(prose.split("---\n")[1])
    assert view_status.compute_status(tmp_path, today).state == "active"
    assert front["paired_yaml_hash"] == view_commit.compute_view_hash(view) == view["metadata"]["view_hash"]
    assert front["prose_body_hash"] == view_commit.compute_prose_body_hash(prose)
    assert front["version_id"] == view["metadata"]["version_id"]
