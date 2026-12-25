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
