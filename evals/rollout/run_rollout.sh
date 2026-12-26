#!/usr/bin/env bash
# evals/rollout/run_rollout.sh — one live fresh-session stock-review rollout,
# captured as stream-json (trajectory + final prose).
#
# Usage:
#   ./evals/rollout/run_rollout.sh '<args>' [lang] [label] [model]
# Example:
#   ./evals/rollout/run_rollout.sh AAPL en baseline claude-opus-4-8
#
# Output (gitignored): evals/results/stock-review_<label>_<id>_<UTC>.stream.json
# Cost: task-dependent Parallax credits; see skills/_parallax/token-costs.md.

set -euo pipefail

ARGS="${1:?usage: $0 '<args>' [lang] [label] [model]}"
LANG_ARG="${2:-en}"
LABEL="${3:-$(git rev-parse --short HEAD 2>/dev/null || echo nogit)}"
TARGET_MODEL="${4:-}"
TIMEOUT_SECONDS="${ROLLOUT_TIMEOUT_SECONDS:-900}"
# The idle timer and HTTP request deadline are separate. Async tools need both.
export MCP_TOOL_TIMEOUT="${MCP_TOOL_TIMEOUT:-300000}"
export CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT="${CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT:-0}"

command -v claude >/dev/null || { echo "claude CLI not on PATH" >&2; exit 1; }

REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
RESULTS="$REPO_ROOT/evals/results"
mkdir -p "$RESULTS"

# Skill is parameterized via env so existing stock-review callers are unchanged.
#   ROLLOUT_CMD              — slash command to invoke (default /parallax-stock-review)
#   ROLLOUT_PREFIX           — output filename prefix   (default stock-review)
#   ROLLOUT_TIMEOUT_SECONDS  — kill the rollout process group after N seconds
#                              (default 900); on timeout the partial output is
#                              removed and the script exits 124.
CMD="${ROLLOUT_CMD:-/parallax-stock-review}"
PREFIX="${ROLLOUT_PREFIX:-stock-review}"

# Bound the id: short-ticker skills (stock-review "AAPL") slug fine, but free-text
# skills (a thesis paragraph) would overflow the 255-byte filename limit. SAFE_ID is
# cosmetic (task identity is parsed from LABEL), but cap the slug and append a stable
# hash of the full args so ids stay unique + readable even when two long theses share
# a prefix.
RAW_ID=$(printf '%s_%s' "$ARGS" "$LANG_ARG" | tr -c 'A-Za-z0-9._-' '_')
ARGS_HASH=$(printf '%s_%s' "$ARGS" "$LANG_ARG" | cksum | cut -d' ' -f1)
SAFE_ID="$(printf '%.60s' "$RAW_ID")_${ARGS_HASH}"
TS=$(date -u +%Y%m%dT%H%M%SZ)
OUT="$RESULTS/${PREFIX}_${LABEL}_${SAFE_ID}_${TS}.stream.json"

PROMPT="$CMD ${ARGS}"
[ "$LANG_ARG" != "en" ] && PROMPT="$PROMPT $LANG_ARG"

echo "[rollout] task-dependent Parallax credits (see skills/_parallax/token-costs.md) — $PROMPT (label=$LABEL)" >&2

python3 - "$OUT" "$PROMPT" "$TARGET_MODEL" "$TIMEOUT_SECONDS" <<'PY'
import os
import signal
import subprocess
import sys

out, prompt, model, timeout_s = sys.argv[1:5]
cmd = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose"]
if model:
    cmd.extend(["--model", model])

# Live-connector flags (CI / live-eval use). All optional — unset leaves behavior
# unchanged, so existing stock-review callers are unaffected. See evals/rollout/README.md.
#   MCP_CONFIG    — path(s) to a .mcp.json defining the Parallax server (--mcp-config)
#   STRICT_MCP    — non-empty => --strict-mcp-config (ONLY the supplied servers load: reproducible)
#   ALLOWED_TOOLS — tool allowlist so a non-interactive run never stalls on a permission
#                   prompt (e.g. "mcp__claude_ai_Parallax__*")
#   DISALLOWED_TOOLS — tools the run must not use (--disallowedTools)
#   PLUGIN_DIR       — load the workflows from this plugin folder (--plugin-dir, --add-dir)
#   SETTING_SOURCES  — settings files to load, e.g. "project" to skip the user's own
if os.environ.get("MCP_CONFIG"):
    cmd.extend(["--mcp-config", *os.environ["MCP_CONFIG"].split()])
if os.environ.get("STRICT_MCP"):
    cmd.append("--strict-mcp-config")
if os.environ.get("ALLOWED_TOOLS"):
    cmd.extend(["--allowedTools", *os.environ["ALLOWED_TOOLS"].split()])
if os.environ.get("DISALLOWED_TOOLS"):
    cmd.extend(["--disallowedTools", *os.environ["DISALLOWED_TOOLS"].split()])
if os.environ.get("PLUGIN_DIR"):
    cmd.extend(["--plugin-dir", os.environ["PLUGIN_DIR"], "--add-dir", os.environ["PLUGIN_DIR"]])
if os.environ.get("SETTING_SOURCES"):
    cmd.extend(["--setting-sources", os.environ["SETTING_SOURCES"]])

proc = None
pending = None   # a signal that came before the session could be stopped


def kill_session():
    try:
        os.killpg(proc.pid, signal.SIGKILL)   # its own process group, so a signal to ours misses it
    except ProcessLookupError:
        pass


def stop(signum, _frame):
    """Stop the session, then die of the same signal, so that a calling loop stops too."""
    global pending
    if proc is None:
        pending = signum
        return
    kill_session()
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)


for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
    if signal.getsignal(signum) is not signal.SIG_IGN:   # nohup ignores a hangup on purpose
        signal.signal(signum, stop)

with open(out, "w") as fh:
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=fh,
        text=True,
        start_new_session=True,
    )
if pending:
    stop(pending, None)

try:
    proc.wait(timeout=int(timeout_s))
except subprocess.TimeoutExpired:
    kill_session()
    proc.wait()
    try:
        os.unlink(out)
    except OSError:
        pass
    sys.stderr.write(f"rollout timeout after {timeout_s}s: {prompt}\n")
    raise SystemExit(124)

raise SystemExit(proc.returncode)
PY

echo "$OUT"
