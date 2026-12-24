---
name: parallax-pair-finder
description: "Long/short equity pair builder: given one leg, suggest top-3 counter-leg candidates from peers; given both legs, report residual factor / sector / macro / dollar / beta exposure. Symbols in RIC format. NOT for single-stock analysis (use /parallax-deep-dive), not for peer comparison tables (use /parallax-peer-comparison), not for portfolio analysis (use /parallax-morning-brief), not for long-only screening (use /parallax-thematic-screen)."
---

<!-- white-label: integration-pattern.md -->

# Pair Finder

## When not to use

- Single stock deep dive → use /parallax-deep-dive
- Generic peer table only → use /parallax-peer-comparison
- Multi-position portfolio analysis → use /parallax-morning-brief
- Long-only stock screening → use /parallax-thematic-screen

## Gotchas

- Expected Parallax spend: suggestion mode with L selected equity legs costs `0.1 + 0.1L + 0.05 + 5M` credits in the canonical-benchmark beta path; evaluate costs `0.35 + 5M`, plus 0.1 if the short needs its own snapshot. M = distinct covered leg markets. Three candidates (L=4), one market: 5.55; evaluate: 5.35–5.45. History adds 0.05 per leg; `--no-beta` removes the 0.05-per-leg beta price reads and 0.05 benchmark read and skips benchmark discovery. ETF search is free; profiles cost 0.1 each, benchmark retry prices 0.05 each. Excludes resolution/recovery; current discovered prices win (`_parallax/token-costs.md`).
- JIT-load `_parallax/parallax-conventions.md` for §0.0 pre-flight, §1 RIC resolution, §3 parallel execution, §4/§4.0 fallbacks, §14 host primitives. JIT-load `references/residual-math.md` for factor-net, beta and hedge-ratio formulas; `references/modes.md` for the per-mode batch tables.
- JIT-load `_parallax/coverage-matrix.md`: equities price via `export_price_series`, the benchmark ETF via `etf_daily_price` — separate endpoints; `etf_daily_price` returns `[]` for a multi-symbol call if any symbol is uncovered, so always one call per benchmark.
- Suggestion mode uses a single `export_peer_comparison` call so factor scores are cross-sectionally comparable, except under the Unflagged own row rule in `references/modes.md` Step A.5; evaluate mode MUST flag score comparability when the short is not in the long's peer set.
- v1 scope: domicile/listing-currency only (no revenue geography), dollar- and beta-neutral ratios only (no share counts), within-sector suggestions only; evaluate mode accepts cross-sector pairs but flags them.
- **Output gate (HARD HALT):** in beta-enabled mode, no hedge ratios when the benchmark series is null or has < 60 observations; never substitute pair-relative regression beta with a caveat — that pattern is banned for primary deliverables (Step 3). Explicit `--no-beta` skips this benchmark requirement and permits only the dollar-neutral 1:1 convention; beta exposure remains unassessed.
- Liquidity disclaimer is mandatory in every output: ADV / borrow / float are not validated by Parallax.
- JIT-load `_parallax/house-view/loader.md` if a view is present: dual-single-stock consumer per §7 — tilts are NOT applied; §7.3 tension banner per leg, §7.1 note once per pair, §6 audit once per invocation; §7.2 is N/A (the candidate set comes from `export_peer_comparison`).
- Apply `_parallax/white-label/integration-pattern.md` §2 (load), §5 (Branding Header), §7 (About This Report).

Long/short equity pair construction for fundamental PMs. Given one leg of a thesis, suggest the other leg from peers and report what residual exposure survives the hedge. Given both legs, report the residual.

## Usage

Three invocation modes:

```bash
# Mode 1 — Find short candidate for a long thesis
/parallax-pair-finder NVDA.O long
/parallax-pair-finder NVDA.O long --candidates=3 --with-history

# Mode 2 — Find long candidate for a short thesis
/parallax-pair-finder INTC.O short

# Mode 3 — Evaluate a pair the PM already has
/parallax-pair-finder long=NVDA.O short=AMD.O
/parallax-pair-finder long=NVDA.O short=AMD.O --with-history
```

**Flags:** `--candidates=N` (default 3, suggestion modes only); `--with-history` (adds a 365-calendar-day synthetic spread history with correlation, volatility, peak-relative drawdown and positive-month fraction); `--benchmark=<ticker>` (explicit benchmark after a HALT); `--no-beta` (dollar-neutral only).

**Default selection criterion (v1):** closest peer with worst total score for short candidates; closest peer with best total score for long candidates (same-sector relative-value framing).

## Workflow

Every host interaction below is a host primitive from `parallax-conventions.md` §14 (bindings §14.2, fail-open §14.3). Parallax callables are whatever `discover-tools` returns this session (§0.1). This is a multi-mode skill: Step 1 selects the mode; `references/modes.md` carries each mode's batch tables; the spine is the same.

### Step 0 — Pre-flight

1. Resolve every `_parallax/...` and `references/...` path named in this file to the canonical copy (conventions §0.0 item 1).
2. `discover-tools`: bind every logical tool named in `references/modes.md` (both modes) to the exact callable and schema exposed now.
   <!-- host-note -->
   Claude Code: `ToolSearch` with query `"+Parallax"` before the first Parallax call.
   <!-- /host-note -->
3. Parse `--no-beta` (default false), `--benchmark=<ticker>` (optional nonempty explicit ETF symbol), `--candidates=N` integer 1–5, and `--with-history`; reject invalid/duplicate identities, both legs the same, unknown flags or conflicting selections before billed analysis. Then detect the mode: `<symbol> long` → Mode 1; `<symbol> short` → Mode 2; `long=<symbol> short=<symbol>` → Mode 3; anything else → ask the operator which mode (`ask-operator`).
4. `load-reference` `_parallax/house-view/loader.md`; run §1–§2. If a view is present, capture the load preamble and the sector tilt vector for the Step 5 per-leg §7 surfacing.
5. `load-reference` `_parallax/white-label/integration-pattern.md`; run §2 and record `white_label_active` + `client_name`.
6. `load-reference` `references/residual-math.md` and `references/modes.md`.

### Step 1 — Resolve inputs

RICs per conventions §1 (`get_company_info` empty → try `.O`, then `.N`, then ask). With `--no-beta`, skip all benchmark selection/profile/price calls and both benchmark gates; skip leg price fetches too unless `--with-history` was requested; retain dollar-neutral/factor residual output only. With `--benchmark=`, resolve the explicitly supplied ETF and use it instead of automatic mapping; report its identity and do not silently replace an unavailable explicit benchmark. Otherwise benchmark from the primary leg's `get_company_info.data.market` via the canonical mapping in `references/modes.md` (other markets: `search_etfs(query="MSCI <country name>", market="UNITED STATES")`, where `<country name>` is the `get_company_info.data.market` field value as-is — known alias: `United States` → `USA`; this is the only alias; do not invent others — keep only broad matches per `references/modes.md`'s definition, profile at most 3 via `etf_profile`, pick highest market cap; keep the ordered shortlist for Step 3's fallback). 180-day window: `end_date = today`, `start_date = today − 180 days`.

### Step 2 — Fetch (parallel batches)

Per `references/modes.md`: **Batch A** identification + peer set + macro coverage (`get_company_info`, `export_peer_comparison` (`format="json"`), `list_macro_countries`); **in-process candidate selection** (suggestion) or **score-comparability resolution** (evaluate, with one `get_peer_snapshot(short)` fallback when the short is outside the long's peer set); **Batch B/C** beta inputs — `export_price_series(days=180, format="json")` per equity leg and `etf_daily_price` for the benchmark ETF, one call per benchmark (asset-class split per coverage-matrix); **macro** `macro_analyst(component="tactical")` per distinct leg market; **`--with-history`**: 365-day series per leg.

### Step 3 — Verify

- `export_peer_comparison` failure: retry once, then `get_peer_snapshot(primary)` with comparability marked best-effort.
- A leg with < 90 days of prices: that pair degrades to dollar-neutral sizing only (per-leg degradation, never a whole-skill halt).
- Benchmark empty or < 60 observations: for a canonical-table market, one `search_etfs(query="MSCI <country name>", market="UNITED STATES")` discovery retry (shortlist the broad matches, remove the canonical ticker that just failed, profile at most 3 of what remains, pick highest market cap); for an "(other)" market, retry with the next-highest-market-cap candidate already shortlisted in Step 1 — never rerun the identical search. Retry order and cap per `references/modes.md`: skip any ticker already tried (the initial fetch does not itself count as a retry); profiled candidates by market cap descending, or search order if none has a market cap; then unprofiled broad matches in search order; 3 retries total. No candidate left counts as still empty. Then the **output gate (HARD HALT, gate-shaped per conventions §4.0)** before any beta-neutral ratio renders — refuse, do not degrade:

```
HARD GATE — refuse, do not degrade:
  if NOT no_beta AND (benchmark_series is null OR len(validated_benchmark_prices) < 60):
    ABORT skill output. Render exactly:

      ⚠ Cannot produce beta-neutral hedge ratios.
        Benchmark: <the last ticker tried, or "none" if no ticker was ever fetched> for market <primary_market>
        <if Benchmark ≠ "none": "Returned: N observations from etf_daily_price (need ≥ 60 for stable beta)" — else omit this line entirely>
        Failure path: <which fallback step ran last — initial-fetch / us-listed-search-discovery / shortlist-exhausted / no-broad-match>

      Operator action — pick one:
        (a) Re-run with explicit benchmark: /parallax-pair-finder <symbol> <side> --benchmark=<alt-ticker>
        (b) Run with --no-beta to get dollar-neutral suggestions only (factor / sector residuals still computed)
        (c) Escalate to API team if etf_daily_price coverage for this market is genuinely missing

    DO NOT render Batch D, Batch E, the comparison table, or any per-pair detail.
    DO NOT emit hedge ratios under any other label (no "pair-relative regression" substitution).
```

Failure path values: `initial-fetch` — the first `etf_daily_price` call, against the canonical or Step-1-discovered ticker, returned empty or < 60 observations before any fallback ran. `us-listed-search-discovery` — the canonical-table market's one-time US-listed `search_etfs` fallback ran, but left no untried candidate (including when its only broad match was the ticker already tried) or its retries stopped at the cap. `shortlist-exhausted` — every profiled and unprofiled broad-match candidate on the shortlist was retried and none passed. `no-broad-match` — no fund in the search results passed the broad-match test at any step.

Rationale: a hedge ratio computed against the wrong benchmark is a confidence-building lie; a footnote does not change a PM's sizing decision. The pair-relative regression formula in `references/residual-math.md` §3a is reference math only in v1, not a runtime fallback.

### Step 4 — Compute

Use `pair_math.py` for all price-derived beta/history values (never inline model arithmetic). `write-artifact` a JSON input with decoded tool payloads under `long_prices`, `short_prices`, and `benchmark_prices` (omit benchmark in no-beta mode; use `{}` when no-beta was requested without history). Optional `history_long_prices` and `history_short_prices` hold 365-day history, while beta inputs retain the 180-day window. Then `run-shell`:

```bash
python3 "<skill-dir>/pair_math.py" --input "<run-dir>/pair-input.json"
```

`<run-dir>` is a fresh temporary directory for this run, such as the host's scratch directory. Never use the skill directory or the user's working tree.

Append `--no-beta` and/or `--history` only for the corresponding requested modes. Exit 2 means malformed/insufficient benchmark evidence: follow the benchmark gate or name the invalid input; no ratio. Successful JSON may still have `beta_neutral_ratio: null` with a per-pair reason; preserve that state and emit dollar-neutral-only evidence. The helper aligns both endpoints of dated return intervals, requires at least 89 common intervals, rejects zero benchmark variance, near-zero short beta and nonpositive/nonfinite ratios. Use its actual dates/counts. History with disjoint common intervals or any interval longer than four calendar days is unavailable with the reason; do not annualize sparse observations as daily. This conservative frequency check can exclude longer legitimate exchange closures. History is a raw-price daily-reset synthetic spread index per dollar long, not realized client P&L; it excludes dividends, borrow, fees and FX conversion.

Per `references/residual-math.md`: net factor scores (long − short per pillar), sector and domicile residuals, beta per leg over the 180-day window against the benchmark, beta-neutral ratio = `β_long / β_short`, dollar-neutral 1:1; macro residual as the qualitative difference of the legs' tactical stances; synthetic historical stats under `--with-history`. Price-derived numbers come only from helper output; factor differences follow the documented subtraction of verified scores. Sector and domicile labels do not establish currency or economic neutrality: report each leg's verified listing currency separately and mark absent currency unknown.

### Step 5 — Compose

Fill **Output Format** below in order for the detected mode: House View Preamble per loader.md §5.1; Branding Header per integration-pattern.md §5; per-leg §7.3 banner and one §7.1 note per pair via `render_view_conflict()` when a view is active; the score-comparability flag always; the liquidity caveat always; `parallax-conventions.md §9.2` disclosure; disclaimer per loader.md §5 rule 5 when a view is active, otherwise the bespoke pair-finder disclaimer below; audit entry per loader.md §6.1 once per invocation.

### Step 6 — Render (deterministic gate, mandatory)

`write-artifact` the complete drafted report to a new `<draft-path>`, then `run-shell` the shared gate with this skill's key, both per conventions §10.3:

```
python3 "<skill-dir>/../_parallax/render_gate.py" --skill pair-finder --input "<draft-path>"
```

Write the draft once and never modify it in place, not even to fix one word. If the report needs a change after the draft is written, run the command above on that draft unchanged (ignore that output), then write the corrected report to a fresh path and run the command on it (conventions §10.3).

The entire final message is that command's stdout (or, on a HALT, exactly the gate message). The stderr `[render-gate] WARN:` line is diagnostics: never include it. If `run-shell` is absent, apply conventions §14.3 (render-gate row; without the arithmetic helper, beta/history are UNVERIFIED and no beta-neutral ratio is emitted). No Step 7.

## Output Format

**Begin the response immediately with the rendered report — no preamble.** In suggestion mode the first expected line is `#### 1. Closest Match` (or the HARD HALT message); in evaluate mode it is the **Pair** line; the House View Preamble / Branding Header precede either when active.

**House View Preamble** (only if view active) — render per loader.md §5 rule 1 at the very top, before the mode-specific output. Per loader.md §5.1.

**Branding Header** (only if `white_label_active` AND `client_name != ""`) — single line immediately below the House View Preamble (or at the very top if no view): `**<client_name>** pair finder`. Logo handling per integration-pattern.md §5: empty path → text only; URL → embed; absolute local (`/` or `~`) → skip embed and append `Logo on file: <basename>` to About This Report.

### Suggestion mode (Mode 1 / Mode 2)

Tiered: closest match → comparison table → per-pair detail.

#### 1. Closest Match (top of output)

One line naming the candidate that ranks first on the numbers, then the fixed line below it:

> **Closest match on the numbers: `<long>` / `<short>` (rank 1 of N).** Cleanest residual: `<one-line idiosyncratic thesis>`. Same reported sector `<sector>` (economic/portfolio neutrality not established); net factor tilt: `<top-2 factor residuals>`.
>
> This is a comparison of exposures, not a trade idea.

If only one candidate viable (e.g., others lacked beta history): say so explicitly.

#### 2. Comparison table

| Rank | Long | Short | Net Total | Net Value | Net Quality | Net Momentum | Net Defensive | Net Tactical | Sector Resid. | Domicile Resid. | $-neutral | β-neutral | Idiosyncratic Thesis |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | NVDA.O | ARM.O | +2.7 | +1 | +1 | +2 | +5 | +3 | 0 | 0 | 1:1 | 0.94:1 | Long defensive moat vs ARM royalty risk |
| 2 | ... | ... | ... | ... | ... | ... | ... | ... | ... | ... | ... | ... | ... |

(Sector residual is "0" when both legs share the same sector. Domicile residual is "0" when both share the same `market` field.)

#### 3. Per-pair detail (one block per candidate)

For each candidate, render:

- **Pair identification**: long ric + name + sector/industry; short ric + name + sector/industry; market cap ratio
- **Net factor scores**: 5-pillar table (long − short for each)
- **Sector / domicile residual**: "Both legs report `<sector>` / `<industry>` / `<market>`" when verified labels match; matching labels do not establish economic neutrality.
- **Macro residual**: from `macro_analyst` — primary market regime stance. A shared country stance does not prove that market or macro exposure cancels. Dollar-neutral 1:1 is not market-neutral: under `--no-beta`, market-beta exposure is unassessed; never claim it is hedged or largely nets out.
- **Hedge ratios** (arithmetic, never a suggested position size):
  - Dollar-neutral: 1:1 notional
  - Beta-neutral: `<ratio>` dollars short per dollar long (β_long / β_short = `<num>`)
- **Idiosyncratic thesis residual**: 1-2 sentence narrative — "After this pair, you are net long `<top factor>` and `<sector/macro>`; the bet is `<plain English>`."
- **(`--with-history` only)** Historical price-return correlation `<corr>`, synthetic spread vol `<vol>` annualized, peak-relative max drawdown `<dd>`, positive-month fraction `<hr>` (including partial months), with the helper basis/cost exclusions.

#### 4. Mandatory disclaimers (bottom)

- *Liquidity caveat: hedge ratios assume executable liquidity. Average daily volume, short borrow, and float are not validated by Parallax — verify externally before sizing.*
- *Score comparability flag* (suggestion mode: "same_universe — single peer-comparison call", except "cross_universe — best-effort comparable" when the Unflagged own row rule in Step A.5 applies or when the export failed and the `get_peer_snapshot` fallback supplied the peer set; evaluate mode: render the flag from Step A.5).
- The disclaimer in `## Disclaimer` below. It is this skill's own wording and replaces the generic §9.1 text, per the bespoke-disclaimer carve-out in `_parallax/parallax-conventions.md` §9.1.

### Evaluate mode (Mode 3)

Single-pair report — no comparison table:

- **Pair**: `<long>` / `<short>` — sector / industry / market for each
- **Net factor scores** (5-pillar table)
- **Sector residual** (== 0 if same sector, else "cross-sector exposure: `<long_sector>` long / `<short_sector>` short")
- **Domicile / currency residual** (same domicile only when verified markets agree; list verified currencies separately, marking unknowns; same market never proves currency-neutrality)
- **Macro residual** (per-leg regime stance + delta if cross-market)
- **Hedge ratios**: dollar-neutral and beta-neutral (arithmetic, never a suggested position size)
- **Idiosyncratic thesis residual** (1-2 sentences)
- **(`--with-history`)** Synthetic spread history (helper basis and actual dates)
- **Score comparability flag** (always render — same_universe or cross_universe)
- The line `This is a comparison of exposures, not a trade idea.`, then the liquidity disclaimer and the standard disclaimer

### About This Report (always present, bottom of output)

One line stating branding state per integration-pattern.md §7 markdown column (render per table; do not collapse). If a logo was skipped per the Branding Header rule, append `Logo on file: <basename>` as a second About This Report line.


## Failure modes

- Mode not detectable: ask, do not guess.
- Benchmark unavailable after discovery: the HARD HALT message with the three operator options; no comparison table, no per-pair detail.
- Leg with insufficient history: dollar-neutral only for that pair, stated in its row.
- Cross-universe scores in evaluate mode: the comparability flag renders prominently.
- Macro market uncovered: "macro context unavailable for this market".
- House-view banner states `malformed` / `expired` / `critical`: the banner renders verbatim (conventions §0.3 item 4).
- Host lacks a primitive: conventions §14.3, per primitive.

## Done when

- First line is the House View Preamble, the Branding Header, or the mode's first section (`#### 1. Closest Match` in suggestion mode; the Pair line in evaluate mode).
- No beta-neutral ratio rendered unless the benchmark series passed the gate; every degraded pair says why.
- Score-comparability flag and liquidity caveat present; when a view is active, the `view_status` banner appears verbatim and the audit entry is appended once.
- The render gate ran and the reply is its stdout (or the §14.3 note is present in About This Report).
- `parallax-conventions.md §9.2` disclosure and the §9.1-family disclaimer are present; expected spend stated in About This Report, computed per Gotchas.

## Disclaimer

**AI-interaction disclosure (required regardless of view state):** Render `parallax-conventions.md §9.2` immediately above the disclaimer below.

If active view: use the view-aware disclaimer per loader.md §5 rule 5. Otherwise:

*This is informational analysis based on Parallax factor scores. Hedge ratios assume executable liquidity; ADV, short borrow, and float are not validated by Parallax — verify externally before sizing. All outputs should be reviewed by qualified professionals before any investment decisions.*
