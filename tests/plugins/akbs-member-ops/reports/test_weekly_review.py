"""Run the member review path without a live version check or HTTP transport."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

PLUGIN = Path(__file__).resolve().parents[4] / "plugins" / "akbs-member-ops"
sys.path[:0] = [str(PLUGIN / "lib"), str(PLUGIN / "internal/incoming-v2/scripts")]
import akbs_member_intake as intake
from akbs_intake.reports.common import report_dates
from akbs_intake.reports.weekly_review import weekly_main

DAY = "2026-12-25"


@pytest.fixture
def cli(tmp_path):
    config = {"member_alias": "simlead", "out_dir": str(tmp_path), "allowed_modes": "weekly"}
    return SimpleNamespace(
        parse_args=intake.parse_args, load_config=lambda profile: (config, []),
        plugin_version_gate_check=Mock(return_value={"blocking": False}),
        enforce_mode_allowed=intake.enforce_mode_allowed,
        parse_date_arg=intake.parse_date_arg, latest_pending=intake.latest_pending,
        submit_package=Mock(return_value={"status": "accepted"}),
        main=Mock(side_effect=AssertionError("unexpected direct generation or upload")),
    )


def prepare(cli, root, capsys, suffix="one", date=DAY, member="simlead", ready=True):
    run = date.replace("-", "") + "-085500-" + suffix
    package = root / "pending" / run[:8] / member / run
    (package / "reports").mkdir(parents=True)
    (package / "reports/weekly.md").write_text("正文 " + suffix, encoding="utf-8")
    manifest = {
        "run_id": run, "member_alias": member, "date": date,
        "week_range": report_dates("weekly", dt.date.fromisoformat(date))[-1],
        "package_kind": "weekly_trace",
    }
    (package / "manifest.json").write_text(json.dumps(manifest))

    def prepared(args):
        print(json.dumps({"package": str(package), "local_check": {"status": "PASS" if ready else "FAIL"}}))
        return 0 if ready else 1

    cli.main = prepared
    assert weekly_main(["weekly", "--date", date, "--prepare"], cli) == (0 if ready else 1)
    output = json.loads(capsys.readouterr().out)
    return package, output.get("weekly_review")


def submit(review):
    return ["weekly", "--submit-latest", "--date", review["date"], "--run-id",
            review["run_id"], "--review-sha256", review["sha256"]]


def test_only_the_reviewed_version_even_if_old_folder_touched(tmp_path, cli, capsys):
    old, first = prepare(cli, tmp_path, capsys)
    current, last = prepare(cli, tmp_path, capsys, "two")
    assert last["markdown"] == "正文 two" and last["ready"]
    os.utime(old, (2000000000, 2000000000))
    with pytest.raises(SystemExit, match="已修改"):
        weekly_main(submit(first), cli)
    with pytest.raises(SystemExit, match="确认"):
        weekly_main(["weekly", "--submit-latest", "--date", DAY], cli)
    cli.submit_package.assert_not_called()
    assert weekly_main(submit(last), cli) == 0
    assert cli.submit_package.call_args.args[0] == current


def test_incomplete_edit_invalidates_prior_review(tmp_path, cli, capsys):
    _, first = prepare(cli, tmp_path, capsys)
    _, draft = prepare(cli, tmp_path, capsys, "draft", ready=False)
    assert draft["markdown"] and not draft["ready"] and not draft["sha256"]
    with pytest.raises(SystemExit, match="已修改"):
        weekly_main(submit(first), cli)
    cli.submit_package.assert_not_called()


def test_other_week_other_member_and_edited_content_are_rejected(tmp_path, cli, capsys):
    package, current = prepare(cli, tmp_path, capsys)
    for kwargs in ({"date": "2027-01-01"}, {"member": "simpeer"}):
        _, wrong = prepare(cli, tmp_path, capsys, **kwargs)
        with pytest.raises(SystemExit):
            weekly_main(submit({**current, "sha256": wrong["sha256"]}), cli)
    (package / "reports/weekly.md").write_text("changed after review")
    with pytest.raises(SystemExit, match="已修改"):
        weekly_main(submit(current), cli)
    cli.submit_package.assert_not_called()


def test_no_direct_upload_and_version_gate_still_blocks(tmp_path, cli, capsys):
    with pytest.raises(SystemExit, match="直接上传"):
        weekly_main(["weekly", "--date", DAY, "--upload"], cli)
    _, review = prepare(cli, tmp_path, capsys)
    cli.plugin_version_gate_check.return_value = {"blocking": True}
    assert weekly_main(submit(review), cli) == 1
    cli.submit_package.assert_not_called()


def test_historical_week_retains_original_submission(tmp_path, cli, capsys):
    package, review = prepare(cli, tmp_path, capsys, date="2026-12-18")
    assert review is None
    assert weekly_main(["weekly", "--date", "2026-12-18", "--submit-latest"], cli) == 0
    assert cli.submit_package.call_args.args[0] == package

def test_unscoped_latest_does_not_send_old_week_after_new_review(tmp_path, cli, capsys):
    prepare(cli, tmp_path, capsys)
    old, _ = prepare(cli, tmp_path, capsys, date="2026-12-18")
    os.utime(old, (2000000000, 2000000000))
    with pytest.raises(SystemExit, match="周报日期"):
        weekly_main(["weekly", "--submit-latest"], cli)
    cli.submit_package.assert_not_called()
    assert weekly_main(["weekly", "--date", "2026-12-18", "--submit-latest"], cli) == 0
    assert cli.submit_package.call_args.args[0] == old


def test_local_edits_do_not_require_a_server_revision(tmp_path, cli, capsys):
    from akbs_intake.reports.common import ensure_report_not_duplicate

    config, _ = cli.load_config(None)
    old, review = prepare(cli, tmp_path, capsys)
    _, last = prepare(cli, tmp_path, capsys, suffix="next")
    assert ensure_report_not_duplicate(config, "weekly", review["week_range"], last["run_id"]) == []
    # An attempted upload or a receipt must still prevent a second first submission.
    (old / ".akbs-upload-receipt.json").write_text("{}")
    with pytest.raises(SystemExit, match="已存在"):
        ensure_report_not_duplicate(config, "weekly", review["week_range"], last["run_id"])
    (old / ".akbs-upload-receipt.json").unlink()
    (old / "local-check.json").write_text('{"status":"PASS"}')
    with pytest.raises(SystemExit, match="已存在"):
        ensure_report_not_duplicate(config, "weekly", review["week_range"], last["run_id"])


def test_corrected_list_must_match_overview_and_key_points():
    from akbs_intake.reports.weekly_roles import check_progress_text

    row = {"project_role": "主责", "key_points": ["首批 7 项工作已全部完成，当前剩余 4 项均为本周新增事项。"]}
    with pytest.raises(ValueError, match="重点说明.*4 项.*6 项"):
        check_progress_text(row, completed=1, remaining=6, total=13)
    row["key_points"] = ["上周剩余 3 项。", "当前剩余 6 项。"]
    check_progress_text(row, completed=1, remaining=6, total=13)
    row["week_summary"] = "个人完成 3 项。"
    with pytest.raises(ValueError, match="本周概述"):
        check_progress_text(row, completed=1, remaining=6, total=13)
