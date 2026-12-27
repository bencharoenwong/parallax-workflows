"""Batch-grade a live corpus rollout and report a variance pass.

Reads every `evals/results/<prefix>_<label>-*.stream.json` produced by run_corpus.sh or
run_repeats.py, grades each with the tier-1 structural checks, and — for tasks run more than once —
reports the STABILITY of the model's judgments across the repeats: the spec's `readings`, or by
default Assumption Strength light, hype reading, coverage classification and load-bearing ranking.

Infrastructure failures (auth 401, empty transcript, connector missing) are detected and
reported SEPARATELY from skill failures: an empty transcript is not the skill's fault, and
counting it as a skill failure is the exact mistake this pipeline exists to prevent.

Pure helpers (detect_infra_failure / extract_readings / id_from_filename / stability) carry
no I/O and are unit-tested in test_grade_corpus.py. Only `main` touches the filesystem.

Usage:
    python3 evals/graders/grade_corpus.py <label> [--prefix stress-test-thesis] [--expected file.json]
"""
from __future__ import annotations

import argparse
import glob
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_HERE.parent / "skills" / "stress-test-thesis"))

from transcript import parse_stream_json  # noqa: E402
from tier1_structural import Check, grade_tier1  # noqa: E402
from eval_spec import load_spec  # noqa: E402
from infra_failure import detect_infra_failure, result_event  # noqa: E402,F401

_RESULTS = _HERE.parent / "results"

# These checks describe a report with no house view: a view puts its banner first and has its own disclaimer.
_NO_VIEW_CHECKS = {"clean_start", "disclaimer_present_correct"}
_REPORT_START = re.compile(r"\s*(?:#|\*\*|>|Active house view)")
_VIEW_DISCLAIMER = "This analysis reflects active house view"

# --- pure helpers -----------------------------------------------------------

# `detect_infra_failure` is re-exported from infra_failure so this module and
# runrecord cannot drift into disagreeing about which runs are gradeable.


def _light(prose: str, section_kw: str, labels: tuple[str, ...]) -> str | None:
    """The `<glyph> <Label>` reading bound on the first matching line (adjacency-bound,
    mirroring the tier-1 checks so the variance view agrees with the grader)."""
    pat = re.compile(r"(🔴|🟡|🟢)\s*\**\s*\b(" + "|".join(labels) + r")\b", re.I)
    for line in prose.splitlines():
        if section_kw in line.lower():
            m = pat.search(line)
            if m:
                return f"{m.group(1)} {m.group(2).title()}"
    # fall back to first line anywhere carrying a bound reading
    for line in prose.splitlines():
        m = pat.search(line)
        if m and section_kw in prose.lower():
            return f"{m.group(1)} {m.group(2).title()}"
    return None


def extract_readings(prose: str) -> dict:
    """The four judgment signals whose stability we track across repeated runs."""
    strength = _light(prose, "assumption strength", ("weak", "mixed", "strong"))
    hype = _light(prose, "bias & conviction", ("low", "elevated", "high"))
    cov = None
    lines = prose.splitlines()
    for i, line in enumerate(lines):
        if re.match(r"#*\s*coverage notice", line.strip(), re.I):
            body = " ".join(lines[i + 1:i + 4]).lower()
            cov = next((k for k in ("out-of-scope", "out of scope", "partial", "full") if k in body), None)
            break
    lb: list[str] = []
    cap = False
    for line in lines:
        if re.match(r"#*.*load-bearing", line.strip(), re.I):
            cap = True
            continue
        if cap and re.match(r"#+\s", line.strip()):
            break
        if cap:
            for m in re.findall(r"\b([a-z]+-\d+)\b", line):
                if m not in lb:
                    lb.append(m)
    return {"strength": strength, "hype": hype, "coverage": cov, "load_bearing": lb[:4]}


def id_from_filename(name: str, prefix: str, label: str) -> str | None:
    """Recover the corpus task id from a run_corpus.sh filename.

    run_corpus.sh labels each run `<label>-<id>-<i>`, so the file is
    `<prefix>_<label>-<id>-<i>_<safe>_<ts>.stream.json`. Task ids carry underscores but no
    hyphens, so the id is the token between `<label>-` and the next hyphen."""
    stem = f"{prefix}_{label}-"
    if not name.startswith(stem):
        return None
    rest = name[len(stem):]
    return rest.split("-", 1)[0] or None


def stability(values: list) -> dict:
    """Summarize a list of readings from repeated runs: unique set + whether it never moved."""
    norm = [tuple(v) if isinstance(v, list) else v for v in values]
    uniq = list(dict.fromkeys(norm))
    return {"n": len(values), "unique": uniq, "stable": len(uniq) <= 1}


def check_expected(runs: list[dict], want: dict) -> tuple[list[str], list[str]]:
    """Compare repeated runs of one case. Returns (problems, notes).

    `want` holds the readings the case's data decides, {"one of": [...]} where the rules allow
    more than one, and None for a reading with no known answer. A problem is a reading that a
    run did not give (UNREAD, as runs that all failed to parse do not agree), one that is wrong
    against `want` (WRONG), or one that moves between runs (DIFFERS).
    """
    problems, notes = [], []
    for key in sorted({*want, *(k for r in runs for k in r)}):
        given = [r.get(key, "UNREAD") for r in runs]
        counts = Counter(tuple(v) if isinstance(v, list) else v for v in given)
        shown = ", ".join(f"{_show(v)} x{n}" for v, n in counts.most_common())
        expected = want.get(key)
        allowed = expected["one of"] if isinstance(expected, dict) else None if expected is None else [expected]
        if "UNREAD" in counts:
            problems.append(f"UNREAD   {key}: {shown}")
        elif allowed and not set(counts) <= set(allowed):
            problems.append(f"WRONG    {key}: expected {' or '.join(map(_show, allowed))}, got {shown}")
        elif len(counts) > 1:
            problems.append(f"DIFFERS  {key}: {shown}")
        else:
            notes.append(f"SAME     {key}: {shown}")
    return problems, notes


def _show(value) -> str:
    return (" + ".join(value) or "no flags") if isinstance(value, tuple) else str(value)


# --- CLI --------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("label")
    ap.add_argument("--prefix", default="stress-test-thesis")
    ap.add_argument("--results", default=str(_RESULTS))
    ap.add_argument("--expected", help="JSON {task id: {reading: value}}; a wrong, unread or "
                                       "differing reading then fails the grade")
    args = ap.parse_args(argv)

    spec = load_spec(args.prefix)
    read = spec.readings or (lambda t: extract_readings(t.final_prose))
    expected = json.loads(Path(args.expected).read_text()) if args.expected else {}
    pattern = str(Path(args.results) / f"{args.prefix}_{args.label}-*.stream.json")
    files = sorted(glob.glob(pattern))
    if not files:
        print(f"no result files match {pattern}", file=sys.stderr)
        return 5

    by_id: dict[str, list] = defaultdict(list)
    infra: list[tuple[str, str]] = []
    skill_fail = 0

    print(f"\n=== corpus grade: label={args.label} ({len(files)} run(s)) ===")
    for f in files:
        name = Path(f).name
        tid = id_from_filename(name, args.prefix, args.label) or "?"
        raw = Path(f).read_text()
        reason = detect_infra_failure(raw)
        if reason:
            infra.append((tid, reason))
            print(f"  [INFRA] {tid:22s} {reason}")
            continue
        t = parse_stream_json(raw)
        checks = grade_tier1(t, spec)
        if expected.get(tid, {}).get("house view") == "applied":
            checks = [c for c in checks if c.name not in _NO_VIEW_CHECKS]
            checks.append(Check("view_disclaimer_present", _VIEW_DISCLAIMER in t.final_prose, "view disclaimer present"))
            checks.append(Check("view_clean_start", bool(_REPORT_START.match(t.final_prose)), "opens with the report"))
        end = result_event(raw)   # a complete report can come before the error
        if end.get("is_error") or end.get("subtype", "success") != "success":
            checks = [*checks, Check("run_ended_cleanly", False, "the session ended in an error")]
        fails = [c.name for c in checks if not c.passed]
        readings = read(t)
        by_id[tid].append(readings)
        ok = not fails
        skill_fail += 0 if ok else 1
        tag = "PASS" if ok else "FAIL"
        print(f"  [{tag}] {tid:22s} tier1 {len(checks)-len(fails)}/{len(checks)}"
              + ("" if spec.readings else f"  strength={readings['strength']} hype={readings['hype']}"
                                          f" cov={readings['coverage']}")
              + (f"  fails={fails}" if fails else ""))

    moved = 0
    for tid, want in expected.items():
        runs = by_id.pop(tid, [])
        want = {k: tuple(v) if isinstance(v, list) else v for k, v in want.items()}
        problems, notes = check_expected(runs, want) if runs else (["UNREAD   no graded run"], [])
        moved += len(problems)
        print(f"\n--- {tid}: {len(runs)} run(s), {len(notes)} readings "
              f"{'the same' if len(runs) > 1 else 'given, nothing to compare'}, {len(problems)} problem(s) ---")
        for line in problems:
            print(f"  {line}")

    # variance pass — only meaningful for ids run more than once
    printed_hdr = False
    for tid, runs in by_id.items():
        if len(runs) < 2:
            continue
        if not printed_hdr:
            print("\n--- variance (repeated runs) ---")
            printed_hdr = True
        for key in dict.fromkeys(k for r in runs for k in r):
            s = stability([r.get(key) for r in runs])
            flag = "STABLE " if s["stable"] else "UNSTABLE"
            print(f"  {tid:22s} {key:13s} [{flag}] {s['unique']}")

    print("\n--- summary ---")
    print(f"  graded runs : {len(files) - len(infra)}")
    print(f"  skill fails : {skill_fail}")
    print(f"  infra fails : {len(infra)}")
    if expected:
        print(f"  readings wrong, unread or differing: {moved}")
    if infra:
        print("  NOTE: infra fails are NOT skill failures — fix the harness/connector, then re-run.")
    # exit codes: 2 = infra problem (inconclusive), 1 = a real skill failure or, with --expected,
    # a wrong, unread or differing reading, 0 = clean
    return 2 if infra else (1 if skill_fail or moved else 0)


if __name__ == "__main__":
    raise SystemExit(main())
