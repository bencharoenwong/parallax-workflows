"""Reading each holding's flags and priority, and grading repeated runs against known answers."""
from __future__ import annotations

import json
import os
import signal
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
    "| Flag | Holdings |\n|---|---|\n| Low Score | ZQAC.O |\n| Redundancy | ZQAC.O |\n"
    "| Macro Misalignment | not checked for Canada: ZQFM.TO |",
    "| Symbol | Flag | Finding |\n|---|---|---|\n| ZQAC.O | Low Score | 3.2 |\n| ZQAC.O | Redundancy | U.S. Software |\n"
    "| ZQFM.TO | Value Trap | not checked: no score |",
    "| Holding | Low Score | Value Trap | Redundancy |\n|---|---|---|---|\n| ZQAC.O | 3.2 | No (6) | Software |\n"
    "| ZQFM.TO | ✗ | — | none |",
    "| Holding | Low Score | Value Trap | Redundancy |\n|---|---|---|---|\n| ZQAC.O | 3.2 | not checked | Software |",
    "- Low Score: ZQAC.O\n- Redundancy: ZQAC.O and ZQDS.O\n- ZQFM.TO: no Low Score or Value Trap",
    "**ZQAC.O**\n- Low Score\n- Redundancy\n\n**ZQFM.TO**\n- Value Trap could not be checked",
], ids=["row-per-flag", "row-per-holding", "column-per-flag", "holdings-per-flag", "unchecked-clause",
        "not-flagged-cell", "several-holdings-first", "unchecked-holdings",
        "unchecked-finding", "no-with-a-number", "unchecked-column", "flag-then-holdings", "holding-headings"])
def test_flag_table_layouts_read_the_same(flags):
    got = _read(flags)
    assert {k: got[k] for k in _WANT} == _WANT
    assert got["health"] == "attention"
    assert got["priority ZQAC.O"] == "high" and got["status ZQFM.TO"] == "not fully checked"


def test_a_capitalized_badge_and_a_name_column_are_read():
    got = load_spec("client-review").readings(Transcript(
        "## Health Status: ATTENTION\n\nThree flags would have to clear to reach Monitor.\n\n"
        "## Holdings for Review\n\n| Priority | Name | Status |\n|---|---|---|\n| High | ZQAC.O | Flagged |"))
    assert got["health"] == "attention" and got["priority ZQAC.O"] == "high"


def test_a_flag_outside_the_table_or_in_an_unclear_clause_is_not_lost():
    table = "| Symbol | Flags |\n|---|---|\n| ZQAC.O | Low Score |\n"
    assert _read(table + "\n- ZQFM.TO: Value Trap")["flags ZQFM.TO"] == ("Value Trap",)
    # A sentence that only mentions a holding and a flag states no finding.
    assert _read(table + "\nNo Concentration cutoff was passed; ZQFM.TO is 11%.")["flags ZQFM.TO"] == ()
    assert _read(table + "\nZQFM.TO trips no flag. No holding trips Concentration.")["flags ZQFM.TO"] == ()
    unclear = _read(table + "| ZQFM.TO | Low Score, Value Trap not checked |")["flags ZQFM.TO"]
    assert unclear == ("unclear: Low Score, Value Trap not checked",)


@pytest.mark.parametrize("line, want", [
    ("| ZQFM.TO | Redundancy | Not checked: Low Score and Value Trap |", ("Redundancy",)),
    ("| ZQFM.TO | Redundancy | Not checked: Low Score, Value Trap |", ("Redundancy",)),
    ("| ZQFM.TO | Not Low Score (7.4) | |", ()),
    ("\n- ZQFM.TO: Concentration (16% vs. 15% cutoff), Redundancy", ("Concentration", "Redundancy")),
    ("\n**ZQFM.TO (11%)**\n- Redundancy", ("Redundancy",)),
    ("\n1. ZQFM.TO: Redundancy", ("Redundancy",)),
    ("\n> ZQFM.TO: Redundancy", ("Redundancy",)),
    ("\n- Farrowgate Minerals (ZQFM.TO): Redundancy", ("Redundancy",)),
    ("\n- Farrowgate (ZQFM.TO) - Redundancy", ("Redundancy",)),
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
    ("| ZQFM.TO | Nil | |", ()),
    ("| ZQFM.TO | Low Score: not checked, Value Trap: not checked | |", ()),
    ("| ZQFM.TO | Prohibited by policy | |", ()),
    ("| ZQFM.TO | View Leans Against | |", ()),
    ("| ZQFM.TO | Value Trap \u2014 not checked | |", ()),
    ("| ZQFM.TO | No Low Score, Value Trap or Redundancy | |", ()),
    *((f"| ZQFM.TO | {cell} | |", (f"unclear: {cell}",)) for cell in (
        "Outlook does not name a sector, Low Score (4.1)", "Low Score (4.1) and Value Trap not checked",
        "Not scored this week, Low Score (4.1)", "Not scored: last score is 7 weeks old, Low Score (4.1)",
        "Not Low Score (7.4), Concentration (18%)", "Low Score (3.2) - Value Trap not checked")),
    ("\n- Farrowgate Minerals (ZQFM.TO, 11%): Redundancy", ("Redundancy",)),
    ("| ZQFM.TO | Redundant pair | |", ("unclear: Redundant pair",)),
    ("\n**ZQAC.O**\n- Low Score\n\n**Farrowgate (ZQFM.TO)**\n- Concentration", ("Concentration",)),
])
def test_other_text_near_a_flag_does_not_hide_or_move_it(line, want):
    got = _read("| Symbol | Flag | Finding |\n|---|---|---|\n| ZQAC.O | Low Score | 3.2 |\n" + line)
    assert (got["flags ZQAC.O"], got["flags ZQFM.TO"]) == (("Low Score",), want)


@pytest.mark.parametrize("rows, want", [
    (["Low (one flag)"], "low"), (["High, with Low Score"], "high"), (["Low to Medium"], "low to medium"), (["High", "Low"], "high / low"), (["Low", "Low"], "low")])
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


@pytest.mark.parametrize("status", [
    "Not flagged for full-position review", "Flagged for full-position review / Flagged for allocation review"])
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


def test_expected_statuses_show_whether_the_view_flag_was_raised():
    cases = run_repeats.replay_server.CASES
    conflict = run_repeats.expected_readings("client-review", cases["view_conflict"])
    assert conflict["health"] == "attention"
    assert conflict["status ZQHI.N"] == "flagged for allocation review" and conflict["status ZQGS.L"] is None
    for case in ("view_exclude", "prohibited"):
        got = run_repeats.expected_readings("client-review", cases[case])
        assert (got["priority ZQFM.TO"], got["status ZQFM.TO"]) == ("high", "flagged for full-position review")
    assert run_repeats.expected_readings("rebalance", cases["view_exclude"])["status ZQFM.TO"] is None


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
assert "client-branding" not in [l for l in (plugin / "skills/_parallax/white-label/loader.py").read_text()
                                 .splitlines() if l.startswith("_CONFIG_PATH")][0]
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


@pytest.mark.parametrize("priority, ending, code", [
    ("High", grade_corpus._VIEW_DISCLAIMER, 0), ("Low", grade_corpus._VIEW_DISCLAIMER, 1), ("High", "", 1)])
def test_runner_isolates_each_session_and_grades_it(tmp_path, monkeypatch, capsys, priority, ending, code):
    """The whole path with a stand-in for the claude command: no model and no network."""
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "claude"
    fake.write_text(_FAKE_CLAUDE.format(python=sys.executable))
    fake.chmod(0o755)
    want = run_repeats.replay_server.expected(run_repeats.replay_server.CASES["base"])
    rows = "\n".join(f"| {priority if s == 'ZQAC.O' else v['priority']} | {s} | x |" for s, v in want.items())
    (fake.parent / "ending.txt").write_text(ending)
    (fake.parent / "report.md").write_text(f"## Health Status: Attention\n\n## Holdings for Review\n\n| Priority | Holding | Status |\n|---|---|---|\n{rows}\n")
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("MADE_UP_API_KEY", "made-up")
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("PARALLAX_BEARER_TOKEN", "made-up")
    monkeypatch.setattr(run_repeats, "RESULTS", tmp_path / "results")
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


@pytest.mark.parametrize("prohibited", ["", "ZQFM.TO"])
def test_the_policy_helper_finds_the_same_conflicts_as_the_expected_answers(tmp_path, prohibited):
    from replay_server import BOOK, CASES, REGION_KEY, VIEW_TILTS, expected, sector_key
    run_repeats.write_policy(tmp_path / "policy.yaml", run_repeats.dt.date(2031, 3, 5), prohibited)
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
