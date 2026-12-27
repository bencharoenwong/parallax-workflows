"""Unit tests for view_status."""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).parent
HOUSE_VIEW_DIR = HERE.parent
sys.path.insert(0, str(HOUSE_VIEW_DIR))

import view_status  # noqa: E402


def _write_view(tmp_path: Path, meta: dict) -> Path:
    view_dir = tmp_path / "active-house-view"
    view_dir.mkdir()
    (view_dir / "view.yaml").write_text(yaml.safe_dump({"metadata": meta}))
    return view_dir


def test_none_when_dir_missing(tmp_path: Path):
    s = view_status.compute_status(view_dir=tmp_path / "does_not_exist")
    assert s.state == "none"
    assert s.tilts_apply is False
    assert "No active house view" in s.banner


def test_active_well_inside_window(tmp_path: Path):
    today = date(2026, 5, 1)
    view_dir = _write_view(tmp_path, {
        "view_name": "Q2 2026",
        "effective_date": "2026-04-01",
        "valid_through": "2026-06-30",
    })
    s = view_status.compute_status(view_dir=view_dir, today=today)
    assert s.state == "active"
    assert s.tilts_apply is True
    assert s.days_remaining == 60
    assert "Q2 2026" in s.banner


def test_warning_boundary_at_13_days(tmp_path: Path):
    today = date(2026, 6, 17)  # 13 days before 2026-06-30
    view_dir = _write_view(tmp_path, {
        "view_name": "Q2 2026",
        "effective_date": "2026-04-01",
        "valid_through": "2026-06-30",
    })
    s = view_status.compute_status(view_dir=view_dir, today=today)
    assert s.state == "warning"
    assert s.tilts_apply is True
    assert s.days_remaining == 13


def test_critical_at_9_days_prompts_refresh(tmp_path: Path):
    today = date(2026, 6, 21)  # 9 days before 2026-06-30
    view_dir = _write_view(tmp_path, {
        "view_name": "Q2 2026",
        "effective_date": "2026-04-01",
        "valid_through": "2026-06-30",
    })
    s = view_status.compute_status(view_dir=view_dir, today=today)
    assert s.state == "critical"
    assert s.tilts_apply is True
    assert s.days_remaining == 9
    assert "updated CIO view" in s.banner


def test_critical_exact_boundary_10_days_is_warning(tmp_path: Path):
    today = date(2026, 6, 20)  # 10 days before 2026-06-30
    view_dir = _write_view(tmp_path, {
        "view_name": "Q2 2026",
        "effective_date": "2026-04-01",
        "valid_through": "2026-06-30",
    })
    s = view_status.compute_status(view_dir=view_dir, today=today)
    assert s.state == "warning"
    assert s.days_remaining == 10


def test_warning_exact_boundary_14_days_is_active(tmp_path: Path):
    today = date(2026, 6, 16)  # 14 days before 2026-06-30
    view_dir = _write_view(tmp_path, {
        "view_name": "Q2 2026",
        "effective_date": "2026-04-01",
        "valid_through": "2026-06-30",
    })
    s = view_status.compute_status(view_dir=view_dir, today=today)
    assert s.state == "active"
    assert s.days_remaining == 14


def test_expired(tmp_path: Path):
    today = date(2026, 7, 5)  # 5 days past 2026-06-30
    view_dir = _write_view(tmp_path, {
        "view_name": "Q2 2026",
        "effective_date": "2026-04-01",
        "valid_through": "2026-06-30",
    })
    s = view_status.compute_status(view_dir=view_dir, today=today)
    assert s.state == "expired"
    assert s.tilts_apply is False
    assert "expired 5 day(s) ago" in s.banner


def test_not_yet_effective(tmp_path: Path):
    today = date(2026, 3, 20)
    view_dir = _write_view(tmp_path, {
        "view_name": "Q2 2026",
        "effective_date": "2026-04-01",
        "valid_through": "2026-06-30",
    })
    s = view_status.compute_status(view_dir=view_dir, today=today)
    assert s.state == "not_yet_effective"
    assert s.tilts_apply is False


def test_malformed_both_dates_null(tmp_path: Path):
    view_dir = _write_view(tmp_path, {
        "view_name": "Bad View",
        "effective_date": None,
        "valid_through": None,
    })
    s = view_status.compute_status(view_dir=view_dir, today=date(2026, 5, 1))
    assert s.state == "malformed"
    assert s.tilts_apply is False


def test_auto_expire_days_fallback(tmp_path: Path):
    today = date(2026, 5, 1)  # 30 days after effective
    view_dir = _write_view(tmp_path, {
        "view_name": "Q2 2026",
        "effective_date": "2026-04-01",
        "valid_through": None,
        "auto_expire_days": 90,
    })
    s = view_status.compute_status(view_dir=view_dir, today=today)
    assert s.state == "active"
    assert s.valid_through == "2026-06-30"
    assert s.days_remaining == 60


def test_malformed_unreadable_yaml(tmp_path: Path):
    view_dir = tmp_path / "active-house-view"
    view_dir.mkdir()
    (view_dir / "view.yaml").write_text("not: valid: yaml: [unclosed")
    s = view_status.compute_status(view_dir=view_dir, today=date(2026, 5, 1))
    assert s.state == "malformed"
    assert s.tilts_apply is False


def test_env_var_override(tmp_path: Path, monkeypatch):
    view_dir = _write_view(tmp_path, {
        "view_name": "Env Test",
        "effective_date": "2026-04-01",
        "valid_through": "2026-06-30",
    })
    monkeypatch.setenv("PARALLAX_HOUSE_VIEW_DIR", str(view_dir))
    s = view_status.compute_status(today=date(2026, 5, 1))
    assert s.state == "active"
    assert s.view_name == "Env Test"


def test_json_round_trip(tmp_path: Path):
    view_dir = _write_view(tmp_path, {
        "view_name": "JSON Test",
        "effective_date": "2026-04-01",
        "valid_through": "2026-06-30",
    })
    s = view_status.compute_status(view_dir=view_dir, today=date(2026, 5, 1))
    d = s.to_dict()
    assert d["state"] == "active"
    assert d["view_name"] == "JSON Test"
    assert d["days_remaining"] == 60
    assert d["tilts_apply"] is True


def test_cli_json_names_the_folder_it_resolved(tmp_path, monkeypatch, capsys):
    """Consumers read the view from here, so they never guess the folder."""
    monkeypatch.setenv("PARALLAX_HOUSE_VIEW_DIR", str(tmp_path / "hv"))
    assert view_status.main(["--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["state"] == "none"
    assert payload["view_dir"] == str(tmp_path / "hv")
    assert view_status.main(["--json", "--dir", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["view_dir"] == str(tmp_path)


def test_loader_runs_the_status_helper_before_it_names_the_default_folder():
    text = (Path(view_status.__file__).parent / "loader.md").read_text(encoding="utf-8")
    section = text[text.index("## 1. Locating the active view"):text.index("## 2. ")]
    assert section.index("view_status.py") < section.index("~/.parallax/active-house-view/")
    assert "House view not checked" in section


@pytest.mark.parametrize("utc_hour, expected", [
    (15, date(2026, 12, 23)),  # 23:59 in Singapore
    (16, date(2026, 12, 24)),  # 00:59 in Singapore, still the 23rd in UTC
])
def test_view_date_is_the_singapore_calendar_day(utc_hour: int, expected: date):
    utc = datetime(2026, 12, 23, utc_hour, 59, tzinfo=timezone.utc)
    assert view_status.view_date(utc) == expected
    new_york = utc.astimezone(timezone(timedelta(hours=-5)))
    assert view_status.view_date(new_york) == expected


def test_view_date_refuses_a_time_without_a_zone():
    with pytest.raises(ValueError):
        view_status.view_date(datetime(2026, 12, 23, 20, 0))


def test_compute_status_defaults_to_view_date(tmp_path: Path, monkeypatch):
    view_dir = _write_view(tmp_path, {
        "view_name": "Default Clock",
        "effective_date": "2020-06-15",
        "valid_through": "2020-07-15",
    })
    monkeypatch.setattr(view_status, "view_date", lambda: date(2020, 6, 14))
    assert view_status.compute_status(view_dir=view_dir).state == "not_yet_effective"
    monkeypatch.setattr(view_status, "view_date", lambda: date(2020, 6, 15))
    assert view_status.compute_status(view_dir=view_dir).tilts_apply is True


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))


# --- integrity: the helper checks the pairing, so no model writes its own hash code ---

_TODAY = view_status.view_date()
_STAMP = f"{_TODAY}T09:00:00+08:00"


def _paired_view(folder: Path, *, tilts=None, meta=None, front=None, confirmed=True, body="\n# V\n\nText.\n") -> Path:
    view = {"metadata": {"view_name": "V", "version_id": "v-1", "effective_date": str(_TODAY - timedelta(days=1)),
                         "valid_through": str(_TODAY + timedelta(days=60)), "upload_timestamp": _STAMP} | (meta or {}),
            "tilts": tilts if tilts is not None else {"regions": {"us": 1}, "excludes": ["canada"]}, "excludes": [],
            "extraction": {"uploader_confirmed": confirmed}}
    head = {"paired_yaml_hash": view_status.compute_view_hash(view), "prose_body_hash": view_status.hash_prose_body(body),
            "version_id": "v-1"} | (front or {})
    folder.mkdir(exist_ok=True)
    (folder / "view.yaml").write_text(yaml.safe_dump(view), encoding="utf-8")
    (folder / "prose.md").write_text("---\n" + yaml.safe_dump({k: v for k, v in head.items() if v is not None})
                                     + "---\n" + body, encoding="utf-8")
    return folder


def _cli(folder: Path, capsys) -> dict:
    assert view_status.main(["--json", "--dir", str(folder)]) == 0
    return json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("tilts", [{"regions": {"us": 1}}, {"regions": {"us": 1}, "excludes": ["canada"], "exclude_reasons": ["Test"]},
                                   {"sectors": {"energy": 0}}, {}])
def test_an_intact_view_applies_and_says_it_was_verified(tmp_path, capsys, tilts):
    got = _cli(_paired_view(tmp_path / "hv", tilts=tilts), capsys)
    assert (got["state"], got["tilts_apply"], got["integrity"]) == ("active", True, "verified")


def test_windows_line_endings_do_not_break_the_pairing(tmp_path, capsys):
    prose = _paired_view(tmp_path / "hv") / "prose.md"
    prose.write_bytes(prose.read_bytes().replace(b"\n", b"\r\n"))
    assert _cli(tmp_path / "hv", capsys)["integrity"] == "verified"


@pytest.mark.parametrize("change", [
    {"front": {"paired_yaml_hash": "0" * 64}}, {"front": {"prose_body_hash": "0" * 64}}, {"front": {"version_id": "v-2"}},
    {"front": {"prose_body_hash": None}}, {"front": {"paired_yaml_hash": None}},
    {"front": {"prose_body_hash": None}, "meta": {"upload_timestamp": None}},
    {"front": {"prose_body_hash": None}, "meta": {"upload_timestamp": "2026-04-24T00:00:00Z"}},
    {"front": {"version_id": None}, "meta": {"version_id": None}},
])
def test_a_view_that_does_not_match_its_prose_is_not_applied(tmp_path, capsys, change):
    got = _cli(_paired_view(tmp_path / "hv", **change), capsys)
    assert (got["state"], got["tilts_apply"], got["integrity"]) == ("malformed", False, "drift")
    assert got["banner"].startswith("House view prose and structure are out of sync") and "without view" in got["banner"]


@pytest.mark.parametrize("damage", [
    lambda d: (d / "prose.md").unlink(), lambda d: (d / "prose.md").write_text("no frontmatter"),
    lambda d: (d / "prose.md").write_text("---\n[1, 2]\n---\nx"), lambda d: (d / "prose.md").write_text("---\na: [\n---\nx"),
    lambda d: (d / "prose.md").write_bytes(b"---\n\xff\xfe\n---\nx"),
], ids=["missing", "no-frontmatter", "list", "bad-yaml", "bad-bytes"])
def test_an_unreadable_prose_file_is_drift(tmp_path, capsys, damage):
    damage(_paired_view(tmp_path / "hv"))
    got = _cli(tmp_path / "hv", capsys)
    assert (got["tilts_apply"], got["integrity"]) == (False, "drift")


@pytest.mark.parametrize("confirmed", [False, None, "true"])
def test_an_unconfirmed_view_is_not_applied(tmp_path, capsys, confirmed):
    got = _cli(_paired_view(tmp_path / "hv", confirmed=confirmed), capsys)
    assert (got["tilts_apply"], got["integrity"]) == (False, "unconfirmed")
    assert "never confirmed" in got["banner"]


def test_a_legacy_view_without_a_prose_hash_applies_with_a_warning(tmp_path, capsys):
    got = _cli(_paired_view(tmp_path / "hv", front={"prose_body_hash": None},
                            meta={"upload_timestamp": "2026-04-23T23:59:59Z"}), capsys)
    assert (got["tilts_apply"], got["integrity"]) == (True, "legacy")
    assert "Legacy view: prose body integrity not verified" in got["banner"]


def test_no_view_and_an_expired_view_keep_their_own_message(tmp_path, capsys):
    assert _cli(tmp_path, capsys)["integrity"] is None
    old = {"effective_date": "2026-01-01", "valid_through": "2026-02-01"}
    for front, integrity in (({}, "verified"), ({"paired_yaml_hash": "0" * 64}, "drift")):
        got = _cli(_paired_view(tmp_path / "hv", meta=old, front=front), capsys)
        assert (got["state"], got["tilts_apply"], got["integrity"]) == ("expired", False, integrity)
        assert "expired" in got["banner"]


@pytest.mark.parametrize("text", ["metadata: null\n", "metadata: []\n", "metadata: x\n", "- 1\n",
                                  "metadata: {effective_date: 2026-13-45}\n", "metadata: \"\"\n"])
def test_an_unusable_view_file_is_malformed(tmp_path, capsys, text):
    folder = _paired_view(tmp_path / "hv", front={"prose_body_hash": None})
    (folder / "view.yaml").write_text(text)
    got = _cli(folder, capsys)
    assert (got["state"], got["tilts_apply"], got["integrity"]) == ("malformed", False, "drift")


def test_unquoted_dates_do_not_drop_a_valid_view(tmp_path, capsys):
    folder = _paired_view(tmp_path / "hv", meta={"effective_date": _TODAY, "valid_through": _TODAY + timedelta(days=60),
                                                 "view_name": _TODAY})
    got = _cli(folder, capsys)
    assert (got["state"], got["tilts_apply"], got["integrity"]) == ("active", True, "verified")
    assert got["effective_date"] == str(_TODAY)


def test_an_impossible_expiry_is_malformed(tmp_path, capsys):
    got = _cli(_paired_view(tmp_path / "hv", meta={"valid_through": None, "auto_expire_days": 99999999}), capsys)
    assert (got["state"], got["tilts_apply"]) == ("malformed", False)


@pytest.mark.parametrize("extra", ["extraction: x\n", "extraction: [1]\n", "tilts: &a {b: *a}\n"])
def test_an_odd_view_file_is_refused_without_a_crash(tmp_path, capsys, extra):
    view = _paired_view(tmp_path / "hv") / "view.yaml"
    data = yaml.safe_load(view.read_text())
    data.pop(extra.split(":")[0])
    view.write_text(yaml.safe_dump(data) + extra)
    got = _cli(tmp_path / "hv", capsys)
    assert (got["tilts_apply"], got["integrity"]) == (False, "drift")


def test_the_plain_banner_reports_drift_too(tmp_path, capsys):
    folder = _paired_view(tmp_path / "hv", front={"version_id": "v-2"})
    assert view_status.main(["--dir", str(folder), "--exit-code-by-state"]) == 2
    assert "out of sync" in capsys.readouterr().out


def test_the_loader_tells_the_model_to_compute_no_hash():
    text = (Path(view_status.__file__).parent / "loader.md").read_text(encoding="utf-8")
    section = text[text.index("## 2. "):text.index("### Failure handling")]
    assert "never compute a hash yourself" in section and "Recompute" not in section
