# Shared MCP Mock Fixtures

<!-- authority: registry -->
<!-- verified: 2026-10-07 -->
<!-- overrides: the code it mirrors (contract_schemas.py); regenerate, do not hand-edit -->

One JSON file per Parallax MCP endpoint consumed by parallax-* skills. These mocks back the contract tests in `../contract_validator.py` + `../contract_schemas.py` and are imported by per-skill `test_mcp_contracts.py` files.

## Why these exist

Multiple skills orchestrate the same Parallax MCP endpoints. Each skill reads a specific subset of fields from each response. If an upstream response shape changes silently, every consuming skill degrades silently.

The contract tests:

1. Define a per-endpoint schema (in `../contract_schemas.py`) listing the fields skills are **known** to read, marked required vs optional with expected types.
2. Validate that each happy-path mock JSON in this directory conforms to that schema.
3. Run sanity checks on values (factor scores in `[0,10]`, dates ISO, prices positive, weights in `[0,1]`).

A red contract test in CI surfaces drift before a customer hits it.

## Files

| File | Endpoint | Notes |
|---|---|---|
| `get_telemetry.json` | `mcp__claude_ai_Parallax__get_telemetry` | Market regime, signals, divergences. **Corrected 2026-10-06** against a live probe: `divergences[]` carries `{name, type, market, daily, mtd, basket_id}` — there is no `ticker`/`factor`/`magnitude` shape and no `basket_name` field. |
| `analyze_portfolio.json` | `mcp__claude_ai_Parallax__analyze_portfolio` | **MANAGED — generated.** Full response: `{"success": true, "result": {…}}`. **Consumers read `response["result"][<block>]`** — the blocks are not at the top level. A 4-holding / 3-sector / 28-calendar-day book. `result` carries `_meta`, `portfolio_parameters`, `data_quality`, `portfolio_summary`, `performance_metrics`, `drawdown_analysis`, `portfolio_scores`, `concentration_metrics`, `company_contribution`, `sector_contribution`, `sector_allocation`, `time_period_returns`, `latest_holdings`. Shape corrected 2026-08-13 to the live response: `sector_allocation` and `sector_contribution` are **lists**, not dicts; holdings key on `ric`, not `symbol`; there is no `factor_exposures` block. `rolling_metrics` is not in this mock; `benchmark_prices` is not an accepted `fields=` name (see `_parallax/response-schemas.md`). |
| `analyze_portfolio_credit_exhausted.json` | `mcp__claude_ai_Parallax__analyze_portfolio` | **MANAGED — generated. Failure-mode fixture.** The credit-exhausted envelope: `success: true` on a call that FAILED, a `detail` object, and **no `result` key at all**. Branch on the presence of `result`, never on `success` — `if payload["success"]` passes here and then raises `KeyError`. |
| `export_price_series.json` | `mcp__claude_ai_Parallax__export_price_series` | **Corrected 2026-10-06** against a live probe. Models `format="json"` ONLY: `{success, symbol, format, data_points, data: [{date, price, open, high, low, volume}]}` — there is no `prices`/`close` field. `format="list"` (the tool's DEFAULT) and `format="csv"` are NOT a subset of this row shape — they carry no `data` key at all: `list` returns `{success, symbol, format, data_points, dates: [...], prices: [...]}` (two parallel top-level arrays), `csv` returns `{success, symbol, format, data_points, csv: "<string>"}` (one CSV-text field). A skill calling with `format="list"` or `format="csv"` needs its own schema/mock, not this one. `price` is the raw daily close, not confirmed dividend-adjusted/total-return. |
| `get_company_info.json` | `mcp__claude_ai_Parallax__get_company_info` | **MANAGED — generated.** One synthetic holding; ground-truth name oracle. Cross-references the first `analyze_portfolio` holding. **Corrected 2026-10-06** against a live probe: the live endpoint wraps identity/pricing/score fields under `data`, keyed `{success, symbol, data: {...}, score_scale: {...}, field_notes: {...}}` — there is no top-level `name`/`sector`/`market_cap_usd`, and the live field is `data.market` (not `country`; `data` has no `country` key). Price, volume, market cap, shares outstanding and the five factor scores + composite are returned as **strings**, not numbers. `field_notes` carries in-band caveats for a subset of `data` fields (e.g. `market_cap` is the listing line only, not the multi-class company total). |
| `check_portfolio_redundancy.json` | `mcp__claude_ai_Parallax__check_portfolio_redundancy` | **Corrected 2026-10-06** (no longer PROVISIONAL — confirmed by a live probe): `{success, has_issues, holdings_input/resolved/failed/trimmed, holdings_unresolved, coverage_weight_fraction, sector_concentration, industry_overlap, warnings, notes}`. `recommendations` was renamed to `notes` on 2026-12-11; `notes` holds only data-coverage caveats. There is no `overlap_pairs`, `coverage_pct`, `holdings_analyzed` or `holdings_total` field live. `sector_concentration` is a dict of sector → weight **fraction** (0-1), a third numeric scale alongside the 0-10 score scale and the 0-100 `analyze_portfolio` scale used elsewhere. **Corrected 2026-10-07** to the live response shape: `has_issues` is tri-state (`true`/`false`/the literal string `"unknown"` when resolved coverage < 50%), not bool-only, and `holdings_unresolved` is a list of per-holding failure objects (`{symbol, weight, status?, error, industry?}`) — not a list of symbol strings. This mock now carries one such entry; see `check_portfolio_redundancy_insufficient_coverage.json` for the `has_issues: "unknown"` branch. |
| `check_portfolio_redundancy_silent_fail.json` | `mcp__claude_ai_Parallax__check_portfolio_redundancy` | **Failure-mode fixture** — models the empty-payload silent-failure on sector-concentrated portfolios. Pair with the happy-path mock when testing skills that have sanity-check gates against this mode (portfolio-builder Step 4 + Step 6 fallback, halal-screen Step 2). Field names corrected 2026-10-06 to match the happy-path mock above. |
| `check_portfolio_redundancy_insufficient_coverage.json` | `mcp__claude_ai_Parallax__check_portfolio_redundancy` | **Failure-mode fixture, added 2026-10-07** — models the live tool's `has_issues: "unknown"` branch, which fires whenever resolved weight covers less than 50% of the input portfolio. Synthetic fixture modeled on the live response shape, not a captured response. Distinct from `check_portfolio_redundancy_silent_fail.json`, which models a different bug (empty payload despite real concentration) where `has_issues` stays a real bool. |
| `get_assessment.json` | `mcp__claude_ai_Parallax__get_assessment` | AI synthesis (async, ~30-90s) |
| `get_score_analysis.json` | `mcp__claude_ai_Parallax__get_score_analysis` | **MANAGED — generated.** Weekly score history per ticker. Shape corrected 2026-08-13 to the live response: rows live under **`data`** (not `history`) with **lowercase** factor keys, sub-scores are 0-10 ints, and `total` is a separately-computed 0-10 composite that is **not** the mean of the five. |
| `get_news_synthesis.json` | `mcp__claude_ai_Parallax__get_news_synthesis` | **Corrected 2026-10-06** against a live probe: the live endpoint returns a FIXED 3-bullet shape, `{success, symbol, title, bullet1, bullet2, bullet3, sources, generation_time_ms}` — there is no `summary`/`key_themes`/`sentiment`/`articles_analyzed` field. `sources` was empty in the probed sample despite the tool description's "sources used" framing. **Corrected 2026-10-07**: the live tool also returns `as_of` (where available) and `cached: true` on the instant-cache-hit branch only (never on the polled branch) — both were missing from `GET_NEWS_SYNTHESIS_SCHEMA`; this mock now carries `as_of`. |
| `macro_analyst.json` | `mcp__claude_ai_Parallax__macro_analyst` | One country's tactical **drilldown** view (`component` given). **Corrected 2026-10-06** against a live probe: the live endpoint returns free prose in `content` plus a pre-signed, time-limited storage URL in `file_url` for the fuller report, `{report_date, market, file_url, component_name, content, truncated, success, next_steps}` — there is no structured `regime`/`tactical.stance`/`factor_tilts` object. `truncated` flags server-side truncation of `content` itself, not completeness of the underlying report. **Scope note, added 2026-10-07:** this mock and `MACRO_ANALYST_SCHEMA` model the drilldown shape ONLY. A call with `component` omitted returns a structurally different response — see `macro_analyst_overview.json` / `MACRO_ANALYST_OVERVIEW_SCHEMA` below. |
| `macro_analyst_overview.json` | `mcp__claude_ai_Parallax__macro_analyst` | **Added 2026-10-07.** One country's **overview** view (`component` omitted). Synthetic fixture modeled on the live response shape, not a captured response. The overview response differs from the drilldown mode: no top-level `content`/`component_name`/`truncated` — instead a `components` dict keyed by component name (`{content, truncated}` per entry), plus `component_count` and `budget_applied`. Validate against `MACRO_ANALYST_OVERVIEW_SCHEMA`, not `MACRO_ANALYST_SCHEMA`. |
| `get_stock_outlook_dividends.json` | `mcp__claude_ai_Parallax__get_stock_outlook` (`aspect="dividends"`) | **MANAGED — generated.** Flat list of dividend-event records for one holding, no envelope. Consumed by `parallax-cio-letter-prep` to build `dividend_schedule` for its local reconciliation audit. The underlying server call catches its own exceptions and returns `[]` on error — indistinguishable from a holding with genuinely zero dividends in the period; see the dividend-call-failure Gotcha in that skill's `SKILL.md`. |

For multi-holding fan-out endpoints, the mock represents **one** call's response. Skills call them in parallel per holding / per top-mover.

## How to add contract tests for a new skill

Create `skills/<skill>/scripts/test_mcp_contracts.py` and follow the import
pattern from any existing `test_mcp_contracts.py`. Per-skill realistic-values
tests encode the specific value assumptions that skill makes; structural
conformance is shared via ``contract_validator.validate``.

## Provenance: three categories, and one of them is generated

Every `.json` here is classified in `../test_fixture_provenance.py`, and the union of the three categories must equal this directory's listing. A file nobody classified fails the gate — that is the whole point. An unclassified file is one whose provenance nothing checks, so the gate refuses it until someone states where it came from.

| Category | What it claims | How it is checked |
|---|---|---|
| `MANAGED` | Reproducible byte-for-byte from `../gen_mock_fixtures.py` at a pinned seed | **Gate 1**: regenerate and compare. A proof, not a heuristic. |
| `HAND_AUTHORED` | Deliberately not regenerable (models a failure mode) | **Gate 2** precision budget only |
| `PRE_EXISTING` | Authored before the generator; outside its scope | **Gate 2** precision budget only |

`analyze_portfolio.json`, `get_company_info.json`, `get_score_analysis.json` and `get_stock_outlook_dividends.json` are **MANAGED — do not hand-edit them and never paste a live capture over them.** They are generated:

```
python3 skills/_parallax/scripts/gen_mock_fixtures.py --write
```

The generator derives every value from a seeded synthetic price path, so the arithmetic identities the live API satisfies hold by construction rather than by transcription. `../test_gen_mock_fixtures.py` asserts those identities independently of the generator, which is what stops a generator edit from quietly changing the contract while gate 1 still agrees with itself.

Read the generator's module docstring before changing it. It documents the traps the fixture exists to keep exercised — the mean-vs-sum split inside `sector_contribution`, `invalid_fields` being `null` rather than `[]`, the calendar (not trading-day) grid, `top_5_share` exceeding 1, and above all that **`quantity × close_local` deliberately does not equal `ending_value`**, which is confirmed API behavior and must never be asserted as an identity.

## How to refresh when the live MCP server changes

**For a `MANAGED` fixture, do not capture and paste.** Change `../gen_mock_fixtures.py` so it derives the new shape, re-run it with `--write`, and commit the generator change together with the regenerated fixture. Gate 1 fails otherwise, by design. Reading a live response to check the shape is fine as a local, uncommitted reference; it must not be committed.

For `HAND_AUTHORED` and `PRE_EXISTING` fixtures:

1. **Read the new shape.** Hit the live endpoint via the MCP tool to see the shape. Author the fixture from that shape with your own values. Never commit the response itself, and never edit it down into a fixture — "is this value still from the response?" is an unbounded judgement call, which is exactly the question the `MANAGED` category exists to remove.
2. **Update the mock** in this directory to match the new shape. Keep the same file name.
3. **Update the schema** in `../contract_schemas.py` to reflect the new contract — remove dropped fields, add new fields with required/optional markers, change types as needed.
4. **Re-read every SKILL.md that imports the schema** to confirm those skills are still reading fields that exist in the new shape. If a skill needs to change to read new fields, do that in the same PR.
5. **Run the tests** across all affected skills:
   ```
   pytest $(find skills -name test_mcp_contracts.py) -q
   ```
6. **Commit mock + schema + skill changes together.** The contract test is only a guard if it stays in sync with the live endpoint.

## How to add a new endpoint to the contract surface

1. Read the consuming SKILL.md(s) and identify which fields the skill reads from the response.
2. Add a new mock JSON in this directory (one happy-path response).
3. Add a new schema constant in `../contract_schemas.py` listing the fields with required/optional markers and types.
4. Per-skill: add `test_<endpoint>_mock_conforms_to_schema` + `test_<endpoint>_mock_has_realistic_values` in that skill's `test_mcp_contracts.py`.
5. Update the table above.

## Out of scope (v2)

- **Error-path mocks.** Each endpoint here gets one happy-path mock (exception: `check_portfolio_redundancy_silent_fail.json` was added 2026-05-25 to model the documented empty-payload silent-failure mode that 3 skills sanity-check against). Modeling other error responses ("data unavailable", quota exceeded, partial coverage) is deferred — failure-handling contracts are documented in `_parallax/coverage-matrix.md` and exercised in skill-level integration tests.
- **Cross-endpoint consistency.** The mocks each pin a single endpoint in isolation; they are not jointly consistent. Integration tests within each skill use coordinated fixture sets where needed.
