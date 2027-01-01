---
name: parallax-rebalance
description: "Portfolio review against limits: health flags, score trends and macro context for each holding, and which holdings fall outside the limits the user sets. Gives no buy, sell or sizing advice and proposes no weights. Holdings as [{symbol, weight}]. NOT for initial portfolio construction (use /parallax-portfolio-builder), not for a full client review with drill-down (use /parallax-client-review)."
---

<!-- white-label: integration-pattern.md -->

# Portfolio Rebalance

## When not to use

- Building a new portfolio from scratch → use /parallax-portfolio-builder
- Full client review with per-holding drill-down → use /parallax-client-review
- Single stock analysis → use /parallax-stock-review

## Gotchas

- **No trade advice, in every audience mode.** Never tell the user to buy, sell, trim, exit, add, hold or resize a holding, also when they ask "what should I sell". Do not render those words as labels for a holding. Report which flags each holding trips and what the user's own limits imply. The user decides.
- **Propose no weights.** Report current weights and which limits they break. A limit is a `constraints=` clause, a `policy=` file or an exclusion in an active house view. Never render a target weight, a capped weight, a trade size, freed weight or an after-book. One exception: when a policy and an active view are both present, House View Alignment shows the policy weight of a region or sector and that weight after the view's adjustment (Batch C item 2). Never show such a weight for a holding. Health-flag cutoffs are published reference points, not limits.
- Expected Parallax spend (`_parallax/token-costs.md`): `5 + 0.05I + 0.1E + 0.1T + 0.1H + 5M + 0.1P` credits for one portfolio analysis, I identity reads, E equity snapshots, T trend reads, H redundancy lookups, M tactical markets (≤3) and P successful ETF probes when needed. With I=E=T=H=10, M=3 and no billed classification: **23.5 credits**; allow up to 1 more for ten probes. Replacement searches add `5U + 0.15C` for U universe jobs and C candidate snapshot/identity pairs. A Legacy/V1 current-book call adds 0.1 per selected successful holding; quick scores defaults to 50, maximum 100, and zero-weight lookups bill. Add any new profile-derived trend reads and the conditional Step 0 drift check separately; exact matching successful identity/trend/snapshot responses are reused, never full-batch retries.
- JIT-load _parallax/parallax-conventions.md for fallback patterns and parallel execution
- JIT-load _parallax/house-view/loader.md FIRST; if active view present, follow §2 (validation), §3 (multipliers), §4 (conflict resolution), §5 (output rendering), §6 (audit). Always use an active view. Report where the book differs from it, and do not tell the user to close the gap.
- When active view is present, use the view-aware disclaimer per loader.md §5 rule 5; otherwise use the standard disclaimer
- JIT-load ../parallax-client-review/references/recommendation-matrix.md for priority classification. If missing, use inline fallback: High=3+ flags or outside a limit, Medium=2 flags, Low=1 flag or none
- Priority counts flags. It is not a signal to trade
- Call `analyze_portfolio` at most once. Build its request from the discovered live schema and request only compact current-state/concentration blocks; never request rolling, drawdown, return-period, benchmark-price, or other daily time-series blocks in the normal rebalance path. If the capability is absent, the request cannot be mapped unambiguously, the response is oversized/truncated, or schema/field validation fails, do not retry it with a guessed shape — use discovered concentration/scoring fallbacks.
- Call build_stock_universe only when the user asked for alternatives in this request (Batch C item 5)
- Every status cites the specific flag, score or limit behind it, framed per conventions §12. Vague suggestions such as "consider diversifying" are not allowed
- For portfolios with 10+ holdings, prioritize score trend scans for top/bottom 5 by weight to manage latency
- When `policy=` is supplied, JIT-load `_parallax/client-policy/policy-loader.md` and run Batch C2 (Step 4): `adaptation.py` reports each policy range as inside or breached. No optimizer runs, and nothing suggests how to fix a breach.
- JIT-load `_parallax/white-label/integration-pattern.md` before the Step 5 Pre-Render block. Branding loads with §2's `loader.py --json` command (visual keys only; voice structurally excluded). Apply §5 (Branding Header) and §7 (About This Report) in Output Format. Audience mode resolution (§13.1) is a separate seam call, not a dict read of `branding["render"]`: this skill does not use the RM seam (`rm_consumer.py::load_rm_branding_context`) for branding, but it DOES run that module's `resolve_audience()` through `rm_consumer.py --resolve-audience`, the one `run-shell` step documented under Step 5 Pre-Render — never re-derive the §13.1 precedence in prose.

Show which holdings trip which flags, with macro context and Parallax scores, and which holdings fall outside the limits the user set.

## Usage

```
/parallax-rebalance [{"symbol":"AAPL.O","weight":0.30},{"symbol":"MSFT.O","weight":0.25},{"symbol":"XOM.N","weight":0.20},{"symbol":"JNJ.N","weight":0.25}]
/parallax-rebalance [holdings] target="reduce concentration, improve quality score"
/parallax-rebalance [holdings] constraints="max 25% per position, no energy sector"
/parallax-rebalance [holdings] policy=path/to/client-policy.yaml
/parallax-rebalance [holdings] audience=client_safe
```

`policy=` accepts the same client-policy artifact `parallax-client-review`
consumes (inline YAML/JSON or a file path; schema in
`_parallax/client-policy/schema.yaml`). When supplied, Batch C2 (Step 4) checks the
book against it and reports the breaches.

Optional `audience=` argument: `client_safe | internal_analyst`; precedence follows `parallax-conventions.md` §13.1.

## Workflow

Every host interaction below is a host primitive from `parallax-conventions.md` §14 (bindings §14.2, fail-open §14.3). Parallax callables are whatever `discover-tools` returns this session (§0.1); the logical names below state intent and are never a fixed namespace or permission to reuse a stale request shape. Local helpers (`adaptation.py`, `coverage_check.py`, `rm_consumer.py`, `render_gate.py`) run via `run-shell`. The code-bound batch names (`Batch 0`–`Batch C`, `Batch C2`, `Pre-Render`) are kept as identifiers under the spine headings.

### Step 0 — Pre-flight

1. Resolve every `_parallax/...` and `references/...` path named in this file to the canonical copy (conventions §0.0 item 1). `load-reference` `_parallax/parallax-conventions.md` for discovery, execution mode, fallback patterns and macro reasoning.
2. **Batch 0 — live capability discovery.** `discover-tools` per conventions §0.1. Build a session-local map from each logical capability used below (Steps 2 and 4, including the V1 and `analyze_portfolio` fallbacks) to the exact callable name and live input schema returned now. Live discovery overrides every namespace, parameter, and schema example in this file. Do not synthesize missing callables from a remembered server alias.
   <!-- host-note -->
   Claude Code: `ToolSearch` with query `"+Parallax"` before the first Parallax call.
   <!-- /host-note -->
3. Classify failures before any retry: a transient transport/cancellation/empty-success may retry only the affected call once; tool-not-found, schema-validation, or response `invalid_fields` failures do not permit a same-payload or guessed-shape retry. Use a discovered fallback and record the affected coverage instead.
4. **House-view drift check.** `load-reference` `_parallax/house-view/auto-on-load-judge-pattern.md` and follow its protocol. If the protocol surfaces a banner, render it before proceeding to the rest of this workflow. Skip this pre-flight if invoked with `--skip-drift-check` or if no active house view exists.
5. `load-reference` `_parallax/house-view/loader.md`; run §1–§2 (read the view if present, with the integrity and expiry the status helper returns). If a view is present, capture the tilt vector and excludes. Batch C item 2 compares the book with the view. If validation fails or no view is present, run using health flags and macro context only.
6. `load-reference` `../parallax-client-review/references/recommendation-matrix.md` for the flag conditions, "Which score counts" and priority levels only. Use the status words in Batch C item 4, not the matrix's own statuses.
7. **Policy load (only with `policy=`).** `load-reference` `_parallax/client-policy/policy-loader.md` and `references/policy-reconciliation.md`; Batch C2 in Step 4 runs them.

### Step 1 — Resolve inputs

1. Validate holdings: RIC format (plain tickers → conventions §1), weights ~1.0. Classify instrument type from supplied verified identifiers and a discovered asset-type capability when needed: only a validated successful ETF profile establishes ETF; only the documented explicit no-profile/not-in-ETF-universe coverage response plus independently verified listed-equity identity supports the equity route. Timeout, generic error, null/empty or malformed response means type unknown, never equity by default. Fund/OEIC identifiers remain unsupported per conventions §1. Name unknown/unsupported holdings and original weight share; do not call equity-only enrichment for ETF/fund/unknown holdings or invent look-through.
2. **Parse mandate parameters** (if `constraints=` and/or `target=` were passed):
   - `constraints=`: split on commas; match each clause against two recognized patterns — "max N% per position" (a per-position weight cap) and "no <name or sector>" (an exclusion). Both are checked per holding in Batch C item 4; the exclusion also filters Names for Comparison in item 5 exactly like `tilts.excludes`.
   - `target=`: match against recognized phrases — "reduce concentration" (list concentration-flagged holdings first in Holdings Review; keep the user's words in quotation marks) and "improve quality score" (list holdings by quality sub-score, lowest first, and rank any Names for Comparison by it). A target is a goal, not a limit. Any other phrase is unrecognized.
   - **Fail-loud rule:** any `constraints=` clause that matches neither recognized pattern is never silently dropped — it renders "constraint not recognized, not checked" in the Mandate Constraints Applied output block. Any unrecognized `target=` phrase is echoed verbatim there with a statement of which flags bear on it.
3. Parse `audience=` (`client_safe | internal_analyst`, or none); it is resolved through the seam in Step 5, never read from a dict inline.

### Step 2 — Fetch (parallel batches)

**Batch A — current state.** `call-tool` every row below in ONE turn, best-effort. The parameter column states the semantic intent. Construct every payload from that callable's discovered live schema, using only advertised keys and types. If the schema cannot represent the intent unambiguously, treat that logical capability as unavailable and follow its fallback without probing guessed variants.

| Tool | Parameters | Notes |
|---|---|---|
| `analyze_portfolio` | Map the supplied symbol/weight holdings into the live schema. If `fields` is advertised, request the compact intersection of `portfolio_summary`, `concentration_metrics`, `sector_allocation`, `company_contribution`, and `data_quality`; omit time-series blocks. | **Exactly one call maximum.** Supply a `date` per holding only when the discovered live schema requires one. The date is an as-of date over a price history, not a snapshot key: a deployed connector may need a date early enough that each holding has sufficient prior price history, so today's date can return empty or fail validation. Read the live schema's own description first. When the schema gives no guidance, date every holding at the most recent completed trading day at least 5 calendar days in the past, one date for all holdings, and state the date used in the report — live schema still wins over this default. Skip after 30s, oversized/truncated output, schema validation, or any non-empty `result._meta.invalid_fields`; do not retry this capability. Use discovered `check_portfolio_redundancy` for overlap/concentration and per-holding score aggregation for factor context. |
| `get_peer_snapshot` | per verified equity holding | **Primary scoring source** for `PARALLAX_LOADER_V2=1`. **Timeout handling:** fire in parallel; if N≥2 calls timeout, mark those holdings as "scores unavailable" and continue with health-flags-only scoring. Collect successful scores only. Aggregate client-side per `loader.md` §3b. **For 10+ holdings:** prioritize top/bottom 5 by weight; timeout on remaining holdings is acceptable — fall back to health flags for those positions. **Distinguish a timeout from an empty response:** a timeout leaves the holding unscored and health-flag-driven per the handling above. A successful call that carries no data for the listing is a coverage gap, not a timeout — fall back to `get_company_info` plus `get_score_analysis` for that holding, label every figure derived this way a **profile-derived score**, and name every profile-derived holding in the report. `recommendation-matrix.md "Which score counts"` decides if a history row can be used. |
| `get_company_info` | per holding | **Ground-truth check oracle** per loader.md §5 rule 3 — records `expected_name` for mismatch check against `get_peer_snapshot.target_company`. **Timeout handling:** if timeout, mark holding as "name verification unavailable" and flag ⚠ UNVERIFIED. |
| `get_score_analysis` | per verified equity holding | Score trend (improving/stable/declining) for the Score Momentum table. Input is symbol + weeks only — no Batch A dependency, so it fires here in parallel. **For 10+ holdings:** prioritize top/bottom 5 by weight. **Timeout handling:** mark the holding's trend "unavailable" and continue. |
| `check_portfolio_redundancy` | Map the normalized holdings into the live schema. | Overlap detection and the compact fallback when `analyze_portfolio` is unavailable. **Timeout fallback:** if exceeds 20s, flag "redundancy check skipped" and continue diagnostics only; name the Redundancy flag as not checked. When `analyze_portfolio.sector_allocation` also came back, cross-check the two sector breakdowns per "After Batch A" item 5 before rendering either. |
| `list_macro_countries` | — | Check market coverage. **Timeout fallback:** skip if exceeds 5s. |
| `quick_portfolio_scores`| Map the normalized holdings into the live schema. | **Discovered Legacy/V1 fallback on verified equities only, coverage against the original book's non-cash weight, per conventions §4 "Portfolio scoring coverage".** Do NOT use if `PARALLAX_LOADER_V2=1` and view active. **Timeout fallback:** if exceeds 10s, degrade to health-flags-only scoring. A successful call with no data for a listing (distinct from a timeout) is the same coverage-gap case as the `get_peer_snapshot` row above — fall back to `get_company_info` plus `get_score_analysis` for that holding and label it a **profile-derived score**. `recommendation-matrix.md "Which score counts"` applies. |

**Batch B — macro (after Batch A).** `call-tool` the discovered `macro_analyst` capability for each unique covered market (cap 3), using the live schema's tactical-component value when advertised — fire all calls in one parallel batch. (Score trends run in Batch A: `get_score_analysis` has no Batch A dependency, so it no longer waits behind the portfolio snapshot.)

### Step 3 — Verify

**After Batch A** (best-effort completion):
1. Cross-check returned names against `get_company_info` results per loader.md §5 rule 3. For `PARALLAX_LOADER_V2=1`, any mismatch in `get_peer_snapshot` is flagged ⚠ MISMATCH and excluded from aggregate calculations. Unverified holdings (name check timeout) are flagged ⚠ UNVERIFIED.
2. For holdings with no verified scores/identity, only supported diagnostic flags render; they cannot be factor-ranked. Name each one in the report as not scored. A check that needs a missing score renders as not checked, never as passed.
3. Summary output: "Batch A completed: N/M holdings scored (M-N unavailable or timed out). Portfolio snapshot: available/fallback/unavailable. Checks that need a missing score are marked not checked." Keep this execution receipt inside the rendered report only where the Output Format calls for the information; never leak it as pre-report scaffold. Under `audience=client_safe`, this receipt is ops apparatus per conventions §13.2 — relocate the receipt line to the Methodology appendix (internal) defined in Output Format, and keep in the body only a plain-language note naming the holdings whose scores were unavailable.
4. **Original-book coverage check:** request/read accepted `data_quality`; name every `missing_rics` and `removed_positions_due_to_missing_prices.details` entry with original input weight. Remaining server figures were renormalized and cannot certify original-book exposure. Missing data_quality/coverage evidence is unknown, not clean: say so beside every exposure and policy figure it affects.
5. **Redundancy coverage cross-check** (only when both `analyze_portfolio.sector_allocation` and `check_portfolio_redundancy` sector weights came back): Establish one comparison snapshot date and the same holdings/weight basis for both tools first. `sector_allocation` may be daily history: select the explicit matching date, never sum over dates. An undated redundancy map needs independently established matching-date metadata; a request/report date alone does not prove it. If date/basis is unknown, the comparison is unavailable: skip the helper call, state in Current Portfolio Assessment that the two sector breakdowns were not compared and why, and continue. Otherwise `write-artifact` each sector-weights payload to a literal `.parallax-policy/` draft per `_parallax/parallax-conventions.md` §14.4 (`portfolio-sectors-<8 hex>.json`, `redundancy-sectors-<8 hex>.json`, `holdings-<8 hex>.json`), then one `run-shell` step — `python3 "<skill-dir>/../_parallax/coverage_check.py" --portfolio-sectors "<portfolio-sectors-path>" --redundancy-sectors "<redundancy-sectors-path>" --holdings "<holdings-path>" --snapshot-date "<comparison-date>"` — and render from its JSON verdict. Tag every `--holdings` entry with its `sector` from the `analyze_portfolio` sector mapping (per-holding backstop as usual): the live redundancy payload is aggregate-only, and without sector tags the helper cannot infer absent holdings and resolves `absent_holdings_basis` to `not_computable`. Cite the operator-agnostic-helper rationale by reference to `_parallax/house-view/loader.md` §2 ("Why the helper, not inline math") — the same argument applies here: the coverage arithmetic must be identical across operator LLMs, so it is never reproduced in prose. On `coverage_limited`, label the redundancy output **coverage-limited** in Current Portfolio Assessment, name the `diverging_sectors` and any `absent_holdings`, and prefer the `analyze_portfolio` sector weights for every rendered concentration figure. `absent_holdings` is basis-qualified via `absent_holdings_basis`: when it is `sector_inference`, note that the absent-holdings list is inferred from diverging sectors (the redundancy payload carried no per-holding data) rather than confirmed directly; when it is `not_computable`, render nothing about absent holdings at all — do not claim absence and do not claim confirmed coverage. On `consistent`, render normally.

### Step 4 — Compute

**Batch C — flags and limit checks.**

1. Evaluate the 5 health flags **per holding** — binding flag conditions in `../parallax-client-review/references/recommendation-matrix.md` (same taxonomy and threshold values as `parallax-portfolio-checkup/references/health-flags.md`, whose canonical portfolio-level weighted-average definitions apply to portfolio-checkup, not here): Low Score (holding total score ≤5.0), Concentration (holding weight >15%, or holding among the top-3 when their combined weight >45%), Redundancy (holding is part of a redundant pair), Value Trap (holding value score ≤3.0), Macro Misalignment (the home market's tactical outlook names the holding's sector as unfavorable). Per-holding flag counts drive priority assignment.
2. **House-view alignment check** (if view active; with `policy=`, after Batch C2): follow loader.md §3 "Checking a book against the view" for the House View Alignment rows and for the View Misalignment and View Leans Against results. Match View Excluded per loader.md §3 "Exclusions on holdings", and name each theme and freeform exclusion under Mandate Constraints Applied.
3. After item 4 has set every status, assign priority per recommendation-matrix.md (count View Misalignment / View Excluded as flags, and never View Leans Against):
   - **High**: 3+ flags, or the status "Outside your limit"
   - **Medium**: 2 flags
   - **Low**: 1 flag or none
4. Check each holding against the user's limits, then set one **status** per holding.
   - **Position cap**: a parsed `constraints=` cap is compared with the weight as the user supplied it. A policy cap is a share of the equity sleeve and follows `references/policy-reconciliation.md` step 4. When both exist, check both and name the one that was broken.
   - **Exclusion**: a clause naming a GICS sector needs the holding's verified sector. Without one, render "exclusion not checked: sector unknown" for that holding. A clause naming a company matches the verified company name. Any other term (`no tobacco`) is matched against the verified industry; if that cannot settle it, render "<term> exclusion not checked" under Mandate Constraints Applied and never as passed.
   - **Status words**: "Outside your limit" (cap exceeded, excluded or prohibited holding or sector, or View Excluded), "Differs from your house view" (View Misalignment), "Flagged for review" (any health flag), "Not fully checked" (no flag, and a score, sector, identity or policy check could not run, including a macro outlook that was not fetched for its market or that names no sector, and including an overlap check that did not cover it; a prohibited product type under policy-reconciliation.md step 8 does not set this status), "Your house view leans against it" (View Leans Against) or "No flag". When several apply, use the first in this order and name the rest in the basis column.
   - `CASH.<currency>` lines are never compared with a cap, an exclusion, a score cutoff or the Concentration cutoffs, and do not count toward the top three. Show their weight with the status "Cash".
5. **Names for Comparison — only when the user asked for alternatives or replacements in this request.** An exclusion, a cap or a flag is not such a request. Otherwise skip this item and make no `build_stock_universe` call. If `PARALLAX_LOADER_V2=1` and view active, follow `loader.md` §3 "Application (V2)": decompose the theme into parallel per-sector calls, merge, and dedupe. If V1, prepend tilt context and `call-tool` `build_stock_universe` once. The result is a scored screen; it does not say the user should own any name in it.
   - **Divergence assertion** (per loader.md §5 rule 4 — required universally): REQUIRED for V1 paths. If the query named N≥2 sectors/themes, compute `max_sector_share/total` in returned candidates. If > 0.6, emit fail-loud warning. If `PARALLAX_LOADER_V2=1`, use to verify merge quality.
   - **Ground-truth check per candidate** (per loader.md §5 rule 3): `call-tool` `get_peer_snapshot` AND `get_company_info` in parallel. Drop any candidate where `returned_name ≠ expected_name` after normalizing both per conventions §2 step 2 from the comparison list (flag ⚠ MISMATCH, do not rank).
   - Filter remaining trusted candidates against `tilts.excludes`, `tilts.excludes_freeform`, and any sector/name exclusion parsed from `constraints=`. If an "improve quality score" target bias was parsed, rank remaining candidates by quality sub-score.

**Batch C2 — policy check (only when `policy=` was supplied; run it before item 2 of Batch C).** Follow `references/policy-reconciliation.md` in full: `adaptation.py` as a real `run-shell` call, never prose arithmetic. It reports breached ranges and conflicts. An invalid policy or a failed helper renders the verdict as **UNVERIFIED** (conventions §4.0); diagnostic flags remain available with the reason.

**Every run with an active view:** append the audit log entry per loader.md §6.

### Step 5 — Compose

**Pre-Render — load white-label branding.** `load-reference` `_parallax/white-label/integration-pattern.md` §2 and compute `white_label_active` + `client_name` per that section. Apply §5 (Branding Header) and §7 (About This Report) when composing the Output Format. The loader command prints only the visual keys plus `white_label_active` and `source_reference`; voice is structurally excluded by `loader.py`.

Resolve the §13.1 audience mode in the same step, via one `run-shell` call into the
same seam function `parallax-client-review` uses (`resolve_audience` in
`_parallax/white-label/rm_consumer.py`, which loads `_parallax/white-label/loader.py`)
— never a prose read of `branding["render"]`:

```
python3 "<skill-dir>/../_parallax/white-label/rm_consumer.py" --resolve-audience --audience <flag>
```

Set `--audience` per integration-pattern.md §2: `client_safe` or
`internal_analyst` when the `audience=` value is exactly that, `unrecognized`
for any other value, omitted when no flag was given. Record the returned `mode` for the Output Format branches
below, and if `notice` is non-null, append it verbatim to About This Report.
`resolve_audience` is a pure function — this is a real `run-shell` call, never
prose arithmetic reproducing its precedence logic.

Then fill **Output Format** below in order, applying the §13 audience rules, the `parallax-conventions.md §9.2` disclosure, and the disclaimer that section names.

### Step 6 — Render (deterministic gate, mandatory)

Compose the complete report per **Output Format** below. Then `write-artifact` the complete drafted report to a new `<draft-path>`, and `run-shell` the shared gate with this skill's key, both per conventions §10.3, before replying. The shared gate is `_parallax/render_gate.py`, a sibling of the directory you loaded this SKILL.md from; pass this skill's key (use the loaded directory's absolute path as `<skill-dir>`):

```
python3 "<skill-dir>/../_parallax/render_gate.py" --skill rebalance --input "<draft-path>"
```

Write the draft once and never modify it in place, not even to fix one word. If the report needs a change after the draft is written, run the command above on that draft unchanged (ignore that output), then write the corrected report to a fresh path and run the command on it (conventions §10.3).

**Your entire final message is exactly that command's stdout** — nothing before it (no step/batch-completion notes, no scratch computation, no "no active house view" / white-label config-probe narration), nothing after it.

The result may show a `[render-gate] WARN:` line above the report. That line is stderr diagnostics, not stdout. Never include it in the reply. It means the drafted opening drifted from the documented Output Format start; the gate already deleted that draft, so write the report with the corrected opening to a fresh path and run the gate on it.

**Degraded-state rule:** if an async tool (e.g. `get_assessment`, `get_news_synthesis`) times out or returns no data, render the pending/unavailable note INSIDE the relevant section or the About This Report line — NOT as a preamble above the report — so it is part of the rendered body and survives the gate. (The gate also hoists a leaked degraded note as a backstop.)

`_parallax/render_gate.py` is pure-stdlib and deterministically drops anything before the first rendered block (House View Preamble banner / Branding Header / Ground-truth Integrity / this skill's title or first rendered section), preserving the active-house-view banner in every `view_status` state. Same operator-agnostic-helper pattern as `view_status.py` / `loader.py` (a real `run-shell` call, not prose).

## Output Format

- **House View Preamble** (only if view active) — render per loader.md §5 rule 1 (preamble). Per loader.md §5.1 the preamble goes at the very top — it precedes the Branding Header.
- **Branding Header** (only if `white_label_active` AND `client_name != ""`) — single line immediately below the House View Preamble (or at the very top if no view): `**<client_name>** rebalance`. Logo handling per integration-pattern.md §5: empty path → text only; URL → embed; absolute local (`/` or `~`) → skip embed and append `Logo on file: <basename>` to About This Report.
- **Current Portfolio Assessment** (factor scores, concentration issues, redundancy — label the redundancy figures **coverage-limited** with the diverging sectors and absent holdings when `coverage_check.py` returned that verdict (After Batch A item 5); if view active, which holdings carry a View Misalignment, View Excluded or View Leans Against result; factor names render with the §13.3 plain-language gloss by reference under `audience=client_safe`. Under `audience=client_safe` the coverage-limited label, its plain-language meaning, and the diverging sector names stay in the body — the label is a data-quality caveat and qualifies the figures it sits next to — while the numeric divergence figures from `coverage_check.py` relocate to the Methodology appendix (internal) per conventions §13.2)
- **Health Status** (Healthy/Monitor/Attention badge with flag summary. An excluded or prohibited holding, View Excluded included, makes the badge Attention. A holding over a position cap makes it at least Monitor. When any holding is "Not fully checked", write that beside the badge and name the checks)
- **Verdict sensitivity**: the 1-2 nearest-boundary flags and their arithmetic flip condition for moving Health Status to the adjacent tier, per `parallax-portfolio-checkup/references/health-flags.md` "Verdict sensitivity" (renders `parallax-conventions.md` §11 by reference; internal_analyst mode only — omitted under `audience=client_safe` per conventions §13.2; the Health Status verdict itself renders in both modes). When a limit sets the badge, say so, because a change in flags alone would not move it. For Concentration, state only the current weight and the published cutoff, never a distance, a weight to reach or a size of change.
- **Health Flags** (table: each triggered flag per holding with priority level; View Misalignment / View Excluded shown as their own flag types. View Leans Against is not a flag and is not listed here)
- **House View Alignment** (only if view active) — the table and the lines under it from loader.md §3 "Checking a book against the view", one row per nonzero region or sector tilt. Without a policy, state once: "No client policy was supplied, so there is no base weight to adjust. Supply `policy=` with sector or region weights and ranges to see one."
- **Macro Context** (relevant market outlook, sector outlook for the sectors held)
- **Score Momentum** (table: each holding's score trend — improving/stable/declining)
- **Ground-truth Integrity** (only render if any mismatch detected — table: `input_ticker`, `returned_name`, `expected_name`, match status per holding. ⚠ MISMATCH rows are re-scored individually and flagged — scores not trusted from `quick_portfolio_scores` — per loader.md §5 rule 3.)
- The policy section family (Policy Reconciliation and, when constraints/target/mandate `max_position_weight` triggers it, Mandate Constraints Applied) carries mandate-compliance content and §4.0 gate states; it renders in place, unchanged, in both audience modes — §13.2's relocation rule does not apply to it.
- **Policy Reconciliation** (only if `policy=` was supplied) — the Batch C2 result per `references/policy-reconciliation.md` step 3: each region and sector with its current weight, policy range and status, the gap for each breach, conflicts for the adviser to decide, data-quality rows, and excluded entries that are not held. State once: "This section shows where the book sits against the policy. It does not say what to change." An invalid or failed check renders UNVERIFIED with the reason. Follows conventions §4.0: this section never converts an unknown into a pass.
- **Mandate Constraints Applied** (only if `constraints=` or `target=` was provided, a mandate `max_position_weight` is present, or an active view has an exclusion that is not a symbol, sector or region) — echoes each parsed constraint/target and which holdings fall outside it (or the listing order a target set); any unparsed `constraints=` clause renders "constraint not recognized, not checked"; any unrecognized `target=` phrase is echoed with a statement of which flags bear on it. When a mandate `max_position_weight` is present, state it, state the parsed per-position cap if any, and state which of them a holding breaks (`references/policy-reconciliation.md` step 4).
- **Holdings Review** (table: Priority | Status | Symbol | Current Weight | Basis, one row per holding. Status uses the Batch C item 4 words in every audience mode; Basis cites the specific flag, score, view tilt or limit. For a view result, it states the tilt and the current weight of the region or sector, and no other weight. For a holding outside a limit, the basis states the current weight and the limit, for example "40%, above your 30% cap", and nothing about what would meet it. Add no column for any other weight, and state no freed or unallocated weight. When no limit was supplied, state once: "No limits were supplied, so only published cutoffs were checked." ⚠ MISMATCH/unchecked holdings cannot be treated as verified by reusing the same response). Render a one-line informational preface above this table per conventions §12.2: the table applies published cutoffs and the user's own limits and is not advice to trade. Under `audience=client_safe`, any magnitude beside a flag renders per §13.2.
- **Names for Comparison** (only when the user asked for alternatives: a scored screen, stated as such and not as names to buy; filtered against tilts.excludes + tilts.excludes_freeform if view active; all candidates ground-truth-validated per loader.md §5 rule 3; divergence-assertion result for the screened universe per loader.md §5 rule 4. Under `audience=client_safe` the divergence-assertion result is ops apparatus per conventions §13.2: the body keeps only a plain-language caveat when the assertion fired — the candidate list is concentrated in one sector — and the numeric assertion detail relocates to the Methodology appendix (internal); ⚠ MISMATCH ground-truth results are non-suppressible and render unchanged in both modes)
- **Implementation Notes** (liquidity, tax and cost points the data cannot settle). Give no execution order. Execution capacity remains unverified without an order size and relevant liquidity evidence. Market capitalization or one day's reported volume alone does not establish that liquidity will not constrain a trade; do not give that assurance, including for large-cap names.
- **Methodology appendix (internal)** (`audience=client_safe` only, and only when at least one item was relocated into it; renders immediately before About This Report) — the clearly-separable trailing home per conventions §13.2 for this skill's relocated methodology/ops apparatus: the Batch A execution receipt (After Batch A item 3), the coverage cross-check numeric divergence figures (Current Portfolio Assessment), and the divergence-assertion numeric detail (Names for Comparison). It never receives non-suppressible surfaces (§13.2 list) or policy-family content — those render in place. Under `internal_analyst` this section does not exist; the same material renders inline as specified above.
- **About This Report** (always present): one line stating branding state per integration-pattern.md §7 markdown column (render per table; do not collapse). If a logo was skipped per the Branding Header rule, append `Logo on file: <basename>` as a second About This Report line. Under `audience=client_safe`, append the §13.4 mode line `Audience mode: client-safe`; if `resolve_audience` returned a notice, append it too — place both once, in that order, never duplicated.

Apply audience render mode per `parallax-conventions.md` §13; default `internal_analyst`. Wherever a health flag or other published-cutoff classification renders under `audience=client_safe` (Health Flags, Current Portfolio Assessment concentration issues, Holdings Review basis), state the classification and its plain-language meaning and omit the cutoff arithmetic, per conventions §13.2 — the thresholds are static and published in the reference docs, so nothing about them requires retention and nothing relocates. This wiring is fully conformant with the §13.2 table for this skill: verdict-sensitivity omission, neutral status words, factor gloss, the §13.4 footer line, published-cutoff arithmetic (the health-flag thresholds, as above), and methodology/ops apparatus (the Batch A execution receipt, the coverage cross-check divergence figures, and the divergence-assertion detail — relocated to the Methodology appendix (internal)). The policy section family renders in place, unchanged, in both modes as stated above.

**AI-interaction disclosure (required regardless of view state):** Render `parallax-conventions.md §9.2` immediately above the disclaimer below.

If active view: use the view-aware disclaimer per loader.md §5 rule 5. Otherwise: render the standard disclaimer verbatim from `parallax-conventions.md` §9.1.

## Failure modes

- `analyze_portfolio` schema error, oversized response, or non-empty `_meta.invalid_fields`: no retry; `check_portfolio_redundancy` plus per-holding score aggregation supply concentration and factor context, and every field they cannot supply is named as unavailable.
- Scoring coverage gaps: profile-derived scores labeled as such and named in the report; a holding whose scores never arrive is evaluated on health flags alone and cannot be factor-ranked.
- Identity mismatch: ⚠ MISMATCH holdings are excluded from aggregates and re-scored individually; name-check timeouts render ⚠ UNVERIFIED.
- Coverage cross-check returns `coverage_limited`: redundancy figures are labeled coverage-limited, and `analyze_portfolio` sector weights are preferred for every concentration figure.
- Policy check invalid or failed: Policy Reconciliation renders UNVERIFIED per conventions §4.0, with diagnostic flags and `constraints=` checks only.
- House-view banner states `malformed` / `expired` / `critical`: the banner renders verbatim (conventions §0.3 item 4).
- Host lacks a primitive: conventions §14.3, per primitive.

## Done when

- First line is the House View Preamble, the Branding Header, or this skill's first rendered section; every Output Format section is rendered or marked unavailable with its reason.
- Every rendered policy number came from `adaptation.py`, and every coverage figure from `coverage_check.py`; nothing was recomputed inline.
- Every holding without a score is named as not scored, and every check it blocked reads not checked.
- Every status cites a specific flag, score or limit, and Holdings Review carries the §12.2 informational preface.
- No holding is labeled or described with buy, sell, trim, exit, add, reduce, hold or reweight, and no weight other than a current weight is shown for it.
- When a view is active, every nonzero region or sector tilt has a House View Alignment row, and every adjusted weight there came from `adaptation.py`.
- Policy Reconciliation and Mandate Constraints Applied are present iff `policy=`, `constraints=`, `target=`, a mandate `max_position_weight`, or an unmatched view exclusion triggered them.
- Under `audience=client_safe`: published-cutoff arithmetic is omitted, the Methodology appendix (internal) holds every relocated item, and the §13.4 mode line is present once.
- When a view is active: the banner appears verbatim and the audit entry is appended per loader.md §6.
- The render gate ran and the reply is exactly its stdout (or the §14.3 note is present in About This Report).
- `parallax-conventions.md §9.2` disclosure and the §9.1 or view-aware disclaimer are present.
