# Auto-on-load house-view drift check

<!-- authority: contract -->
<!-- verified: 2026-09-05 -->
<!-- overrides: none -->

JIT-loaded by parallax-portfolio-builder, parallax-rebalance, and
parallax-thematic-screen. Single source of truth so changes to the
pattern don't require touching 3 files.

## When to fire

Fire ONLY when ALL of:
1. The house view applies (`view_status` returns `tilts_apply: true`).
2. View age is at least 30 days, counted from the `effective_date` that `view_status` returns.
3. The consuming skill has not received `--skip-drift-check` flag.

## How to invoke

1. Invoke `parallax-judge-house-view` via the `invoke-skill` host primitive
   (`parallax-conventions.md` §14) with `--dry --json` (the `--dry` flag uses
   the same MCP fan-out shape but skips the LLM-as-judge recommendation
   step; the `--json` flag returns structured output).
   <!-- host-note -->On Claude Code this is `/parallax-judge-house-view --dry --json`.<!-- /host-note -->
   **Cost signal:** the `--dry` run still incurs the full macro fan-out
   (280.05 credits at 14 markets, see `_parallax/token-costs.md`); the 30-day age gate
   bounds frequency — never lower that gate without revisiting cost.
2. If `invoke-skill` is absent on this host (§14.3), or the judge skill is
   NOT installed (ImportError or skill directory missing): surface a
   single-line preamble note: "/parallax-judge-house-view
   not installed; drift check skipped." Do NOT fail or warn — continue
   with the consuming skill's normal flow.
3. Parse the returned `severity` field.
4. If `severity == "drift_material"`: surface a one-line banner ABOVE the
   consuming skill's output:
   "⚠️ House view drift detected (material). Last refreshed N days ago.
   Run /parallax-judge-house-view for the full report or
   /parallax-load-house-view to update."
5. Otherwise (drift_minor or drift_moderate): no banner. The user does
   not need to know about minor drift in every consumer skill load.

## What NOT to do

- Do NOT call the judge LLM step (`--dry` is mandatory).
- Do NOT modify the active view.
- Do NOT block the consuming skill on judge failure — graceful skip is
  always the right behavior.
- Do NOT cache the judge result across consuming skill invocations within
  a single Claude session (acceptable v0 — cadence.py handles in-skill
  caching).