# Live-eval rollout runner (connector-access)

Runs a `/parallax-*` skill against **live Parallax data** in fresh `claude -p` sessions,
captures each as `stream-json`, and grades the batch — including a **variance pass** that
checks whether the model's judgments stay stable across repeated runs of the same input.

Fresh sessions are the point: `SKILL.md` is cached at session start, so a cold `claude -p`
is the only honest way to exercise a `SKILL.md` edit. These scripts are the harness; the
grading is in `../graders/`.

```
rollout/
├── run_rollout.sh          # one fresh session -> one stream.json (also used by stock-review)
├── run_corpus.sh           # batch: preflight, then one fresh session per planned run (+repeats)
├── run_repeats.py          # repeat rebalance or client-review on made-up data, no credits
├── replay_server.py        # the made-up portfolio and the stand-in Parallax server
├── preflight_connector.sh  # HARD GATE: verify auth + connector before spending credits
├── parallax.mcp.json.template  # copy -> parallax.mcp.json, fill in, keep OUT of git
└── README.md
```

## The connector-access contract

A spawned `claude -p` does **not** inherit an interactive session's login or its Claude.ai
connectors — by default it reports `mcp_servers: []` and returns HTTP 401. So the runner must
be *given* both, explicitly, via environment. Nothing here reads or stores a secret; you supply
them and they stay out of the repo.

| Env var | Required | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | yes | Authenticates the `claude -p` session (or run from an already-logged-in shell). |
| `MCP_CONFIG` | yes* | Path to a `.mcp.json` that defines the Parallax server (`--mcp-config`). *Not needed if the session already has the connector ambiently.* |
| `ALLOWED_TOOLS` | yes | Tool allowlist so a non-interactive run never stalls on a permission prompt — e.g. `"mcp__claude_ai_Parallax__*"`. |
| `STRICT_MCP` | optional | Any non-empty value adds `--strict-mcp-config` (only the supplied servers load — reproducible CI). |
| `TARGET_MODEL` | optional | Pin the model (e.g. a specific Claude version) for comparable runs. |

### Supplying the Parallax MCP config

```bash
cp evals/rollout/parallax.mcp.json.template evals/rollout/parallax.mcp.json
# edit parallax.mcp.json: set the real endpoint URL; keep the token as ${PARALLAX_MCP_TOKEN}
export PARALLAX_MCP_TOKEN=...          # never commit this
export MCP_CONFIG=evals/rollout/parallax.mcp.json
export ALLOWED_TOOLS="mcp__claude_ai_Parallax__*"
```

The real `parallax.mcp.json` is **gitignored** (only `.template` is tracked). The server key
name **must contain "Parallax"** — the preflight matches on it. Keep secrets in `${ENV_VARS}`,
not literals, so the file itself carries nothing sensitive.

> Note on Claude.ai OAuth connectors: if your Parallax access is a hosted Claude.ai connector
> rather than a plain HTTP MCP endpoint, replicating it as a local `.mcp.json` may need the
> connector's OAuth details. Either way, the contract is the same — **preflight must pass** —
> and the preflight tells you exactly which half (auth vs. connector) is missing.

## Preflight — the gate that stops silent spends

`preflight_connector.sh` runs one trivial `check_api_health` call in a fresh session and exits:

| exit | meaning |
|---|---|
| 0 | connector loaded, authenticated, `check_api_health` probe responded — safe to run the batch |
| 1 | auth error (401) — no valid credentials |
| 2 | no Parallax MCP server loaded — set `MCP_CONFIG` |
| 3 | `claude` CLI not on PATH |
| 4 | connector declared but the tool never executed — widen `ALLOWED_TOOLS` |

`run_corpus.sh` calls it first and **aborts the whole batch if it fails** — so a dead
connector costs one `check_api_health` probe, not a full corpus of empty, mis-graded 401 stubs. (That
exact failure — an empty transcript scored as a *skill* failure — is what this gate prevents.)

## Running a batch + variance pass

```bash
# 3x the canonical thesis (variance) + one each of the coverage/push-back cases
bash evals/rollout/run_corpus.sh \
  evals/tasks/stress-test-thesis/golden.jsonl live \
  "macro_led_long x3, weak_thesis, fx_carry_partial"

# grade everything under this label + report stability across the repeats
.venv/bin/python3 evals/graders/grade_corpus.py live
```

`grade_corpus.py` prints, per run, the tier-1 pass count and the four judgment signals
(Assumption Strength light, hype reading, Coverage classification, load-bearing ranking); for
any input run more than once it reports whether each signal was **STABLE** or **UNSTABLE**
across the repeats. **Infrastructure failures are counted separately from skill failures** and
never inflate the skill's fail rate. Exit codes: `0` clean, `1` a real skill failure, `2` an
infra problem (inconclusive — fix the harness and re-run).

## Repeating a workflow on made-up data

`run_repeats.py` checks that a portfolio workflow gives the same answer each time for the same
data, and that the answer follows the published rules. For both workflows it checks the health
status, and each holding's priority and status. For `rebalance` it also checks each holding's
flags, which it reads from the tables under Health Flags. `client-review` states flags in prose,
so they are not checked there. A status that rests on how a mixed score trend is read must be
one of the two that the rules allow, and the same in every run.

```bash
python3 evals/rollout/run_repeats.py rebalance --runs 5
python3 evals/rollout/run_repeats.py client-review --cases base stale_score --runs 3
```

It is set up to spend no Parallax credits. The only MCP server a run loads is `replay_server.py`,
which serves invented companies. It does use model tokens: one `claude -p` session per case per run.
It tests the generated `plugin/` folder, so rebuild that first. It loads no house view,
branding or settings of your own. Of your environment it passes on only what a session needs to run
and to sign in to Claude. To sign in through a cloud provider, add its variables to `_KEEP` in
`run_repeats.py`. A session can still run Python and read files as you, so this is not a sandbox.

The stand-in server has no news, assessment, stock outlook, financials or quick-score tool. Reports
say those sections are unavailable.

| Case | What is different |
|---|---|
| `base` | complete data |
| `stale_score` | one holding has only an old score |
| `timeout` | one score call times out |
| `broad_outlook` | one country outlook names no sector |
| `house_view` | a house view is active |
| `view_conflict` | a house view is active and a client policy is supplied, so a conflict counts as a flag |
| `view_exclude` | a house view is active and excludes one region |
| `prohibited` | a client policy prohibits one holding that has no flags |
| `clean_prohibited` | no holding has a flag, and a client policy prohibits one |

In every case but `timeout` and `clean_prohibited`, one holding has three flags and a score that fell and then partly recovered. Its
status in `client-review` rests on how that trend is read.

Each problem line starts with one word:

- `WRONG`: at least one run differs from the answer that the data decides. A status, priority or flag
  cell that the grader cannot read with certainty keeps the report's own words, and a flag cell is
  marked `unclear`. Check such a line by hand, because the report may be right.
- `UNREAD`: at least one report did not give the reading in a form the grader knows. Every flag
  reading is `UNREAD` when Health Flags states a flag that no table row gives to its holding, or
  states one outside the holding tables without a symbol, as a general note on a cutoff does, or
  names a holding beside a flag and denies something in the same cell.
- `DIFFERS`: the runs disagree on something the case has no single answer for, such as a status
  that rests on a mixed score trend.

A session that exits with an error is never a pass. When its report has no problem, the tool names
the run and exits with 2. Run it again.

To add a workflow, set `readings` in its `eval_config.py`, add its name to `SKILLS`, and state
which readings the data decides in `expected_readings`. To add a case, add it to `CASES` in
`replay_server.py` and teach `expected` about it. Do not run this in CI: it needs a model.

## Calling it from CI

Structural CI already runs via `.github/workflows/evals.yml`: the offline grader suite plus
doc-lint scripts run on pull requests and pushes to `main`, with no secrets and no live
Parallax / MCP calls. It does **not** run on feature-branch pushes, so the gated push
guidance in the root `CLAUDE.md` skips the gate's CI wait; otherwise the gate waits for
checks that never register on that push. Verify the actual PR checks separately.

Live evals remain deliberately out of CI. To wire them in, add a job that exports the
contract env (API key + `MCP_CONFIG` + `ALLOWED_TOOLS` from CI secrets), then calls
`run_corpus.sh` followed by `grade_corpus.py` and fails the job on a non-zero grade. The
scripts are self-contained and secret-free; the secrets live only in the CI environment.
