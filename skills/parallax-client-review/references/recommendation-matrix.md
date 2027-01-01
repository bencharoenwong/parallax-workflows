# Review Priority Matrix

## Priority Levels

Priority is determined by the number of flags on a single holding. With an active house view, View Misalignment counts as one flag, the same as a health flag. View Excluded, or a holding the client policy prohibits, is High at any count. In a workflow that checks each holding against a position cap or the user's own exclusions, as `parallax-rebalance` does, a holding outside one of those is High too. `parallax-client-review` checks neither. A region or sector range is a limit on the book, not on a holding.

| Priority | Condition |
|---|---|
| **High** | 3+ flags overlap on one holding, or View Excluded, or a holding the client policy prohibits, or a holding over a checked position cap or user exclusion |
| **Medium** | 2 flags overlap on one holding, when no High condition applies |
| **Low** | 1 flag or none, when no High condition applies. Write Low for a holding with no flags, never a dash or "n/a" |

## Health Flags

Same taxonomy and threshold values as `parallax-portfolio-checkup/references/health-flags.md`, applied at **holding level** so flags can be counted per holding for priority assignment. health-flags.md's canonical definitions are portfolio-level (verified-holdings weighted averages) and apply to parallax-portfolio-checkup; the holding-level conditions below are binding for parallax-client-review and parallax-rebalance.

| Flag | Holding-Level Condition |
|---|---|
| Low Score | Holding total score ≤ 5.0 |
| Concentration | Holding weight >15%, OR holding among the top-3 when their combined weight >45% |
| Redundancy | Holding is part of a redundant pair |
| Value Trap | Holding value score ≤ 3.0 |
| Macro Misalignment | The `macro_analyst` tactical outlook for the holding's home market names the holding's sector as unfavorable. A view on the whole market, or on a group such as cyclicals or exporters, does not name a sector. If the outlook names no sector at all, this flag is not checked for that market. Say so beside Health Status, even when every holding has a flag |

## Which score counts

A flag, an average or a priority uses a current score only. A score that the snapshot, quick-score or company-profile reply of this run returned is current. When each of those replies came back without a score, a score-history row counts only if its date is the most recent score-history date among the holdings that have a current score. Without such a date to compare, the row does not count. If a call timed out and none returned a score, the holding stays unscored. An older row shows the trend only: the holding is not scored, and Low Score and Value Trap are not checked for it.

## Threshold calibration scope

The 15% single-holding / 45% top-3 concentration cutoffs (and the <7-holding structural caveat in `parallax-conventions.md`) are calibrated for concentrated advisor/retail-scale books; on institutional-scale books they rarely trigger. Scale-aware (percentile/HHI) thresholds and per-mandate overrides are a documented roadmap item — until then, state this calibration scope in output when the book exceeds ~30 holdings.

## Statuses

A status describes what was found. It does not tell the reader what to do. Use these labels in every audience mode, per `parallax-conventions.md` §12. When a holding fits more than one row, use the first.

| Status | When to use |
|---|---|
| **Flagged for full-position review** | 3+ flags and a deteriorating score trend. Also View Excluded, or a holding the client policy prohibits, at any count |
| **Flagged for partial-position review** | Concentration with other flags |
| **Flagged for allocation review** | Concentration or View Misalignment, as the only flag |
| **Flagged for further review** | Any other combination of one or more flags; see `/parallax-deep-dive` |
| **Not fully checked** | No flags, and a score, sector, identity, outlook or policy check could not run for the holding. Name the check. A prohibited product type that no field can match does not set this status |
| **No threshold breach** | No flags, and every check ran |

Every status must cite a **specific flag or data finding**. No generic advice like "consider diversifying."

## Per-Holding Drill-Down Prioritization

When deciding which holdings to analyze in detail:

### Selection Criteria (any of)
- Weight > 10% of portfolio
- Any flag, View Misalignment and View Excluded included
- Prohibited by the client policy
- In a sector with macro misalignment

### Constraints
- **Cap at 8 holdings** to manage API call volume and latency
- Prioritize by: (1) flag count descending, (2) weight descending

### Drill-Down Data Per Holding

| Tool | Parameters | Purpose |
|---|---|---|
| `get_score_analysis` | `symbol`, `weeks` as int 26 (26-week lookback, non-default — see conventions §0.2) | Score trend — improving or deteriorating? |
| `get_stock_outlook` | `symbol`, `aspect="risk_return"` | Risk profile vs peers |
| `get_peer_snapshot` | `symbol` | Current factor scores + peer context |

### News (selective)

Call `get_news_synthesis` only for holdings that are:
- Weight >10% **AND** flagged, OR
- In a sector with active macro developments

Cap news calls at 5 holdings. News is async — don't block output.
