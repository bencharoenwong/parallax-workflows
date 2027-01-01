"""End-to-end orchestration tests for maker.py.

Verifies:
- audit row format conforms to loader.md §6.1/§6.2 (forbidden keys absent).
- provenance.yaml has generator_synthesis entries with valid fields.
- hash chain integrity (audit_chain.verify_chain passes).
- gate is required (no save path bypasses it).
- shadow_diff short-circuits save.
- hard abort fires when unreachable_share > 30%.
"""
from __future__ import annotations

import datetime
import json
from pathlib import Path

import pytest
import yaml

import audit_chain
import gate_present
import maker
import provenance_classes
import view_status

from maker import (
    DEFAULT_COMPONENTS,
    HARDCODED_COVERAGE,
    MARKET_TO_SCHEMA_KEY,
    SKILL_NAME,
    MakerOptions,
    MakerOrchestrator,
    MCPResponses,
    MCPRunner,
)


FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict:
    with open(FIXTURES / name, "r", encoding="utf-8") as f:
        return json.load(f)


class _FixtureRunner(MCPRunner):
    """Mock MCPRunner that returns fixtures or synthetic responses for any market."""

    def __init__(
        self,
        markets: list[str] | None = None,
        unreachable: set[str] | None = None,
        list_macro_countries_response: dict | None = None,
    ):
        self.markets = markets if markets is not None else list(HARDCODED_COVERAGE)
        self.unreachable = unreachable or set()
        self._list_response = list_macro_countries_response

    def list_macro_countries(self):
        if self._list_response is not None:
            return self._list_response
        return {
            "success": True,
            "countries": self.markets + ["Global"],
        }

    def get_telemetry(self, fields):
        return _load("telemetry_full.json")

    def macro_analyst_batch(self, requests, *, concurrency=8, per_call_timeout_s=45):
        out: dict[tuple[str, str], dict | None] = {}
        for market, comp in requests:
            if market in self.unreachable:
                out[(market, comp)] = None
                continue
            out[(market, comp)] = self._response_for(market, comp)
        return out

    def _response_for(self, market: str, component: str) -> dict | None:
        # Prefer real fixtures where available.
        if market == "United States" and component == "macro_indicators":
            return _load("us_macro_indicators.json")
        if market == "Japan" and component == "tactical":
            return _load("japan_tactical.json")
        if market == "China" and component == "macro_indicators":
            return _load("china_macro_indicators.json")

        # Synthetic minimal-success response so other markets contribute to
        # fan-out summary and per-region tilts.
        return {
            "report_date": "2026-05-19",
            "market": market,
            "component": component,
            "success": True,
            "content": (
                f"{market} {component}: constructive backdrop with selective "
                "overweight bias; favourable positioning. " if component != "sectors"
                else "Sector ranking data remains unavailable for this reporting period."
            ),
        }


@pytest.fixture
def tmp_view_dir(tmp_path: Path) -> Path:
    d = tmp_path / "active-house-view"
    return d


@pytest.fixture
def runner() -> _FixtureRunner:
    return _FixtureRunner()


def _confirm_dispose(prompt: gate_present.GatePrompt) -> str:
    return "confirm"


# ---------------------------------------------------------------------------
# Step 1: list_macro_countries resolution
# ---------------------------------------------------------------------------


def test_resolve_covered_markets_excludes_global():
    orc = MakerOrchestrator(MakerOptions())
    runner = _FixtureRunner(markets=["United States", "Japan", "Global"])
    markets, _ = orc.resolve_covered_markets(runner)
    assert "Global" not in markets
    assert "United States" in markets
    assert "Japan" in markets


def test_resolve_covered_markets_applies_filter():
    orc = MakerOrchestrator(MakerOptions(market_filter=["us"]))
    runner = _FixtureRunner()
    markets, _ = orc.resolve_covered_markets(runner)
    assert markets == ["United States"]


def test_resolve_falls_back_to_hardcoded_on_list_failure():
    orc = MakerOrchestrator(MakerOptions())
    runner = _FixtureRunner(list_macro_countries_response={"success": False, "countries": []})
    markets, _ = orc.resolve_covered_markets(runner)
    assert set(markets) == set(HARDCODED_COVERAGE)


def test_resolve_covered_markets_drops_unweighted_markets():
    """Regression guard for the 2026-10 coverage-count drift.

    `list_macro_countries` now returns markets (e.g. "Brazil") that
    `aggregator_weights.yaml` / `MARKET_TO_SCHEMA_KEY` has no weight for.
    Fanning out to them would pay for macro_analyst calls that
    `cross_country.aggregate`'s `weights.get(k, 0.0)` then zero-weights —
    paid-for signal silently dropped. `resolve_covered_markets` must filter
    them out rather than fan out to them.
    """
    orc = MakerOrchestrator(MakerOptions())
    runner = _FixtureRunner(markets=["United States", "Japan", "Brazil", "Global"])
    markets, _ = orc.resolve_covered_markets(runner)
    assert "Brazil" not in markets
    assert "Global" not in markets
    assert set(markets) == {"United States", "Japan"}


# ---------------------------------------------------------------------------
# DEFAULT_COMPONENTS fan-out set (cost regression guard)
# ---------------------------------------------------------------------------


def test_default_components_excludes_fixed_income():
    """Cost regression guard.

    `fixed_income` was dropped from the default fan-out because no
    downstream formula consumes it (macro_analyst was fanned out per
    market for `fixed_income` — 14x/run — with the response never read by
    cross_country, pillar_compose, or pillar_formulas). Re-add it ONLY in
    the same change that lands a consuming formula (the deferred "rates
    leg" of econometrics_phase) — a silent re-add here would reinflate the
    make-house-view / judge-house-view MCP fan-out from 14x4 back to 14x5.
    """
    assert DEFAULT_COMPONENTS == ("macro_indicators", "tactical", "sectors", "news")
    assert len(DEFAULT_COMPONENTS) == 4
    assert "fixed_income" not in DEFAULT_COMPONENTS


def test_fan_out_requests_no_fixed_income_component(tmp_view_dir: Path):
    """Functional companion to the structural guard above.

    Verifies the actual fan-out request set built from `DEFAULT_COMPONENTS`
    (not just the constant in isolation) excludes `fixed_income` for every
    covered market.
    """
    orc = MakerOrchestrator(
        MakerOptions(view_dir=tmp_view_dir, market_filter=["us", "japan"])
    )
    runner = _FixtureRunner()
    markets, _ = orc.resolve_covered_markets(runner)
    per_market, _telemetry = orc.fan_out(runner, markets)
    assert per_market, "fan_out should return per-market responses"
    for m in per_market:
        assert set(m.components.keys()) == set(DEFAULT_COMPONENTS)
        assert "fixed_income" not in m.components


# ---------------------------------------------------------------------------
# End-to-end save: audit + provenance + chain
# ---------------------------------------------------------------------------


def test_end_to_end_save_produces_valid_audit_row(tmp_view_dir: Path):
    orc = MakerOrchestrator(
        MakerOptions(view_dir=tmp_view_dir, market_filter=["us", "japan", "china"])
    )
    runner = _FixtureRunner()
    result = orc.execute_synthesis(runner, dispose_fn=_confirm_dispose)
    assert result.disposition == "confirm"
    assert result.saved_paths is not None
    assert tmp_view_dir.is_dir()
    audit_path = tmp_view_dir / "audit.jsonl"
    assert audit_path.exists()

    # Read the audit entry and verify shape.
    lines = audit_path.read_text().strip().splitlines()
    assert lines, "audit.jsonl should have at least one entry"
    entry = json.loads(lines[-1])
    assert entry["action"] == "generate"
    assert entry["applied"] is True
    assert entry["skill"] == SKILL_NAME
    assert entry["calibration_status"] == "heuristic_phase0"
    assert isinstance(entry["source_tools"], list)
    assert entry["source_tools"]
    # provenance_hash is present + 64 hex chars.
    assert len(entry["provenance_hash"]) == 64

    # Loader.md §6.2 forbids these keys on the generate row.
    for forbidden in (
        "composition_formula",
        "aggregator_weights_ref",
        "source_snippets",
        "pillar_missing_inputs",
    ):
        assert forbidden not in entry, f"forbidden key {forbidden!r} on audit row"


def test_save_leaves_a_symlinked_view_dir_target_mode_alone(tmp_path: Path):
    """Matches audit_append.py's `if not view_dir.is_symlink(): os.chmod(...)`
    guard -- a view dir pointing at a symlink must not have its target's mode
    silently overwritten to 0o700 by the maker's save path."""
    target = tmp_path / "real-view"
    target.mkdir(mode=0o755)
    target.chmod(0o755)
    view_dir = tmp_path / "view-link"
    view_dir.symlink_to(target, target_is_directory=True)

    orc = MakerOrchestrator(
        MakerOptions(view_dir=view_dir, market_filter=["us", "japan", "china"])
    )
    runner = _FixtureRunner()
    result = orc.execute_synthesis(runner, dispose_fn=_confirm_dispose)
    assert result.saved_paths is not None
    assert target.stat().st_mode & 0o777 == 0o755


def test_provenance_yaml_has_generator_synthesis_entries(tmp_view_dir: Path):
    orc = MakerOrchestrator(
        MakerOptions(view_dir=tmp_view_dir, market_filter=["us", "japan", "china"])
    )
    runner = _FixtureRunner()
    orc.execute_synthesis(runner, dispose_fn=_confirm_dispose)

    prov_path = tmp_view_dir / "provenance.yaml"
    assert prov_path.exists()
    with open(prov_path, "r") as f:
        prov = yaml.safe_load(f)
    assert isinstance(prov, dict) and prov, "provenance.yaml should have entries"

    # Every entry should validate against generator_synthesis spec.
    for path, entry in prov.items():
        errs = provenance_classes.validate_provenance_entry(entry)
        assert not errs, f"{path}: {errs}"
        assert entry["class"] == "generator_synthesis"
        # Required composition_formula + aggregator_weights_ref live here,
        # NOT on the audit row.
        assert "composition_formula" in entry
        assert "aggregator_weights_ref" in entry


@pytest.mark.parametrize("moment", [
    "2026-12-23T15:30:00+00:00",
    "2026-12-23T20:00:00+00:00",  # Singapore is a day ahead of UTC
    "2026-12-24T01:50:00+00:00",  # UTC is a day ahead of New York
])
def test_a_saved_view_is_in_effect_at_the_moment_it_is_saved(
    tmp_view_dir: Path, monkeypatch, moment: str
):
    real = datetime.datetime
    frozen = real.fromisoformat(moment)

    class _Clock(real):
        @classmethod
        def now(cls, tz=None):
            return frozen.astimezone(tz) if tz else frozen.replace(tzinfo=None)

    monkeypatch.setattr(maker, "datetime", _Clock)
    monkeypatch.setattr(view_status, "datetime", _Clock)
    MakerOrchestrator(MakerOptions(view_dir=tmp_view_dir)).execute_synthesis(
        _FixtureRunner(), dispose_fn=_confirm_dispose)
    status = view_status.compute_status(tmp_view_dir)
    assert status.state == "active"
    assert status.effective_date == view_status.view_date(frozen).isoformat()


def test_audit_chain_verifies(tmp_view_dir: Path):
    orc = MakerOrchestrator(
        MakerOptions(view_dir=tmp_view_dir, market_filter=["us", "japan", "china"])
    )
    runner = _FixtureRunner()
    orc.execute_synthesis(runner, dispose_fn=_confirm_dispose)

    audit_path = tmp_view_dir / "audit.jsonl"
    entries = audit_chain.verify_chain(audit_path)
    assert entries
    # First entry must carry chain_root flag.
    assert entries[0].get("chain_root") is True


# ---------------------------------------------------------------------------
# View YAML written matches save path semantics
# ---------------------------------------------------------------------------


def test_view_yaml_round_trips(tmp_view_dir: Path):
    orc = MakerOrchestrator(
        MakerOptions(view_dir=tmp_view_dir, market_filter=["us", "japan"])
    )
    runner = _FixtureRunner()
    result = orc.execute_synthesis(runner, dispose_fn=_confirm_dispose)
    view_path = tmp_view_dir / "view.yaml"
    with open(view_path, "r") as f:
        view = yaml.safe_load(f)
    assert view["metadata"]["view_id"] == result.view_id
    assert view["metadata"]["version_id"] == result.version_id
    assert view["metadata"]["calibration_status"] == "heuristic_phase0"
    assert view["extraction"]["uploader_confirmed"] is True
    # Synthesized views default to 30-day auto-expire.
    assert view["metadata"]["auto_expire_days"] == 30
    # Pillar values present in tilts.pillars.
    pillars = view["tilts"]["pillars"]
    assert set(pillars.keys()) == {
        "econometrics_phase",
        "valuation_state",
        "market_entropy",
        "psychological_wavelength",
    }


def test_prose_md_paired_yaml_hash_matches_view_hash(tmp_view_dir: Path):
    orc = MakerOrchestrator(
        MakerOptions(view_dir=tmp_view_dir, market_filter=["us"])
    )
    runner = _FixtureRunner()
    orc.execute_synthesis(runner, dispose_fn=_confirm_dispose)

    prose_path = tmp_view_dir / "prose.md"
    text = prose_path.read_text()
    # frontmatter contains paired_yaml_hash + prose_body_hash.
    assert "paired_yaml_hash:" in text
    assert "prose_body_hash:" in text


# ---------------------------------------------------------------------------
# Gate is REQUIRED (no save path bypass)
# ---------------------------------------------------------------------------


def test_no_dispose_fn_raises_when_not_shadow_diff(tmp_view_dir: Path):
    orc = MakerOrchestrator(
        MakerOptions(view_dir=tmp_view_dir, market_filter=["us"])
    )
    runner = _FixtureRunner()
    with pytest.raises(ValueError, match="dispose_fn"):
        orc.execute_synthesis(runner)


def test_abandon_disposition_does_not_save(tmp_view_dir: Path):
    orc = MakerOrchestrator(
        MakerOptions(view_dir=tmp_view_dir, market_filter=["us"])
    )
    runner = _FixtureRunner()
    result = orc.execute_synthesis(runner, dispose_fn=lambda p: "abandon")
    assert result.disposition == "abandoned"
    assert result.saved_paths is None
    assert not (tmp_view_dir / "view.yaml").exists()


# ---------------------------------------------------------------------------
# Shadow-diff mode short-circuits save
# ---------------------------------------------------------------------------


def test_shadow_diff_returns_report_without_save(tmp_view_dir: Path):
    orc = MakerOrchestrator(
        MakerOptions(
            view_dir=tmp_view_dir,
            market_filter=["us", "japan"],
            shadow_diff=True,
        )
    )
    runner = _FixtureRunner()
    # No dispose_fn required in shadow_diff mode.
    result = orc.execute_synthesis(runner)
    assert result.disposition == "shadow_diff"
    assert result.shadow_diff_report is not None
    assert "ADDITIVE" in result.shadow_diff_report
    # No save: view.yaml should NOT exist.
    assert not (tmp_view_dir / "view.yaml").exists()


# ---------------------------------------------------------------------------
# Hard abort on unreachable_share > 30%
# ---------------------------------------------------------------------------


def test_hard_abort_when_unreachable_share_above_threshold(tmp_view_dir: Path):
    """Make most markets unreachable → execute_synthesis raises."""
    markets = ["United States", "Japan", "China"]
    # 2/3 unreachable = 66% > 30%
    runner = _FixtureRunner(
        markets=markets, unreachable={"Japan", "China"}
    )
    orc = MakerOrchestrator(
        MakerOptions(
            view_dir=tmp_view_dir,
            market_filter=[MARKET_TO_SCHEMA_KEY[m] for m in markets],
        )
    )
    with pytest.raises(RuntimeError, match="unreachable_share"):
        orc.execute_synthesis(runner, dispose_fn=_confirm_dispose)


# ---------------------------------------------------------------------------
# Pillars surfaced in result
# ---------------------------------------------------------------------------


def test_pillars_surface_on_result(tmp_view_dir: Path):
    orc = MakerOrchestrator(
        MakerOptions(view_dir=tmp_view_dir, market_filter=["us", "japan", "china"])
    )
    runner = _FixtureRunner()
    result = orc.execute_synthesis(runner, dispose_fn=_confirm_dispose)
    assert result.pillars is not None
    assert set(result.pillars.keys()) == {"omega", "phi", "xi", "psi"}
    assert result.aggregated is not None
    assert result.mcp_responses is not None


# ---------------------------------------------------------------------------
# response_hash determinism
# ---------------------------------------------------------------------------


def test_mcp_responses_response_hash_is_deterministic():
    runner = _FixtureRunner()
    orc = MakerOrchestrator(MakerOptions(market_filter=["us"]))
    markets, raw = orc.resolve_covered_markets(runner)
    per_market, telemetry = orc.fan_out(runner, markets)
    r1 = MCPResponses(list_macro_countries=raw, per_market=per_market, telemetry=telemetry)
    _, hash1 = r1.as_chain_payload()

    # Rebuild — should produce identical hash.
    per_market2, telemetry2 = orc.fan_out(runner, markets)
    r2 = MCPResponses(list_macro_countries=raw, per_market=per_market2, telemetry=telemetry2)
    _, hash2 = r2.as_chain_payload()

    assert hash1 == hash2
    assert len(hash1) == 64


def test_source_tools_list_includes_per_market_per_component(tmp_view_dir: Path):
    orc = MakerOrchestrator(
        MakerOptions(view_dir=tmp_view_dir, market_filter=["us", "japan"])
    )
    runner = _FixtureRunner()
    orc.execute_synthesis(runner, dispose_fn=_confirm_dispose)
    audit_path = tmp_view_dir / "audit.jsonl"
    entry = json.loads(audit_path.read_text().strip().splitlines()[-1])
    tools = entry["source_tools"]
    assert any(t.startswith("macro_analyst:United States:") for t in tools)
    assert any(t.startswith("macro_analyst:Japan:") for t in tools)
    assert any(t.startswith("get_telemetry") for t in tools)
    assert any(t.startswith("list_macro_countries") for t in tools)


# ---------------------------------------------------------------------------
# Save races the interactive gate
# ---------------------------------------------------------------------------


def test_save_aborts_when_active_view_moved_since_synthesis(tmp_view_dir: Path):
    """A stale parent_version_id must abort, not record false lineage.

    parent_version_id is read at synthesis, before the confirmation gate. The
    transaction lock serialises writes but cannot notice a read taken before
    it existed, so a draft built against V1 could be saved after V2 landed --
    producing an audit row that chains and verifies while naming a parent that
    was never its parent.
    """
    orc = MakerOrchestrator(
        MakerOptions(view_dir=tmp_view_dir, market_filter=["us", "japan"])
    )
    first = orc.execute_synthesis(_FixtureRunner(), dispose_fn=_confirm_dispose)
    assert first.disposition == "confirm"

    audit_before = (tmp_view_dir / "audit.jsonl").read_text(encoding="utf-8")
    committed = yaml.safe_load((tmp_view_dir / "view.yaml").read_text(encoding="utf-8"))

    # A draft carrying the pre-existing (now superseded) parent.
    stale = yaml.safe_load(yaml.safe_dump(committed))
    stale["metadata"]["parent_version_id"] = None

    second = MakerOrchestrator(MakerOptions(view_dir=tmp_view_dir))
    with pytest.raises(audit_chain.ViewChangedMidRun, match="between synthesis and save"):
        second.save_view(stale, {}, {}, MCPResponses(), ["United States"])

    assert (tmp_view_dir / "audit.jsonl").read_text(encoding="utf-8") == audit_before, \
        "a rejected save must append nothing"
    audit_chain.verify_chain(tmp_view_dir / "audit.jsonl")


def test_second_save_landing_during_the_gate_aborts_the_outer_run(tmp_view_dir: Path):
    """The realistic shape: another writer commits while the gate is parked."""
    inner_done = {"ran": False}

    def dispose_then_race(prompt: gate_present.GatePrompt) -> str:
        if not inner_done["ran"]:
            inner_done["ran"] = True
            inner = MakerOrchestrator(
                MakerOptions(view_dir=tmp_view_dir, market_filter=["us"])
            )
            inner.execute_synthesis(_FixtureRunner(), dispose_fn=_confirm_dispose)
        return "confirm"

    orc = MakerOrchestrator(
        MakerOptions(view_dir=tmp_view_dir, market_filter=["us", "japan"])
    )
    with pytest.raises(audit_chain.ViewChangedMidRun):
        orc.execute_synthesis(_FixtureRunner(), dispose_fn=dispose_then_race)

    assert inner_done["ran"], "the racing writer must actually have committed"
    # The inner run's view is the one that survives, intact.
    surviving = yaml.safe_load((tmp_view_dir / "view.yaml").read_text(encoding="utf-8"))
    assert surviving["metadata"]["version_id"]
    audit_chain.verify_chain(tmp_view_dir / "audit.jsonl")


def test_save_commits_through_view_commit(tmp_view_dir: Path, monkeypatch):
    """The maker must not write canonical artifacts itself. Routing through
    view_commit gives it staging, the row-vs-bytes check and fsync."""
    import view_commit

    calls: list[dict] = []
    real = view_commit.commit_view_locked

    def _spy(view_dir, **kwargs):
        calls.append(kwargs)
        return real(view_dir, **kwargs)

    monkeypatch.setattr(view_commit, "commit_view_locked", _spy)
    orc = MakerOrchestrator(MakerOptions(view_dir=tmp_view_dir, market_filter=["us"]))
    result = orc.execute_synthesis(_FixtureRunner(), dispose_fn=_confirm_dispose)
    assert result.disposition == "confirm"
    assert len(calls) == 1
    assert set(calls[0]["write"]) == {"view.yaml", "prose.md", "provenance.yaml"}
    assert calls[0]["audit_entry"]["action"] == "generate"
    assert not list(tmp_view_dir.glob("*.tmp.*"))
    for name in ("view.yaml", "prose.md", "provenance.yaml"):
        assert (tmp_view_dir / name).stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("dates, message", [
    ({"valid_through": "2020-01-31", "effective_date": "2020-01-01"}, "already ended on 2020-01-31"),
    ({"valid_through": "2999-01-31", "effective_date": "2999-02-01"}, "before it starts on 2999-02-01"),
    ({"valid_through": "30/09/2027"}, "valid_through"),
])
def test_an_edited_draft_that_could_never_apply_is_not_saved(tmp_view_dir: Path, dates, message):
    import view_commit

    answers = iter(["edit", "confirm"])

    def _edit(draft, context):
        draft["metadata"].update(dates)
        return draft, None

    orc = MakerOrchestrator(MakerOptions(view_dir=tmp_view_dir, market_filter=["us"]))
    with pytest.raises(view_commit.CommitRejected, match=message):
        orc.execute_synthesis(_FixtureRunner(), dispose_fn=lambda prompt: next(answers), edit_fn=_edit)
    assert not any((tmp_view_dir / name).exists() for name in ("view.yaml", "prose.md", "provenance.yaml", "audit.jsonl"))


@pytest.mark.parametrize("damage", [
    b"excl", b"", b"excludes: []\nextraction: {}\n",
    b"excludes: []\nextraction: {}\nmetadata:\n  auth\n",
])
def test_an_unreadable_active_view_stops_synthesis_before_the_gate(tmp_view_dir: Path, damage):
    """A torn view.yaml left by an interrupted in-place write must be refused
    before the gate, never crash, and never be replaced by a generate row
    that records no parent."""
    import view_commit

    tmp_view_dir.mkdir(parents=True, exist_ok=True)
    (tmp_view_dir / "view.yaml").write_bytes(damage)
    disposed: list = []

    def _dispose(prompt):
        disposed.append(prompt)
        return "confirm"

    orc = MakerOrchestrator(MakerOptions(view_dir=tmp_view_dir, market_filter=["us"]))
    with pytest.raises(view_commit.CommitRejected, match="cannot be read"):
        orc.execute_synthesis(_FixtureRunner(), dispose_fn=_dispose)
    assert disposed == []
    assert (tmp_view_dir / "view.yaml").read_bytes() == damage
    assert not (tmp_view_dir / "prose.md").exists()
    assert not list(tmp_view_dir.glob("*.tmp.*"))


def test_no_truncation_of_a_saved_view_raises_anything_but_commit_rejected(
    tmp_view_dir: Path, tmp_path: Path
):
    """A torn in-place write can stop at any byte. Every reader of the active
    view either refuses the prefix with CommitRejected or reads it; none
    raises any other exception. The whole file reads back unchanged."""
    import view_commit
    from maker import (
        _read_active_view,
        _read_parent_version_id,
        _resolve_or_new_view_id,
        render_status,
    )

    orc = MakerOrchestrator(MakerOptions(view_dir=tmp_view_dir, market_filter=["us"]))
    orc.execute_synthesis(_FixtureRunner(), dispose_fn=_confirm_dispose)
    view = yaml.safe_load((tmp_view_dir / "view.yaml").read_text(encoding="utf-8"))
    view["excludes"] = [{"type": "sector", "value": "tobacco"}]
    view["metadata"]["view_hash"] = view_commit.compute_view_hash(view)
    saved = yaml.safe_dump(
        view, sort_keys=True, default_flow_style=False, allow_unicode=True
    ).encode("utf-8")
    readers = (
        _read_active_view,
        _read_parent_version_id,
        _resolve_or_new_view_id,
        render_status,
        *view_commit.IDENTITY_RESOLVERS.values(),
    )

    torn_dir = tmp_path / "torn"
    torn_dir.mkdir()
    (torn_dir / "view.yaml").write_bytes(saved)
    assert _read_active_view(torn_dir) == view
    for n in range(len(saved)):
        (torn_dir / "view.yaml").write_bytes(saved[:n])
        for reader in readers:
            try:
                reader(torn_dir)
            except view_commit.CommitRejected:
                pass


def test_a_non_string_extraction_method_does_not_crash_the_maker(tmp_path: Path):
    import maker as maker_mod
    view_dir = tmp_path / "v"
    view_dir.mkdir()
    (view_dir / "view.yaml").write_text(
        "extraction:\n  extraction_method: 5\nmetadata:\n  version_id: v1\n  view_id: vw\n",
        encoding="utf-8")
    new_id = maker_mod._resolve_or_new_view_id(view_dir)
    assert new_id != "vw"
    assert "Method:         unknown" in maker_mod.render_status(view_dir)
