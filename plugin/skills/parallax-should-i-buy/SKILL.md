---
name: parallax-should-i-buy
description: "Old name of /parallax-stock-review, kept so saved prompts still work. Runs that workflow with the same arguments. NOT for new requests (use /parallax-stock-review)."
---

# Renamed to Stock Review

## When not to use

- Any new request → use /parallax-stock-review

## Gotchas

- This skill has no workflow of its own. Never answer from this file alone.
- Expected Parallax spend: the same as /parallax-stock-review.

## Usage

```
/parallax-should-i-buy AAPL
```

## Forwarding

1. `load-reference` `../parallax-stock-review/SKILL.md`, relative to the directory this file was loaded from.
2. Follow that file from its first step. Pass every argument through unchanged. Treat its directory as `<skill-dir>` and use its render-gate key.
3. If that file is missing, stop before any Parallax call. Tell the user that the workflow is now `/parallax-stock-review` and that they need to update the plugin or run the installer again.

## Output Format

Exactly the output of `/parallax-stock-review`, including its AI-interaction disclosure (`parallax-conventions.md` §9.2) and disclaimer. Add no note about the rename.
