"""The made-up portfolio: its answers, its damaged cases, and the MCP wire format."""
from __future__ import annotations

import datetime as dt
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rollout"))
import replay_server as rs  # noqa: E402

TODAY = dt.date(2031, 3, 5)


def _replay(case: str) -> rs.Replay:
    return rs.Replay(rs.CASES[case], TODAY)


def test_base_answers_match_a_hand_worked_table():
    got = {s: (v["priority"], v["flags"]) for s, v in rs.expected(rs.CASES["base"]).items()}
    assert got == {
        "ZQAC.O": ("High", ["Concentration", "Low Score", "Redundancy", "Value Trap"]),
        "ZQBF.N": ("Low", ["Concentration"]),
        "ZQCE.L": ("High", ["Concentration", "Low Score", "Macro Misalignment"]),
        "ZQDS.O": ("Low", ["Redundancy"]),
        "ZQEH.N": ("High", ["Low Score", "Macro Misalignment", "Value Trap"]),
        "ZQFM.TO": ("Low", []),
        "ZQGS.L": ("Medium", ["Low Score", "Value Trap"]),
        "ZQHI.N": ("Low", []),
    }


@pytest.mark.parametrize("case, changed", [
    ("stale_score", {"ZQGS.L": ("Low", [])}),
    ("timeout", {"ZQEH.N": ("Low", ["Macro Misalignment"])}),
    ("broad_outlook", {"ZQCE.L": ("Medium", ["Concentration", "Low Score"])}),
    ("house_view", {}),
    ("view_conflict", {"ZQGS.L": ("High", ["Low Score", "Value Trap", "View Misalignment"]),
                       "ZQHI.N": ("Low", ["View Misalignment"])}),
    ("view_exclude", {"ZQFM.TO": ("High", ["View Excluded"])}),
    ("prohibited", {"ZQFM.TO": ("High", [])}),
])
def test_each_case_changes_only_the_holding_it_damages(case, changed):
    base, got = ({s: (v["priority"], v["flags"]) for s, v in rs.expected(rs.CASES[c]).items()} for c in ("base", case))
    assert {s: got[s] for s in got if got[s] != base[s]} == changed


def test_the_clean_book_has_one_barred_holding_and_no_flags():
    got = rs.expected(rs.CASES["clean_prohibited"])
    assert {s: v["flags"] for s, v in got.items()} == {h.symbol: [] for h in rs.BOOK}
    assert {s for s, v in got.items() if v["barred"]} == {"ZQFM.TO"}
    assert [s for s, v in got.items() if v["priority"] != "Low"] == ["ZQFM.TO"]
    replay = _replay("clean_prohibited")
    assert not replay.call("check_portfolio_redundancy", {"holdings": json.loads(rs.book_argument(replay.case))})["has_issues"]
    assert "underweight" not in " ".join(replay.call("macro_analyst", {"market": m})["content"].lower() for m in rs.OUTLOOKS)
    assert rs.policy_weights(replay.case)["region"] == {"us": 0.625, "europe": 0.25, "canada": 0.125}


def test_weights_add_up_and_names_are_unique():
    assert sum(h.weight for h in rs.BOOK) == sum(h.weight for h in rs.CLEAN_BOOK) == pytest.approx(1)
    assert len({h.name for h in rs.BOOK}) == len(rs.BY_SYMBOL) == len(rs.BOOK)


@pytest.mark.parametrize("case", rs.CASES)
def test_snapshot_profile_and_history_agree_on_name_and_score(case):
    replay = _replay(case)
    for h in rs.book(rs.CASES[case]):
        info = replay.call("get_company_info", {"symbol": h.symbol})["data"]
        snap = replay.call("get_peer_snapshot", {"symbol": h.symbol})
        rows = replay.call("get_score_analysis", {"symbol": h.symbol, "weeks": 13})["data"]
        assert info["name"] == h.name and len(rows) == 13 and rows[-1]["total"] == h.total
        if h.symbol in (rs.CASES[case].stale, rs.CASES[case].timeout):
            assert "total" not in info
            assert not snap["success"] or snap["comparison"][0]["total_score"] is None
        else:
            assert snap["target_company"] == h.name
            assert snap["comparison"][0]["total_score"] == float(info["total"]) == h.total


def test_only_the_stale_holding_has_an_older_latest_date():
    replay = _replay("stale_score")
    last = {h.symbol: replay.call("get_score_analysis", {"symbol": h.symbol})["data"][-1]["date"] for h in rs.BOOK}
    stale = last.pop("ZQGS.L")
    assert set(last.values()) == {"2031-03-01"} and stale == "2031-01-11"


def test_one_holding_has_a_mixed_trend_and_the_others_move_one_way():
    for h in rs.BOOK:
        totals = [r["total"] for r in _replay("base").call("get_score_analysis", {"symbol": h.symbol})["data"]]
        one_way = totals in (sorted(totals), sorted(totals, reverse=True))
        assert one_way == (h.symbol != rs.MIXED), (h.symbol, totals)
        if h.symbol == rs.MIXED:
            assert min(totals) < totals[-1] < totals[0]
        assert rs.trend(h) == ("mixed" if h.symbol == rs.MIXED else "falling" if totals[0] > totals[-1] else "rising")


def test_broad_outlook_names_no_sector():
    text = _replay("broad_outlook").call("macro_analyst", {"market": "United Kingdom"})["content"]
    assert not any(h.sector.lower() in text.lower() for h in rs.BOOK)
    for market, (outlook, unfavorable) in rs.OUTLOOKS.items():
        assert all(s in outlook for s in unfavorable), market


def test_requests_outside_the_book_fail():
    replay = _replay("base")
    for tool, args in (("get_peer_snapshot", {"symbol": "NONE.X"}), ("macro_analyst", {"market": "Peru"}),
                       ("get_peer_snapshot", {}), ("get_news_synthesis", {"symbol": "ZQAC.O"})):
        assert replay.call(tool, args)["success"] is False


def test_portfolio_tools_report_the_book():
    replay, book = _replay("base"), json.loads(rs.book_argument(rs.CASES["base"]))
    overlap = replay.call("check_portfolio_redundancy", {"holdings": book})
    assert overlap["industry_overlap"] == {"Software": ["ZQAC.O", "ZQDS.O"]}
    out = replay.call("analyze_portfolio", {"portfolio": book, "fields": ["concentration_metrics", "rolling_metrics"]})
    assert out["result"]["_meta"]["fields_unavailable"] == ["rolling_metrics"]
    assert out["result"]["concentration_metrics"]["weight_statistics"]["maximum"] == 0.18


def test_server_answers_over_stdio():
    asks = [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list"},
            {"id": 3, "method": "tools/call", "params": {"name": "list_macro_countries", "arguments": {}}}]
    sink = io.StringIO()
    rs.serve(_replay("base"), [json.dumps(a) for a in asks], sink)
    first, tools, call = map(json.loads, sink.getvalue().splitlines())
    assert first["result"]["serverInfo"]["name"] == "parallax"
    assert {t["name"] for t in tools["result"]["tools"]} == set(rs.TOOLS)
    assert all(callable(getattr(rs.Replay, name)) for name in rs.TOOLS)
    assert json.loads(call["result"]["content"][0]["text"])["market_count"] == 3
