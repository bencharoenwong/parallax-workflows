---
name: parallax-ai-greenblatt
description: "Applies Joel Greenblatt's Magic Formula (per 'The Little Book That Beats the Market', 2006; academic replication Gray & Carlisle 2012) to Parallax data. Two modes: universe mode returns a top-decile ranked basket; ticker-check mode reports whether a single stock falls in the top decile of the sampled query/composite-selected peer cohort by combined ROC + earnings yield rank. Third-person framing, book citation, AI-inferred from public information. NOT financial advice. NOT personalized. Accepts no args (universe mode) or a single ticker. NOT for portfolio-level health check (use /parallax-portfolio-checkup). Other lenses: /parallax-ai-buffett, /parallax-ai-klarman, /parallax-ai-soros, /parallax-ai-ptj. For all five profiles simultaneously use /parallax-ai-consensus."
---

<!-- white-label: integration-pattern.md -->

# Parallax AI Greenblatt Profile

## When not to use

- Bottom-up factor scoring without the mechanical formula → use /parallax-ai-buffett
- Balance-sheet-first special situations → use /parallax-ai-klarman
- Top-down macro analysis → use /parallax-ai-soros
- Trend-following + macro overlay → use /parallax-ai-ptj
- Cross-profile consensus → use /parallax-ai-consensus
- Full due diligence → use /parallax-due-diligence
- Running backtests (not covered by Parallax workflows)

## Gotchas

- Preserve the requested RIC(s), each observation’s source as-of date and unavailable fields. Generation time is not a substitute for a missing data date. Any handoff carries this provenance; a prior rendered profile is not a fresh or independent observation.

- Expected Parallax spend: **5 + 0.05R + 0.05K + 0.1P + 0.05I credits** before expansion/retry, where R = returned candidates checked for sector (before the cap), K = selected ratio reads (≤30), P = snapshots (3 universe / 1 ticker-check), I = 1 for the ticker identity read, else 0. At R=K=30: **8.30 universe / 8.15 ticker-check**. Comma-separated info bills per symbol. A failed whole batch is uncharged; single-symbol fallback costs 0.05 per successful symbol, replacing that failed batch rather than adding a one-credit surcharge. An under-10-name expansion can add a successful universe call (5) plus its successful metadata/ratio reads; report actual calls and any extra identity-resolution reads (`_parallax/token-costs.md`).
- JIT-load `_parallax/parallax-conventions.md`, `_parallax/AI-profiles/profile-schema.md`, `_parallax/AI-profiles/output-template.md`, `_parallax/AI-profiles/profiles/greenblatt.md` — Step 0.
- Universe mode is the default with no ticker; ticker-check mode with exactly one. `build_stock_universe` is a free-text relevance search with no sector-exclusion parameter — it does NOT enforce Greenblatt's financials/utilities exclusion itself. Step 2.2 enforces it instead: a `get_company_info` batch call reads each candidate's `sector` and drops Financials and Utilities names before the top-30 cap.
- `build_stock_universe` is async and broad queries time out: queries MUST be sector-scoped (default `"US large-cap consumer staples"`); a broad request runs sector-by-sector and merges.
- NEVER use first-person impersonation — always "Greenblatt-style" or "Magic Formula". Disclaimer verbatim with "Joel Greenblatt" for [Investor]. Public book + academic replication only — no `get_assessment`, no `score_total`.
- Apply `_parallax/white-label/integration-pattern.md` §2 (load), §5 (Branding Header), §7 (About This Report).

Applies Joel Greenblatt's Magic Formula (ROC rank + earnings yield rank, combined, top decile) to Parallax data.

## Usage

```
/parallax-ai-greenblatt                    # universe mode — default US large-cap consumer-staples sample
/parallax-ai-greenblatt AAPL               # ticker-check mode — is AAPL in the top decile?
/parallax-ai-greenblatt AAPL.O             # RIC format also accepted
```

## Workflow

Every host interaction below is a host primitive from `parallax-conventions.md` §14 (bindings §14.2, fail-open §14.3). Parallax callables are whatever `discover-tools` returns this session (§0.1). This dispatcher is generic — all differentiation lives in the profile spec; the contract is `_parallax/AI-profiles/profile-schema.md` §2.

### Step 0 — Pre-flight

1. Resolve every `_parallax/...` path named in this file to the canonical copy (conventions §0.0 item 1).
2. `load-reference` `_parallax/parallax-conventions.md`, `_parallax/AI-profiles/profile-schema.md`, `_parallax/AI-profiles/output-template.md`, `_parallax/AI-profiles/profiles/greenblatt.md`.
3. `discover-tools`: bind every tool in the profile's `tool_sequence` to the exact callable and schema exposed now.
   <!-- host-note -->
   Claude Code: `ToolSearch` with query `"+Parallax"` before the first Parallax call.
   <!-- /host-note -->
4. `load-reference` `_parallax/white-label/integration-pattern.md`; run §2 and record `white_label_active` + `client_name`.

### Step 1 — Resolve inputs

Mode: no ticker → **universe mode**; exactly one → **ticker-check mode**; more → reject: "Greenblatt profile takes zero or one ticker. For multi-ticker checks use /parallax-ai-consensus." Ticker-check: resolve the RIC per conventions §1 and `call-tool` `get_company_info` for sector/industry. If the target's own `sector` is Financials or Utilities, the Magic Formula's ROC/EY metrics don't fit that capital structure (Greenblatt's own exclusion rule): return `"Greenblatt-style profile does not apply to <ticker> — sector <sector> is excluded by Greenblatt's financials/utilities rule."` and decline to render a verdict; treat the profile as `skipped` in /parallax-ai-consensus, same as `INSUFFICIENT_UNIVERSE`.

### Step 2 — Fetch (parallel batches)

1. `call-tool` `build_stock_universe` with a sector-scoped query — universe mode: the default or `--universe "<theme>"`; ticker-check: a peer universe derived from the ticker's sector (e.g. Technology Hardware → `"US large-cap technology hardware"`). A `status: "running"` reply is not a timeout: check that job per conventions §4 and never start a second job while it runs. If the job failed, or is still running after the §4 budget, return `INSUFFICIENT_UNIVERSE`, no verdict, with the `job_id` of a running job so the user can check it later. Never start a replacement or narrower universe job.
2. `call-tool` `get_company_info` once with every returned candidate as a comma-separated batch; read each hit's `sector` and drop any candidate whose sector is Financials or Utilities (Greenblatt's own exclusion rule — `build_stock_universe` has no sector parameter, so this step is what enforces it). The batch either returns a row per symbol or fails as a whole (one unresolvable symbol returns `success: false`, status 400); if it fails, re-query each candidate individually with a single-symbol `get_company_info` and apply the same rule — drop Financials/Utilities and drop any candidate whose `sector` cannot be read (fail closed). Note both dropped counts (excluded sector, unreadable sector) for the methodology footer.
3. Cap the filtered universe at the top 30 by `composite_score`. In ticker-check mode, explicitly retain the resolved target: if absent from that sample, use the top 29 eligible other names plus the target. Deduplicate by verified RIC. Fetch target financials even when the search did not return it. The target counts once in the ranking denominator. This is a sampled cohort selected by search/composite score, not a complete sector or US universe; state the query, exclusions, selection rule and actual N.
4. `call-tool` `get_financials(statement=ratios)` for every selected name, including the target, together (ROC via `return_on_invested_capital` when direct ROC is absent; label that proxy). Earnings yield = `1 / enterprise_value_ebit` only for a finite positive denominator. Missing/nonfinite ROC or missing/nonfinite/nonpositive EV/EBIT makes the name unrankable in this screen, not an attractive positive-yield pass. Drop unrankable peers with reasons; an unrankable target returns `skipped` with `Target rank unavailable`, never `no_match`.
5. Universe mode: `get_peer_snapshot` for the top-3 basket members (pedagogy). Ticker-check: `get_peer_snapshot` on the target.

### Step 3 — Verify

Cross-validation gate per `profile-schema.md §2 Step 2`: `target_company` (top level; no `name` field — peers are `comparison[].company`) against `get_company_info.data.name`; refuse to render on mismatch (ticker-check: the target; universe: each top-3 member). Names whose `get_financials(ratios)` failed are dropped from the ranking and the coverage loss noted in the methodology footer. A universe under 10 names is expanded once, else `INSUFFICIENT_UNIVERSE`.

### Step 4 — Compute

Rank each eligible candidate on ROC and earnings yield independently; sum ranks and sort ascending. Report the tie convention and final sampled N. Universe mode: top 10% of this cohort (3 of 30 when N=30), not the entire market. Ticker-check: use the target's rank within that same cohort; top 10% → `match`, top 25% → `partial_match`, below → `no_match`. Do not compute a target percentile when its metrics or the minimum cohort are unavailable; return `skipped` instead. Thresholds are unchanged.

### Step 5 — Compose (render through the output template)


**Universe mode output:**

```
Greenblatt-style basket (Magic Formula)
Source: Greenblatt, J. (2006). The Little Book That Beats the Market.
Secondary: Gray, W., Carlisle, T. (2012). Quantitative Value.

Universe: <query>
Universe size: <N>

Top decile by combined ROC + earnings yield rank:

| Rank | Ticker  | ROC rank | EY rank | Combined | Sector          |
|------|---------|----------|---------|----------|-----------------|
| 1    | XXX.N   | 2        | 5       | 7        | Consumer Disc.  |
| 2    | YYY.O   | 4        | 3       | 7        | Technology      |
| ...  | ...     | ...      | ...     | ...      | ...             |

Workflow derived from: Greenblatt, J. (2006). The Little Book That Beats the Market; Gray & Carlisle (2012).
Last anchor-tested: 2026-04-06 (CSCO.O, MSFT.O, NVDA.O)
Tool sequence: build_stock_universe, get_company_info (sector filter), get_financials(ratios) × N, get_peer_snapshot × N
Dropped: <n> excluded sector, <n> unreadable sector
Parallax credit estimate: <actual successful reads; 8.30 universe / 8.15 ticker-check at R=K=30 before expansion/retry; formula in Gotchas>

---
This output is an AI-inferred interpretation of Joel Greenblatt's approach, derived solely from publicly available information — the cited source, Parallax factor data, and Parallax's public methodology. It is produced by the Parallax AI Investor Profiles framework. It is not financial advice, not personalized, not endorsed by Joel Greenblatt or his representatives, and not a recommendation to buy or sell any security. For illustrative and educational use only. Past characterization does not guarantee future relevance. Please consult a qualified financial advisor before making investment decisions.
```

**Ticker-check mode output:**

```
Greenblatt-style profile applied to <ticker>
Source: Greenblatt, J. (2006). The Little Book That Beats the Market.

Sampled peer cohort: <query, composite-score selection, target inclusion and exclusions>
Universe size: <N>

<Ticker> ranking:
  ROC rank:            <R> of <N> (<percentile>th percentile)
  Earnings yield rank: <R> of <N> (<percentile>th percentile)
  Combined rank:       <R> of <N> (<percentile>th percentile)

Profile fit: <match/partial_match/no_match> — <ticker> is in the [top 10% | top 25% | below top 25%] of the peer universe by Greenblatt combined rank.

Verdict sensitivity: combined rank sits at the <percentile>th percentile, <D> positions from the [top-10% match | top-25% partial] cutoff; the verdict flips to the adjacent tier if the combined rank crosses that boundary.

Workflow derived from: Greenblatt, J. (2006). The Little Book That Beats the Market; Gray & Carlisle (2012).
Last anchor-tested: 2026-04-06 (CSCO.O, MSFT.O, NVDA.O)
Tool sequence: get_company_info (target), build_stock_universe, get_company_info (sector filter), get_financials(ratios) × N, get_peer_snapshot
Dropped: <n> excluded sector, <n> unreadable sector
Parallax credit estimate: <actual successful reads; 8.30 universe / 8.15 ticker-check at R=K=30 before expansion/retry; formula in Gotchas>

---
This output is an AI-inferred interpretation of Joel Greenblatt's approach, derived solely from publicly available information — the cited source, Parallax factor data, and Parallax's public methodology. It is produced by the Parallax AI Investor Profiles framework. It is not financial advice, not personalized, not endorsed by Joel Greenblatt or his representatives, and not a recommendation to buy or sell any security. For illustrative and educational use only. Past characterization does not guarantee future relevance. Please consult a qualified financial advisor before making investment decisions.
```

### Step 6 — Render — Emit

**Steps 1–6 are silent.** Perform the ticker resolution, cross-validation, scoring, threshold logic, and verdict computation internally — none of that working appears in your reply. Your **entire visible response consists only of the selected Step 6 rendered template plus every required Output addition below**. In universe mode, the analytical template begins at the Header line `Greenblatt-style basket (Magic Formula)`; in ticker-check mode, it begins at `Greenblatt-style profile applied to <ticker>`. Before the analytical Header, render only the leading white-label elements required by `integration-pattern.md` §5, in its prescribed order, including a URL logo and the conditional Branding Header when applicable. If no leading white-label element applies, the mode-specific analytical Header is the absolute first output. The About This Report footer, AI-interaction disclosure, and standard disclaimer remain required parts of the visible response in the positions specified below. In both modes, do NOT add `**Step N**` labels, "Cross-validation passed", "All data verified", a "Let me…" preamble, or any other workflow narration.


## Output additions (white-label branding + §9.2 disclosure)

These additions apply to the rendered output ABOVE in addition to the persona-specific disclaimer shown in the output example. They are required regardless of view state.

### Pre-Render — Load white-label branding

Load `_parallax/white-label/integration-pattern.md` §2 and compute `white_label_active` + `client_name` per that section. Apply §5 (Branding Header) and §7 (About This Report) when composing the Output Format.

- **Branding Header** (only if `white_label_active` AND `client_name != ""`) — single line at the very top of the rendered output: `**<client_name>** Greenblatt-style screen`. Logo handling per integration-pattern.md §5.
- **About This Report** (always present): one line stating branding state per integration-pattern.md §7. If a logo was skipped, append `Logo on file: <basename>` as a second About This Report line.

**AI-interaction disclosure (required regardless of view state):** Render `parallax-conventions.md §9.2` immediately above the disclaimer below. The persona-specific disclaimer in the output example characterizes the source of the framing; the §9.2 banner characterizes the LLM-generated synthesis itself.

Render the standard disclaimer verbatim from `parallax-conventions.md` §9.1.

## Failure modes


If `build_stock_universe` returns fewer than 10 names, the top-decile calculation is unreliable. Expand the universe query once; if expansion fails, return `INSUFFICIENT_UNIVERSE` and decline to render a verdict. In ticker-check mode, this means the /parallax-ai-consensus meta-skill should treat the profile as `skipped`.

If `get_financials(ratios)` fails for a subset of universe members, drop those names from the ranking and note the coverage loss in the methodology footer.


## Done when

- The reply begins at the analytical Header (or the white-label header when active) and contains only the rendered template plus the Output additions; no workflow narration.
- The cross-validation gate passed, or the exact refusal message was emitted and nothing else rendered.
- The verdict line, the citation, the methodology footer with tool sequence and credit cost, the persona disclaimer verbatim, `parallax-conventions.md §9.2` disclosure and the §9.1 disclaimer are present.
- Expected spend stated (Gotchas).
