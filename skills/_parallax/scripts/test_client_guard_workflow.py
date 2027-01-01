"""Exercise the client guard workflow with synthetic events and a local GitHub API stub."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "client-guard.yml"

_FIXED_UNTRUSTED_ERROR = (
    "::error::Pull request from an outside contributor or a bot: the "
    "client-name scan does not run in CI. A maintainer scans it locally "
    "and merges; see CONTRIBUTING.md."
)


def _load(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    # PyYAML 1.1 resolves the unquoted scalar key `on` to the boolean True.
    if "on" not in data and True in data:
        data["on"] = data.pop(True)
    return data


def _run_steps(data: dict) -> list[dict]:
    return data["jobs"]["client-guard"]["steps"]


def _run_texts(data: dict) -> list[str]:
    return [s["run"] for s in _run_steps(data) if "run" in s]


def _checkout_step(data: dict) -> dict:
    for step in _run_steps(data):
        if step.get("uses", "").startswith("actions/checkout@"):
            return step
    raise AssertionError("no actions/checkout step found")


def _step_by_id(data: dict, step_id: str) -> dict:
    for step in _run_steps(data):
        if step.get("id") == step_id:
            return step
    raise AssertionError(f"no step with id {step_id!r} found")


def _step_by_name(data: dict, name: str) -> dict:
    for step in _run_steps(data):
        if step.get("name") == name:
            return step
    raise AssertionError(f"no step named {name!r} found")


@pytest.fixture(scope="module")
def wf() -> dict:
    return _load(WORKFLOW_PATH)


# --- trigger set -------------------------------------------------------------

def test_removed_triggers_absent(wf):
    on_block = wf["on"]
    for removed in ("pull_request", "pull_request_review", "pull_request_review_comment", "release"):
        assert removed not in on_block, f"{removed} must be removed (it let PR/review/release content run the workflow file)"


def test_pull_request_target_only_for_main(wf):
    # The environment's branch policy admits only main; a PR into any other
    # branch would otherwise show as a failed deployment.
    assert wf["on"]["pull_request_target"]["branches"] == ["main"]


def test_pull_request_target_types_no_labeled(wf):
    # `labeled` belonged to the removed maintainer-label override. There is
    # no in-CI override of the author-based trust gate any more, so there is
    # nothing for a `labeled` event to do here.
    types = wf["on"]["pull_request_target"]["types"]
    assert set(types) == {"opened", "edited", "synchronize", "reopened"}
    assert len(types) == 4
    assert "labeled" not in types


def test_push_restricted_to_main_no_tags(wf):
    push = wf["on"]["push"]
    assert push["branches"] == ["main"]
    assert "tags" not in push


def test_issues_and_issue_comment_present(wf):
    assert wf["on"]["issues"]["types"] == ["opened", "edited"]
    assert wf["on"]["issue_comment"]["types"] == ["created", "edited"]


# --- environment / permissions ------------------------------------------------

def test_job_uses_client_guard_environment(wf):
    assert wf["jobs"]["client-guard"]["environment"] == "client-guard"


def test_permissions_are_minimal_and_read_only(wf):
    assert wf["permissions"] == {"contents": "read"}
    assert wf["jobs"]["client-guard"]["permissions"] == {
        "contents": "read", "issues": "read", "pull-requests": "read"}


# --- checkout never fetches PR code ------------------------------------------

def test_checkout_default_no_pr_ref(wf):
    step = _checkout_step(wf)
    with_block = step.get("with", {})
    assert with_block.get("persist-credentials") is False
    assert "ref" not in with_block
    assert "repository" not in with_block


def test_concurrency_cancels_pr_runs_only(wf):
    assert wf["concurrency"]["cancel-in-progress"] == "${{ github.event_name == 'pull_request_target' }}"


# --- shell syntax --------------------------------------------------------------

def test_run_scripts_are_valid_bash(wf, tmp_path):
    for i, text in enumerate(_run_texts(wf)):
        script = tmp_path / f"step_{i}.sh"
        script.write_text(text, encoding="utf-8")
        result = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert result.returncode == 0, f"step {i} run: block fails bash -n: {result.stderr}"


# --- label-flow removal --------------------------------------------------------
# The owner-approved redesign replaces the maintainer-label override outright:
# no `labeled` trigger type (checked above) and no CLIENT_GUARD_LOCATIONS
# variable that used to suppress per-file paths on a labeled run.

def test_scan_step_env_has_no_locations_variable(wf):
    scan = _step_by_name(wf, "Scan for registered client names")
    env = scan.get("env", {})
    assert "CLIENT_GUARD_LOCATIONS" not in env
    assert set(env) == {"CLIENT_GUARD_KEY"}


# --- author permission checks --------------------------------------------------

PR = "pull_request_target"


def test_trust_controls_all_following_steps(wf):
    job = wf["jobs"]["client-guard"]
    assert "if" not in job
    trust, *steps = job["steps"]
    assert trust["id"] == "trust" and "if" not in trust
    assert trust["env"] == {"GH_TOKEN": "${{ github.token }}"}
    assert len(steps) == 5
    assert _step_by_name(wf, "Fetch PR head as a git object") in steps
    assert _step_by_name(wf, "Load the trusted guard copy") in steps
    assert _step_by_name(wf, "Scan for registered client names") in steps
    for step in steps:
        condition = "steps.trust.outputs.run_scan == 'true'"
        if step.get("name") == "Fetch PR head as a git object":
            condition = "github.event_name == 'pull_request_target' && " + condition
        assert step["if"] == condition


FIELDS = {PR: "pull_request", "issues": "issue", "issue_comment": "comment"}


ITEMS = {PR: "pullRequest", "issues": "issue"}
TEXT = {"number": 7, "title": "Sample title", "body": "Sample\r\nbody"}
MAINTAINER = {"__typename": "User", "login": "sample-editor"}
APP = {"__typename": "Bot", "login": "sample-app"}


def _text_state(title=TEXT["title"], body=TEXT["body"], editor=None, renamer=None):
    """The shape GitHub's GraphQL API returns for a PR or issue."""
    return {"title": title, "body": body, "editor": editor,
            "lastEditedAt": "2026-01-01T00:00:00Z" if editor else None,
            "timelineItems": {"nodes": [{"currentTitle": title, "actor": renamer}]
                              if renamer else []}}


def _response(state):
    return json.dumps({"data": {"repository": {"item": state}}})


def _text_payload(event, action, sender="sample-author", **text):
    item = {**TEXT, **text, "user": {"type": "User", "login": "sample-author"}}
    if event == PR:
        item["head"] = {"repo": {"full_name": "org/project"}}
    return {"action": action, "sender": {"type": "User", "login": sender}, FIELDS[event]: item}


def _check_event(wf, tmp_path, event, payload, permission, scan, calls, editor="read",
                 response=None, lookup=None, text_status=0):
    if event in ITEMS:
        payload[FIELDS[event]] = {**TEXT, **payload[FIELDS[event]]}
    path = tmp_path / "event.json"
    path.write_text(json.dumps(payload))
    stub = tmp_path / "gh"
    stub.write_text("""#!/bin/bash
if [ "$2" = graphql ]; then
  for arg in "$@"; do
    case "$arg" in
      owner=*) owner=${arg#*=} ;;
      name=*) name=${arg#*=} ;;
      number=*) number=${arg#*=} ;;
      *"pullRequest(number:"*) item=pullRequest ;;
      *"issue(number:"*) item=issue ;;
    esac
  done
  echo "graphql $owner/$name $item $number" >> "$CALL"
  echo private-diagnostic >&2
  printf '%s' "$TEXT_RESPONSE"
  exit "$TEXT_STATUS"
fi
echo "$@" >> "$CALL"
if [[ "$2" == */sample-editor/permission ]]; then RESPONSE="$EDITOR_ACCESS"; fi
echo private-diagnostic >&2
case "$RESPONSE" in
  error) echo '{"permission":"write"}'; exit 1 ;;
  malformed) echo invalid ;;
  *) printf '{"permission":"%s"}' "$RESPONSE" ;;
esac
""")
    stub.chmod(0o700)
    call = tmp_path / "call"
    output = tmp_path / "output"
    env = dict(PATH=f"{tmp_path}:{os.environ['PATH']}", CALL=str(call),
               RESPONSE=permission, EDITOR_ACCESS=editor, GITHUB_EVENT_NAME=event,
               TEXT_RESPONSE=_response(_text_state()) if response is None else response,
               TEXT_STATUS=str(text_status),
               GITHUB_EVENT_PATH=str(path), GITHUB_REPOSITORY="org/project",
               GITHUB_OUTPUT=str(output), GITHUB_ACTOR="other")
    result = subprocess.run(["bash", "-c", _step_by_id(wf, "trust")["run"]],
                            env=env, capture_output=True, text=True)
    if lookup is None:
        lookup = bool(calls)
    lookups = [f"graphql org/project {ITEMS[event]} 7"] if lookup and event in ITEMS else []
    assert (call.read_text().splitlines() if call.exists() else []) == lookups + [
        f"api repos/org/project/collaborators/{login}/permission" for login in calls
    ]
    fail = event == PR and not scan
    assert result.returncode == int(fail)
    assert output.read_text() == f"run_scan={str(scan).lower()}\n"
    assert result.stderr == ""
    assert result.stdout.strip() == (_FIXED_UNTRUSTED_ERROR if fail else "")


@pytest.mark.parametrize("event", [*FIELDS, "push"])
@pytest.mark.parametrize("permission,kind,allowed", [
    ("admin", "User", True),
    ("write", "User", True),
    ("read", "User", False),
    ("none", "User", False),
    ("unknown", "User", False),
    ("error", "User", False),
    ("malformed", "User", False),
    ("admin", "Bot", False),
    ("admin", None, False),
])
def test_author_permission(wf, tmp_path, event, permission, kind, allowed):
    payload = {"action": "created" if event == "issue_comment" else "opened"}
    if event != "push":
        payload[FIELDS[event]] = {
            "user": {"type": kind, "login": "sample-author"},
            "author_association": "MEMBER",
        }
    if event == PR:
        payload["pull_request"]["head"] = {"repo": {"full_name": "org/project"}}
    if event == "issue_comment":
        payload["issue"] = {"user": {"type": "User", "login": "other"}}
    calls = ["sample-author"] if event != "push" and kind == "User" else []
    _check_event(wf, tmp_path, event, payload, permission, event == "push" or allowed, calls)


@pytest.mark.parametrize("repo", [None, {"full_name": "fork/project"}])
def test_reject_foreign_or_deleted_head(wf, tmp_path, repo):
    payload = {"action": "opened", "pull_request": {
        "user": {"type": "User", "login": "sample-author"}, "head": {"repo": repo}}}
    _check_event(wf, tmp_path, PR, payload, "admin", False, [])


@pytest.mark.parametrize("event", FIELDS)
@pytest.mark.parametrize("author,editor,allowed", [
    ("write", "read", False),
    ("read", "admin", False),
    ("write", "error", False),
    ("admin", "write", True),
])
def test_edit_requires_both_accounts(wf, tmp_path, event, author, editor, allowed):
    payload = {"action": "edited", "sender": {"type": "User", "login": "sample-editor"},
               FIELDS[event]: {"user": {"type": "User", "login": "sample-author"}}}
    if event == PR:
        payload["pull_request"]["head"] = {"repo": {"full_name": "org/project"}}
    calls = ["sample-author"]
    if author != "read":
        calls.append("sample-editor")
    _check_event(wf, tmp_path, event, payload, author, allowed, calls, editor,
                 _response(_text_state(editor=MAINTAINER)))


@pytest.mark.parametrize("sender,allowed", [
    (None, False),
    ({"type": "Bot", "login": "sample-editor"}, False),
    ({"type": "User", "login": ""}, False),
    ({"type": "User", "login": "sample-author"}, True),
])
def test_validate_editor_before_lookup(wf, tmp_path, sender, allowed):
    payload = {"action": "edited", "sender": sender,
               "issue": {"user": {"type": "User", "login": "sample-author"}}}
    _check_event(wf, tmp_path, "issues", payload, "write", allowed,
                 ["sample-author"] if allowed else [])


# --- current title and body provenance ------------------------------------------

@pytest.mark.parametrize("event,action", [
    (PR, "opened"), (PR, "edited"), (PR, "synchronize"), (PR, "reopened"),
    ("issues", "opened"), ("issues", "edited"),
])
@pytest.mark.parametrize("state,editor,allowed", [
    (_text_state(), "read", True),
    (_text_state(editor=MAINTAINER), "write", True),
    (_text_state(renamer=MAINTAINER), "write", True),
    (_text_state(editor=MAINTAINER), "read", False),
    (_text_state(renamer=MAINTAINER), "read", False),
])
def test_last_editors_need_push_access(wf, tmp_path, event, action, state, editor, allowed):
    edited = state["editor"] or state["timelineItems"]["nodes"]
    _check_event(wf, tmp_path, event, _text_payload(event, action), "write", allowed,
                 ["sample-author"] + (["sample-editor"] if edited else []), editor,
                 _response(state))


@pytest.mark.parametrize("event,follow_ups", [(PR, ["synchronize", "reopened"]), ("issues", [])])
@pytest.mark.parametrize("field,other", [("body", "title"), ("title", "body")])
def test_denied_edit_stays_denied_until_replaced(wf, tmp_path, event, follow_ups, field, other):
    provenance = {"body": "editor", "title": "renamer"}
    app_edit = {field: "App text", provenance[field]: APP}
    steps = [("edited", "sample-app", app_edit, False)]
    steps += [(action, "sample-editor", app_edit, False) for action in follow_ups]
    app_edit_and_other = {**app_edit, other: "New text", provenance[other]: MAINTAINER}
    steps.append(("edited", "sample-editor", app_edit_and_other, False))
    replaced = {**app_edit_and_other, field: "Replaced text", provenance[field]: MAINTAINER}
    steps += [(action, "sample-editor", replaced, True) for action in ["edited", *follow_ups]]
    for i, (action, sender, state, allowed) in enumerate(steps):
        run = tmp_path / str(i)
        run.mkdir()
        payload = _text_payload(event, action, sender, title=state.get("title", TEXT["title"]),
                                body=state.get("body", TEXT["body"]))
        if sender == "sample-app":
            payload["sender"]["type"] = "Bot"
        calls = ["sample-author", "sample-editor"] if allowed else []
        _check_event(wf, run, event, payload, "write", allowed, calls, "write",
                     _response(_text_state(**state)), lookup=sender != "sample-app")


@pytest.mark.parametrize("event", ITEMS)
@pytest.mark.parametrize("response", [
    "",
    "invalid",
    "{}",
    _response(None),
    _response(_text_state()) * 2,
    json.dumps({**json.loads(_response(_text_state())), "errors": [{"message": "private"}]}),
    _response(_text_state(title="Newer title")),
    _response(_text_state(body="Newer body")),
    _response({**_text_state(), "lastEditedAt": "2026-01-01T00:00:00Z"}),
    _response({k: v for k, v in _text_state().items() if k != "lastEditedAt"}),
    _response({k: v for k, v in _text_state().items() if k != "editor"}),
    _response({**_text_state(), "timelineItems": None}),
    _response({**_text_state(), "timelineItems": {"nodes": [None]}}),
    _response({**_text_state(), "timelineItems": {"nodes": [
        {"currentTitle": TEXT["title"], "actor": None}]}}),
    _response({**_text_state(), "timelineItems": {"nodes": [
        {"currentTitle": "Other title", "actor": MAINTAINER}]}}),
])
def test_unverified_text_is_denied(wf, tmp_path, event, response):
    _check_event(wf, tmp_path, event, _text_payload(event, "opened"), "write", False, [],
                 "write", response, lookup=True)


@pytest.mark.parametrize("event", ITEMS)
def test_failed_text_lookup_is_denied(wf, tmp_path, event):
    _check_event(wf, tmp_path, event, _text_payload(event, "opened"), "write", False, [],
                 lookup=True, text_status=1)


@pytest.mark.parametrize("event", ITEMS)
def test_empty_body_matches_null_event_body(wf, tmp_path, event):
    _check_event(wf, tmp_path, event, _text_payload(event, "opened", body=None), "write", True,
                 ["sample-author"], response=_response(_text_state(body="")))


# --- the trusted-guard load step ---------------------------------------------

_GUARD_REL = "skills/_parallax/scripts/client_guard.py"


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def _repo_with_commit(tmp_path: Path, with_guard: bool, marker: str) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.invalid")
    _git(repo, "config", "user.name", "t")
    (repo / "README.md").write_text("x\n")
    if with_guard:
        (repo / _GUARD_REL).parent.mkdir(parents=True)
        (repo / _GUARD_REL).write_text(f"# {marker}\n")
        (repo / ".client-guard").mkdir()
        (repo / ".client-guard/registry.json").write_text("{}\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    return repo, _git(repo, "rev-parse", "HEAD")


def _run_load_step(data: dict, repo: Path, tmp_path: Path, env: dict[str, str]):
    """Run the "Load the trusted guard copy" step's script in `repo`.
    Returns (returncode, output, copied guard text or None, GITHUB_ENV text)."""
    step = _step_by_name(data, "Load the trusted guard copy")
    script = tmp_path / "load.sh"
    script.write_text(step["run"], encoding="utf-8")
    runner_temp = tmp_path / "runner_temp"
    runner_temp.mkdir()
    github_env = tmp_path / "github_env"
    github_env.write_text("")
    full_env = dict(os.environ)
    full_env.update({"RUNNER_TEMP": str(runner_temp), "GITHUB_ENV": str(github_env),
                     "EVENT_NAME": "", "PR_BASE": "", "PUSH_BEFORE": ""})
    full_env.update(env)
    r = subprocess.run(["bash", str(script)], cwd=repo, capture_output=True, text=True,
                       env=full_env)
    copied = runner_temp / "client_guard.py"
    return (r.returncode, r.stdout + r.stderr,
            copied.read_text() if copied.exists() else None, github_env.read_text())


def test_load_step_pr_never_falls_back_to_the_copy_under_test(wf, tmp_path):
    """A PR whose base has no guard must fail, not run a guard from the
    workspace: that copy is not the trusted revision, and running it would
    also skip CLIENT_GUARD_TRUSTED_REV and the registry-shrink check."""
    repo, base = _repo_with_commit(tmp_path, with_guard=False, marker="")
    (repo / _GUARD_REL).parent.mkdir(parents=True)
    (repo / _GUARD_REL).write_text("# workspace copy\n")
    rc, out, copied, env_text = _run_load_step(
        wf, repo, tmp_path, {"EVENT_NAME": "pull_request_target", "PR_BASE": base})
    assert rc == 2, out
    assert copied is None
    assert "CLIENT_GUARD_TRUSTED_REV" not in env_text


def test_load_step_issue_event_never_falls_back(wf, tmp_path):
    repo, _ = _repo_with_commit(tmp_path, with_guard=False, marker="")
    (repo / _GUARD_REL).parent.mkdir(parents=True)
    (repo / _GUARD_REL).write_text("# workspace copy\n")
    rc, out, copied, _ = _run_load_step(wf, repo, tmp_path, {"EVENT_NAME": "issues"})
    assert rc == 2, out
    assert copied is None


def test_load_step_pr_uses_the_trusted_revision_copy(wf, tmp_path):
    repo, base = _repo_with_commit(tmp_path, with_guard=True, marker="trusted copy")
    (repo / _GUARD_REL).write_text("# workspace copy\n")
    rc, out, copied, env_text = _run_load_step(
        wf, repo, tmp_path, {"EVENT_NAME": "pull_request_target", "PR_BASE": base})
    assert rc == 0, out
    assert copied == "# trusted copy\n"
    assert f"CLIENT_GUARD_TRUSTED_REV={base}" in env_text


def test_load_step_first_install_push_uses_the_checkout(wf, tmp_path):
    repo, base = _repo_with_commit(tmp_path, with_guard=False, marker="")
    (repo / _GUARD_REL).parent.mkdir(parents=True)
    (repo / _GUARD_REL).write_text("# first install\n")
    rc, out, copied, env_text = _run_load_step(
        wf, repo, tmp_path, {"EVENT_NAME": "push", "PUSH_BEFORE": base})
    assert rc == 0, out
    assert copied == "# first install\n"
    assert "CLIENT_GUARD_TRUSTED_REV" not in env_text


# --- the PR-head fetch step ----------------------------------------------------

def _workspace_with_pr_ref(tmp_path: Path, pr_number: str) -> tuple[Path, str]:
    origin, base = _repo_with_commit(tmp_path, with_guard=False, marker="")
    _git(origin, "checkout", "-q", "-b", "pr")
    (origin / "pr-only.txt").write_text("pr content\n")
    _git(origin, "add", "-A")
    _git(origin, "commit", "-qm", "pr")
    head = _git(origin, "rev-parse", "HEAD")
    _git(origin, "update-ref", f"refs/pull/{pr_number}/head", head)
    _git(origin, "checkout", "-q", base)
    _git(origin, "branch", "-q", "-D", "pr")
    workspace = tmp_path / "workspace"
    subprocess.run(["git", "clone", "-q", str(origin), str(workspace)], check=True,
                   capture_output=True)
    return workspace, head


def _run_fetch_step(data: dict, workspace: Path, tmp_path: Path, env: dict[str, str]):
    step = _step_by_name(data, "Fetch PR head as a git object")
    script = tmp_path / "fetch.sh"
    script.write_text(step["run"], encoding="utf-8")
    github_env = tmp_path / "github_env"
    github_env.write_text("")
    full_env = {**os.environ, "GITHUB_ENV": str(github_env), **env}
    r = subprocess.run(["bash", str(script)], cwd=workspace, capture_output=True, text=True,
                       env=full_env)
    return r.returncode, r.stdout + r.stderr, github_env.read_text()


def test_fetch_step_exports_pr_head_without_checking_it_out(wf, tmp_path):
    workspace, head = _workspace_with_pr_ref(tmp_path, "7")
    before = _git(workspace, "rev-parse", "HEAD")
    rc, out, env_text = _run_fetch_step(wf, workspace, tmp_path,
                                        {"PR_NUMBER": "7", "PR_HEAD": head})
    assert rc == 0, out
    assert env_text.splitlines() == [f"CLIENT_GUARD_CHANGE_REV={head}"]
    assert _git(workspace, "cat-file", "-t", head) == "commit"
    assert _git(workspace, "rev-parse", "HEAD") == before
    assert not (workspace / "pr-only.txt").exists()


def test_fetch_step_fails_when_announced_head_is_missing(wf, tmp_path):
    workspace, _ = _workspace_with_pr_ref(tmp_path, "7")
    rc, out, env_text = _run_fetch_step(wf, workspace, tmp_path,
                                        {"PR_NUMBER": "7", "PR_HEAD": "1" * 40})
    assert rc == 2, out
    assert env_text == ""


# --- the scan step -------------------------------------------------------------

def test_scan_step_runs_only_the_loaded_guard_copy_isolated(wf, tmp_path):
    record = tmp_path / "record.json"
    workspace_marker = tmp_path / "workspace-guard-ran"
    workspace = tmp_path / "workspace"
    (workspace / _GUARD_REL).parent.mkdir(parents=True)
    (workspace / _GUARD_REL).write_text(
        f"open({str(workspace_marker)!r}, 'w').write('ran')\n")
    runner_temp = tmp_path / "runner_temp"
    runner_temp.mkdir()
    (runner_temp / "client_guard.py").write_text(
        "import json, os, sys\n"
        "json.dump(dict(argv=sys.argv[1:], isolated=sys.flags.isolated,\n"
        "               root=os.environ.get('CLIENT_GUARD_REPO_ROOT'),\n"
        "               key=os.environ.get('CLIENT_GUARD_KEY')),\n"
        f"          open({str(record)!r}, 'w'))\n")
    step = _step_by_name(wf, "Scan for registered client names")
    script = tmp_path / "scan.sh"
    script.write_text(step["run"], encoding="utf-8")
    env = {**os.environ, "RUNNER_TEMP": str(runner_temp), "GITHUB_WORKSPACE": str(workspace),
           "CLIENT_GUARD_KEY": "synthetic-key"}
    r = subprocess.run(["bash", str(script)], cwd=workspace, capture_output=True, text=True,
                       env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(record.read_text()) == {
        "argv": ["ci"], "isolated": 1, "root": str(workspace), "key": "synthetic-key"}
    assert not workspace_marker.exists()
