"""Round-trip confirmed member work through the same v6 input and view as submission."""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
import tempfile
import unittest
from copy import deepcopy
from unittest.mock import Mock
from pathlib import Path


PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "akbs-member-ops"
INCOMING = PLUGIN / "internal" / "incoming-v2"
sys.path[:0] = [str(PLUGIN / "lib"), str(INCOMING / "scripts")]

import akbs_member_intake as intake
from akbs_intake.reports import builder, weekly_facts
from akbs_intake.reports.render import report_markdown_from_view, report_view_payload
from akbs_intake.reports.validation import validate_weekly_report_view_project
from akbs_intake.reports.weekly_facts import _previous_week_projects, load_explicit_facts


class ConfirmedWorkTest(unittest.TestCase):
    def test_use_complete_issue_id_when_matching_previous_week(self):
        match = weekly_facts.same_item
        self.assertFalse(match("#245 图标位置偏移复测", "#1245 图标位置偏移复测"))
        self.assertFalse(match("#245 图标位置偏移复测", "图标位置偏移复测"))
        self.assertFalse(match("#245、#126 图标位置偏移复测", "#126 图标位置偏移复测"))
        self.assertTrue(match("#245 修复底栏异常", "＃２４５、已提交"))
        self.assertTrue(match("#245底栏异常", "已复测 #245。"))
        self.assertTrue(match("[APP-245] 待确认", "已通过【app-245】"))
        self.assertFalse(match("[APP-245] 待确认", "[API-245] 待确认"))
        self.assertTrue(match("底栏图标位置偏移复测", "底栏图标位置偏移复测通过"))

    def setUp(self):
        guide = (INCOMING / "references" / "weekly-facts-contract.md").read_text(encoding="utf-8")
        samples = re.findall(r"```json\n(.*?)\n```", guide, re.DOTALL)
        self.opening, self.continuation = map(json.loads, samples[:2])
        self.patch, self.app = self.opening["projects"][:2]
        self.first = self.opening["week_range"]
        self.second = "20261228-20270103"

    def render(self, project, *, week=None, previous=None):
        week = week or self.first
        payload = {"schema": self.opening["schema"], "week_range": week, "projects": [project]}
        history = {}
        if previous is not None:
            history = _previous_week_projects([{
                "package_key": "example-package",
                "week_range": self.first,
                "report_view": previous,
            }])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "weekly.json"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            rows = load_explicit_facts(path, week, previous_projects=history)
        date = dt.datetime.strptime(week.split("-")[0], "%Y%m%d").date()
        view = report_view_payload(
            "weekly", date, week, {"member_name": "示例成员", "member_alias": "example"},
            {}, [], "", weekly_projects=rows, display_date=(date + dt.timedelta(days=4)).isoformat(),
        )["payload"]
        errors = []
        validate_weekly_report_view_project("report_view.json", 0, view["projects"][0], errors)
        self.assertEqual(errors, [])
        return view, report_markdown_from_view(view)

    def test_opening_then_source_specific_additions_using_prior_productless_record(self):
        previous, first = self.render(self.patch)
        self.assertIn("初始清单：2 项", first)
        self.assertIn("项目剩余：1 项", first)
        self.assertNotIn("累计新增", first)
        self.continuation["baseline"] = {"package_key": "example-package", "week_range": self.first}
        self.patch.update(product_variant="示例产品", confirmed_work=self.continuation)
        for field in ("project_role", "requirement_date", "requirement_source"):
            self.patch.pop(field)
        current, second = self.render(self.patch, week=self.second, previous=previous)
        row = current["projects"][0]
        self.assertEqual(row["ledger"]["baseline_package_key"], "example-package")
        self.assertEqual(row["requirement_source"], "TL")
        self.assertIn("TE（姓名）：Bug 2", second)
        self.assertIn("项目总数：4 项（初始 2、累计新增 2）", second)
        self.assertIn("项目剩余：2 项", second)
        self.assertLess(second.index("本周变化"), second.index("项目总数"))

    def test_continuation_with_incomplete_legacy_history_avoids_inventing_split(self):
        previous, _ = self.render(self.patch)
        row = previous["projects"][0]
        row.pop("weekly_tracking")
        self.patch.update(confirmed_work=self.continuation, next_week_plan=["修复两个新问题。"])
        with self.assertRaisesRegex(SystemExit, "请主责核对"):
            self.render(self.patch, week=self.second, previous=previous)
        self.continuation["carry_in"] = {
            "total": {"bug": 1, "demand": 1}, "remaining": {"demand": 1}, "bsp_pending": {}
        }
        current, text = self.render(self.patch, week=self.second, previous=previous)
        self.assertNotIn("weekly_tracking", row)
        self.assertIn("项目总数：4 项", text)
        self.assertIn("本周变化：新增 2 项", text)
        self.assertNotIn("累计新增", text)
        self.assertIsNone(current["projects"][0]["weekly_tracking"]["initial_total"])

    def test_draft_reuses_open_plan_only_if_not_superseded(self):
        previous, _ = self.render(self.app)
        scope = _previous_week_projects([{
            "week_range": self.first, "package_key": "example", "report_view": previous,
        }])[self.app["project"]][0]
        monday = dt.date(2026, 12, 28)

        def draft(records):
            return weekly_facts._history_project_row(
                self.app["project"], scope, {}, records, period_start=monday, as_of=monday,
                role_draft=True,
            )[0]

        self.assertEqual(draft([])["next_week_plan"], self.app["next_week_plan"])
        completed = {"text": scope["remaining_items"][0], "progress": "已完成", "date": monday.isoformat()}
        self.assertEqual(draft([completed])["next_week_plan"], [])
        scope["next_week_plan"] = ["继续推进：无具体动作"]
        self.assertEqual(draft([])["next_week_plan"], [])

    def test_proposed_summary_has_only_one_period(self):
        self.assertEqual(weekly_facts.weekly_summary("", ["桌面已验证。"], []), "本周完成桌面已验证。")
        self.assertEqual(weekly_facts.weekly_summary("", [], ["应用待验证。"]), "本周持续推进应用待验证。")
        self.assertEqual(weekly_facts.weekly_summary("原文。", [], []), "原文。")

    def test_transfer_to_lead_needs_project_balances_not_personal_totals(self):
        for kind in ("App", "Patch"):
            with self.subTest(kind=kind):
                collaborator = deepcopy(self.patch if kind == "Patch" else self.app)
                collaborator["project_role"] = "协作"
                work = collaborator["confirmed_work"]
                work.pop("initial", None)
                work.pop("additions", None)
                previous, _ = self.render(collaborator)
                new_lead = {**collaborator, "project_role": "主责", "requirement_source": "TL",
                            "requirement_date": "2026-05-25"}
                with self.assertRaisesRegex(SystemExit, "协作转主责"):
                    self.render(new_lead, week=self.second, previous=previous)
                work["additions"] = []
                if kind == "Patch":
                    work["carry_in"] = {"total": {"demand": 4, "bug": 2},
                                        "remaining": {"demand": 1, "bug": 1}, "bsp_pending": {}}
                else:
                    work["carry_in"] = {"total": 6, "remaining": 2}
                with self.assertRaisesRegex(SystemExit, "需原主责明确确认"):
                    self.render(new_lead, week=self.second, previous=previous)
                work["carry_in"]["confirmed_by"] = "原主责"
                view, text = self.render(new_lead, week=self.second, previous=previous)
                row = view["projects"][0]
                self.assertIsNone(row["weekly_tracking"]["initial_total"])
                self.assertEqual(row["ledger"]["baseline_package_key"], "")
                self.assertEqual(row["ledger"]["baseline_week_range"], "")
                self.assertFalse(row["ledger"]["opening"])
                self.assertIn("本周接手主责", text)
                self.assertIn("项目总数：6 项", text)
                self.assertNotIn("累计新增", text)
                self.assertNotIn("新项目建账", text)
                self.assertEqual(previous["projects"][0]["project_role"], "协作")
                with self.assertRaisesRegex(SystemExit, "原始需求"):
                    self.render({**new_lead, "requirement_date": ""}, week=self.second, previous=previous)
                work["initial"] = work["carry_in"]["total"]
                with self.assertRaisesRegex(SystemExit, "不能从个人"):
                    self.render(new_lead, week=self.second, previous=previous)

    def test_patch_collaborator_reports_only_personal_work(self):
        self.patch["project_role"] = "协作"
        work = self.patch["confirmed_work"]
        work.pop("initial")
        work.pop("additions")
        current, text = self.render(self.patch)
        overview, details = text.split("## 二、项目详情")
        self.assertIn("个人完成：1 项（Bug 1）", overview)
        self.assertNotIn("项目剩余", overview)
        self.assertNotIn("项目总数", overview)
        self.assertIn(work["remaining"][0]["text"], details)
        self.assertNotIn("requirement_structure", current["projects"][0])

    def test_independent_collaboration_and_inherited_metadata(self):
        self.app.update(requirement_date="2026-06-02", requirement_source="PM（示例）")
        previous, text = self.render(self.app)
        overview, details = text.split("## 二、项目详情")
        self.assertIn("个人完成：1 项", overview)
        self.assertNotIn("项目总数", overview)
        self.assertNotIn("项目剩余", overview)
        self.assertNotIn("需求来源", overview)
        self.assertIn(self.app["confirmed_work"]["remaining"][0], details)
        for field in ("project_role", "requirement_date", "requirement_source"):
            self.app.pop(field)
        self.app.update(confirmed_work={"completed": ["验证播放进度保存通过"], "remaining": []})
        current, _ = self.render(self.app, week=self.second, previous=previous)
        row = current["projects"][0]
        self.assertEqual(row["project_role"], "协作")
        self.assertEqual(row["requirement_date"], "2026-06-02")
        self.assertEqual(row["requirement_source"], "PM")
        self.assertEqual(row["weekly_tracking"]["source_name"], "示例")
        self.assertNotIn("work_total", row)

    def test_first_collaboration_omits_unknown_metadata_and_excludes_project_changes(self):
        view, _ = self.render(self.app)
        row = view["projects"][0]
        self.assertNotIn("requirement_date", row)
        self.assertNotIn("requirement_source", row)
        self.assertEqual(row["weekly_tracking"], {"source_name": ""})
        self.assertFalse(row["ledger"]["opening"])
        self.assertEqual(row["ledger"]["baseline_package_key"], "")
        for field, invalid in (("requirement_date", "2026-02-31"), ("requirement_source", "PDM")):
            with self.subTest(field=field), self.assertRaisesRegex(SystemExit, field + "|来源"):
                self.render({**self.app, field: invalid})
        self.app["confirmed_work"]["additions"] = []
        with self.assertRaisesRegex(SystemExit, "协作"):
            self.render(self.app)

    def test_reject_manual_counts_conflicting_with_confirmed_work(self):
        for field in ("ledger", "completed_this_week", "remaining", "requirement_structure"):
            with self.subTest(field=field), self.assertRaisesRegex(SystemExit, "手算数量"):
                self.render({**self.patch, field: {}})

    def test_invalid_source_and_first_week_additions(self):
        for value in ("TL（姓名）", "CR(姓名)", "PDM"):
            with self.subTest(source=value), self.assertRaisesRegex(SystemExit, "来源|姓名"):
                self.render({**self.patch, "requirement_source": value})
        self.patch["confirmed_work"]["additions"] = self.continuation["additions"]
        with self.assertRaisesRegex(SystemExit, "首批清单"):
            self.render(self.patch)

    def test_reopening_requires_prior_history_and_never_increases_scope(self):
        previous, _ = self.render(self.patch)
        self.patch["confirmed_work"]["changes"] = {"reopened": {"bug": 1}}
        with self.assertRaisesRegex(SystemExit, "reopened"):
            self.render(self.patch)
        self.patch["confirmed_work"] = {
            "additions": [], "changes": {"reopened": {"bug": 1}},
            "completed": [], "remaining": [
                {"type": "demand", "text": "布局锁定待开发"},
                {"type": "bug", "text": "横屏图标重叠再次出现"},
            ],
        }
        current, text = self.render(self.patch, week=self.second, previous=previous)
        self.assertEqual(current["projects"][0]["weekly_tracking"]["added_total"], 0)
        self.assertIn("重新打开 1 项", text)
        self.assertIn("项目总数：2 项", text)
        self.assertIn("项目剩余：2 项", text)

    def test_missing_or_unrelated_history_cannot_open_a_continuation(self):
        self.patch["confirmed_work"] = self.continuation
        self.continuation["baseline"] = {"package_key": "missing", "week_range": self.first}
        with self.assertRaisesRegex(SystemExit, "不一致"):
            self.render(self.patch, week=self.second)
        self.continuation.pop("baseline")
        with self.assertRaisesRegex(SystemExit, "首批清单|首次建账"):
            self.render(self.patch, week=self.second)


    def test_report_view_rejects_rebound_counts_sources_and_item_lists(self):
        previous, _ = self.render(self.patch)
        self.patch.update(confirmed_work=self.continuation)
        current, _ = self.render(self.patch, week=self.second, previous=previous)
        project = current["projects"][0]
        for field, change, diagnostic in (
            ("total", lambda row: row["weekly_tracking"].update(initial_total=3), "项目总数"),
            ("source", lambda row: row["weekly_tracking"]["additions"][0].update(source="PDM"), "来源"),
            ("addition counts", lambda row: row["weekly_tracking"]["additions"][0]["counts"].update(bug=1), "本周新增"),
            ("remaining", lambda row: row["remaining_items"].pop(), "逐项清单"),
            ("duplicates", lambda row: row["remaining_items"].__setitem__(1, row["remaining_items"][0]), "重复事项"),
        ):
            with self.subTest(field=field):
                tampered = deepcopy(project)
                change(tampered)
                errors = []
                validate_weekly_report_view_project("report_view.json", 0, tampered, errors)
                self.assertTrue(any(diagnostic in error for error in errors), errors)


def test_normal_prepare_waits_for_confirmation_and_regenerates_a_compatible_package(tmp_path, monkeypatch):
    from akbs_intake.reports import common
    from akbs_intake.reports.weekly_roles import expand_confirmed_work, uses_role_template
    # Simulate both a normal run and a correction made after the changeover.
    monkeypatch.setattr(common, "local_now", lambda config: dt.datetime(2027, 1, 5, 9))
    case = ConfirmedWorkTest()
    case.setUp()
    date = dt.datetime.strptime(case.first.split("-")[0], "%Y%m%d").date()
    project = case.patch
    daily = {
        "package_key": "weekly-test-daily",
        "report_date": date.isoformat(),
        "report_view": {"projects": [{
            key: project[key] for key in ("project", "project_version", "customer", "work_type")
        } | {"work_items": [{
            "name": project["confirmed_work"]["completed"][0]["text"],
            "did": ["完成修改"], "how": ["检查同一问题"], "result": "验证通过", "status": "已完成",
        }]}]},
    }
    history = Mock(return_value=([daily], [], {
        "source": "akbs_api",
        "daily_package_keys": [daily["package_key"]],
        "previous_weekly_package_keys": [],
    }))
    monkeypatch.setattr(weekly_facts, "load_history", history)
    monkeypatch.setattr(builder, "ensure_report_not_duplicate", lambda *args, **kwargs: [])
    forbid = Mock(side_effect=AssertionError("report facts must not read sessions"))
    monkeypatch.setattr(intake, "parse_sessions", forbid)
    version = json.loads((PLUGIN / ".codex-plugin/plugin.json").read_text())["version"]
    metadata = {"plugin_name": "akbs-member-ops", "plugin_version": version}
    gate = {
        "status": "PASS", "result": "PASS", "blocking": False, "plugin_version": version,
        "installed_plugin_version": version, "remote_plugin_version": version,
        "skill_cache_version": version, "checked_at": dt.datetime.now().isoformat(),
    }
    monkeypatch.setattr(intake, "plugin_install_metadata", lambda: metadata)
    monkeypatch.setattr(intake, "LAST_PLUGIN_VERSION_GATE", gate)
    monkeypatch.setattr(intake, "plugin_version_gate_check", lambda *args, **kwargs: gate)
    config = {
        "member_alias": "example", "member_name": "示例成员", "out_dir": str(tmp_path / "incoming"),
        "codex_home": str(tmp_path / "never-read-sessions"), "synthetic_data": "false",
        "timezone": "Asia/Shanghai", "include_patches": "false", "incoming_schema_version": "2",
    }
    draft = intake.prepare_package("weekly", date, config, run_id=f"{date:%Y%m%d}-091500-draft")
    check = json.loads((draft / "local-check.json").read_text())
    assert check["status"] == "FAIL"
    assert any("confirmed_work" in error for error in check["errors"])
    candidates = (draft / "reports/weekly.md").read_text()
    assert project["confirmed_work"]["completed"][0]["text"] in candidates

    facts = tmp_path / "weekly.json"
    facts.write_text(json.dumps(case.opening, ensure_ascii=False), encoding="utf-8")
    final = intake.prepare_package("weekly", date, config, run_id=f"{date:%Y%m%d}-091500-confirmed",
                                   weekly_facts_path=str(facts))
    check = json.loads((final / "local-check.json").read_text())
    assert check["status"] == "PASS", check["errors"]
    assert len(history.call_args_list) >= 2
    forbid.assert_not_called()
    view = json.loads((final / "materials/display/report_view.json").read_text())["payload"]
    tracked = [row for row in view["projects"] if row["work_type"] in {"Patch", "App"}]
    assert [row["project_role"] for row in tracked] == ["主责", "协作"]
    assert {"requirement_date", "requirement_source"}.isdisjoint(tracked[1])
    assert all(row["ledger"]["schema"] == "akbs-weekly-project-ledger-v2" for row in tracked)
    assert "## 一、本周概述" in (final / "reports/weekly.md").read_text()

    # Next week, ordinary preparation must honor the previous role, while
    # keeping this new draft unconfirmed and ineligible for submission.
    next_date = date + dt.timedelta(days=7)
    prior = {"week_range": case.first, "package_key": "prior", "report_view": view}
    app_prior = tracked[1]
    plan = {
        field: app_prior[field] for field in (
            "project", "customer", "project_version", "work_type", "app_name"
        )
    }
    daily_plan = {
        "report_date": next_date.isoformat(), "package_key": "next-daily",
        "report_view": {"tomorrow_plan": {"projects": [
            {**plan, "plan_items": ["按实际操作验证播放进度恢复。"]},
            {**plan, "app_name": "另一个应用", "plan_items": ["不相关的计划。"]},
        ]}},
    }
    first_history = history.return_value
    history.return_value = ([daily_plan], [prior], {
        "source": "akbs_api", "daily_package_keys": ["next-daily"],
        "previous_weekly_package_keys": ["prior"],
    })
    pending = intake.prepare_package("weekly", next_date, config, run_id=f"{next_date:%Y%m%d}-091500-draft")
    check = json.loads((pending / "local-check.json").read_text())
    assert check["status"] == "FAIL"
    diagnostics = " ".join(check["errors"])
    assert "confirmed_work" in diagnostics
    assert "requirement_date" not in diagnostics and "requirement_source" not in diagnostics
    draft_md = (pending / "reports/weekly.md").read_text()
    assert "## 一、本周概述" in draft_md and "## 二、项目详情" in draft_md
    assert "按实际操作验证播放进度恢复。" in draft_md and "不相关的计划" not in draft_md
    assert "继续推进：" not in draft_md and "。。" not in draft_md
    preview = draft_md.split("## 二、项目详情")[0]
    assert "需求来源：TL" in preview and "项目剩余" in preview
    collaborator = preview.split("### App：")[1]
    assert "个人完成" in collaborator
    assert not any(field in collaborator for field in ("需求时间", "需求来源", "项目剩余"))
    provisional = json.loads((pending / "materials/display/report_view.json").read_text())["payload"]
    for project in provisional["projects"]:
        if project["work_type"] not in {"Patch", "App"}:
            continue
        assert project["weekly_role_draft"] is True
        assert "weekly_tracking" not in project
        assert "ledger" not in project
        if project["project_role"] == "协作":
            assert {"requirement_date", "requirement_source"}.isdisjoint(project)

    from akbs_intake import submit
    with monkeypatch.context() as guard:
        transport = Mock(return_value={"status": "accepted"})
        guard.setattr(submit, "server_submit_package", transport)
        guard.setattr(submit, "record_submitted_package", Mock())
        assert intake.validate_package(pending)["status"] == "FAIL"
        with case.assertRaisesRegex(SystemExit, "成员周报入口"):
            intake.submit_package(pending, config)
        transport.assert_not_called()
        fact_row = deepcopy(case.app)
        fact_row["confirmed_work"]["completed"] = []
        fact_row["next_week_plan"] = ["按实际操作验证播放进度恢复。"]
        renewed_facts = tmp_path / "renewed.json"
        renewed_facts.write_text(json.dumps({
            "schema": case.opening["schema"], "week_range": case.second, "projects": [fact_row],
        }), encoding="utf-8")
        renewed = intake.prepare_package("weekly", next_date, config,
            run_id=f"{next_date:%Y%m%d}-091500-renewed", weekly_facts_path=str(renewed_facts))
        assert json.loads((renewed / "local-check.json").read_text())["status"] == "PASS"
        # A structurally valid package still needs a reviewed, current preview.
        with case.assertRaisesRegex(SystemExit, "成员周报入口"):
            intake.submit_package(renewed, config)
        transport.assert_not_called()
        from akbs_intake.reports.weekly_review import add_review, weekly_main
        guard.setattr(intake, "load_config", lambda _: (config, []))
        prepared = {"package": str(renewed), "local_check": intake.validate_package(renewed)}
        add_review(prepared)
        review = prepared["weekly_review"]
        assert review["ready"] and review["markdown"]
        assert weekly_main(["weekly", "--submit-latest", "--date", review["date"],
                            "--run-id", review["run_id"], "--review-sha256", review["sha256"]], intake) == 0
        transport.assert_called_once_with(renewed, config)

    history.return_value = first_history

    def existing_revision(_config, _report_type, week, _run_id, replace_run_id):
        old = final if replace_run_id == final.name else draft
        return [{"run_id": old.name, "path": str(old), "week_range": week,
                 "package_key": "synthetic-weekly/" + old.name}]

    monkeypatch.setattr(builder, "ensure_report_not_duplicate", existing_revision)
    unchecked = intake.prepare_package("weekly", date, config, run_id=f"{date:%Y%m%d}-091500-unchecked",
                                       replace_report_run_id=final.name)
    result = json.loads((unchecked / "local-check.json").read_text())
    assert any("confirmed_work" in error for error in result["errors"])
    revised = intake.prepare_package("weekly", date, config, run_id=f"{date:%Y%m%d}-091500-revised",
                                     replace_report_run_id=final.name, weekly_facts_path=str(facts))
    assert json.loads((revised / "local-check.json").read_text())["status"] == "PASS"
    # A legacy first submission, a replacement of that week and a new
    # week can all be prepared on the same day. Use the reporting week only.
    old_week = "20261214-20261220"
    old_day = dt.date(2026, 12, 20)
    assert not uses_role_template(old_week)
    assert uses_role_template(case.first) and uses_role_template(case.second)
    legacy = expand_confirmed_work(case.patch, None)
    legacy.pop("weekly_tracking")
    old_facts = tmp_path / "old.json"
    def write_facts(week, data):
        old_facts.write_text(json.dumps({
            "schema": case.opening["schema"], "week_range": week, "projects": [data],
        }), encoding="utf-8")

    write_facts(old_week, legacy)
    monkeypatch.setattr(builder, "ensure_report_not_duplicate", lambda *args, **kwargs: [])
    old = intake.prepare_package("weekly", old_day, config, run_id="20261220-090000-legacy",
                                 weekly_facts_path=str(old_facts))
    def check_old(package):
        result = json.loads((package / "local-check.json").read_text())
        assert result["status"] == "PASS", result["errors"]
        old_body = (package / "reports/weekly.md").read_text()
        assert "本周概况" in old_body and "个人完成：" not in old_body
        row = json.loads((package / "materials/display/report_view.json").read_text())["payload"]["projects"][0]
        assert "weekly_tracking" not in row and "weekly_role_draft" not in row

    check_old(old)
    old_bytes = (old / "reports/weekly.md").read_bytes()
    monkeypatch.setattr(builder, "ensure_report_not_duplicate", lambda *args, **kwargs: [{
        "run_id": old.name, "path": str(old), "week_range": old_week,
        "package_key": "synthetic-weekly/" + old.name,
    }])
    correction = intake.prepare_package("weekly", old_day, config, run_id="20261220-091500-corrected",
        replace_report_run_id=old.name, weekly_facts_path=str(old_facts))
    check_old(correction)
    assert old_bytes == (old / "reports/weekly.md").read_bytes()
    write_facts(old_week, case.patch)
    retrofit = intake.prepare_package("weekly", old_day, config, run_id="20261220-091500-retrofit",
        replace_report_run_id=old.name, weekly_facts_path=str(old_facts))
    result = json.loads((retrofit / "local-check.json").read_text())
    assert any("legacy_weekly_format" in error for error in result["errors"])
    monkeypatch.setattr(builder, "ensure_report_not_duplicate", lambda *args, **kwargs: [])
    write_facts(case.first, legacy)
    outdated = intake.prepare_package("weekly", date, config, run_id="20261221-100100-legacy",
        weekly_facts_path=str(old_facts))
    assert "confirmed_work" in (outdated / "local-check.json").read_text()


if __name__ == "__main__":
    unittest.main()
