"""
Canonical per-endpoint contracts for Parallax MCP: fields skills are known to
read, marked required/optional with expected types. Schema DSL documented in
``contract_validator.py``.
"""

from __future__ import annotations

from contract_validator import CLOSED, NULLABLE, NUM, OPTIONAL

# Several blocks carry JSON null in a numeric or string slot, and null is NOT
# the same as absent -- see the OPTIONAL semantics note in
# ``contract_validator``. Those fields are spelled ``(inner, NULLABLE)``, which
# is the one notation for "present, and may be null". Writing ``type(None)``
# into a tuple of types would say it a second way AND lose the bool rule, since
# the marker unwraps to a spec the validator checks in full.


GET_TELEMETRY_SCHEMA = {
    "regime_tag": str,
    "signals": dict,  # opaque blob; skill reads opportunistically
    "commentary": {
        "headline": str,
        "mechanism": str,
    },
    # Corrected 2026-10-06 against a live probe. There is no "ticker"/"factor"/
    # "magnitude" shape and no "basket_name" field anywhere in this array.
    # Per-ticker basket membership exists only as an upstream baskets[].members
    # field this tool does not expose; best-effort matching is on "name" (a
    # sector/industry theme label), not a ticker-level field.
    "divergences": [
        {
            "name": str,
            "type": str,
            "market": str,
            "daily": NUM,
            "mtd": NUM,
            "basket_id": (str, OPTIONAL),
        }
    ],
}


# Corrected 2026-08-13 to the shape the live endpoint actually returns.
#
# The previous version of this schema described a shape the API does not emit --
# ``factor_exposures``, ``sector_exposures``, dict-valued ``sector_allocation``
# and ``sector_contribution``, ``symbol``/``contribution``/``weight`` rows in
# ``company_contribution``. That divergence was already on record in
# ``response-schemas.md`` (the observed live shape, dated 2026-05-07/2026-08-11).
# The mock and this schema now follow the live shape.
#
# THREE STRUCTURAL POINTS THAT BIT PEOPLE, restated here because a schema is
# where the next reader looks:
#
#   * ``sector_allocation`` is a LIST of (date x sector) rows, not a
#     ``{sector: weight}`` dict. Modelling it as a dict silently discards the
#     entire time dimension and collapses the value column.
#   * ``sector_contribution`` is a LIST of one row per sector, and it mixes
#     aggregations column by column: ``total_pl`` and ``contribution_pct`` SUM
#     over their members while ``avg_weight`` is the MEAN.
#   * Holdings are keyed by ``ric``, not ``symbol``.
ANALYZE_PORTFOLIO_SCHEMA = {
    # Present whenever the call passed ``fields=``. ``invalid_fields`` is null
    # on a clean request -- NOT [] -- and a non-empty list is a CALLER error,
    # not unavailable data (parallax-conventions.md §0 item 2).
    "_meta": (
        {
            # Same SET in a different ORDER — compare as sets, never as lists.
            "fields_requested": [str],
            "fields_returned": [str],
            # A list of the offending names, or null on a clean request.
            "invalid_fields": ([str], NULLABLE),
        },
        OPTIONAL,
    ),
    "portfolio_parameters": (
        {
            "start_date": (str, OPTIONAL),
            "end_date": (str, OPTIONAL),
            "base_currency": (str, OPTIONAL),
            "benchmark": (str, OPTIONAL),
            "initial_value": (NUM, OPTIONAL),
        },
        OPTIONAL,
    ),
    "data_quality": (dict, OPTIONAL),
    "concentration_metrics": (dict, OPTIONAL),
    "portfolio_summary": (
        {
            "final_value": (NUM, OPTIONAL),
            "total_return": (NUM, OPTIONAL),
            "total_pl": (NUM, OPTIONAL),
            "total_price_pl": (NUM, OPTIONAL),
            "total_fx_pl": (NUM, OPTIONAL),
        },
        OPTIONAL,
    ),
    "performance_metrics": (
        {
            "portfolio": (
                {
                    "total_return": (NUM, OPTIONAL),
                    "annualized_return": (NUM, OPTIONAL),
                    "annualized_volatility": (NUM, OPTIONAL),
                    "max_drawdown": (NUM, OPTIONAL),
                    "sharpe_ratio": (NUM, OPTIONAL),
                    "win_rate": (NUM, OPTIONAL),
                    "days": (int, OPTIONAL),
                },
                OPTIONAL,
            ),
            # A strict SUBSET of ``portfolio`` -- eight keys narrower. Iterating
            # the portfolio dict's keys over this one raises KeyError.
            "benchmark": (dict, OPTIONAL),
            "relative": (dict, OPTIONAL),
        },
        OPTIONAL,
    ),
    "drawdown_analysis": (
        {
            "portfolio": (
                {
                    "max_drawdown": (NUM, OPTIONAL),
                    "current_drawdown": (NUM, OPTIONAL),
                    "at_peak": (bool, OPTIONAL),
                    "max_recovery_days": (int, OPTIONAL),
                },
                OPTIONAL,
            ),
            "benchmark": (dict, OPTIONAL),
            "timeseries": (
                [
                    {
                        "date": str,
                        "portfolio_drawdown": NUM,
                        # Null whenever not underwater, not 0.
                        "portfolio_episode": (int, NULLABLE),
                    }
                ],
                OPTIONAL,
            ),
            "episode_details": (
                {
                    "portfolio": (
                        [
                            {
                                "episode": int,
                                "start_date": str,
                                "trough_date": str,
                                # The still-open final episode carries nulls
                                # here and ``recovered: false``.
                                "end_date": (str, NULLABLE),
                                "max_drawdown": NUM,
                                "recovery_days": (NUM, NULLABLE),
                                "recovered": bool,
                            }
                        ],
                        OPTIONAL,
                    ),
                    "benchmark": ([dict], OPTIONAL),
                },
                OPTIONAL,
            ),
        },
        OPTIONAL,
    ),
    "company_contribution": (
        [
            {
                "ric": str,
                "name": (str, OPTIONAL),
                "total_pl": NUM,
                "avg_weight": NUM,
                "contribution_pct": NUM,
                "avg_allocation": (NUM, OPTIONAL),
                "return_pct": (NUM, OPTIONAL),
            }
        ],
        OPTIONAL,
    ),
    # One row per (date x sector). NOT a {sector: weight} dict.
    "sector_allocation": (
        [
            {
                "date": str,
                "sector": str,
                "value": NUM,
                "weight": NUM,
            }
        ],
        OPTIONAL,
    ),
    # One row per sector, no date column. ``avg_weight`` is a MEAN while
    # ``total_pl`` and ``contribution_pct`` are SUMS.
    "sector_contribution": (
        [
            {
                "sector": str,
                "total_pl": NUM,
                "avg_weight": NUM,
                "contribution_pct": NUM,
            }
        ],
        OPTIONAL,
    ),
    # Twelve fixed buckets. A bucket the window cannot cover is PRESENT with all
    # four sub-keys null -- never absent.
    "time_period_returns": (dict, OPTIONAL),
    "latest_holdings": (
        [
            {
                "ric": str,
                "name": (str, OPTIONAL),
                "quantity": NUM,
                "weight": NUM,
                "close_local": NUM,
                # Rides a dividend-inclusive value path, so
                # quantity * close_local != ending_value. Confirmed API
                # behaviour, not a bug -- never assert that identity.
                "ending_value": NUM,
                "sector": (str, OPTIONAL),
                "industry": (str, OPTIONAL),
                "market": (str, OPTIONAL),
                # Per-security factor scores are ints on 0-10; ``total`` is a
                # one-decimal float on 0-10.
                "value": (int, OPTIONAL),
                "quality": (int, OPTIONAL),
                "momentum": (int, OPTIONAL),
                "defensive": (int, OPTIONAL),
                "tactical": (int, OPTIONAL),
                "total": (NUM, OPTIONAL),
                "pick_toscore": (bool, OPTIONAL),
                "recommendation": (str, OPTIONAL),
            }
        ],
        OPTIONAL,
    ),
    # Portfolio-level factor scores are ints on 0-100 (per-security scores are
    # 0-10; the factor of ten is the whole conversion). ``coverage`` is 0-1.
    "portfolio_scores": (dict, OPTIONAL),
    "rolling_metrics": (dict, OPTIONAL),
}


# The schema above describes the INNER block map. The live response WRAPS it:
# the analytics blocks, ``_meta`` included, live under ``result``, so the
# consumer path is ``response["result"]["portfolio_summary"]`` and a bare
# ``response["portfolio_summary"]`` returns nothing. Validate a whole response
# against this; validate an already-unwrapped block map against
# ANALYZE_PORTFOLIO_SCHEMA directly.
ANALYZE_PORTFOLIO_ENVELOPE_SCHEMA = {
    "success": bool,
    "result": ANALYZE_PORTFOLIO_SCHEMA,
}


# The credit-exhausted envelope: ``success: true`` on a call that FAILED, a
# ``detail`` object, and NO ``result`` key at all -- absent, not null. That is
# why ``"result" in payload`` is the only sound guard, and why
# ``if payload["success"]:`` is a bug that then raises KeyError on ``result``.
ANALYZE_PORTFOLIO_ERROR_SCHEMA = {
    "success": bool,
    "detail": {
        "error": str,
        "balance": NUM,
        "required": NUM,
        "endpoint": (str, OPTIONAL),
    },
}


# Corrected 2026-10-06 against a live probe. "prices"/"close" never existed
# as a top-level field. This schema models format="json" ONLY (the mock's
# format), with the shape {success, symbol, format, data_points, data: [{date,
# price, open, high, low, volume}]}.
#
# format="list" and format="csv" are NOT a subset of this row schema -- they
# are structurally different responses with no "data" key at all:
#   * format="list" (the tool's DEFAULT): {success, symbol, format,
#     data_points, dates: [...], prices: [...]} -- two parallel top-level
#     arrays.
#   * format="csv": {success, symbol, format, data_points, csv: "<string>"}
#     -- a single CSV-text field.
# "data" is required (not OPTIONAL) here, so validating a list/csv response
# against EXPORT_PRICE_SERIES_SCHEMA fails outright rather than silently
# passing. If a skill calls with format="list" or format="csv", write a
# separate schema/mock for that shape rather than reusing this one.
# "price" is the raw daily close, NOT a dividend-adjusted or total-return
# series -- do not assume TR convention for this endpoint.
EXPORT_PRICE_SERIES_SCHEMA = {
    "success": bool,
    "symbol": str,
    "format": (str, OPTIONAL),
    "data_points": (int, OPTIONAL),
    "data": [
        {
            "date": str,
            "price": NUM,
            "open": (NUM, OPTIONAL),
            "high": (NUM, OPTIONAL),
            "low": (NUM, OPTIONAL),
            "volume": (NUM, OPTIONAL),
        }
    ],
}


# Corrected 2026-10-06 against a live probe. The live endpoint wraps every
# identity/pricing/score field under "data", keyed by {success, symbol, data,
# score_scale} -- there is no top-level "name"/"sector"/"market_cap_usd", and
# the live field is "data.market" (a country/region name), never "country".
# Price, volume, market cap and the five factor scores + composite are all
# returned as STRINGS by the live endpoint, not numbers.
GET_COMPANY_INFO_SCHEMA = {
    "success": bool,
    "symbol": str,
    # Closed: the key set is the contract, so a renamed field fails here as an
    # unknown key instead of passing unnoticed.
    "data": {
        CLOSED: True,
        "ric": (str, OPTIONAL),
        "name": str,
        "sector": str,
        "industry": (str, OPTIONAL),
        "market": (str, OPTIONAL),
        "exchange": (str, OPTIONAL),
        "currency": (str, OPTIONAL),
        "description": (str, OPTIONAL),
        "activity": (str, OPTIONAL),
        "close": (str, OPTIONAL),
        "change": (str, OPTIONAL),
        "changepercent": (str, OPTIONAL),
        "volume": (str, OPTIONAL),
        "exchangecode": (str, OPTIONAL),
        # Listing-line market cap in ``currency``; not the company total for a
        # multi-class issuer. ``field_notes.market_cap`` says so in-band.
        "market_cap": (str, OPTIONAL),
        "shares_outstanding": (str, OPTIONAL),
        "value": (str, OPTIONAL),
        "quality": (str, OPTIONAL),
        "momentum": (str, OPTIONAL),
        "defensive": (str, OPTIONAL),
        "tactical": (str, OPTIONAL),
        "total": (str, OPTIONAL),
        "recommendation": (str, OPTIONAL),
    },
    "field_notes": (
        {
            "close": (str, OPTIONAL),
            "market_cap": (str, OPTIONAL),
            "shares_outstanding": (str, OPTIONAL),
        },
        OPTIONAL,
    ),
    "score_scale": (
        {
            "range": (str, OPTIONAL),
            "weighting": (str, OPTIONAL),
            "more": (str, OPTIONAL),
            "cadence": (str, OPTIONAL),
        },
        OPTIONAL,
    ),
}


# Statement rows from get_financials (income, balance_sheet, cash_flow,
# ratios; not the "summary" narrative). Line items vary by statement and
# issuer, so the row is open; the period labels are the contract. Every row
# carries ``period_end`` (ISO date) and ``frequency``: "annual" or
# "quarterly", ratios always "annual", null when the period type is not
# recognized. Consumers key period alignment on these two fields.
GET_FINANCIALS_SCHEMA = {
    "success": bool,
    "symbol": str,
    "statement": str,
    "latest": (bool, OPTIONAL),
    "data": [
        {
            "period_end": str,
            "frequency": (str, NULLABLE),
            "currency": (str, OPTIONAL),
        }
    ],
    "basis": (str, OPTIONAL),
    "_note": (str, OPTIONAL),
}

FINANCIALS_FREQUENCIES = ("annual", "quarterly")


# export_peer_comparison with format="json": one shaped row per peer, the same
# fields as the list and csv formats. Closed, because the row is an allowlist.
# Values the source lacks are null, never absent; ``recommendation`` appears
# only for organizations with recommendation access.
EXPORT_PEER_COMPARISON_JSON_SCHEMA = {
    "success": bool,
    "symbol": str,
    "format": str,
    "data": [
        {
            CLOSED: True,
            "symbol": str,
            "company": (str, NULLABLE),
            "market": (str, NULLABLE),
            "sector": (str, NULLABLE),
            "industry": (str, NULLABLE),
            "total": (NUM, NULLABLE),
            "quality": (NUM, NULLABLE),
            "value": (NUM, NULLABLE),
            "momentum": (NUM, NULLABLE),
            "defensive": (NUM, NULLABLE),
            "tactical": (NUM, NULLABLE),
            "pe_ratio": (NUM, NULLABLE),
            "ev_ebitda": (NUM, NULLABLE),
            "roe": (NUM, NULLABLE),
            "ytd_return": (NUM, NULLABLE),
            "mtd_return": (NUM, NULLABLE),
            "debt_to_equity": (NUM, NULLABLE),
            "market_cap_b": (NUM, NULLABLE),
            "is_target": bool,
            "recommendation": (str, OPTIONAL),
        }
    ],
    "pe_basis": (str, OPTIONAL),
    "score_scale": (dict, OPTIONAL),
}


# Corrected 2026-10-06 against a live probe (no longer PROVISIONAL): the live
# shape is sector_concentration (dict of sector -> weight FRACTION, 0-1) +
# industry_overlap + warnings + notes. There is no overlap_pairs,
# coverage_pct, holdings_analyzed or holdings_total field anywhere live.
#
# Corrected 2026-10-07 to the live response shape: ``has_issues`` is tri-state,
# not bool-only -- the tool returns the literal string "unknown" when
# coverage is insufficient (< 50% of weight resolved), and only falls back to
# a real bool (warnings present) once coverage is sufficient.
# ``holdings_unresolved`` is a list of per-holding failure objects
# (``{symbol, weight, status?, error, industry?}``), not a list of symbol
# strings -- it carries the resolution error alongside each symbol.
CHECK_PORTFOLIO_REDUNDANCY_SCHEMA = {
    "success": bool,
    "has_issues": ((bool, str), OPTIONAL),
    "holdings_input": (int, OPTIONAL),
    "holdings_resolved": (int, OPTIONAL),
    "holdings_failed": (int, OPTIONAL),
    "holdings_trimmed": (int, OPTIONAL),
    "holdings_unresolved": (
        [
            {
                "symbol": str,
                "weight": NUM,
                "status": (NUM, OPTIONAL),
                "error": str,
                "industry": (str, OPTIONAL),
            }
        ],
        OPTIONAL,
    ),
    "coverage_weight_fraction": (NUM, OPTIONAL),
    "sector_concentration": dict,
    "industry_overlap": (dict, OPTIONAL),
    "warnings": ([str], OPTIONAL),
    # Renamed from `recommendations` by parallax-mcp #120 (2026-12-11): the field now
    # carries only data-coverage caveats and is empty on a normal result.
    "notes": ([str], OPTIONAL),
}


GET_ASSESSMENT_SCHEMA = {
    "symbol": str,
    "name": (str, OPTIONAL),
    "assessment": str,
    "rationale": (str, OPTIONAL),
    "confidence": (str, OPTIONAL),
    "generated_at": (str, OPTIONAL),
}


# Corrected 2026-08-13 to the live shape. Three shapes were in play here at
# once -- a credit-lens fixture on ``factor_trajectory``, this canonical mock on
# ``history[]`` with uppercase keys, and the live API on ``data[]`` with
# lowercase keys. The live response wins.
#
# The payload is FLAT: there is no ``result`` wrapper, unlike analyze_portfolio.
# ``success`` is not a reliable status flag -- a credit-exhausted call returns
# ``success: true`` with a ``detail`` object and no payload -- so branch on the
# presence of ``data``, never on ``success``.
GET_SCORE_ANALYSIS_SCHEMA = {
    "success": (bool, OPTIONAL),
    "symbol": str,
    "weeks": (int, OPTIONAL),
    "data": [
        {
            # Repeated on every row as well as at the top level.
            "symbol": (str, OPTIONAL),
            "date": str,
            # Sub-scores are ints on 0-10.
            "value": int,
            "quality": int,
            "momentum": int,
            "defensive": int,
            "tactical": int,
            # A separately-computed composite on 0-10, one decimal. NOT the
            # mean of the five sub-scores -- it differs in both directions.
            "total": (NUM, OPTIONAL),
        }
    ],
}


# Corrected 2026-10-06 against a live probe. There is no "summary"/
# "key_themes"/"sentiment"/"articles_analyzed" shape -- the live endpoint
# returns a FIXED 3-bullet shape every time, not a variable-length synthesis.
# "sources" was an empty array in the probed sample despite the tool
# description's "sources used" framing; do not assume it is ever populated.
GET_NEWS_SYNTHESIS_SCHEMA = {
    "success": (bool, OPTIONAL),
    "symbol": str,
    "title": str,
    "bullet1": str,
    "bullet2": str,
    "bullet3": str,
    "sources": ([str], OPTIONAL),
    "generation_time_ms": (int, OPTIONAL),
    # Present in the polled (non-cached) branch per the tool description's
    # "as-of date where available"; absent when upstream omits it.
    "as_of": (str, OPTIONAL),
    # Only the instant-cache-hit branch sets this (to `true`); the polled
    # branch never sets it at all, so OPTIONAL rather than a plain bool.
    "cached": (bool, OPTIONAL),
}


# Flat list of dividend-event records for one symbol -- no envelope, no
# wrapper key. The endpoint returns [] on error, which is indistinguishable from a holding with
# genuinely zero dividends in the period -- see the dividend-call-failure
# gotcha in parallax-cio-letter-prep/SKILL.md. ``divtypecode`` is read but
# not constrained to a vocabulary here: callers decide which codes count as
# cash (recurring codes plus the special-cash ``SPL``) and exclude the rest.
GET_STOCK_OUTLOOK_DIVIDENDS_SCHEMA = [
    {
        "divrate": NUM,
        "currency": str,
        "effective_date": str,
        "divtypecode": str,
        "record_date": (str, OPTIONAL),
        "pay_date": (str, OPTIONAL),
        "announce_date": (str, OPTIONAL),
        "taxmarker": (str, OPTIONAL),
        "infocode": (int, OPTIONAL),
        "symbol": (str, OPTIONAL),
    }
]


# Corrected 2026-10-06 against a live probe. There is no structured "regime"/
# "tactical.stance"/"factor_tilts" object -- the live endpoint returns free
# prose in "content" plus a pre-signed, time-limited storage URL in
# "file_url" for the fuller report. "truncated" flags server-side truncation
# of the "content" field itself, not completeness of the underlying report.
MACRO_ANALYST_SCHEMA = {
    "success": (bool, OPTIONAL),
    "report_date": (str, OPTIONAL),
    "market": str,
    "component": (str, OPTIONAL),
    "component_name": (str, OPTIONAL),
    "content": str,
    "file_url": (str, OPTIONAL),
    "truncated": (bool, OPTIONAL),
    "next_steps": (dict, OPTIONAL),
}


# MACRO_ANALYST_SCHEMA above models the DRILLDOWN shape only -- a call with an
# explicit `component`, rendered as a single top-level
# `content`/`component_name`/`truncated`. A call with `component` omitted
# ("overview") returns a structurally different live payload instead: no
# top-level `content` at all, a `components` dict keyed by component name (each value
# `{content, truncated}`), plus `component_count` and `budget_applied`.
# Validating an overview-mode mock against MACRO_ANALYST_SCHEMA fails on the
# missing required `content` field -- use this schema for component-omitted
# mocks instead.
MACRO_ANALYST_OVERVIEW_SCHEMA = {
    "success": (bool, OPTIONAL),
    "report_date": (str, OPTIONAL),
    "market": str,
    "component": (str, OPTIONAL),
    # Opaque: keys are component names (macro_indicators, tactical,
    # fixed_income, currency, sectors/sector_positioning, liquidity, news,
    # factors) and vary by market/availability; values are {content, truncated}.
    "components": dict,
    "component_count": (int, OPTIONAL),
    "budget_applied": (bool, OPTIONAL),
    "file_url": (str, OPTIONAL),
    "partial": (bool, OPTIONAL),
    "missing_components": ([str], OPTIONAL),
    "next_steps": (dict, OPTIONAL),
}
