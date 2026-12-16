"""Probe an extracted member plugin with no source checkout, server or real account."""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
from pathlib import Path
import runpy
import sys
from unittest.mock import patch
import zoneinfo


def require(ok: bool, message: str) -> None:
    if not ok:
        raise RuntimeError(message)


def verify(member: Path) -> dict:
    descriptor = json.loads((member / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
    require(descriptor.get("name") == "akbs-member-ops", "unexpected member plugin identity")
    main = runpy.run_path(str(member / "skills/akbs-patch-submit/scripts/akbs_patch_submit.py"))["main"]
    import akbs_member_intake as cli
    from akbs_intake import config, report_sessions, version_gate

    for module in (cli, config, report_sessions, version_gate):
        require(Path(module.__file__).resolve().is_relative_to(member), "import escaped member distribution")

    require(not zoneinfo.TZPATH and sys.flags.no_site, "timezone probe requires an isolated interpreter")
    require(config.local_now({}).utcoffset() == dt.timedelta(hours=8), "packaged Shanghai rules unavailable")
    require(report_sessions.local_date("2026-11-30T16:00:00Z", {}) == dt.date(2026, 12, 1),
            "Shanghai month boundary mismatch")

    profile = {
        "role": "member", "allowed_modes": "patch", "member_alias": "fixture", "member_name": "fixture",
        "out_dir": str(Path.cwd() / "packages"), "synthetic_data": "true", "timezone": "Asia/Shanghai",
    }
    cli.load_config = lambda *_: (profile, [])
    cli.plugin_version_gate_check = lambda *a, **kw: {"blocking": False}
    cli.installed_plugin_family_status = lambda: {"blocking": False}
    captured = []

    def capture(path, _profile):
        captured.append((path / "manifest.json").read_bytes())
        return {"status": "PASS"}

    cli.submit_package = capture
    days = []
    for i, extra in enumerate(([], ["--backfill-date", "2025-12-31"])):
        selector = ["--date", "2026-01-20", "--run-id", f"20260120-13200{i}-patch"]
        with contextlib.redirect_stdout(io.StringIO()) as output:
            require(main(["--prepare", "--project", "TVE1234M", *selector, *extra]) == 0, "prepare failed")
        package = Path(json.loads(output.getvalue())["package"])
        raw = (package / "manifest.json").read_bytes()
        manifest = json.loads(raw)
        require(manifest["date"] == "2026-01-20", "lost original date")
        if extra:
            require(manifest.get("patch_attribution_date") == extra[-1], "lost backfill date")
        else:
            require("patch_attribution_date" not in manifest, "implicit backfill")
        with contextlib.redirect_stdout(io.StringIO()):
            require(main(["--submit-latest", *selector]) == 0, "retry failed")
        require(captured == [raw], "retry changed manifest or delivered more than once")
        captured.clear()
        days.append(manifest.get("patch_attribution_date"))
    # Avoid any installed Codex, network or user profile. Exercise the actual
    # lookup decision and packaged CLI through to the immutable submit boundary.
    with patch.object(version_gate, "latest_installed_plugin_cache_metadata", return_value={}), \
            patch.object(version_gate, "current_skill_cache_metadata", return_value={}), \
            patch.object(version_gate, "auto_update_packaged_plugin", side_effect=RuntimeError("unexpected install")), \
            patch.object(version_gate, "fetch_remote_plugin_manifest", return_value={"version": "99.0.0"}):
        decision = version_gate.packaged_plugin_freshness({"plugin_version": descriptor["version"]}, True, True)
        require(decision["status"] == "UNKNOWN" and decision["blocking"], "accepted an unidentified release")

    return {"version": descriptor["version"], "attribution": days, "timezone": "Asia/Shanghai",
            "unidentified_release": decision["status"]}


if __name__ == "__main__":
    require(os.environ.get("CODEX_HOME") == str(Path.cwd() / "empty-home"), "use the incoming contract gate")
    print(json.dumps(verify(Path(sys.argv[1]).resolve())))
