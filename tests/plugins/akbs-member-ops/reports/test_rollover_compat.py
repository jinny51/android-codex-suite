"""Exercise rollover, closed scopes and explicit product ownership with isolated facts."""
import datetime as dt
import json
import sys
from copy import deepcopy
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[4] / "plugins" / "akbs-member-ops"
sys.path[:0] = [str(PLUGIN / "lib"), str(PLUGIN / "internal/incoming-v2/scripts")]
from akbs_intake.reports import weekly_facts as wf
from akbs_intake.reports.render import report_view_payload

OLD = "20261214-20261220"
FIRST = "20261221-20261227"
LATER = "20261228-20270103"
IDENTITY = dict(project="TVE9998M", project_version="A16", customer="演练客户", work_type="Patch")
BASE = dict(**IDENTITY, project_role="主责", requirement_source="TL", requirement_date="2026-12-01")


def prior_record(**kwargs):
    row = dict(**BASE, requirement_structure={"bug": 2}, remaining={"bug": 1},
               completed_this_week={"bug": 1}, remaining_items=["图标排序异常。"])
    return dict(row, **kwargs)


def history(*rows, key="old", week=OLD, **other):
    return dict(package_key=key, week_range=week, report_view=dict(projects=list(rows), **other))


def explicit(tmp_path, rows, previous, period=FIRST):
    path = tmp_path / "facts.json"
    path.write_text(json.dumps(dict(schema=wf.WEEKLY_FACTS_SCHEMA, week_range=period, projects=rows)))
    return wf.load_explicit_facts(path, period, previous_projects=wf._previous_week_projects(previous))


def products():
    done = [dict(type="bug", text="修复图标排序异常。")]
    owner = dict(BASE, product_variant="Soundbar", confirmed_work=dict(
        completed=done, remaining=[], additions=[], baseline=dict(package_key="old", week_range=OLD),
        carry_in=dict(total={"bug": 2}, remaining={"bug": 1}, bsp_pending={})))
    new = dict(BASE, product_variant="全息屏",
               confirmed_work=dict(completed=done, remaining=[], additions=[], initial={"bug": 1}))
    return owner, new


@pytest.mark.parametrize("reverse", [False, True])
def test_named_products_claim_once_then_open(tmp_path, reverse):
    old = history(prior_record())
    owner, new = products()
    rows = explicit(tmp_path, [new, owner] if reverse else [owner, new], [old])
    by_product = {r["product_variant"]: r for r in rows}
    assert by_product["Soundbar"]["ledger"]["baseline_package_key"] == "old"
    assert by_product["Soundbar"]["work_total"] == 2
    assert by_product["全息屏"]["ledger"]["opening"] is True
    assert by_product["全息屏"]["work_total"] == 1


def test_legacy_claim_does_not_block_future_products(tmp_path):
    old = history(prior_record())
    owner, new = products()
    first = explicit(tmp_path, [owner], [old])
    view = report_view_payload("weekly", dt.date(2026, 12, 25), FIRST,
                               dict(member_alias="trial", member_name="演练成员"),
                               {}, [], "", weekly_projects=first)["payload"]
    continued = dict(package_key="prior", week_range=FIRST, report_view=view)
    assert explicit(tmp_path, [new], [old, continued], LATER)[0]["ledger"]["opening"]


def test_legacy_source_needs_unique_owner(tmp_path):
    old = history(prior_record())
    owner, new = products()
    with pytest.raises(SystemExit, match="无法唯一续报"):
        explicit(tmp_path, [new], [old])
    with pytest.raises(SystemExit, match="同一份历史"):
        explicit(tmp_path, [owner, dict(owner, product_variant="备用产品")], [old])


def generate(previous, daily=(), role=True):
    return wf.build_weekly_facts(
        {"member_alias": "trial"}, dt.date(2026, 12, 21), dt.date(2026, 12, 27), FIRST,
        role_drafts=role, history=(daily, previous, {"source": "akbs_api"}),
    )


def test_skip_closed_without_losing_open_or_current_scope():
    old = history(prior_record(remaining={}, remaining_items=[], next_week_plan=["预计下周重测"]),
                  prior_record(work_type="App", app_name="Launcher", remaining=1),
                  prior_record(work_type="GMS", gms_cycle_status="approved",
                               remaining_items=["无明确剩余项"], remaining=0),
                  prior_record(work_type="App", app_name="Player", remaining=0, remaining_items=[]),
                  documents=[dict(work_type="Doc", document_name="旧文档", remaining=0)],
                  standalone_work=[dict(work_type="Other", work_name="联调", remaining=1,
                                        remaining_items=["还需确认连接器"])])
    rows = generate([old])
    assert [row["app_name"] for row in rows.projects] == ["Launcher"]
    assert "上周结转" in rows.projects[0]["week_summary"]
    assert "上周结转" in rows.standalone_work[0]["week_summary"]
    assert not rows.documents
    assert not wf.clean_list(rows.projects[0]["risks"])
    daily = dict(report_date="2026-12-25", report_view={"projects": [
        dict(IDENTITY, work_items=[dict(name="完成接口核对。", status="已完成")])]})
    result = generate([old], [daily])
    assert len(result.projects) == 2
    assert result.projects[0]["project_role"] == "主责"
    assert result.projects[0]["week_summary"] == "本周完成接口核对。"
    assert len(generate([old], role=False).projects) == 4


def test_keep_bsp_and_active_gms():
    old = history(prior_record(remaining={}, remaining_items=[], ledger={"bsp_pending": {"bug": 2}}),
                  prior_record(work_type="GMS", gms_cycle_status="active", remaining_items=[]))
    rows = generate([old]).projects
    assert [row["work_type"] for row in rows] == ["Patch", "GMS"]
    assert all("上周结转" in row["week_summary"] for row in rows)


def test_camera_projection_must_match_member_profile_and_evidence():
    daily = dict(report_date="2026-12-25", report_view=dict(
        member_alias="trial", projects=[dict(IDENTITY, today_topic="Camera 调优",
        work_items=[dict(name="完成标定", status="已完成")])]))
    assert generate([], [daily]).projects[0]["work_type"] == "Patch"
    view = daily["report_view"]
    view["member_reporting"] = dict(profile_id="independent-gms-camera", numeric_scope="independent")
    original = deepcopy(view)
    row = generate([], [daily]).projects[0]
    assert row["work_type"] == "Other" and "weekly_role_draft" not in row
    assert view == original
    view["member_alias"] = "another"
    assert generate([], [daily]).projects[0]["work_type"] == "Patch"
    view["member_alias"] = "trial"
    view["projects"][0]["today_topic"] = "桌面布局"
    assert generate([], [daily]).projects[0]["work_type"] == "Patch"


def test_closed_only_week_retains_source_without_requesting_old_patch():
    old = history(prior_record(remaining={}, remaining_items=["无明确剩余项。"]))
    result = generate([old])
    assert not result.projects
    assert result.evidence["source"] == "akbs_api"
    assert result.evidence["missing_fields"] == ["本周未找到实际工作记录，请核对本周日报或补充实际工作"]


def test_keep_legacy_unclassified_balance_without_inventing_work():
    old = history(prior_record(remaining="当前剩余 1 项", remaining_items=[]))
    result = generate([old])
    assert len(result.projects) == 1
    assert not result.projects[0]["completed_items"]
    assert "上周结转" in result.projects[0]["week_summary"]
    assert "本周完成" not in wf.weekly_summary("", [], ["完成客户联调。"])



def test_carry_conflicting_zero_and_open_detail_needs_confirmation():
    old = history(prior_record(work_type="App", app_name="MeetingNotes", remaining=0,
                               remaining_items=["还需实机验收。"]))
    row, = generate([old]).projects
    assert row["remaining_items"] == ["还需实机验收。"]
    assert any("上周剩余数为 0" in text for text in row["key_points"])
    assert not row["completed_items"] and row["weekly_role_draft"]


def day(day_number, title, status, **scope):
    project = dict(IDENTITY, work_items=[dict(name=title, status=status)], **scope)
    return dict(report_date=f"2026-12-{day_number}", report_view=dict(projects=[project]))


@pytest.mark.parametrize("product_first", [False, True])
@pytest.mark.parametrize("reopened", [False, True])
def test_latest_numbered_status_in_single_optional_product(product_first, reopened):
    days = [
        day(21, "#318 图标排序异常", "已完成" if reopened else "处理中", key_points=["已复现"]),
        day(23, "＃３１８． 重新验证", "处理中" if reopened else "已完成", dependencies=["等待设备"]),
    ]
    days[0 if product_first else 1]["report_view"]["projects"][0]["product_variant"] = "Soundbar"
    original = deepcopy(days)
    row, = generate([], days[::-1]).projects
    assert row["product_variant"] == "Soundbar"
    assert row["completed_items"] == ([] if reopened else ["＃３１８． 重新验证"])
    assert row["remaining_items"] == (["＃３１８． 重新验证"] if reopened else [])
    assert row["completed_this_week_total"] == int(not reopened)
    assert row["remaining_total"] == int(reopened)
    assert "已复现" in row["key_points"] and "等待设备" in row["dependencies"]
    assert days == original
    assert len(generate([], days, role=False).projects) == 2


def test_two_products_and_ambiguous_day_require_a_choice():
    days = [day(21, "#318 修复", "已完成", product_variant="Soundbar"),
            day(22, "#318 修复", "已完成", product_variant="全息屏")]
    assert len(generate([], days).projects) == 2
    result = generate([], days + [day(23, "#319 复测", "处理中")])
    assert any("请确认未填产品" in error for error in result.evidence["missing_fields"])
    assert sum(len(row["remaining_items"]) for row in result.projects) == 1


def test_same_id_in_other_app_version_customer_and_subnumber_remain_separate():
    days = [day(21, "#318 复测", "已完成", product_variant="Soundbar"),
            day(22, "#318.2 分项", "处理中"),
            day(23, "#318 复测", "处理中", work_type="App", app_name="Launcher"),
            day(24, "#318 复测", "处理中", project_version="A15"),
            day(25, "#318 复测", "处理中", customer="乙方")]
    rows = generate([], days).projects
    assert len(rows) == 4
    soundbar, = [r for r in rows if r.get("product_variant")]
    assert soundbar["remaining_items"] == ["#318.2 分项"]
    assert soundbar["completed_items"] == ["#318 复测"]


def test_product_and_open_item_roll_forward_without_rewriting_source():
    old = history(prior_record(product_variant="Soundbar", remaining_items=["#318. 图标异常"]))
    original = deepcopy(old)
    days = [day(21, "（#318）复测", "处理中")]
    row, = generate([old], days).projects
    assert row["product_variant"] == "Soundbar"
    assert row["remaining_items"] == ["（#318）复测"]
    row, = generate([old], [*days, day(22, "#318 修复图标", "已完成")]).projects
    assert row["remaining_total"] == 0 and row["remaining_items"] == []
    assert row["completed_this_week_total"] == 1
    assert old == original


@pytest.mark.parametrize("field", ["completed", "remaining"])
def test_member_cannot_confirm_duplicate_id(tmp_path, field):
    _, row = products()
    work = row["confirmed_work"]
    work["initial"] = {"bug": 2}
    work["completed"][0]["text"] = "#318 修复双击锁屏"
    work[field].append(dict(type="bug", text="＃３１８． 联调通过"))
    with pytest.raises(SystemExit, match="重复事项|同时列入"):
        explicit(tmp_path, [row], [])


def test_app_id_and_plan_do_not_create_an_extra_scope():
    daily = day(21, "[APP-3] 调试", "处理中", work_type="App", app_name="Launcher")
    daily["report_view"]["tomorrow_plan"] = {"projects": [
        dict(IDENTITY, work_type="App", app_name="Launcher", plan_items=["继续联调"]),
        dict(IDENTITY, work_type="App", app_name="Launcher", product_variant="不同产品", plan_items=["新计划"]),
    ]}
    follow = day(22, "已交付【app-3】", "已完成", work_type="App", app_name="Launcher",
                 product_variant="Soundbar")
    row, = generate([], [daily, follow]).projects
    assert row["work_total"] == row["completed_this_week_total"] == 1
    assert not row["remaining_items"]
    assert row["next_week_plan"] == ["继续联调"]


def test_edited_confirmed_scope_with_blank_and_named_product_needs_review(tmp_path):
    _, named = products()
    unnamed = deepcopy(named)
    unnamed.pop("product_variant")
    with pytest.raises(SystemExit, match="未填产品"):
        explicit(tmp_path, [unnamed, named], [])
