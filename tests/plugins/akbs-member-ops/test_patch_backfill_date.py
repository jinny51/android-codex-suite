"""The package date selects an immutable pending package, never an implicit backfill."""
import datetime as dt
import importlib.util
import json
from pathlib import Path
import sys

import pytest


PLUGIN = Path(__file__).resolve().parents[3] / "plugins/akbs-member-ops"
RUN = "20260120-132000-patch"


@pytest.fixture
def entry(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "patch_backfill_entry", PLUGIN / "skills/akbs-patch-submit/scripts/akbs_patch_submit.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    intake = sys.modules[module.incoming_main.__module__]
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setenv("AKBS_ROOT", str(tmp_path / "akbs"))
    config = {
        "role": "member", "allowed_modes": "patch", "member_alias": "fixture", "member_name": "测试",
        "out_dir": str(tmp_path / "artifacts"), "synthetic_data": "true", "timezone": "Asia/Shanghai",
    }
    monkeypatch.setattr(intake, "load_config", lambda profile: (config, []))
    monkeypatch.setattr(intake, "plugin_version_gate_check", lambda *args, **kwargs: {"blocking": False})
    monkeypatch.setattr(intake, "installed_plugin_family_status", lambda: {"blocking": False})
    submitted = []

    def capture(path, config):
        submitted.append((path / "manifest.json").read_bytes())
        return {"status": "PASS"}

    monkeypatch.setattr(intake, "submit_package", capture)
    return module.main, submitted


@pytest.mark.parametrize("action", ["--prepare", "--upload"])
@pytest.mark.parametrize("backfill", [[], ["--backfill-date", "2025-12-31"]])
def test_original_manifest_survives_submit_and_retries(entry, capsys, action, backfill):
    main, submitted = entry
    selector = ["--date", "2026-01-20", "--run-id", RUN]
    assert main([action, "--project", "TVE1234M", *selector, *backfill]) == 0
    package = Path(json.loads(capsys.readouterr().out)["package"])
    raw = (package / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    assert manifest["date"] == "2026-01-20"
    assert manifest["run_id"] == RUN
    if backfill:
        assert manifest["patch_attribution_date"] == "2025-12-31"
    else:
        assert "patch_attribution_date" not in manifest
    assert main(["--validate", str(package)]) == 0
    assert main(["--submit-latest", *selector]) == 0
    assert submitted == [raw] * (2 if action == "--upload" else 1)
    assert (package / "manifest.json").read_bytes() == raw


@pytest.mark.parametrize("args", [
    ["--submit-latest"], ["--validate", "pending"],
    ["--inspect-information-request", "req"], ["--complete-information-request", "file.json"],
    ["--prepare", "--backfill-date", "2025-12-30"],
])
def test_cannot_retarget_a_pending_package_or_supply_conflicting_dates(entry, args):
    main, submitted = entry
    with pytest.raises(SystemExit) as exc:
        main([*args, "--backfill-date", "2025-12-31"])
    assert exc.value.code == 2
    assert not submitted


@pytest.mark.parametrize("value", ["", "20260201", "2025-02-29", "2025-12-31T20:00:00", "9999-12-31"])
def test_backfill_must_be_a_real_nonfuture_iso_day(entry, value):
    main, submitted = entry
    with pytest.raises(SystemExit) as exc:
        main(["--upload", "--backfill-date", value])
    assert exc.value.code == 2
    assert not submitted


@pytest.mark.parametrize("value", [None, 20260101, "2025-02-29", "9999-12-31"])
def test_validate_rejects_invalid_dates_in_a_saved_manifest(entry, capsys, tmp_path, value):
    main, submitted = entry
    manifest = json.loads((PLUGIN.parents[1] / "contracts/incoming/v2/fixtures/patch.manifest.json").read_bytes())
    manifest["patch_attribution_date"] = value
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    assert main(["--validate", str(tmp_path)]) == 1
    assert any("patch_attribution_date" in error for error in json.loads(capsys.readouterr().out)["errors"])
    assert not submitted


def test_backfill_boundary_uses_beijing_time(entry, monkeypatch):
    from akbs_intake.patch import validation

    instant = dt.datetime(2026, 11, 30, 16, tzinfo=dt.timezone.utc)

    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz)

    monkeypatch.setattr(validation.dt, "datetime", Clock)
    assert validation.parse_patch_attribution_date("2026-12-01") == dt.date(2026, 12, 1)
    with pytest.raises(ValueError, match="补交日期"):
        validation.parse_patch_attribution_date("2026-12-02")
