# Batch C2 — Policy check

JIT-loaded by `parallax-rebalance/SKILL.md` at Step 0 item 7 when `policy=` was supplied; Batch C2 (inside Step 4) runs it.

This check reports where the book sits against the client's policy. It does not choose weights. It names no holding to increase and gives no way to fix a breach. The adviser decides what to change.

JIT-load `_parallax/client-policy/policy-loader.md`. All policy numbers come from `adaptation.py`, run as a real Bash tool call, never prose arithmetic. Do not run any optimizer or solver, and do not write one.

1. **Assemble the exposures and tilts** per policy-loader.md §3 (same payloads as `parallax-client-review`), then `write-artifact` each to a literal `.parallax-policy/` draft per `_parallax/parallax-conventions.md` §14.4 (`exposures-<8 hex>.json`, `tilts-<8 hex>.json`). With no active view, pass empty tilts: `{}`. Include `holdings`, with `isin` where available, so that prohibited and excluded holdings are matched.
2. **Run the check**: `python3 "<skill-dir>/../_parallax/client-policy/adaptation.py" --policy "<policy-path>" --exposures "<exposures-path>" --view-tilts "<tilts-path>" --json` and parse the JSON result.
3. **Render Policy Reconciliation** from that result:
   - **Policy ranges**: one row per `drift[]` entry: segment, current weight, policy weight, policy range, and status. For a breach, state the range edge and the gap from `distance_to_edge`, for example "US 62%, policy maximum 55%, 7 points above". For any other row, state that it is inside the range, close to an edge, or has no range.
   - **Conflicts**: every `conflicts[]` row, for the adviser to decide. Never resolve one.
   - **Data quality**: every `data_quality[]` and `errors[]` row per policy-loader.md §7.4, including mapped coverage below 100% and the listing-venue basis for region. Replace the `position_cap_not_evaluated` row with "The position cap is applied per holding in Holdings Review", or, when sizing is withheld, "The position cap was not applied".
   - **Excluded, not held**: each `tilts.excludes` entry that matches no holding.
   - A breached range is a fact about the region or sector. Do not say which holding should change, and do not turn it into a weight for any holding.
4. **Per-holding limits.** Only two policy rules set a weight for a single holding. They feed Weight Under Your Limits (Batch C item 4) once the sizing gate passes:
   - **Position cap**: the result's `max_position_weight`, a share of the equity sleeve. If current weights are total-portfolio weights, first multiply it by the equity weight and show that conversion. Then use the lower of it and any `constraints=` cap, and name which one applied in Mandate Constraints Applied. `CASH.<currency>` lines are never capped.
   - **Prohibited or excluded holding**: a `prohibited_vs_holding` or `exclude_vs_holding` conflict shows 0% and names the rule.
   - State next to the weights: "These weights apply the position cap and exclusions only. They do not bring regions or sectors inside their policy ranges, and applying a cap can move a region or sector outside its range."
5. **When the check cannot run or the policy is invalid** (`fallback_tier` is `no_policy`, the helper fails, or a `hard_constraint_not_checkable` row reports incomplete ISIN coverage): the policy verdict is **UNVERIFIED**. State the reason, show no weight under limits, and begin Holdings Review with "Sizing withheld — UNVERIFIED, not policy-checked". Flags still render. Never replace the check with model judgement.
