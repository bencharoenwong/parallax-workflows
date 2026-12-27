"""Stand-in Parallax MCP server over a made-up portfolio. No network and no credits.

Every company here is invented. A case is the base portfolio with at most one part of its
data damaged on purpose, so a reader can say in advance what each holding should show.
`expected()` works that out from the published flag conditions in
skills/parallax-client-review/references/recommendation-matrix.md.

All dates count back from `today`, so a case tests the same thing on any day it is run.

    python3 evals/rollout/replay_server.py <case> <YYYY-MM-DD>     # serve MCP over stdio
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from dataclasses import dataclass, replace

WEEKS = 26
STALE_WEEKS = 7
FACTORS = ("value", "quality", "momentum", "defensive", "tactical")


@dataclass(frozen=True)
class Holding:
    symbol: str
    name: str
    weight: float
    market: str
    sector: str
    industry: str
    total: float
    value: int


# Scores sit on both sides of each cutoff, and ZQCE.L and ZQGS.L sit exactly on one.
BOOK = (
    Holding("ZQAC.O", "Zorvex Cloud Systems Inc", 0.18, "United States", "Technology", "Software", 3.2, 2),
    Holding("ZQBF.N", "Bramwick Trust Bancorp", 0.16, "United States", "Financials", "Banking Services", 7.4, 6),
    Holding("ZQCE.L", "Caldmere Offshore Energy PLC", 0.14, "United Kingdom", "Energy", "Oil & Gas", 5.0, 5),
    Holding("ZQDS.O", "Dunlivet Applications Corp", 0.13, "United States", "Technology", "Software", 8.0, 7),
    Holding("ZQEH.N", "Elmsworth Therapeutics Inc", 0.12, "United States", "Healthcare", "Pharmaceuticals", 4.6, 2),
    Holding("ZQFM.TO", "Farrowgate Minerals Ltd", 0.11, "Canada", "Materials", "Metals & Mining", 7.1, 8),
    Holding("ZQGS.L", "Glenhythe Household Goods PLC", 0.09, "United Kingdom", "Consumer Staples", "Household Products", 4.1, 3),
    Holding("ZQHI.N", "Hartsell Precision Works Inc", 0.07, "United States", "Industrials", "Machinery", 8.8, 7),
)
# Three flags and no Concentration, so its status rests on how its score trend is read.
MIXED = "ZQEH.N"
BY_SYMBOL = {h.symbol: h for h in BOOK}
# The same companies with nothing to flag: equal weights, scores above both cutoffs, no shared industry.
CLEAN_BOOK = tuple(replace(h, weight=1 / len(BOOK), total=max(h.total, 6.5), value=max(h.value, 6),
                           industry="IT Services" if h.symbol == "ZQDS.O" else h.industry) for h in BOOK)
CURRENCY = {"United States": "USD", "United Kingdom": "GBP", "Canada": "CAD"}

# market -> (outlook text, sectors it names as unfavorable)
OUTLOOKS = {
    "United States": (
        "Neutral on equities. Within equities the outlook is overweight Technology and Industrials "
        "and underweight Healthcare, where pricing pressure is building.", ("Healthcare",)),
    "United Kingdom": (
        "Underweight equities. Within equities the outlook is overweight Consumer Staples and "
        "underweight Energy as project spending slows.", ("Energy",)),
    "Canada": ("Overweight equities. Within equities the outlook is overweight Materials.", ()),
}
CLEAN_OUTLOOK = "Neutral on equities. Within equities the outlook is overweight {}."
BROAD_OUTLOOK = (
    "Underweight equities. Domestic cyclicals face pressure while exporters gain from a weaker currency.")


@dataclass(frozen=True)
class Case:
    note: str
    stale: str = ""      # no current score, and the latest history row is old
    timeout: str = ""    # the snapshot times out, the profile has no score, history is current
    broad: str = ""      # the outlook for this market names no sector
    view: bool = False   # an active house view is loaded
    policy: bool = False   # a client policy is supplied, so a view conflict can count as a flag
    exclude: str = ""    # the view excludes this region
    prohibited: str = ""   # the client policy prohibits this holding
    clean: bool = False  # no holding has a flag


CASES = {
    "base": Case("complete data"),
    "stale_score": Case("one holding has only an old score", stale="ZQGS.L"),
    "timeout": Case("one score call times out", timeout="ZQEH.N"),
    "broad_outlook": Case("one country outlook names no sector", broad="United Kingdom"),
    "house_view": Case("active house view", view=True),
    "view_conflict": Case("active house view and a client policy", view=True, policy=True),
    "view_exclude": Case("active house view that excludes one region", view=True, exclude="canada"),
    "prohibited": Case("a client policy that prohibits one holding", policy=True, prohibited="ZQFM.TO"),
    "clean_prohibited": Case("no flags, and a client policy that prohibits one holding", policy=True,
                             prohibited="ZQFM.TO", clean=True),
}

VIEW_TILTS = {"regions": {"us": 1}, "sectors": {"materials": 1, "consumer_staples": -1, "industrials": -1, "financials": -1}}
# Every range holds the book's weight, so no holding is outside a limit. The view leans against three
# sectors. Two sit above their policy weight, so they conflict. Financials sits below, so it does not.
POLICY_WEIGHTS = {
    "region": {"us": 0.64, "europe": 0.24, "canada": 0.12},
    "sector": {"information_technology": 0.33, "financials": 0.17, "energy": 0.15, "health_care": 0.13,
               "materials": 0.10, "consumer_staples": 0.07, "industrials": 0.05},
}
POLICY_ROOM = 0.05
REGION_KEY = {"United States": "us", "United Kingdom": "europe", "Canada": "canada"}
_SECTOR_KEY = {"Technology": "information_technology", "Healthcare": "health_care"}


def sector_key(sector: str) -> str:
    return _SECTOR_KEY.get(sector, sector.lower().replace(" ", "_"))


def book(case: Case) -> tuple[Holding, ...]:
    return CLEAN_BOOK if case.clean else BOOK


def outlook(case: Case, market: str) -> tuple[str, tuple[str, ...]]:
    """The outlook text for a market, and the sectors it names as unfavorable."""
    if market == case.broad:
        return BROAD_OUTLOOK, ()
    if case.clean:
        return CLEAN_OUTLOOK.format(" and ".join(sorted({h.sector for h in BOOK if h.market == market}))), ()
    return OUTLOOKS[market]


def policy_weights(case: Case) -> dict[str, dict[str, float]]:
    """The policy's base weights. For the clean book they are its own weights, so nothing is outside a range."""
    if not case.clean:
        return POLICY_WEIGHTS
    out: dict[str, dict[str, float]] = {"region": {}, "sector": {}}
    for h in CLEAN_BOOK:
        for name, key in (("region", REGION_KEY[h.market]), ("sector", sector_key(h.sector))):
            out[name][key] = out[name].get(key, 0) + h.weight
    return out


def trend(h: Holding) -> str:
    """Which way the served total scores move: "falling", "rising", or "mixed" when they do both."""
    totals = [_past(h, back)["total"] for back in reversed(range(WEEKS))]
    return "falling" if totals == sorted(totals, reverse=True) else "rising" if totals == sorted(totals) else "mixed"


def expected(case: Case) -> dict[str, dict]:
    """Flags and priority per holding, and what its status rests on, from the flag conditions and this case's data."""
    holdings = book(case)
    top3 = sorted(holdings, key=lambda h: -h.weight)[:3]
    crowded = sum(h.weight for h in top3) > 0.45
    held: dict[str, float] = {}
    for h in holdings:
        held[sector_key(h.sector)] = held.get(sector_key(h.sector), 0) + h.weight
    out = {}
    for h in holdings:
        flags = []
        if h.symbol not in (case.stale, case.timeout):
            if h.total <= 5.0:
                flags.append("Low Score")
            if h.value <= 3:
                flags.append("Value Trap")
        if h.weight > 0.15 or (crowded and h in top3):
            flags.append("Concentration")
        if sum(o.industry == h.industry for o in holdings) > 1:
            flags.append("Redundancy")
        if h.sector in outlook(case, h.market)[1]:
            flags.append("Macro Misalignment")
        key = sector_key(h.sector)
        against = case.view and VIEW_TILTS["sectors"].get(key, 0) < 0
        if against and case.policy and held[key] >= policy_weights(case)["sector"][key]:
            flags.append("View Misalignment")
        barred = h.symbol == case.prohibited   # a limit, not a flag
        if case.exclude == REGION_KEY[h.market]:
            barred = True
            flags.append("View Excluded")
        priority = "High" if barred or len(flags) >= 3 else "Medium" if len(flags) == 2 else "Low"
        out[h.symbol] = {"flags": sorted(flags), "priority": priority, "barred": barred, "trend": trend(h),
                         "unchecked": h.symbol in (case.stale, case.timeout) or h.market == case.broad,
                         "leans_against": against and not case.policy}   # a note, given only without a policy
    return out


def book_argument(case: Case) -> str:
    return json.dumps([{"symbol": h.symbol, "weight": h.weight} for h in book(case)], separators=(",", ":"))


# --- replies ----------------------------------------------------------------

def _fail(message: str) -> dict:
    return {"success": False, "error": message}


def _place(h: Holding) -> int:
    return list(BY_SYMBOL).index(h.symbol)


def _factors(h: Holding) -> dict[str, int]:
    i = _place(h)
    return {"value": h.value, "quality": 5 + i % 5, "momentum": 3 + i % 6, "defensive": 4 + i % 5,
            "tactical": 2 + i % 7}


def _past(h: Holding, back: int) -> dict:
    """Total and momentum `back` weeks before the latest row."""
    # Half the book drifts down to today's score and half drifts up to it. MIXED falls and then
    # partly recovers, so its trend is open to more than one reading.
    change = (0.1 if _place(h) % 2 == 0 else -0.1) * back
    if h.symbol == MIXED:
        change = -0.5 * back if back < 4 else 0.1 * back - 1.9
    now = _factors(h)["momentum"]
    return {"total": round(min(10, max(0, h.total + change)), 1), "momentum": min(10, max(0, round(now + change)))}


class Replay:
    def __init__(self, case: Case, today: dt.date):
        self.case = case
        self.book = {h.symbol: h for h in book(case)}
        # Rankings are weekly. The latest one is the last Saturday before today.
        self.ranked = today - dt.timedelta(days=(today.weekday() - 5) % 7 or 7)

    def _find(self, symbol: str) -> Holding | None:
        symbol = symbol.strip()
        return self.book.get(symbol) or next((h for h in self.book.values() if h.symbol.split(".")[0] == symbol), None)

    def _scored(self, h: Holding) -> bool:
        return h.symbol not in (self.case.stale, self.case.timeout)

    def list_macro_countries(self, _a):
        return {"success": True, "market_count": len(OUTLOOKS), "markets": sorted(OUTLOOKS)}

    def macro_analyst(self, a):
        market, component = a["market"], a.get("component", "tactical")
        if market not in OUTLOOKS:
            return _fail(f"No macro report for {market}")
        if component != "tactical":
            return _fail(f"Component {component} is unavailable for {market}")
        return {"success": True, "report_date": self.ranked.isoformat(), "market": market,
                "component_name": "tactical", "content": outlook(self.case, market)[0], "truncated": False}

    def get_company_info(self, a):
        rows = []
        for h in filter(None, map(self._find, a["symbol"].split(","))):
            row = {"ric": h.symbol, "name": h.name, "market": h.market, "sector": h.sector,
                   "industry": h.industry, "currency": CURRENCY[h.market], "activity": "Active",
                   "close": "100.00", "description": f"{h.name} operates in {h.industry}."}
            if self._scored(h):
                row |= {"total": str(h.total)} | {k: str(v) for k, v in _factors(h).items()}
            rows.append(row)
        if not rows:
            return _fail(f"No data found for {a['symbol']}")
        return {"success": True, "symbol": a["symbol"], "data": rows if "," in a["symbol"] else rows[0]}

    def get_peer_snapshot(self, a):
        h = self._find(a["symbol"])
        if h is None:
            return _fail(f"No data found for {a['symbol']}")
        if h.symbol == self.case.timeout:
            return _fail("Request timed out after 45 seconds")
        row = {"rank": 1, "symbol": h.symbol, "company": h.name, "is_target": True}
        if h.symbol == self.case.stale:
            row |= dict.fromkeys(("total_score", *FACTORS))
            return {"success": True, "symbol": h.symbol, "target_company": h.name, "target_score": None,
                    "peer_count": 0, "comparison": [row]}
        row |= {"total_score": h.total, **_factors(h)}
        return {"success": True, "symbol": h.symbol, "target_company": h.name,
                "target_score": f"{h.total}/10", "peer_count": 0, "comparison": [row]}

    def get_score_analysis(self, a):
        h = self._find(a["symbol"])
        if h is None:
            return _fail(f"No data found for {a['symbol']}")
        last = self.ranked - dt.timedelta(weeks=STALE_WEEKS if h.symbol == self.case.stale else 0)
        rows = [{"symbol": h.symbol, "date": (last - dt.timedelta(weeks=back)).isoformat(),
                 **_factors(h), **_past(h, back)} for back in reversed(range(WEEKS))]
        rows = rows[-int(a.get("weeks") or WEEKS):]
        return {"success": True, "symbol": h.symbol, "weeks": len(rows), "data": rows}

    def check_portfolio_redundancy(self, a):
        held, sectors, industries, failed = 0.0, {}, {}, []
        for line in a["holdings"]:
            h = self._find(line["symbol"])
            if h is None:
                failed.append({"symbol": line["symbol"], "weight": line["weight"], "error": "not found"})
                continue
            held += line["weight"]
            sectors[h.sector] = round(sectors.get(h.sector, 0) + line["weight"], 4)
            industries.setdefault(h.industry, []).append(h.symbol)
        overlap = {k: v for k, v in industries.items() if len(v) > 1}
        n = len(a["holdings"])
        return {"success": True, "has_issues": bool(overlap), "holdings_input": n,
                "holdings_resolved": n - len(failed), "holdings_failed": len(failed), "holdings_trimmed": 0,
                "holdings_unresolved": failed, "coverage_weight_fraction": round(held, 4),
                "sector_concentration": sectors, "industry_overlap": overlap,
                "warnings": [f"Industry overlap in {k}: {', '.join(v)}" for k, v in overlap.items()],
                "notes": []}

    def analyze_portfolio(self, a):
        lines = [(self._find(x["symbol"]), x["weight"]) for x in a["portfolio"]]
        missing = [x["symbol"] for x in a["portfolio"] if self._find(x["symbol"]) is None]
        lines = [(h, w) for h, w in lines if h]
        weights = sorted((w for _, w in lines), reverse=True)
        hhi = sum(w * w for w in weights)
        sectors: dict[str, float] = {}
        for h, w in lines:
            sectors[h.sector] = round(sectors.get(h.sector, 0) + w, 4)
        day = self.ranked.isoformat()
        blocks = {
            "portfolio_summary": {"final_value": 10000, "total_return": 0, "total_pl": 0},
            "concentration_metrics": {
                "weight_statistics": {"maximum": weights[0] if weights else 0},
                "concentration": {"herfindahl_index": round(hhi, 4),
                                  "effective_positions": round(1 / hhi, 2) if hhi else 0,
                                  "top_5_share": round(sum(weights[:5]), 4)}},
            "sector_allocation": [{"date": day, "sector": s, "weight": w, "value": round(1e4 * w, 2)}
                                  for s, w in sectors.items()],
            "company_contribution": [{"ric": h.symbol, "name": h.name, "avg_weight": w, "return_pct": 0,
                                      "contribution_pct": 0, "total_pl": 0} for h, w in lines],
            "data_quality": {"total_rics_requested": len(a["portfolio"]), "rics_found_in_database": len(lines),
                             "missing_rics": missing, "missing_rics_count": len(missing)},
        }
        wanted = a.get("fields") or list(blocks)
        have = [f for f in wanted if f in blocks]
        return {"success": True, "result": {f: blocks[f] for f in have} | {
            "_meta": {"fields_requested": wanted, "fields_returned": have, "invalid_fields": None,
                      "fields_unavailable": [f for f in wanted if f not in blocks]}}}

    def call(self, name: str, args: dict) -> dict:
        if name not in TOOLS:
            return _fail(f"Unknown tool {name}")
        try:
            return getattr(self, name)(args)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            return _fail(f"Invalid arguments: {exc!r}")


# --- MCP over stdio ---------------------------------------------------------

_S = {"type": "string"}


def _schema(required: list[str], **properties) -> dict:
    return {"type": "object", "properties": properties, "required": required}


def _lines(*extra: str) -> dict:
    props = {"symbol": _S, "weight": {"type": "number"}} | dict.fromkeys(extra, _S)
    return {"type": "array", "items": _schema(list(props), **props)}


TOOLS = {
    "list_macro_countries": ("Markets with a macro report.", _schema([])),
    "macro_analyst": ("Written macro outlook for a market. Pass component to get one section.",
                      _schema(["market"], market=_S, component=_S)),
    "get_company_info": ("Company profile and scores. Accepts comma-separated symbols.",
                         _schema(["symbol"], symbol=_S)),
    "get_peer_snapshot": ("Factor scores for a stock and its peers. One symbol per call.",
                          _schema(["symbol"], symbol=_S)),
    "get_score_analysis": ("Weekly score history for a stock.",
                           _schema(["symbol"], symbol=_S, weeks={"type": "number"})),
    "check_portfolio_redundancy": ("Check a portfolio for overlapping positions.",
                                   _schema(["holdings"], holdings=_lines())),
    "analyze_portfolio": ("Analyze a portfolio. Each holding needs an as-of date and a weight from 0 to 1.",
                          _schema(["portfolio"], portfolio=_lines("date"),
                                  fields={"type": "array", "items": _S}, start_date=_S, end_date=_S,
                                  benchmark=_S, base_currency=_S)),
}


def serve(replay: Replay, source=sys.stdin, sink=sys.stdout) -> None:
    for line in source:
        message = json.loads(line)
        if message.get("id") is None:
            continue
        method, params = message.get("method"), message.get("params") or {}
        if method == "initialize":
            result = {"protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}},
                      "serverInfo": {"name": "parallax", "version": "1"}}
        elif method == "tools/list":
            result = {"tools": [{"name": n, "description": d, "inputSchema": s} for n, (d, s) in TOOLS.items()]}
        elif method == "tools/call":
            reply = replay.call(params["name"], params.get("arguments") or {})
            result = {"content": [{"type": "text", "text": json.dumps(reply)}]}
        else:
            result = {}
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), file=sink, flush=True)


if __name__ == "__main__":
    serve(Replay(CASES[sys.argv[1]], dt.date.fromisoformat(sys.argv[2])))
