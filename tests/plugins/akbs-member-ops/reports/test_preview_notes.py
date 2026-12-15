"""Checks are local to the preview and do not alter a submitted fact."""
import json
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[4] / "plugins" / "akbs-member-ops"
sys.path[:0] = [str(PLUGIN / "lib"), str(PLUGIN / "internal/incoming-v2/scripts")]
from akbs_intake.reports.preview_notes import daily_main, preview_notes
from akbs_intake.reports.weekly_roles import check_progress_text

NOTE = "移植来源是 TVE9901U 的修改。各项处理和复测细节采用来源会话的 TVE9902U 记录。"
TARGET = "TVE9903U"


def project(**extra):
    return dict(project=TARGET, work_type="Patch", project_role="主责", **extra)


def test_daily_prepare_only(tmp_path, capsys):
    path = tmp_path / "materials/display/report_view.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(dict(payload=dict(projects=[
        project(key_points=[NOTE], work_items=[dict(result=NOTE)])]))))
    before = path.read_bytes()

    def invoke(args):
        print(json.dumps(dict(package=str(tmp_path), local_check=dict(status="PASS", warnings=["已有提示"]))))
        return 0
    assert daily_main(["daily", "--prepare"], invoke) == 0
    result = json.loads(capsys.readouterr().out)["local_check"]
    assert result["status"] == "PASS" and len(result["warnings"]) == 2
    message = result["warnings"][-1]
    assert "TVE9902U" in message and TARGET in message and "TVE9901U" not in message
    assert before == path.read_bytes()
    assert daily_main(["daily", "--submit-latest"], invoke) == 0
    assert json.loads(capsys.readouterr().out)["local_check"]["warnings"] == ["已有提示"]


def test_unrelated_projects_stay_separate():
    view = dict(projects=[project(key_points=[NOTE, "目标机尚未验证。"]),
                          project(week_summary="移植自 TVE9901U，真机回归通过。"),
                          project(completed_items=["在 TVE9902U 上测试通过。"], product_variant="Demo")])
    warnings = preview_notes(view)
    assert len(warnings) == 1 and "Demo" in warnings[0]


def test_edit_opening_only():
    row = project(ledger={"opening": True}, key_points=["首批清单已全部完成。"])
    with pytest.raises(ValueError, match="仍有 1 项"):
        check_progress_text(row, completed=2, remaining=1, total=3)
    row["ledger"]["opening"] = False
    check_progress_text(row, completed=2, remaining=1, total=4)
    row.update(key_points=["项目已全部完成。"])
    with pytest.raises(ValueError, match="仍有 1 项"):
        check_progress_text(row, completed=2, remaining=1, total=4)
    row.update(project_role="协作", key_points=["个人部分已全部完成，项目另有剩余。"])
    check_progress_text(row, completed=2, remaining=0, total=None)
