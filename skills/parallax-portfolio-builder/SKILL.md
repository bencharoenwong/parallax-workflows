---
name: parallax-portfolio-builder
description: "Build a portfolio from a natural language investment thesis. Constructs universe, scores, checks redundancy, and outputs allocation-ready list via Parallax MCP tools. Supports `--augment-silent` mode to fill active house view gaps from Parallax data for the current portfolio (saved view never mutates). Trigger for that mode: 'fill house view gaps from Parallax data for this portfolio'. NOT for analyzing existing portfolios (use /parallax-client-review), not for screening without allocation (use /parallax-thematic-screen), not for rebalancing an existing portfolio (use /parallax-rebalance), not for single stocks (use /parallax-stock-review)."
---

<!-- white-label: integration-pattern.md -->

# Portfolio Builder

## When not to use

- Analyzing existing portfolio → use /parallax-client-review
- Screening without allocation → use /parallax-thematic-screen
- Single stock analysis → use /parallax-stock-review
- Rebalancing existing portfolio → use /parallax-rebalance

## Gotchas

- Expected Parallax spend (`_parallax/token-costs.md`): `10 + 0.15N + 0.1H` credits for one universe (5), N candidate snapshots + identity reads (0.15 each), H selected holdings checked for redundancy (0.1 each), and validation (5). At N=10 and H=5–8: **12–12.3 credits**. Add 5 per bounded changed-scope universe correction, actual `--augment-silent` planned-call costs, and the conditional Step 0 drift check separately. Validation fallback adds 0.1 per holding lookup in each redundancy/scoring call actually made; reuse a successful redundancy result only if its exact holdings/weights match the final allocation. Per-holding tools count selected successful lookups, including zero weights, and cap at 100; `quick_portfolio_scores` defaults to 50 unless its live limit is set explicitly.
- JIT-load `_parallax/parallax-conventions.md` for §0.0 pre-flight, §1 RIC resolution, §2 identity cross-check, §3 parallel execution, §4 fallbacks, §13 audience mode, §14 host primitives.
- JIT-load `_parallax/house-view/loader.md` FIRST; if a view is present follow §2, §3 (multipliers), §4 (conflict resolution), §5, §6. **The view-status banner is REQUIRED first in output** — never buried after the holdings table; if output gets compressed, keep it and drop other sections first.
- Drift check: JIT-load `_parallax/house-view/auto-on-load-judge-pattern.md` in Step 0 (this skill builds a portfolio); `--skip-drift-check` bypasses it.
- The saved view never carries Parallax-derived overlays. A dimension the view is silent on is neutral by default (non-blocking, RM-fan-out-safe) or JIT-augmented with `--augment-silent`, provenance-tagged per holding, never written back.
- `build_stock_universe` returns relevance-ranked results — re-rank by factor scores. Run the redundancy check before finalizing weights. Weights sum to ~1.0; include the allocation table AND the factor rationale.
- `analyze_portfolio` has no streaming mode; an unrecognized `stream` parameter is silently dropped. The MCP response-size guard enforces a 400,000-byte ceiling and returns `success:false` with a "Response too large" error above it, not a truncated stream. Step 4's Validate call requests an explicit, bounded `fields` list to stay under that ceiling; trigger the fallback there on a schema-validation error, that guard error, or a timeout — never on "streaming unavailable."
- **Operator verification:** see [examples/testing-posture.md](../../examples/testing-posture.md)
- Apply `_parallax/white-label/integration-pattern.md` §2 (load), §5 (Branding Header), §7 (About This Report).

Construct a portfolio from a plain-English investment thesis using Parallax MCP tools.

## Usage

```
/parallax-portfolio-builder "defensive dividend-focused Asian equities under $10B market cap"
/parallax-portfolio-builder "US tech companies with strong quality and momentum scores" top_n=10
/parallax-portfolio-builder "ESG leaders in European industrials"
/parallax-portfolio-builder "EM-tilt balanced" --augment-silent   # JIT-augment dimensions the active view is silent on (default: off)
/parallax-portfolio-builder "defensive dividend-focused Asian equities" audience=client_safe
```

Optional `audience=` argument: `client_safe | internal_analyst`; precedence follows `parallax-conventions.md` §13.1.

## Workflow

Every host interaction below is a host primitive from `parallax-conventions.md` §14 (bindings §14.2, fail-open §14.3). Parallax callables are whatever `discover-tools` returns this session (§0.1). This is a multi-mode skill (`--augment-silent`); the mode branch lives inside Step 2.

### Step 0 — Pre-flight

1. Resolve every `_parallax/...` path named in this file to the canonical copy (conventions §0.0 item 1).
2. `discover-tools`: bind every logical tool named anywhere in this workflow (Steps 1–3 and the `--augment-silent` branch) to the exact callable and schema exposed now.
   <!-- host-note -->
   Claude Code: `ToolSearch` with query `"+Parallax"` before the first Parallax call.
   <!-- /host-note -->
3. Parse args: thesis; `top_n=` (default 10 scored, 5–8 selected); `--augment-silent`; `--skip-drift-check`; `audience=`.
4. `load-reference` `_parallax/house-view/loader.md`; run §1–§2 (integrity, expiry, extraction-confidence warnings); capture tilt vector + excludes. On §2 failure or timeout run without the view (non-blocking). Then the drift pre-flight: `load-reference` `_parallax/house-view/auto-on-load-judge-pattern.md` and follow it; a surfaced banner renders before the report (`invoke-skill` unavailable → its documented skipped line). Skip this pre-flight if invoked with `--skip-drift-check` or if no active house view exists.
5. `load-reference` `_parallax/white-label/integration-pattern.md`; run §2 and record `white_label_active` + `client_name`.

### Step 1 — Resolve inputs

An explicitly selected candidate list is not a supported input flag: if the user requires allocation of only those names, clarify this limitation rather than silently replacing their selection with a fresh universe. Resolve the thesis against the view per loader.md §4; if a view is present, prepend tilt context to the universe query (e.g. "exclude tech, overweight defensive sectors") and note any thesis-vs-view conflict for the Investment Thesis section.

### Step 2 — Fetch (parallel batches)

**Batch A — universe (after the validated Step 0 view load and Step 1 conflict resolution; the query depends on them).** `call-tool` `build_stock_universe`; force-include sectors/themes with tilt +2 if absent. A `status: "running"` reply follows the conventions §4 check budget before any pending decision. **Divergence assertion** (loader.md §5 rule 4): only after a completed valid response, if the query named N ≥ 2 required sectors/themes and `max_sector_share / total > 0.6`, warn "universe collapsed to single sector despite multi-sector request". One bounded semantic correction may request those required sectors separately in parallel, merged and deduped by symbol (highest rank wins); these are changed-scope calls, never replacements for a pending job. Record the additional calls/cost and the reason. If that completed correction is itself skewed, refuse selection; never loop. **Failed, or still running after the §4 budget:** preserve any returned job identifier/status, render the shared async pending/unavailable note, and do not start a replacement or narrower-query job. Set `universe_status = "unavailable"` for selection and continue the empty-universe gate; never call `check_portfolio_redundancy` as a placeholder.

**Batch A (mode `--augment-silent`).** After the universe: identify dimensions the THESIS depends on but the view is silent on. Default: treat as neutral and render the one-line note `Active view is silent on <dims>; using neutral. Run with --augment-silent to fill from Parallax data for THIS portfolio.` (and the ℹ invitation line between Universe Built and Selected Holdings when ≥ 1 thesis-relevant silent dimension exists). With the flag: `load-reference` `_parallax/house-view/gap_detect` + `gap_suggest`; build a synthetic draft view enumerating the silent dimensions; `gap_detect.detect_gaps()` scoped to them; `gap_suggest.plan_calls(gaps, available_markets=<list_macro_countries()["markets"]>)`; `call-tool` the planned calls together; `gap_suggest.fold_responses()` → Suggestions applied as tilts for THIS portfolio only, each tagged `[parallax_jit, <tool>[<args>]@<data_as_of>]` for the Tilt Source column. Never write back to `~/.parallax/active-house-view/`.

**Batch B — scoring.** For the top N candidates, `call-tool` all N `get_peer_snapshot` AND all N `get_company_info` in ONE turn (2N calls; a one-at-a-time loop is the dominant latency leak). Per-holding aggregation is the factor-profile source; `quick_portfolio_scores` only after every returned name is cross-validated. **Transient scoring failures:** retry only affected fast-response calls once when shared §0.1/§4 permits; retain successful cached scores and identity responses, never replay the full 2N batch or top-five siblings. Tool-not-found/schema/invalid-fields failures do not permit guessed retries. Persistent gaps stay named and unverified, outside funded selection; a discovered V1 fallback may be used only with the same identity/eligibility guards, without discarding successful siblings.

### Step 3 — Verify

- **Empty-universe gate (first check):** `universe_status = "unavailable"` → skip Steps 4–5's selection, render Universe Built as unavailable with `Allocation withheld — universe unavailable` in Selected Holdings and no funded table, append the audit row noting the abort, and call none of `check_portfolio_redundancy` / `analyze_portfolio` / `quick_portfolio_scores`.
- Cross-validation per conventions §2 / loader.md §5 rule 3: `returned_name` vs `expected_name` after normalization; ⚠ MISMATCH, missing-oracle and missing/unverified-score candidates are excluded from funded selection and score-ranked aggregates. Preserve them with the rejection reason in an Unverified Candidates diagnostic table; never repair identity by copying the input ticker. A hard thesis eligibility criterion without evidence remains UNVERIFIED, not eligible. If fewer trusted eligible names remain than requested, disclose the shortfall; never fabricate replacements or allocate to an unverified name.
- Redundancy sanity check: >60% in one sector with `sector_concentration: {}` and `has_issues: false` returned means the tool's detection failed — compute concentration client-side and flag the tool bug. Applies to Step 4's call and to the validation fallback alike.

### Step 4 — Compute

Sequential. **Rank & select:** only verified, eligible candidates may receive positive allocation weights. If none remain, render `Allocation withheld — no verified eligible candidates` in Selected Holdings without a funded table and do not validate a fabricated portfolio. With a view, re-rank by `composite × multiplier(sector/region/theme)` per loader.md §3 and apply factor-tilt re-weighting; drop `tilts.excludes` (surface the §4 block message); select 5–8. **Redundancy:** `call-tool` `check_portfolio_redundancy` on the equal-weight proposal; apply the Step 3 sanity check. **Weights:** adjust for scores, redundancy, sector balance and tilt multipliers; cap any sector at 2× neutral when the view is +2 (loader.md §3); factor profile = weight-aggregated per-holding snapshots. **Validate:** `call-tool` `analyze_portfolio` on the final allocation with `fields=["portfolio_summary","performance_metrics","rolling_metrics","drawdown_analysis","concentration_metrics","company_contribution","data_quality"]`. **Call shape:** `portfolio=[{date: <ISO>, symbol: <ric>, weight: <w>}, ...]`, subject to the discovered live schema. Each holding's `date` doubles as the analysis window's start: the server clamps a `start_date` earlier than the earliest holding date to that holding date (observed live 2026-10-06: `success:true`, `portfolio_parameters.start_date` clamped), so an earlier `start_date` adds no history and the holding date IS the window start. A freshly built portfolio has no entry date, so unless the live schema says otherwise date every holding at least 1 year in the past, so the performance, rolling, drawdown and contribution fields cover a real window rather than a near-degenerate one; this makes the call a backtest of the proposed weights — the selection itself used today's factor scores, including momentum, so every figure from this call (`performance_metrics`, `rolling_metrics`, `drawdown_analysis`, `concentration_metrics`, `company_contribution`) is in-sample and benefits from hindsight, not just `concentration_metrics`'s end-of-window drifted weights. Label every one of those figures, e.g. "backtest of the proposed weights over `<date>` to `<end>`; selection uses current scores (in-sample)" — a label on `concentration_metrics` alone is not enough. The Selected Holdings weights remain the allocation of record. State the date used in Implementation Notes. **Dropped-holding check:** read the response's `data_quality` block; compare `rics_found_in_database` against `total_rics_requested` and name every entry in `missing_rics` and every row under `removed_positions_due_to_missing_prices.details`. A holding dropped there was renormalized out of every figure in that response with no other flag, so give each affected row in Selected Holdings the status `dropped from analyze_portfolio — missing price data` (use the named price-coverage status, not an identity-mismatch warning; the row's scores stay valid) and state in Implementation Notes that the remaining weights were renormalized for the validation figures. On an MCP schema-validation error, a response-too-large guard error, or a timeout, fall back to `check_portfolio_redundancy` + `quick_portfolio_scores` (name-validated; ⚠ MISMATCH excluded) and flag every `analyze_portfolio` field the fallback cannot recover — rolling metrics, drawdown, contribution, performance series — as "unavailable in fallback path", never silently omitted.

### Step 5 — Compose

Fill **Output Format** below in order: House View Preamble FIRST when a view is active (short view_id, view_name, `effective_date → valid_through`, `Applying tilts: …`, `JIT-augmented: …` when used); Branding Header per integration-pattern.md §5; the Tilt Source compliance contract on every row × dimension; audience mode per §13 (Tilt Effect / Tilt Source relocate to the Methodology appendix under `client_safe`; ⚠ MISMATCH remains visible in the main-body Unverified Candidates diagnostics); `parallax-conventions.md §9.2` disclosure; disclaimer per loader.md §5 when a view is active, otherwise `parallax-conventions.md §9.1`. Audit entry per loader.md §6 with `augmented_dimensions: [{path, source_tool, source_call_args, data_as_of}]` when augmentation ran, else `silent_dimensions_skipped: [...]` when silent dimensions existed.

### Step 6 — Render (deterministic gate, mandatory)

`write-artifact` the complete drafted report to a new `<draft-path>`, then `run-shell` the shared gate with this skill's key, both per conventions §10.3:

```
python3 "<skill-dir>/../_parallax/render_gate.py" --skill portfolio-builder --input "<draft-path>"
```

Write the draft once and never modify it in place, not even to fix one word. If the report needs a change after the draft is written, run the command above on that draft unchanged (ignore that output), then write the corrected report to a fresh path and run the command on it (conventions §10.3).

The entire final message is that command's stdout. The stderr `[render-gate] WARN:` line is diagnostics: never include it. Degraded-state notes go inside their section. If `run-shell` is absent, apply conventions §14.3 (render-gate row). No Step 7.

## Output Format

- **House View Preamble** (REQUIRED FIRST when view active — render BEFORE any other section, never bury after the holdings table) — Per loader.md §5. MUST include: short view_id (first 8 chars), view_name, `effective_date → valid_through`, and a one-line summary `Applying tilts: <comma list of non-zero tilt names with values>`. If `--augment-silent` was used, append `JIT-augmented: <list of dim paths>`. This preamble is the user's primary signal that the view is active and what it's doing. If execution gets token-compressed, KEEP this section — drop other sections first if needed.
- **Branding Header** (only if `white_label_active` AND `client_name != ""`) — single line immediately below the House View Preamble (or at the very top if no view): `**<client_name>** portfolio construction`. Logo handling per integration-pattern.md §5: empty path → text only; URL → embed; absolute local (`/` or `~`) → skip embed and append `Logo on file: <basename>` to About This Report.
- **Investment Thesis** (restate and refine the user's intent; note any view-vs-thesis conflicts inline per loader.md §4)
- **Universe Built** (how many candidates, key sectors; note force-includes from +2 tilts and excludes applied; surface divergence-assertion result per loader.md §5 rule 4)
- **Why These Holdings**: 2-3 plain-language sentences summarizing why the selected names fit the stated thesis; no factor jargon without the §13.3 gloss. Rendered in both audience modes.
- **Selected Holdings** (funded trusted/eligible candidates only; excluded candidates stay in the separate Unverified Candidates table. Table: `input_ticker`, `returned_name` (from scoring-tool response), `expected_name` (from get_company_info), sector, total score, weight, key factor strengths, `status` (empty unless a trusted selected holding was `dropped from analyze_portfolio — missing price data` per the Dropped-holding check above — mismatched/unverified candidates appear only in the separate diagnostic table, never as funded rows); if view active, include a "Tilt Effect" column showing the multiplier applied to each holding AND a "Tilt Source" column tagging the dimension's source. Under `audience=client_safe`, move the `Tilt Effect` / `Tilt Source` columns out of the primary table into a trailing **Methodology appendix (internal)** section that reproduces the full row × dimension tag map. **Tilt Source enforcement (compliance contract):** EVERY row × dimension cell MUST carry a non-empty tag in `{[house_view: <path>=<value>], [parallax_jit, <tool>[<args>]@<date>], [neutral, <reason>]}`. If any cell would be empty, that's a runtime bug — emit `⚠ Tilt Source missing for <row> × <dim>; verify before relying on this output` and refuse to claim the output is compliance-ready. This compliance contract applies to the appendix identically — relocation never deletes or weakens it. **Move any candidate where `returned_name ≠ expected_name` after normalizing both per conventions §2 step 2 into the Unverified Candidates table with ⚠ MISMATCH and no funded weight** — per loader.md §5 rule 3. `⚠ MISMATCH` warnings remain visible in the main-body Unverified Candidates diagnostic table in both audience modes, never in the funded Selected Holdings table or relocated solely to the internal appendix; data-integrity warnings are non-suppressible per §13.2.)
- **Unverified Candidates** (only when candidates were rejected for identity, score or hard-eligibility gaps; table of candidate and reason, no funded allocation weight).
- **View-Effect Summary** (only when view active AND ≥1 holding's ranking shifted vs raw-score order) — One paragraph: `Without the active view, the top-N ranking would have been [list]. With the view's tilts applied, ranking is [list]. The biggest change: <name> moved from #X to #Y because <view tilt that drove it: e.g., 'US +1 region multiplier + Defensive 10 × low_vol +2 factor re-weight'>.` This section is the auditability story made tangible per portfolio — it lets the RM defend "the view materially affected this allocation" rather than asserting it.
- **Portfolio Factor Profile** (VALUE, QUALITY, MOMENTUM, DEFENSIVE scores — computed as weighted aggregate of per-holding `get_peer_snapshot` scores; note `quick_portfolio_scores` batch output only if all names cross-validated)
- **Redundancy Notes** (any overlap flagged and how it was resolved; include client-computed sector concentration if `check_portfolio_redundancy` returned an empty concentration map on a clearly-concentrated portfolio)
- **Implementation Notes** (liquidity, position sizing, suggested rebalance frequency; state the Validate call's date and, per the Rank & select backtest label above, that its performance/rolling/drawdown/contribution figures are an in-sample backtest of today's selection, not a track record)
- **About This Report** (always present): one line stating branding state per integration-pattern.md §7 markdown column (render per table; do not collapse). If a logo was skipped per the Branding Header rule, append `Logo on file: <basename>` as a second About This Report line. Under `audience=client_safe`, append the §13.4 mode line.

**AI-interaction disclosure (required regardless of view state):** Render `parallax-conventions.md §9.2` immediately above the disclaimer below.

If active view: use the view-aware disclaimer per loader.md §5. Otherwise: render the standard disclaimer verbatim from `parallax-conventions.md` §9.1.


## Failure modes

- Universe still running after the conventions §4 check budget, or failed: preserve returned job/status, no automatic replacement; the empty-universe gate with no funded table, audit row notes pending/unavailable selection.
- Completed universe collapsed to one sector despite required multi-sector scope: one bounded changed-scope per-sector correction, with extra calls/cost disclosed; no duplicate pending job and no correction loop.
- Transient scoring failures: only affected calls retry once under shared policy; successful siblings stay cached. Remaining unverified candidates cannot receive funded weights.
- `analyze_portfolio` too large or timed out: the light validation fallback with every unrecoverable field named.
- Any Tilt Source cell empty: `⚠ Tilt Source missing for <row> × <dim>; verify before relying on this output` and no compliance-ready claim.
- House-view banner states `malformed` / `expired` / `critical`: the banner renders verbatim (conventions §0.3 item 4).
- Host lacks a primitive: conventions §14.3, per primitive (drift check: the judge pattern's skipped line).

## Done when

- When a view is active the House View Preamble is the first line; otherwise the Branding Header or `## Investment Thesis`.
- When allocation is available, Selected Holdings weights sum to ~1.0; every row carries `returned_name`, `expected_name`, and (view active) a non-empty Tilt Source per dimension; mismatched/unverified candidates are diagnostic rows outside the funded table and receive no allocation.
- View-Effect Summary present whenever a view changed the ranking.
- Audit entry appended per loader.md §6 with the augmentation or silent-dimension fields (every consume event, including the abort case).
- The render gate ran and the reply is its stdout (or the §14.3 note is present in About This Report).
- `parallax-conventions.md §9.2` disclosure and the §9.1 or view-aware disclaimer are present; expected spend stated (Gotchas).
