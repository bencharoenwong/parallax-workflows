"""The infra-failure predicate must give ONE answer per stream.

`grade_corpus` excludes infra failures from its report and `runrecord` excludes
them from `AGGREGATABLE`. When the two disagree, the same run is dropped from
one report and averaged into the other — the specific corruption these tests
exist to prevent. Every case below is asserted through BOTH entry points.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import runrecord  # noqa: E402
from grade_corpus import detect_infra_failure  # noqa: E402
from infra_failure import detect_infra_failure as detect_raw  # noqa: E402

_INIT_OK = '{"type":"system","subtype":"init","mcp_servers":[{"name":"claude_ai_Parallax"}]}'
_RESULT = '{"type":"result","subtype":"success","result":"# report","is_error":false}'


def _both(raw: str) -> tuple[str | None, str | None]:
    """(grade_corpus verdict, runrecord verdict) for the same stream."""
    rec = runrecord.from_stream_json(raw, run_id="t")
    return detect_infra_failure(raw), rec.infra_reason


def _agree(raw: str) -> None:
    corpus_reason, record_reason = _both(raw)
    assert (corpus_reason is None) == (record_reason is None), (
        f"graders disagree: grade_corpus={corpus_reason!r} runrecord={record_reason!r}"
    )


def test_healthy_run_is_gradeable_by_both():
    raw = _INIT_OK + "\n" + _RESULT
    assert _both(raw) == (None, None)
    assert runrecord.from_stream_json(raw, run_id="t").aggregatable()


def test_spaced_401_in_a_successful_result_fails_both():
    """The regression: a pretty-printed `"error_status": 401` alongside a
    `subtype: success` result. A literal-substring test misses the space, so
    the run reads OK to one grader and infra_failure to the other."""
    raw = _INIT_OK + '\n{"type":"result","subtype":"success","error_status": 401}'
    corpus_reason, record_reason = _both(raw)
    assert corpus_reason is not None and record_reason is not None
    assert "401" in corpus_reason and "401" in record_reason
    _agree(raw)


def test_compact_401_fails_both():
    raw = _INIT_OK + '\n{"type":"system","status":401}\n' + _RESULT
    assert all(r is not None for r in _both(raw))
    _agree(raw)


def test_a_status_that_merely_starts_with_401_is_not_an_auth_failure():
    """Unanchored, the widened `"status": 401` alternative also matches 4010 —
    dropping a gradeable run from the aggregate as an authentication error."""
    raw = _INIT_OK + '\n{"type":"system","status":4010}\n' + _RESULT
    assert _both(raw) == (None, None)
    _agree(raw)


def test_401_unauthorized_prose_fails_both():
    raw = _INIT_OK + '\n{"type":"assistant","text":"401 Unauthorized"}\n' + _RESULT
    _agree(raw)


def test_a_401_quoted_inside_a_tool_result_is_not_an_auth_failure():
    """A Parallax response enumerating HTTP status codes (`get_docs`,
    `explain_methodology`) must not read as a connector auth failure: the run
    authenticated fine and would otherwise be silently dropped from the
    aggregate. Auth rejection is reported by the harness, not by a payload a
    tool handed back."""
    raw = (
        _INIT_OK + "\n"
        '{"type":"user","message":{"role":"user","content":[{"type":"tool_result",'
        '"content":"Errors: {\\"status\\": 401} means 401 Unauthorized; '
        'authentication_failed is returned when the key is stale."}]}}\n'
        + _RESULT
    )
    assert _both(raw) == (None, None)
    _agree(raw)


def test_a_401_beside_a_tool_result_in_the_same_event_still_fails_both():
    """Dropping tool-result blocks must not blind the scan to the rest of the
    event they were carried in."""
    raw = (
        _INIT_OK + "\n"
        '{"type":"user","error_status":401,"message":{"role":"user","content":'
        '[{"type":"tool_result","content":"fine"}]}}\n' + _RESULT
    )
    assert all(r is not None for r in _both(raw))
    _agree(raw)


def test_empty_stream_fails_both():
    _agree("   ")
    assert all(r is not None for r in _both("   "))


def test_missing_result_event_fails_both():
    _agree(_INIT_OK)
    assert all(r is not None for r in _both(_INIT_OK))


def test_missing_connector_fails_both():
    raw = '{"type":"system","subtype":"init","mcp_servers":[]}\n' + _RESULT
    corpus_reason, record_reason = _both(raw)
    assert "connector" in (corpus_reason or "").lower()
    assert "connector" in (record_reason or "").lower()


def test_empty_server_list_with_parallax_present_is_not_a_connector_failure():
    """Another server reporting an empty list must not be read as Parallax
    being absent. Connector state comes from the init event's own entries."""
    raw = (
        '{"type":"system","subtype":"init","mcp_servers":[{"name":"claude_ai_Parallax"}],'
        '"other_servers":{"mcp_servers":[]}}\n' + _RESULT
    )
    _agree(raw)
    assert _both(raw) == (None, None)


def test_connector_missing_is_detected_when_the_prompt_names_parallax():
    """The regression this pins: the rollout prompt IS the skill command
    (`/parallax-stock-review AAPL`), echoed back as a user event, so the word
    `parallax` is in every captured stream — including one where the connector
    failed to load. Deciding connector presence by substring-scanning the
    transcript therefore never fires when it matters, and the empty report gets
    scored as a skill failure instead of an infra failure."""
    raw = (
        '{"type":"system","subtype":"init","mcp_servers":[]}\n'
        '{"type":"user","message":{"role":"user","content":'
        '"/parallax-stock-review AAPL"}}\n' + _RESULT
    )
    assert "parallax" in raw.lower()
    corpus_reason, record_reason = _both(raw)
    assert "connector" in (corpus_reason or "").lower()
    assert "connector" in (record_reason or "").lower()


def test_foreign_connectors_only_is_a_connector_failure():
    """A session that loaded other servers but not Parallax cannot produce a
    Parallax report; the tool names in the prose must not vouch for the
    connector."""
    raw = (
        '{"type":"system","subtype":"init","mcp_servers":[{"name":"claude_ai_HubSpot"}]}\n'
        '{"type":"assistant","message":{"content":[{"type":"text",'
        '"text":"I could not reach mcp__claude_ai_Parallax__get_score_analysis."}]}}\n'
        + _RESULT
    )
    corpus_reason, record_reason = _both(raw)
    assert "connector" in (corpus_reason or "").lower()
    assert "connector" in (record_reason or "").lower()


def test_parallax_listed_but_not_connected_fails_both():
    raw = (
        '{"type":"system","subtype":"init","mcp_servers":'
        '[{"name":"claude_ai_Parallax","status":"failed"}]}\n' + _RESULT
    )
    corpus_reason, record_reason = _both(raw)
    assert "connector" in (corpus_reason or "").lower()
    assert "connector" in (record_reason or "").lower()


def test_parallax_listed_as_connected_is_gradeable():
    raw = (
        '{"type":"system","subtype":"init","mcp_servers":'
        '[{"name":"claude_ai_Parallax","status":"connected"},'
        '{"name":"claude_ai_HubSpot","status":"failed"}]}\n' + _RESULT
    )
    assert _both(raw) == (None, None)


def test_tracked_fixtures_are_gradeable():
    """Real captured streams carry no init event, so the connector check falls
    back to the raw signals. Those must not fire on a healthy transcript."""
    fixtures = sorted(
        (Path(__file__).parent.parent / "fixtures" / "stock-review").glob("golden_*.stream.json")
    )
    assert fixtures, "expected at least one golden fixture"
    for path in fixtures:
        raw = path.read_text(encoding="utf-8", errors="replace")
        assert _both(raw) == (None, None), f"{path.name} misread as an infra failure"


def test_parsed_result_checks_only_fire_with_a_parsed_result():
    """`subtype` counts only for the caller that passes the parsed result. An
    `api_error_status` counts for both."""
    raw = _INIT_OK + '\n{"type":"result","subtype":"error_during_execution"}'
    assert detect_raw(raw) is None
    assert detect_raw(raw, {"subtype": "error_during_execution"}) is not None
    raw = _INIT_OK + '\n{"type":"result","subtype":"success","api_error_status":529}'
    assert all(r is not None for r in _both(raw))


def test_infra_failure_run_is_never_aggregated():
    raw = _INIT_OK + '\n{"type":"result","subtype":"success","error_status": 401}'
    rec = runrecord.from_stream_json(raw, run_id="t")
    assert rec.status == runrecord.STATUS_INFRA_FAILURE
    assert not rec.aggregatable()


@pytest.mark.parametrize("is_error, text, dropped", [
    (True, "API Error: Can't reach the API server (ENOTFOUND)", True),
    (True, "API Error: The response stopped arriving. The response above may be incomplete.", True),
    (True, "API Error: Connection refused (ECONNREFUSED)", True),
    *((True, f"API Error: {text}", True) for text in (
        "Unable to connect to API", "No internet route", "Request timed out", "Connection closed before the response finished",
        "Connection lost mid-response", "Server error mid-response", "Your computer went to sleep mid-response",
        "The response stalled before a response was produced", "The response stream was malformed",
        "Part of the response never arrived")),
    (True, "The report ends here. API Error: Connection refused", False),
    (False, "API Error: Connection refused, quoted in a finished report", False),
    (True, "API Error: the response exceeded the 32000 output token maximum", False),
    (True, "## Portfolio Summary", False),
])
def test_a_dropped_connection_is_not_a_skill_failure(is_error, text, dropped):
    result = {"type": "result", "subtype": "success", "is_error": is_error, "result": text}
    for reason in _both(_INIT_OK + "\n" + json.dumps(result)):
        assert (reason is not None) == dropped
