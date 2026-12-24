---
name: parallax-scenario-analysis
description: "React to a news event or scenario: assess portfolio exposure, macro regime shift, sector impact, identify most-exposed holdings, and list the exposed holdings to review, with comparison names for rotation candidates on request, via Parallax MCP tools. Also surfaces under PM/RIA vocabulary: 'stress book', 'scenario suite', 'stress test' (e.g., rates +100bps, USD shock, 2008 / 2020 / 2022 replays). Requires a portfolio and a scenario description. NOT for routine morning briefs (use /parallax-morning-brief), not for macro outlook without a triggering event (use /parallax-macro-outlook), not for testing the reasoning of a written thesis (use /parallax-stress-test-thesis (not in the plugin)), not for stress-testing the house view itself (use /parallax-stress-house-view)."
---

<!-- white-label: integration-pattern.md -->

# Scenario Analysis

## When not to use

- Routine morning brief → use /parallax-morning-brief
- General macro outlook → use /parallax-macro-outlook
- Pressure-testing a written thesis's reasoning → use /parallax-stress-test-thesis (not in the plugin)
- Stress-testing the active house view for contradictions → use /parallax-stress-house-view
- Single stock analysis → use /parallax-deep-dive
- Portfolio rebalancing without a trigger event → use /parallax-rebalance
- How a book did over an event that already happened → use /parallax-event-review

## Gotchas

- Expected Parallax spend (`_parallax/token-costs.md`): `25.05 + 0.1P + 0.05I + 0.1T + 5S + Σ macro_cost` credits for two assessments (20), portfolio analysis (5), telemetry (0.05), P successful ETF probes, I identity reads, T equity trend reads and S sector news jobs (2–3). Ten equity holdings with ten identity/trend reads, S=2 and one explicit tactical market cost **41.55 credits before classification**; allow up to 1 more for ten probes (HTTP 4xx/5xx probes are free). Requested additions add `5U + 0.15C + 0.05F` for U universe jobs, C candidate snapshot/identity pairs (≤5 per candidate batch) and F summary financial reads (≤3). Explicit macro components cost 5; no-component summaries may cost up to 50 per market. Redundancy fallback adds 0.1 per successful selected holding (maximum 100, zero weights included); the >20 fan-out cap is not an absolute cost cap because flagged holdings and uncapped classification remain.
- JIT-load `_parallax/parallax-conventions.md` for §0.0 pre-flight, §0.3 field-request integrity, §1 RIC resolution, §2 identity cross-check, §3 parallel execution, §4/§5 fallbacks, §12 framing, §14 host primitives.
- JIT-load `_parallax/coverage-matrix.md`: factor scores are equity-only; every holding is classified via `etf_profile` before the per-equity fan-out.
- JIT-load `_parallax/house-view/loader.md` if a view is present: portfolio-level consumer — §3 multipliers on comparison-name scoring, §4 (the user-supplied scenario is sovereign: a contradicting scenario surfaces a banner and Holdings to Review follows the scenario), §5, §6.
- `get_assessment` with a scenario-focused prompt is the core analytical engine and this skill's core job (conventions §4); `get_news_synthesis` may already surface the event — check before assuming the user's framing is complete; for a breaking event scores have not moved yet, for a historical one `get_score_analysis` shows what did.
- FORWARD-LOOKING analysis — always caveat uncertainty.
- Apply `_parallax/white-label/integration-pattern.md` §2 (load), §5 (Branding Header), §7 (About This Report).

Something happened (or might happen). What's exposed? What shifts? What should you review?

## Usage

```
/parallax-scenario-analysis "China announces 25% tariff on US semiconductors" portfolio=[{"symbol":"NVDA.O","weight":0.15},{"symbol":"AAPL.O","weight":0.20},{"symbol":"TSM.N","weight":0.10},{"symbol":"JPM.N","weight":0.15},{"symbol":"XOM.N","weight":0.20},{"symbol":"JNJ.N","weight":0.20}]
/parallax-scenario-analysis "Fed cuts rates 50bps emergency" portfolio=[holdings]
/parallax-scenario-analysis "Oil spikes to $120 on Middle East escalation" portfolio=[holdings]
```

## Workflow

Every host interaction below is a host primitive from `parallax-conventions.md` §14 (bindings §14.2, fail-open §14.3). Parallax callables are whatever `discover-tools` returns this session (§0.1).

### Step 0 — Pre-flight

1. Resolve every `_parallax/...` path named in this file to the canonical copy (conventions §0.0 item 1).
2. `discover-tools`: bind every logical tool named anywhere in this workflow (Steps 2 and 4) to the exact callable and schema exposed now; read `analyze_portfolio`'s live schema for the `portfolio`/`fields` shape.
   <!-- host-note -->
   Claude Code: `ToolSearch` with query `"+Parallax"` before the first Parallax call.
   <!-- /host-note -->
3. Parse args: scenario text; `portfolio=` holdings.
4. `load-reference` `_parallax/house-view/loader.md`; run §1–§2. If a view is present, capture the load preamble, tilt vector + excludes, and whether the scenario aligns with or contradicts the view per §4.
5. `load-reference` `_parallax/white-label/integration-pattern.md`; run §2 and record `white_label_active` + `client_name`.

### Step 1 — Resolve inputs

If scenario or selected portfolio is missing/ambiguous, ask one compact bundle of missing prerequisites and stop before data calls. For historical replay requests, clarify that this is a qualitative transmission assessment using current evidence, not a calibrated historical P&L replay engine. Classify instrument type from supplied verified identifiers and a discovered asset-type capability when needed: only a validated successful ETF profile establishes ETF; only the documented explicit no-profile/not-in-ETF-universe coverage response plus independently verified listed-equity identity supports the equity route. Timeout, generic error, null/empty or malformed response means type unknown, never equity by default. Fund/OEIC identifiers remain unsupported per conventions §1. Name unknown/unsupported holdings and original weight share; do not call equity-only enrichment for ETF/fund/unknown holdings or invent look-through. Holdings in RIC form (plain tickers → conventions §1), weights ~1.0; the 2–3 sectors most affected by the scenario; only if the user requests rotation/addition candidates, a beneficiary theme derived from the scenario text alone (e.g. "domestic US semiconductor manufacturers" for a tariff on imports) — if not derivable yet, defer it to after Batch B; the as-of date for `analyze_portfolio` per the schema note below.

### Step 2 — Fetch (parallel batches)

**Fan-out cap:** for >20 holdings, restrict Batch B's `get_score_analysis` and the cost-bearing per-holding fan-outs to the top 20 by weight plus any already-flagged holding; classification stays uncapped; render the degraded-coverage note listing skipped symbols.

**Batch A — event + classification + ground truth.** `call-tool` ALL together in one turn:

| Tool | Parameters | Notes |
|---|---|---|
| `get_news_synthesis` | 2–3 most affected sectors | Async 30–90 s; never gates anything (§5) |
| `get_telemetry` | fields: regime_tag, signals, commentary.headline, commentary.mechanism, divergences | Starting macro environment |
| `macro_analyst` | relevant markets; `component="tactical"` for a macro event | Positioning implications |
| `analyze_portfolio` | `portfolio=[{date: <as-of ISO>, symbol: <ric>, weight: <w>}]`, `fields=["concentration_metrics","sector_allocation","company_contribution","data_quality"]` | Sector and concentration exposure. Supply a `date` per holding only when the live schema requires one; it is an as-of date over a price history, so today's date can return empty — when the schema gives no guidance, date every holding at the most recent completed trading day at least 5 calendar days back and state the date used. Returns **no** factor-exposure block; an unknown field name fails MCP schema validation before the call reaches the server — still check `result._meta.invalid_fields` (§0.3) for a schema-valid name the deployed worker rejects. `holdings` and `lens` do not exist. The MCP response-size guard enforces a 400,000-byte ceiling and returns `success:false` with a "Response too large" error above it — fall back to `check_portfolio_redundancy` on that guard error or on a schema-validation error. `data_quality` is the only field that flags a holding silently dropped for missing price data — include it on every explicit `fields=` call. |
| `etf_profile` | per holding, plain ticker, all N in parallel | **Asset-class evidence**: validated successful ETF profile → ETF; documented explicit negative ETF-universe response plus verified listed-equity identity → equity route; arbitrary failure/timeout/null → unknown, never equity. 0.1 credits per successful probe; HTTP 4xx/5xx probes are free. |
| `get_company_info` | per holding, all N in parallel | **Ground-truth name oracle** (conventions §2). Per-holding only — a comma-joined call fails empty on partial coverage. |
| `build_stock_universe` | the beneficiary theme, only when rotation/additions were requested | Exposure-only requests skip universe search and candidate scoring/financials; offer that investigation only as an optional next question |

**Batch B — after Step 3 clears the gate**, in one turn: `get_score_analysis` (4–8 weeks, typed int) per **equity, non-mismatched** holding; only when candidates were requested, `get_peer_snapshot` plus `get_company_info` for the top 5 beneficiary candidates from the universe, excluding unverified/mismatched candidates before ranking. Then `get_financials(statement="summary")` for the top 2–3 verified comparison names. Exposure-only tasks skip all of these candidate calls.

### Step 3 — Verify

**Gate between Batch A and Batch B** — perform the following checks on Batch A results before firing Batch B:

1. **Asset-class routing**: partition holdings into verified equities, validated-profile ETFs and unknown/unsupported instruments using Step 1; arbitrary profile failures do not classify type, and an explicit negative ETF-universe response alone does not prove listed-equity identity. Batch B's `get_score_analysis` runs ONLY on the `equities` set.
2. **Name cross-validation** (per conventions §2): for each holding, find the `analyze_portfolio` `company_contribution[]` row whose `ric` equals that holding's RIC and compare the row's `name` against `get_company_info.name`, normalizing both sides first per conventions §2 step 2 — `Apple Inc` and `Apple Inc.` are the same company and must not flag ⚠ MISMATCH. `analyze_portfolio` has no top-level identity field and no peer rollup — `company_contribution[]` is the per-holding identity 2a requests, so it is the only one available at this gate. A holding with no `company_contribution` row, or whose `get_company_info` call fails or returns empty, has no name pair to compare and therefore cannot be identity-checked at all — record it as UNCHECKED and surface it in the Ground-truth Integrity table rather than treating a missing comparison as a pass. Do not defer such a holding to Batch B's `get_score_analysis` `data[0].symbol` as a substitute: per conventions §2 step 2 the RIC is the input to both calls, so it agrees by construction and confirms nothing. UNCHECKED is not ⚠ MISMATCH — the holding stays in Batch B and in the assessment prompt, and the output states that its identity was never confirmed. Mismatches are flagged ⚠ MISMATCH and the holding is **fully excluded** from downstream analysis — both from Batch B's `get_score_analysis` and from Step 4's `get_assessment` prompt construction. Do not include mismatched holdings with empty profiles; that produces hallucinated factor profiles in the assessor's output.
3. **Dropped-holding check**: read the `analyze_portfolio` response's `data_quality` block. Compare `rics_found_in_database` against `total_rics_requested`; name every entry in `missing_rics` and every row under `removed_positions_due_to_missing_prices.details`. A holding dropped there was renormalized out of `concentration_metrics` and `sector_allocation` with no other flag — surface it in the Ground-truth Integrity table with status `dropped from analyze_portfolio — missing price data` (never a bare ⚠, which in that table means MISMATCH) and state that the remaining weights were renormalized for the exposure figures.

### Step 4 — Compute

No deterministic helper. Two `call-tool` `get_assessment` passes, both async (fire early; compose other sections while they run):
1. **Exposure ranking** — prompt: the scenario; each equity, non-mismatched holding with sector and factor profile; ETF holdings with only independently verified per-instrument exposure when present; aggregate `sector_allocation` is whole-book information and never ETF look-through. Otherwise ETF sector exposure is unavailable, name that limitation; ⚠ MISMATCH holdings excluded entirely; ask: "Rank these holdings from most-exposed to least-exposed to this scenario. For each, explain the transmission mechanism (direct revenue impact, supply chain, regulatory, sentiment)."
2. **Synthesis** — prompt: the scenario and its transmission mechanisms; the exposure ranking; macro regime and tactical outlook; comparison names and scores, if requested (with loader.md §3 multipliers applied to candidate scoring when a view is active); the active view (basis_statement + relevant tilts + the alignment-vs-contradiction flag); ask: "Given this scenario, which holdings does the scenario affect most, through which mechanism, and what evidence would confirm or weaken that? Order by magnitude of exposure. Do not suggest a trade, a weight or a trade size."

### Step 5 — Compose

Fill **Output Format** below in order: House View Preamble per loader.md §5.1 with the "Scenario contradicts house view" line when applicable; Branding Header per integration-pattern.md §5; §12 preface and neutral status labels in Holdings to Review; `parallax-conventions.md §9.2` disclosure; disclaimer per loader.md §5 rule 5 when a view is active, otherwise the bespoke scenario disclaimer below; audit entry per loader.md §6.1 (every consume event).

### Step 6 — Render (deterministic gate, mandatory)

`write-artifact` the complete drafted report to a new `<draft-path>`, then `run-shell` the shared gate with this skill's key, both per conventions §10.3:

```
python3 "<skill-dir>/../_parallax/render_gate.py" --skill scenario-analysis --input "<draft-path>"
```

Write the draft once and never modify it in place, not even to fix one word. If the report needs a change after the draft is written, run the command above on that draft unchanged (ignore that output), then write the corrected report to a fresh path and run the command on it (conventions §10.3).

The entire final message is that command's stdout. The stderr `[render-gate] WARN:` line is diagnostics: never include it. Degraded-state notes go inside their section. If `run-shell` is absent, apply conventions §14.3 (render-gate row). No Step 7.

## Output Format

**Begin the response immediately with the rendered report — no preamble.** The first expected line is `## Scenario Summary`, or the House View Preamble / Branding Header when active.

- **House View Preamble** (only if view active) — render per loader.md §5 rule 1 (banner from Pre-Workflow + low-confidence warnings). If user-supplied scenario CONTRADICTS view tilts, append a "Scenario contradicts house view" line stating which tilt(s) disagree — per loader.md §4, the user's scenario is sovereign. Per loader.md §5.1 the preamble goes at the very top — it precedes the Branding Header.
- **Branding Header** (only if `white_label_active` AND `client_name != ""`) — single line immediately below the House View Preamble (or at the very top if no view): `**<client_name>** scenario analysis`. Logo handling per integration-pattern.md §5: empty path → text only; URL → embed; absolute local (`/` or `~`) → skip embed and append `Logo on file: <basename>` to About This Report.
- **Scenario Summary** (what happened, why it matters — 2-3 sentences)
- **Ground-truth Integrity** *(only render if Phase 2a flagged any mismatches OR recorded any holding UNCHECKED OR ETFs were excluded from per-position trajectory OR Step 3's dropped-holding check found a non-empty `missing_rics` / `removed_positions_due_to_missing_prices`)* — table: `symbol`, `returned_name`, `expected_name`, status (⚠ MISMATCH / UNCHECKED / ETF — exposure coverage limited / `dropped from analyze_portfolio — missing price data` / TRUSTED). Mismatched holdings were fully excluded from the assessment prompt; ETF holdings contribute to supported aggregate portfolio figures but have no per-position factor trajectory or inferred sector look-through; disclose missing per-ETF evidence. An UNCHECKED row fills whichever name is missing with `no row` (absent from `company_contribution[]`) or `no oracle` (`get_company_info` failed or returned empty); it was NOT excluded from the assessment, so state plainly that its identity could not be confirmed. A dropped-holding row may still carry a valid name pair from `get_company_info`; state that the remaining weights in `concentration_metrics` / `sector_allocation` were renormalized.
- **Macro Regime Impact** (how this shifts the current regime, which factors are affected)
- **Exposure Heat Map** (table: each equity holding ranked by exposure level — High/Medium/Low — with transmission mechanism. ETF holdings appear with verified per-instrument exposure or explicitly unknown sector exposure; whole-book sector weights must not be copied to individual ETFs; mismatched holdings are excluded.)
- **Most Exposed** (the 2-3 holdings at greatest risk, with specific reasoning)
- **Least Affected** (comparatively less exposed under this specific hypothesis, never “safe”; state uncertainty)
- **Sector Effects** (which sectors the scenario helps or hurts, and why; only if rotation/addition analysis was requested; otherwise “not requested — exposure analysis only”)
- **Names for Comparison** (only if requested; otherwise “not requested”; table: symbol, name, sector, total score, how the scenario reaches it). A comparison, never a suggested swap.
- **Holdings to Review** (ordered by exposure to the scenario: holding, current weight, status (`flagged for further review` for each High or Medium holding in the Exposure Heat Map; list no Low holding), how the scenario reaches it, and what evidence would confirm or weaken that). Give no trade, target weight or trade size. Leave out any trade instruction in the assessment text. Render the informational preface and status labels per `parallax-conventions.md` §12.
- **What to Watch** (2-3 signals that would confirm or invalidate this thesis)
- **Confidence & Caveats** (how certain is this analysis, where the analysis could be wrong)
- **About This Report** (always present): one line stating branding state per integration-pattern.md §7 markdown column (render per table; do not collapse). If a logo was skipped per the Branding Header rule, append `Logo on file: <basename>` as a second About This Report line.

**AI-interaction disclosure (required regardless of view state):** Render `parallax-conventions.md §9.2` immediately above the disclaimer below.

If active view: use the view-aware disclaimer per loader.md §5 rule 5. Otherwise:

*"This is scenario-based analysis, not investment advice. Forward-looking assessments are inherently uncertain."*


## Failure modes

- `analyze_portfolio` truncated or schema-rejected: `check_portfolio_redundancy` fallback; sector exposure is coarser and says so.
- A holding UNCHECKED (no `company_contribution` row, or no oracle): stays in the analysis with its identity stated as unconfirmed in Ground-truth Integrity; never treated as a pass.
- ⚠ MISMATCH holding: fully excluded from Batch B and both assessment prompts; listed in Ground-truth Integrity.
- >20 holdings: the fan-out cap with the skipped symbols named.
- `get_assessment` pending or failed: Exposure Heat Map and Holdings to Review render the §4 async note; Scenario Summary, Macro Regime Impact and Names for Comparison still render.
- News pending: a supporting job; the §4 pending text with its `job_id` per §5; never holds the output.
- House-view banner states `malformed` / `expired` / `critical`: the banner renders verbatim (conventions §0.3 item 4).
- Host lacks a primitive: conventions §14.3, per primitive.

## Done when

- First line is `## Scenario Summary` or the House View Preamble / Branding Header; every Output Format section rendered or marked pending/unavailable with its reason.
- Every holding is in the Exposure Heat Map (equity), listed as ETF exposure-limited, or in Ground-truth Integrity as ⚠ MISMATCH or UNCHECKED; none silently dropped.
- Holdings to Review carries the §12 preface; no holding is given a label or an instruction to buy, sell, trim, exit, add, reduce, hold or reweight.
- When a view is active: the `view_status` banner appears verbatim; a contradicting scenario is stated; audit entry appended per loader.md §6.
- The render gate ran and the reply is its stdout (or the §14.3 note is present in About This Report).
- `parallax-conventions.md §9.2` disclosure and the view-aware or scenario disclaimer are present; expected spend stated (Gotchas).
