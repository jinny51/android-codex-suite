"""Exercise the member Skill, package validator and submitter without any network calls."""
from __future__ import annotations

import datetime as dt
import io
import json
import socket
import sys
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

PLUGIN = Path(__file__).resolve().parents[4] / "plugins" / "akbs-member-ops"
sys.path[:0] = [str(PLUGIN / "lib"), str(PLUGIN / "internal/incoming-v2/scripts"),
                str(PLUGIN / "skills/akbs-weekly-report/scripts")]
import akbs_member_intake as intake
import akbs_weekly_report as skill
from akbs_intake import submit
from akbs_intake.reports import common, weekly_facts

DAY = "2026-12-24"


def project(app=""):
    row = dict(project="TVE9998M", customer="演练客户", project_version="A16", work_type="Patch",
               project_role="主责", requirement_source="TL", requirement_date="2026-12-01",
               key_points=["首版桌面已提供测试验证。"], next_week_plan=["验证桌面重启后的图标顺序。"],
               risks=[], dependencies=[])
    done = "修复横屏时桌面图标重叠，实机验证通过。"
    left = "重启后图标顺序仍异常。"
    if app:
        row.update(work_type="App", app_name=app,
                   confirmed_work=dict(initial=2, additions=[], completed=[done], remaining=[left]))
    else:
        row["confirmed_work"] = dict(initial={"bug": 2}, additions=[],
                                     completed=[dict(type="bug", text=done)],
                                     remaining=[dict(type="bug", text=left)])
    return row


def send(review):
    return ["--date", review["date"], "--run-id", review["run_id"],
            "--submit-latest", "--review-sha256", review["sha256"]]


@pytest.fixture
def member(monkeypatch, tmp_path):
    config = dict(member_alias="reviewprobe", member_name="演练成员", out_dir=str(tmp_path),
                  codex_home=str(tmp_path / "empty"), synthetic_data="false", timezone="Asia/Shanghai",
                  include_patches="false", incoming_schema_version="2", allowed_modes="weekly")
    version = json.loads((PLUGIN / ".codex-plugin/plugin.json").read_bytes())["version"]
    gate = dict(status="PASS", result="PASS", blocking=False, plugin_version=version,
                installed_plugin_version=version, remote_plugin_version=version,
                skill_cache_version=version, checked_at="2027-01-05T10:00:00")
    monkeypatch.setattr(socket.socket, "connect", Mock(side_effect=AssertionError("network access")))
    monkeypatch.setattr(intake, "load_config", lambda _: (config, []))
    monkeypatch.setattr(intake, "plugin_install_metadata", lambda: dict(
        plugin_name="akbs-member-ops", plugin_version=version))
    monkeypatch.setattr(intake, "LAST_PLUGIN_VERSION_GATE", gate)
    monkeypatch.setattr(intake, "plugin_version_gate_check", Mock(return_value=gate))
    monkeypatch.setattr(common, "local_now", lambda _: dt.datetime(2027, 1, 5, 10))
    monkeypatch.setattr(weekly_facts, "load_history", Mock(return_value=(
        [], [], dict(source="akbs_api", daily_package_keys=[], previous_weekly_package_keys=[]))))
    monkeypatch.setattr(intake, "parse_sessions", Mock(side_effect=AssertionError("session access")))
    transport = Mock(return_value={"status": "simulated"})
    monkeypatch.setattr(submit, "server_submit_package", transport)

    def prepare(label, rows, date=DAY, *, token=None, expected=0):
        facts = tmp_path / "facts.json"
        week = common.report_dates("weekly", dt.date.fromisoformat(date))[-1]
        facts.write_text(json.dumps(dict(schema="akbs-weekly-work-facts-v6", week_range=week, projects=rows)))
        args = ["--prepare", "--date", date, "--run-id", date.replace("-", "") + "-093000-" + label,
                "--weekly-facts", str(facts)]
        if token is not None:
            args.extend(["--confirm-removed-scopes", token])
        with redirect_stdout(io.StringIO()) as buf:
            code = skill.main(args)
        output = json.loads(buf.getvalue())
        assert code == expected, output["local_check"]
        return output.get("weekly_review")

    return SimpleNamespace(prepare=prepare, transport=transport, config=config)


def test_invalid_work_before_package_revokes_only_this_week(member):
    a = member.prepare("a", [project()])
    c = member.prepare("c", [project()], "2026-12-31")
    bad = project()
    bad["confirmed_work"]["remaining"].extend(bad["confirmed_work"]["completed"])
    with pytest.raises(SystemExit, match="同一事项"):
        member.prepare("b", [bad], "2026-12-25")
    with pytest.raises(SystemExit, match="已修改"):
        skill.main(send(a))
    member.transport.assert_not_called()
    assert skill.main(send(c)) == 0
    assert member.transport.call_count == 1


def test_old_entry_does_not_send_pending_weekly_and_context_is_cleared(member):
    a = member.prepare("new", [project()])
    with pytest.raises(SystemExit, match="成员周报入口"):
        intake.main(["weekly", "--date", DAY, "--submit-latest"])
    with pytest.raises(SystemExit, match="成员周报入口"):
        intake.main(["weekly", "--date", DAY, "--upload"])
    member.transport.assert_not_called()
    assert skill.main(send(a)) == 0
    with pytest.raises(SystemExit, match="成员周报入口"):
        intake.main(["weekly", "--date", DAY, "--submit-latest"])
    assert member.transport.call_count == 1


def test_partial_edit_cannot_drop_app_even_on_retry_or_change_removal(member):
    patch, launcher, player = project(), project("Launcher"), project("Player")
    old = member.prepare("old", [patch, launcher, player])
    part = member.prepare("part", [patch, launcher], expected=1)
    assert not part["ready"] and not part["sha256"]
    assert len(part["removed_scopes"]) == 1 and "Player" in part["removed_scopes"][0]
    with pytest.raises(SystemExit, match="已修改"):
        skill.main(send(old))
    with pytest.raises(SystemExit, match="确认"):
        skill.main(send(part))
    again = member.prepare("again", [patch, launcher], expected=1)
    other = member.prepare("different", [patch], token=again["removal_token"], expected=1)
    assert len(other["removed_scopes"]) == 2
    restored = member.prepare("restored", [launcher, patch, player])
    assert restored["ready"] and "Player" in restored["markdown"]
    member.transport.assert_not_called()
    assert skill.main(send(restored)) == 0


@pytest.mark.parametrize("remove", [False, True], ids=["restore", "confirm-removal"])
def test_new_app_in_unconfirmed_daily_preview_survives_later_edits(member, remove):
    patch, launcher = project(), project("Launcher")
    old = member.prepare("original", [patch])
    daily = dict(project=patch["project"], customer=patch["customer"], project_version="A16")
    rows = [
        dict(daily, work_type="Patch", work_items=[dict(name="重启图标排序异常", status="处理中")]),
        dict(daily, work_type="App", app_name="Launcher",
             work_items=[dict(name="修复横屏时桌面图标重叠", status="已完成")]),
    ]
    weekly_facts.load_history.return_value = (
        [dict(report_date="2026-12-21", report_view={"projects": rows}, package_key="day21")],
        [], dict(source="akbs_api", daily_package_keys=["day21"], previous_weekly_package_keys=[]),
    )
    with redirect_stdout(io.StringIO()) as buf:
        assert skill.main(["--prepare", "--date", DAY, "--run-id", "20261224-111500-added"]) == 1
    draft = json.loads(buf.getvalue())["weekly_review"]
    assert not draft["ready"] and "Launcher" in draft["markdown"]

    for label in ("partial", "retry"):
        edit = member.prepare(label, [patch], expected=1)
        assert not edit["ready"] and not edit["sha256"]
        assert len(edit["removed_scopes"]) == 1 and "Launcher" in edit["removed_scopes"][0]
    with pytest.raises(SystemExit, match="已修改"):
        skill.main(send(old))
    with pytest.raises(SystemExit, match="确认"):
        skill.main(send(edit))

    if remove:
        final = member.prepare("removed", [patch], token=edit["removal_token"])
        assert "Launcher" not in final["markdown"]
    else:
        final = member.prepare("restored", [patch, launcher])
        assert "Launcher" in final["markdown"]
    assert final["ready"] and final["sha256"]
    member.transport.assert_not_called()
    assert skill.main(send(final)) == 0
    assert member.transport.call_count == 1


def test_filling_an_unambiguous_product_does_not_hide_other_removals(member):
    patch = project()
    named = dict(patch, product_variant="Soundbar")
    launcher = project("Launcher")
    member.prepare("old", [patch, launcher])
    edited = member.prepare("name", [named], expected=1)
    assert len(edited["removed_scopes"]) == 1 and "Launcher" in edited["removed_scopes"][0]
    restored = member.prepare("restored", [named, launcher])
    assert restored["ready"] and "Soundbar" in restored["markdown"]
    changed = member.prepare("changed", [dict(patch, product_variant="全息屏"), launcher], expected=1)
    assert len(changed["removed_scopes"]) == 1 and "Soundbar" in changed["removed_scopes"][0]
    member.transport.assert_not_called()


def test_two_named_products_cannot_silently_replace_an_unnamed_scope(member):
    patch = project()
    member.prepare("old", [patch])
    rows = [dict(patch, product_variant=name) for name in ("Soundbar", "全息屏")]
    edited = member.prepare("ambiguous", rows, expected=1)
    assert not edited["ready"] and len(edited["removed_scopes"]) == 1
    assert "Patch" in edited["removed_scopes"][0]
    member.transport.assert_not_called()


def test_deliberate_removal_still_needs_full_preview_and_separate_submission(member):
    member.prepare("full", [project(), project("Launcher")])
    part = member.prepare("partial", [project()], expected=1)
    final = member.prepare("confirmed", [project()], token=part["removal_token"])
    assert final["ready"] and final["sha256"]
    assert "Launcher" not in final["markdown"] and "TVE9998M" in final["markdown"]
    member.transport.assert_not_called()
    assert skill.main(send(final)) == 0
    assert member.transport.call_count == 1


def test_original_week_keeps_dated_submission_after_new_week_edit(member):
    pending = member.prepare("new", [project()])
    old = project()
    work = old.pop("confirmed_work")
    old.update(requirement_structure=work["initial"], completed_this_week={"bug": 1}, remaining={"bug": 1},
               completed_items=[work["completed"][0]["text"]], remaining_items=[work["remaining"][0]["text"]],
               ledger=dict(schema="akbs-weekly-project-ledger-v2", opening=True,
                           baseline_package_key="", baseline_week_range="", project_completed={"bug": 1},
                           changes={}, bsp_pending={}))
    assert member.prepare("legacy", [old], "2026-12-18") is None
    assert skill.main(["--date", "2026-12-18", "--submit-latest"]) == 0
    assert skill.main(send(pending)) == 0
    assert member.transport.call_count == 2
