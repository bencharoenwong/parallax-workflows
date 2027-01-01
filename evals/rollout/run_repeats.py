#!/usr/bin/env python3
"""Run a portfolio workflow several times on made-up data and report every answer that moves.

No Parallax credits: the only MCP server a run can reach is replay_server.py. Each run is a
fresh `claude -p` session, so it does use model tokens.

    python3 evals/rollout/run_repeats.py rebalance --runs 5
    python3 evals/rollout/run_repeats.py client-review --cases base stale_score --runs 3

Exit codes come from grade_corpus.py: 0 all readings right and the same, 1 a wrong, unread or
differing reading or a failed check, 2 a run that could not be graded. A session that exited with
an error also gives 2 when its report passes.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RESULTS = ROOT / "evals" / "results"
sys.path[:0] = [str(HERE), str(ROOT / "evals" / "graders"), str(ROOT / "skills" / "_parallax" / "house-view")]

import grade_corpus  # noqa: E402
import replay_server  # noqa: E402

SKILLS = ("rebalance", "client-review")
_SGT = dt.timezone(dt.timedelta(hours=8))   # house views are dated on the Singapore calendar
_BRANDING = re.compile(r"^_CONFIG_PATH: Path = .*$", re.M)
# What a session may inherit: enough to run and to sign in to Claude. A session can run Python, so it
# gets no other key, and no Parallax setting.
_KEEP = re.compile(r"PATH|HOME|USER|LOGNAME|SHELL|TMPDIR|TERM|LANG|LC_\w+|SSL_CERT_\w+|NODE_EXTRA_CA_CERTS"
                   r"|(?:HTTPS?|NO)_PROXY|(?:https?|no)_proxy|ANTHROPIC_\w+|CLAUDE_CONFIG_DIR|CLAUDE_CODE_OAUTH_TOKEN")
TIMED_OUT = 124   # run_rollout.sh's exit code


def copy_plugin(dest: Path) -> Path:
    """Copy plugin/ without its live server entry, and with the user's own branding off."""
    shutil.copytree(ROOT / "plugin", dest, ignore=shutil.ignore_patterns(".mcp.json", "__pycache__"))
    loader = dest / "skills" / "_parallax" / "white-label" / "loader.py"
    text, n = _BRANDING.subn(f'_CONFIG_PATH: Path = Path({str(dest / "no-branding.yaml")!r})', loader.read_text())
    if n != 1:
        raise RuntimeError(f"expected one _CONFIG_PATH line in {loader}, found {n}")
    loader.write_text(text)
    return dest


def write_view(folder: Path, today: dt.date, exclude: str = "") -> None:
    """Write a made-up house view that is active on `today`."""
    import yaml
    from view_commit import compute_view_hash, hash_prose_body

    start, end = today - dt.timedelta(days=20), today + dt.timedelta(days=60)
    stamp = f"{start}T09:00:00+08:00"
    ids = {"view_id": str(uuid.uuid5(uuid.NAMESPACE_URL, "replay-view")),
           "version_id": str(uuid.uuid5(uuid.NAMESPACE_URL, "replay-view-v1"))}
    view = {
        "metadata": {"schema_version": 1, "calibration_status": "heuristic_phase0", **ids,
                     "view_name": "Made-up view for testing", "uploader_role": "Other",
                     "effective_date": str(start), "valid_through": str(end),
                     "basis_statement": "Invented for a test.", "source_documents": [],
                     "parent_version_id": None, "uploaded_by": "test", "upload_timestamp": stamp,
                     "auto_expire_days": 90},
        "tilts": replay_server.VIEW_TILTS | ({"excludes": [exclude], "exclude_reasons": ["Test"]} if exclude else {}),
        "excludes": [],
        "extraction": {"source_type": "manual", "extracted_at": stamp, "uploader_confirmed": True},
    }
    view["metadata"]["view_hash"] = compute_view_hash(view)
    body = ("\n# Made-up view for testing\n\nOverweight the United States and Materials. "
            "Underweight Consumer Staples, Industrials and Financials.\n" + (f"Exclude {exclude.title()}.\n" if exclude else ""))
    front = {"paired_yaml_hash": view["metadata"]["view_hash"], "prose_body_hash": hash_prose_body(body), **ids}
    (folder / "view.yaml").write_text(yaml.safe_dump(view, sort_keys=False))
    (folder / "prose.md").write_text("---\n" + yaml.safe_dump(front, sort_keys=False) + "---\n" + body)


def write_policy(path: Path, today: dt.date, weights: dict, prohibited: str = "") -> None:
    """Write a made-up client policy with a range around every weight."""
    import yaml

    room = replay_server.POLICY_ROOM
    dimensions = {name: {
        "basis": "sleeve", "code_list": {"region": "parallax_region_v1", "sector": "gics_sector_v1"}[name],
        "strategic_allocation": base,
        "allocation_bands": {k: {"min": round(w - room, 4), "max": round(w + room, 4)} for k, w in base.items()},
    } for name, base in weights.items()}
    path.write_text(yaml.safe_dump({
        "metadata": {"schema_version": 1, "policy_id": str(uuid.uuid5(uuid.NAMESPACE_URL, "replay-policy")),
                     "policy_name": "Made-up policy for testing", "client_ref": "test-1", "supplied_by": "test",
                     "supplied_at": f"{today}T09:00:00+08:00", "as_of_date": str(today - dt.timedelta(days=20)),
                     "review_due": str(today + dt.timedelta(days=60)), "calibration_status": "heuristic_phase0"},
        "mandate": {"base_currency": "USD", "strategic_allocation": {"equity": 1.0},
                    "allocation_bands": {"equity": {"min": 0.95, "max": 1.0}},
                    "tactical_overlay": {"enabled": True, "max_total_tilt": 0.2, "max_tracking_error": None},
                    "prohibited_products": [prohibited] if prohibited else [], "sub_allocations": {"dimensions": dimensions}},
        "adaptation": {"k_preset": "balanced", "k": None},
    }, sort_keys=False))


def expected_status(skill: str, want: dict) -> str | dict:
    """The first published status that fits a holding, or the two it can be where a mixed score trend decides."""
    flags = want["flags"]
    if skill == "rebalance":   # parallax-rebalance/SKILL.md, Batch C item 4 "Status words"
        rows = (("outside your limit", want["barred"]),
                ("differs from your house view", "View Misalignment" in flags),
                ("flagged for review", flags),
                ("not fully checked", want["unchecked"]),
                ("your house view leans against it", want["leans_against"]))
        return next((status for status, fits in rows if fits), "no flag")
    # recommendation-matrix.md "Statuses"
    if want["barred"] or (len(flags) >= 3 and want["trend"] == "falling"):
        return "flagged for full-position review"
    if flags in (["Concentration"], ["View Misalignment"]):
        return "flagged for allocation review"
    if flags:
        status = f"flagged for {'partial-position' if 'Concentration' in flags else 'further'} review"
        open_to_reading = len(flags) >= 3 and want["trend"] == "mixed"
        return {"one of": ["flagged for full-position review", status]} if open_to_reading else status
    return "not fully checked" if want["unchecked"] else "no threshold breach"


def expected_readings(skill: str, case: replay_server.Case) -> dict:
    # Every case has a holding with three or more flags, or a barred one.
    out: dict = {"health": "attention", "house view": "applied" if case.view else "not applied"}
    for symbol, want in replay_server.expected(case).items():
        out[f"priority {symbol}"] = want["priority"].lower()
        out[f"status {symbol}"] = expected_status(skill, want)
        if skill == "rebalance":   # client-review states flags in prose
            out[f"flags {symbol}"] = want["flags"]
    return out


def session_env(work: Path, plugin: Path, skill: str, case: str, today: dt.date, timeout: int) -> dict:
    view = work / "house-view"
    view.mkdir()   # empty means no view; without this setting a run would load the user's own
    if replay_server.CASES[case].view:
        write_view(view, today, replay_server.CASES[case].exclude)
    config = work / "mcp.json"
    config.write_text(json.dumps({"mcpServers": {"parallax": {
        "command": sys.executable, "args": [str(HERE / "replay_server.py"), case, today.isoformat()]}}}))
    # ZDOTDIR points zsh at an empty folder, because the user's own startup files can set the key again.
    startup = work / "no-shell-startup"
    startup.mkdir()
    env = {k: v for k, v in os.environ.items() if _KEEP.fullmatch(k)}
    return env | {
        "ROLLOUT_CMD": f"/parallax:parallax-{skill}", "ROLLOUT_PREFIX": skill,
        "ROLLOUT_TIMEOUT_SECONDS": str(timeout), "PLUGIN_DIR": str(plugin), "SETTING_SOURCES": "project",
        "MCP_CONFIG": str(config), "STRICT_MCP": "1", "PARALLAX_HOUSE_VIEW_DIR": str(view),
        "ALLOWED_TOOLS": "Read Skill ToolSearch Write Bash(python3:*) mcp__parallax",
        "DISALLOWED_TOOLS": "WebSearch WebFetch Agent", "ZDOTDIR": str(startup),
    }


def run_one(work: Path, plugin: Path, args, case: str, i: int, today: dt.date, label: str) -> int:
    work.mkdir()
    spec = replay_server.CASES[case]
    book = replay_server.book_argument(spec)
    if spec.policy:
        write_policy(work / "policy.yaml", today, replay_server.policy_weights(spec), spec.prohibited)
        book += " policy=policy.yaml"
    done = subprocess.run(
        ["bash", str(HERE / "run_rollout.sh"), book, "en", f"{label}-{case}-{i}", args.model],
        cwd=work, env=session_env(work, plugin, args.skill, case, today, args.timeout),
        capture_output=True, text=True)
    saved = list((work / "evals" / "results").glob("*.stream.json"))
    for path in saved:
        shutil.copy(path, RESULTS / path.name)
    if not saved:   # a timed-out run leaves no file; an empty one makes the grader count it
        (RESULTS / f"{args.skill}_{label}-{case}-{i}_none.stream.json").write_text("")
    print(f"  {case} run {i}: exit {done.returncode}", file=sys.stderr, flush=True)
    return done.returncode


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("skill", choices=SKILLS)
    ap.add_argument("--cases", nargs="+", choices=list(replay_server.CASES), default=list(replay_server.CASES))
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--jobs", type=int, default=3, help="sessions at a time")
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--timeout", type=int, default=1500, help="seconds per session")
    args = ap.parse_args(argv)

    today = dt.datetime.now(_SGT).date()
    label = "replay" + dt.datetime.now(_SGT).strftime("%Y%m%dT%H%M%S")
    RESULTS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="parallax-replay-") as tmp:
        plugin = copy_plugin(Path(tmp) / "plugin")
        with ThreadPoolExecutor(args.jobs) as pool:
            runs = [(case, i) for i in range(1, args.runs + 1) for case in args.cases]
            jobs = [pool.submit(run_one, Path(tmp) / f"{case}-{i}", plugin, args, case, i, today, label)
                    for case, i in runs]
            try:
                codes = [job.result() for job in jobs]
            except BaseException:   # Ctrl-C too: do not start the sessions still waiting
                pool.shutdown(wait=False, cancel_futures=True)
                raise
    expected = RESULTS / f"{args.skill}_{label}_expected.json"
    expected.write_text(json.dumps({c: expected_readings(args.skill, replay_server.CASES[c]) for c in args.cases}))
    code = grade_corpus.main([label, "--prefix", args.skill, "--results", str(RESULTS), "--expected", str(expected)])
    if late := codes.count(TIMED_OUT):
        print(f"  TIMEOUT: {late} of the infra fails ran out of time. A workflow that hangs looks like this too.")
    failed = [f"{case} run {i} (exit {n})" for (case, i), n in zip(runs, codes) if n]
    if failed and code == 0:
        print(f"  SESSION ERROR: {', '.join(failed)}. The reports pass, but a failed session is not a pass. Run it again.")
        return 2
    return code


if __name__ == "__main__":
    raise SystemExit(main())
