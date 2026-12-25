---
name: parallax-morning-brief
description: "Fund manager morning brief: market regime, macro outlook, portfolio health, and key holding news via Parallax MCP tools. Provide portfolio as [{symbol, weight}] in RIC format. NOT for individual stock analysis (use /parallax-stock-review), not for client portfolio review (use /parallax-client-review), not for a desk-wide call list across many books (use /parallax-desk-call-list), not for retail health checks (use /parallax-portfolio-checkup), not for backtesting."
---

<!-- white-label: integration-pattern.md -->

# Morning Brief

## When not to use

- Single stock analysis → use /parallax-stock-review or /parallax-deep-dive
- Running backtests (not covered by Parallax workflows)
- Client portfolio review → use /parallax-client-review
- Retail investor health check → use /parallax-portfolio-checkup
- Multiple client books / desk-wide morning call list → use /parallax-desk-call-list
- Thematic screening → use /parallax-thematic-screen

## Gotchas

- Expected Parallax spend (`_parallax/token-costs.md`): `0.05 + 0.05I + 0.1E + 0.1H + 5K + Σ macro_cost` credits: telemetry, I identity reads, E equity snapshots, H redundancy lookups and K news jobs (top-N plus at most one mover). With I=E=H=10, K=3 and one ordinary macro summary: **22.55 credits**; three ordinary markets: **32.55**; a mover adds 5. No-component macro summaries cost 5 normally, up to 50 per market on overview reassembly. Add 0.1 per successful ETF classification probe when needed, and 0.1 per selected successful holding in each V1/split-group call actually made. Portfolio lookups bill zero-weight holdings too, cap at 100, and quick scores defaults to 50.
- JIT-load `_parallax/parallax-conventions.md` for §0.0 pre-flight, §0.2 (`macro_analyst` takes `market`, not `country`), §1 RIC resolution and coverage fallback, §2 identity cross-check, §3 parallel execution, §4/§5 fallbacks, §11 sensitivity, §12 framing, §14 host primitives, §15 translation.
- JIT-load `_parallax/house-view/loader.md` FIRST; if a view is present follow §2, §3, §4, §5, §6. The brief uses the view to (a) frame the Macro Snapshot in view language, (b) note holdings in regions or sectors the view leans against, (c) list the holdings that the view excludes under Items to Review.
- The `macro_analyst` summary call returns every component inline including tactical — never make per-component calls.
- Health flags per `parallax-portfolio-checkup/references/health-flags.md` apply here (flag-level only; no Health Status badge).
- Apply `_parallax/white-label/integration-pattern.md` §2 (load), §5 (Branding Header), §7 (About This Report, with the unconditional currency line).
- A `lang=` value other than `en` makes Step 7 mandatory (conventions §15).

Generate a structured fund manager morning brief by orchestrating Parallax MCP tools.

## Usage

```
/parallax-morning-brief [{"symbol":"AAPL.O","weight":0.25},{"symbol":"MSFT.O","weight":0.20},{"symbol":"JPM.N","weight":0.15},{"symbol":"JNJ.N","weight":0.15},{"symbol":"XOM.N","weight":0.25}]
/parallax-morning-brief [{"symbol":"AAPL.O","weight":0.25},{"symbol":"MSFT.O","weight":0.20}] market=Japan top_n=5 lang=th register=retail
```

Optional after the portfolio JSON: `market=Japan`, `top_n=5`, `lang=<code>` (`en` default; `zh-CN`, `zh-TW`, `zh-HK`, `th`, `vi-VN`, `ar-SA`), `register=retail` (passed only when translation is requested).

## Workflow

Every host interaction below is a host primitive from `parallax-conventions.md` §14 (bindings §14.2, fail-open §14.3). Parallax callables are whatever `discover-tools` returns this session (§0.1).

### Step 0 — Pre-flight

1. Resolve every `_parallax/...` path named in this file to the canonical copy (conventions §0.0 item 1).
2. `discover-tools`: bind every logical tool named anywhere in this workflow (Step 2 and the Step 3 V1 fallback) to the exact callable and schema exposed now.
   <!-- host-note -->
   Claude Code: `ToolSearch` with query `"+Parallax"` before the first Parallax call.
   <!-- /host-note -->
3. Parse args: holdings JSON; `market=` (optional explicit macro lens; otherwise relevant verified-holding home markets per §6, cap 3); `top_n=` (default 3); `lang=`; `register=`.
4. `load-reference` `_parallax/house-view/loader.md`; run §1–§2. If a view is present, capture tilt vector, excludes, prose excerpt (narrative voice) and macro_regime. On §2 failure run without the view.
5. `load-reference` `_parallax/white-label/integration-pattern.md`; run §2 and record `white_label_active` + `client_name`.

### Step 1 — Resolve inputs

Validate holdings: RIC format (plain tickers → conventions §1), weights ~1.0; fund/OEIC identifiers get the §1 not-covered message and are dropped with a note. Classify instrument type from supplied verified identifiers and a discovered asset-type capability when needed: only a validated successful ETF profile establishes ETF; only the documented explicit no-profile/not-in-ETF-universe coverage response plus independently verified listed-equity identity supports the equity route. Timeout, generic error, null/empty or malformed response means type unknown, never equity by default. Fund/OEIC identifiers remain unsupported per conventions §1. Name unknown/unsupported holdings and original weight share; do not call equity-only enrichment for ETF/fund/unknown holdings or invent look-through. Top-N news set = the N largest verified equity holding weights (available after instrument-type verification), plus at most one mover chosen in Step 2.

### Step 2 — Fetch (parallel batches)

**Pre-call** — `call-tool` `get_company_info` per holding, all N in parallel in ONE turn (instant; one symbol per call, so one bad symbol cannot fail the others). Each response is the **ground-truth oracle** for its holding (loader.md §5 rule 3; conventions §2) and records `expected_name`. A call that still fails after the §0.1 retry classification leaves that holding unverified (Step 3).

Mover rule: consider verified equities only, with a dated latest completed-session quote; undated/stale/misaligned changepercent is not a mover trigger. Parse the `changepercent` of each holding whose `get_company_info` call succeeded as a float in percent units (`"-5.73"` = -5.73%); a missing or unparseable value makes the holding ineligible. Among holdings outside the top-N set, take the largest absolute move (ties → larger weight). If it is ≥ 3.0%, add that holding to the news set. Its Holding News paragraph states the move as the last session's change.

**Batch A** — `call-tool` ALL rows in ONE turn; per-holding rows fan out N-wide inside the same turn (a sequential loop is the largest latency leak in this skill):

| Tool | Parameters | Notes |
|---|---|---|
| `get_telemetry` | fields: regime_tag, signals, commentary.headline, commentary.mechanism, divergences | Market regime |
| `macro_analyst` | each covered relevant market inferred from the verified holdings (cap 3), or the explicitly requested market lens; no component | Macro summary with tactical inline |
| `get_peer_snapshot` | per verified equity holding, all N in parallel | **Primary equity scoring source** (V2); ETFs and unknowns stay named/unscored; aggregated client-side per loader.md §3b |
| `check_portfolio_redundancy` | `holdings` | Overlap detection |

`quick_portfolio_scores` is NOT in Batch A; it is the Step 3 V1 fallback only.

**Batch A2** — paid async news. After the Step 3 cross-validation, `call-tool` `get_news_synthesis` once per news-set holding (top-N plus any mover) that passed cross-validation, all in ONE turn (async 30–90 s; never blocks output, §5). Never fire it in the same turn as `get_peer_snapshot` (conventions §3): a paid async job bills on success, so a holding that later fails the check would already have billed. A ⚠ MISMATCH or unverified holding gets no news call; its news is unavailable with the reason "identity cross-check failed".

### Step 3 — Verify

- Run cross-validation as soon as Batch A returns, then start Batch A2.
- Cross-validation per conventions §2 / loader.md §5 rule 3: `get_peer_snapshot.target_company` vs `get_company_info.data.name` (nested under the response's `data` object, not a top-level field); mismatches are ⚠ MISMATCH and excluded from aggregates.
- A holding whose `get_company_info` call failed has no oracle: it is unverified, excluded from every aggregate, and listed in Ground-truth Integrity with status `unverified — company-info lookup failed`. If no holding has an oracle, skip the scoring ladder below and render Portfolio Factor Tilt as unavailable.
- Scoring ladder, first tier whose precondition holds. V2 coverage = weight share of holdings with a non-empty snapshot that passed cross-validation, over non-cash weight (conventions §4 "Portfolio scoring coverage"). **V2** (coverage ≥ 50%) → aggregate per loader.md §3b, no V1 call. **V1** (coverage < 50%) → on verified equities only, coverage still against the original input book's non-cash weight; `call-tool` `quick_portfolio_scores` once, cross-validate its `holdings_analyzed[].company_name` values against the cached per-holding `get_company_info` names (holdings without an oracle stay excluded), and re-derive each mismatched holding's score from its cached Batch A `get_peer_snapshot` `comparison[]` row (no new call): the `is_target: true` row when that snapshot passed cross-validation (the endpoint may drop the exchange suffix, e.g. `HPE` for `HPE.N`), otherwise scores unavailable; a snapshot that failed cross-validation is never a score source. **Split-and-merge** (V1 coverage also < 50%) → per `parallax-portfolio-checkup/references/health-flags.md` "Mixed-Exchange Fallback". The V1 and split-and-merge tiers re-score only holdings with an oracle; if those holdings carry < 50% of the non-cash weight, skip both tiers and render the V2 aggregate marked partial.
- Failed or empty calls: §0.1 retry classification, then §4. News still pending at compose time: the pending note goes inside that holding's paragraph (§5), never above the report.

### Step 4 — Compute

No deterministic helper. Evaluate the five health flags over trusted holdings per `parallax-portfolio-checkup/references/health-flags.md` (Low Score ≤ 5.0, Concentration >15% / >45% top-3, Redundancy ≥ 2 pairs, Value Trap ≤ 3.0, Macro Misalignment). If a view is active: note holdings in a region or sector that the view leans against, per loader.md §3 "Checking a book against the view", and flag holdings on `tilts.excludes` for Items to Review. This brief takes no policy, so every tilt is Direction only. Render no House View Alignment table: state the tilt and the current weight in Redundancy & Alignment Alerts, and no adjusted weight. **Conditional drift pointer:** if the alignment check above finds ≥3 holdings whose factor exposure conflicts with the view's tilts, append one line to Items to Review: "Consider running /parallax-judge-house-view for a full drift analysis (≥3 holdings show view-conflict signals)." Do NOT auto-invoke the judge from morning-brief — the one-liner is a pointer, not an action; this brief already fans out the macro call the judge would repeat.

### Step 5 — Compose

Fill **Output Format** below in order, under 800 words: House View Preamble per loader.md §5.1; Branding Header per integration-pattern.md §5; Verdict sensitivity per §11 by reference (flag-level wording only); `parallax-conventions.md §9.2` disclosure; disclaimer per loader.md §5 rule 5 when a view is active, otherwise `parallax-conventions.md §9.1`; audit entry per loader.md §6.

### Step 6 — Render (deterministic gate, mandatory)

`write-artifact` the complete drafted report to a new `<draft-path>`, then `run-shell` the shared gate with this skill's key, both per conventions §10.3:

```
python3 "<skill-dir>/../_parallax/render_gate.py" --skill morning-brief --input "<draft-path>"
```

Write the draft once and never modify it in place, not even to fix one word. If the report needs a change after the draft is written, run the command above on that draft unchanged (ignore that output), then write the corrected report to a fresh path and run the command on it (conventions §10.3).

The entire final English message is that command's stdout, or the sole input to Step 7. The stderr `[render-gate] WARN:` line is diagnostics: never include or translate it. If a no-anchor WARN appears, fix the opening first (conventions §10.3). A word-cap WARN alone means the brief body ran over 800 words: shorten the draft, write it to a fresh `<draft-path>`, and run the gate once more. Run at most one shortening pass. If the second run still warns, add `Length: over the 800-word cap.` to the draft's About This Report, write it to a fresh `<draft-path>`, and run the gate a final time; that run's WARN is expected, and its stdout is the reply. Degraded-state notes go inside their section. If `run-shell` is absent, apply conventions §14.3 (render-gate row).

### Step 7 — Translate (conditional)

Only when `lang=` is present and not `en`. Translate per `parallax-conventions.md` §15 (routing block §15.2, failure footers §15.3, disclaimer boundary check §15.4, audit `notes` on a boundary event). Body is the gated Step 6 stdout including About This Report, the §9.2 disclosure and the disclaimer; never run the gate on translated text; pass `register: retail` only when supplied.

## Output Format

Present as a structured morning brief, under 800 words:

- **House View Preamble** (only if view active) — 1-line summary per loader.md §5 rule 1 (preamble). Per loader.md §5.1 the preamble goes at the very top — it precedes the Branding Header.
- **Branding Header** (only if `white_label_active` AND `client_name != ""`) — single line immediately below the House View Preamble (or at the very top if no view): `**<client_name>** morning brief`. Logo handling per integration-pattern.md §5: empty path → text only; URL → embed; absolute local (`/` or `~`) → skip embed and append `Logo on file: <basename>` to About This Report.
- **Market Regime & Signals** (2-3 sentences; if view active, note alignment/divergence with view's regime call)
- **Macro Snapshot** (bullet points)
- **Ground-truth Integrity** (only render if any mismatch or unverified holding — table: `input_ticker`, `returned_name`, `expected_name` (`—` when the oracle failed), status. Per loader.md §5 rule 3, a mismatched holding's per-holding scores are re-derived from the `get_peer_snapshot.comparison[]` row whose `symbol` matches the input ticker, otherwise marked "scores unavailable".)
- **Portfolio Factor Tilt** (state original-book verified equity weight coverage; ETF/fund/unknown factor coverage unavailable, not zero or healthy. Table: VALUE, QUALITY, MOMENTUM, DEFENSIVE scores aggregated over TRUSTED holdings only; mismatched and unverified holdings are excluded from the aggregate and say so; if view active, add column showing view-target factor)
- **Redundancy & Alignment Alerts** (only if flagged or noted; include View Leans Against / View Excluded if view active)
- **Verdict sensitivity** (render when any numeric health flag sits near its published cutoff): the 1-2 nearest-boundary flags and their trigger/clear arithmetic per `parallax-portfolio-checkup/references/health-flags.md` "Verdict sensitivity" (§11 by reference). Morning-brief renders no Health Status badge — state flag-level conditions only; do not use the tier-ladder language.
- **Holding News** (one paragraph per holding)
- **Items to Review** (first each holding with a flag or a View Excluded result above, or fetched as the day's mover, largest weight first, with the finding that put it here; then any portfolio-level flag; then macro signals. Label holdings "flagged for further review". View Leans Against alone puts no holding on this list. Give no trade, target weight or trade size. Render the informational preface and status labels per `parallax-conventions.md` §12)
- **About This Report** (always present): one line stating branding state per integration-pattern.md §7 markdown column (render per table; do not collapse), plus the unconditional §7 currency line: `Currency: figures as reported by source data; no base-currency conversion applied.` When Step 3 left the V2 tier, add one line naming the scoring tier used (V1 or split-and-merge) and the weight coverage. If a logo was skipped per the Branding Header rule, append `Logo on file: <basename>` as a further About This Report line.

Lead with what matters.

**AI-interaction disclosure (required regardless of view state):** Render `parallax-conventions.md §9.2` immediately above the disclaimer below.

If active view: use the view-aware disclaimer per loader.md §5 rule 5. Otherwise: render the standard disclaimer verbatim from `parallax-conventions.md` §9.1.


## Failure modes

- `get_telemetry` or `macro_analyst` unavailable: Market Regime & Signals / Macro Snapshot render the §4 unavailable note; the portfolio sections still render.
- V2 scoring gaps: mismatched or unscored holdings are excluded from the Factor Tilt aggregate and named in Ground-truth Integrity. Coverage below 50% moves down the Step 3 scoring ladder; About This Report names the tier used (Output Format).
- News still running after the §4 budget, or failed: the matching §4 note (pending with its `job_id`, or unavailable) inside the holding's paragraph; the brief is not delayed.
- House-view banner states `malformed` / `expired` / `critical`: the banner renders verbatim (conventions §0.3 item 4).
- Host lacks a primitive: conventions §14.3, per primitive.

## Done when

- Every Output Format section rendered or marked unavailable with its reason, under 800 words; first line is the House View Preamble, the Branding Header, or `## Market Regime & Signals`.
- Factor Tilt is computed over trusted holdings only and says so when any were excluded.
- When a view is active: the `view_status` banner appears verbatim; Items to Review names each holding that the view excludes; audit entry appended per loader.md §6 (every consume event).
- The render gate ran and the reply is its stdout (or the §14.3 note is present in About This Report). A word-cap WARN got one shortening pass; a WARN that persists is stated in About This Report.
- `parallax-conventions.md §9.2` disclosure and the §9.1 or view-aware disclaimer are present; expected spend stated (Gotchas).
- Translation (if requested) completed per §15, or the §15.3 footer explains why not.
