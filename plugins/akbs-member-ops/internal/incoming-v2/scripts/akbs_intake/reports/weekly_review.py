"""Bind weekly CLI submissions to the specific draft shown for member review."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
from contextlib import redirect_stdout
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from ..config import expanded_path, require_safe_artifact_path
from ..io_utils import read_json_file, write_json
from .common import report_dates
from .scope import report_scope_key
from .weekly_roles import uses_role_template


# Only the member entry point can authorize one specific package for the
# duration of submit_package. A saved preview alone is not consent to send.
_sending: ContextVar[tuple[Path, str] | None] = ContextVar("weekly_submission", default=None)
_preparing: ContextVar[bool] = ContextVar("weekly_preview", default=False)


def require_preview_entry(date: dt.date) -> None:
    if uses_role_template(report_dates("weekly", date)[-1]) and not _preparing.get():
        raise SystemExit("请通过成员周报入口生成并核对周报，不能直接上传。")


def require_reviewed_submission(package: Path, manifest: dict[str, Any]) -> None:
    try:
        date = dt.date.fromisoformat(manifest["date"])
        week = report_dates("weekly", date)[-1]
    except (KeyError, TypeError, ValueError):
        raise SystemExit("无法确认周报所属日期，请重新生成。") from None
    if manifest.get("week_range") != week:
        raise SystemExit("周报日期和周次不一致，请重新生成。")
    if uses_role_template(week):
        active = _sending.get()
        if not active or active[0] != package.resolve():
            raise SystemExit("请通过成员周报入口核对并确认当前版本后再提交。")
        verify_review(package, manifest["member_alias"], date, manifest["run_id"], active[1])


def _digest(package: Path) -> str:
    # The shared submitter refreshes local-check.json. Bind all other files,
    # including Markdown, rendered view, facts, role, period and revision target.
    digest = hashlib.sha256()
    for path in sorted(package.rglob("*")):
        if path.is_symlink():
            raise SystemExit("周报工作包包含链接，请重新生成。")
        if path.is_file() and path != package / "local-check.json":
            digest.update(path.relative_to(package).as_posix().encode("utf-8") + b"\0")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _review_file(root: Path, member: str, week: str) -> Path:
    owner = hashlib.sha256(member.encode("utf-8")).hexdigest()
    key = hashlib.sha256(week.encode("utf-8")).hexdigest()
    return require_safe_artifact_path(
        root / "weekly-reviews" / owner / f"{key}.json", purpose="weekly review"
    )


def _review_path(package: Path, manifest: dict[str, Any]) -> Path:
    return _review_file(package.parents[3], manifest["member_alias"], manifest["week_range"])


def _invalidate(config: dict, week: str) -> None:
    # Validation can raise before creating a package. Revoke the old draft
    # before entering the builder, retaining its scope list for the next edit.
    path = _review_file(expanded_path(config["out_dir"]), config["member_alias"], week)
    if path.is_file():
        previous = read_json_file(path)
        write_json(path, {**previous, "ready": False, "sha256": ""})


def _scope_labels(package: Path) -> tuple[dict[str, str], dict[str, list[str]]]:
    path = package / "materials/display/report_view.json"
    if not path.is_file():
        return {}, {}
    view = read_json_file(path)["payload"]
    named: dict[str, list[str]] = {}
    result = {}
    for row in view.get("projects", []):
        identity = report_scope_key(row)
        label = " / ".join(filter(None, (
            identity[0], identity[-2], row.get("product_variant"), identity[-3],
            identity[-1], identity[1], row.get("app_name"), identity[3], identity[4],
        )))
        key = json.dumps(identity, ensure_ascii=False)
        result[key] = label
        if row.get("product_variant"):
            unnamed = report_scope_key({**row, "product_variant": ""})
            named.setdefault(json.dumps(unnamed, ensure_ascii=False), []).append(key)
    for section in ("documents", "standalone_work"):
        for row in view.get(section, []):
            parts = [section, row.get("work_type"), row.get("document_name") or row.get("work_name"),
                     row.get("platform")]
            result[json.dumps(parts, ensure_ascii=False)] = " / ".join(filter(None, parts[1:]))
    return result, named


def add_review(output: dict[str, Any], confirm_removal: str = "") -> None:
    package = Path(output["package"])
    manifest = read_json_file(package / "manifest.json")
    if not uses_role_template(manifest["week_range"]):
        return
    from .preview_notes import add_preview_notes
    add_preview_notes(output)
    ready = output["local_check"]["status"] == "PASS"
    review = {key: manifest[key] for key in ("member_alias", "date", "week_range", "run_id")}
    path = _review_path(package, manifest)
    prior = read_json_file(path) if path.is_file() else {}
    before = prior.get("scopes", {})
    current, named = _scope_labels(package)
    # Filling a blank is unambiguous only if every other scope field matches
    # and the single named row is not already protecting a separate scope.
    for unnamed, keys in named.items():
        if len(keys) == 1 and keys[0] not in before and unnamed not in current:
            before.pop(unnamed, None)
    missing = sorted(before.keys() - current.keys())
    removal_token = ""
    if missing:
        target = [review["member_alias"], review["week_range"], missing, sorted(current)]
        removal_token = hashlib.sha256(json.dumps(target).encode("utf-8")).hexdigest()
    if missing and (removal_token != confirm_removal or prior.get("removal_token") != confirm_removal):
        review["removed_scopes"] = [before[key] for key in missing]
        review["removal_token"] = removal_token
        message = "与上一稿相比少了：" + "、".join(review["removed_scopes"]) + "。请恢复漏项，或明确确认删除。"
    elif confirm_removal and confirm_removal != removal_token:
        message = "本次减少的项目已有变化，请重新核对。"
    else:
        message = ""
    if message:
        ready = False
        check = output["local_check"]
        check.update(status="FAIL", errors=[*check.get("errors", []), message])
    review.update(ready=ready, sha256=_digest(package) if ready else "")
    # An unconfirmed preview can introduce new work from late daily reports.
    # Protect both the older draft and these additions until a full review passes.
    scopes = current if ready else {**before, **current}
    write_json(package / "local-check.json", {**output["local_check"], "weekly_preview_only": True})
    markdown = (package / "reports/weekly.md").read_text(encoding="utf-8")
    write_json(path, {**review, "scopes": scopes})
    output["weekly_review"] = {**review, "markdown": markdown}


def verify_review(package: Path, member: str, date: dt.date, run_id: str, sha256: str) -> None:
    manifest = read_json_file(package / "manifest.json")
    expected = {
        "member_alias": member, "week_range": report_dates("weekly", date)[-1],
        "date": date.isoformat(), "run_id": run_id,
    }
    if (manifest.get("package_kind") != "weekly_trace" or not sha256 or not run_id
            or any(manifest.get(k) != v for k, v in expected.items())):
        raise SystemExit("请先展示并确认本周完整周报，再提交这一版。")
    path = _review_path(package, manifest)
    current = read_json_file(path) if path.is_file() else {}
    current.pop("scopes", None)
    if (current != {**expected, "ready": True, "sha256": sha256}
            or _digest(package) != sha256):
        raise SystemExit("周报已修改或尚未确认，请重新核对完整周报后再提交。")


def _submit(intake, args, sha256: str) -> int:
    # The shared --submit-latest selector ignores run_id for weekly reports.
    # Keep its gates and submitter, selecting by identity instead of directory time.
    config, _ = intake.load_config(args.profile)
    gate = intake.plugin_version_gate_check(config, fetch=True, require=True)
    if gate.get("blocking"):
        print(json.dumps({"status": "FAIL", "message": gate.get("message") or "插件更新检查失败。",
                          "plugin_freshness": gate}, ensure_ascii=False))
        return 1
    intake.enforce_mode_allowed(config, "weekly")
    date = intake.parse_date_arg(args.date, config) if args.date else None
    if sha256 and (not date or not args.run_id):
        raise SystemExit("请指定已确认周报的日期和版本。")
    package = intake.latest_pending("weekly", config, date, args.run_id)
    manifest = read_json_file(package / "manifest.json")
    # An older pending folder can have a later directory timestamp. After
    # the first review, never infer the intended week from such timestamps.
    if not date and _review_path(package, manifest).parent.is_dir():
        raise SystemExit("请指定要提交的周报日期和已确认的版本。")
    if sha256 or uses_role_template(manifest["week_range"]):
        if not date or not args.run_id or not sha256:
            raise SystemExit("请先展示并确认本周完整周报，再提交这一版。")
        verify_review(package, config["member_alias"], date, args.run_id, sha256)
    token = _sending.set((package.resolve(), sha256))
    try:
        result = intake.submit_package(package, config)
    finally:
        _sending.reset(token)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def weekly_main(argv: list[str], intake) -> int:
    extra = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    extra.add_argument("--review-sha256")
    extra.add_argument("--confirm-removed-scopes")
    review, original = extra.parse_known_args(argv)
    args = intake.parse_args(original)
    if review.confirm_removed_scopes and not args.prepare:
        raise SystemExit("确认删除仅用于重新生成周报。")
    if args.submit_latest:
        return _submit(intake, args, review.review_sha256 or "")
    if review.review_sha256 is not None:
        raise SystemExit("--review-sha256 仅用于提交已确认的周报。")
    if args.upload:
        config, _ = intake.load_config(args.profile)
        date = intake.parse_date_arg(args.date, config)
        if uses_role_template(report_dates("weekly", date)[-1]):
            raise SystemExit("本周周报需要先生成并确认，不能直接上传。")
    if not args.prepare:
        return intake.main(original)
    config, _ = intake.load_config(args.profile)
    date = intake.parse_date_arg(args.date, config)
    week = report_dates("weekly", date)[-1]
    if uses_role_template(week):
        _invalidate(config, week)
    elif review.confirm_removed_scopes:
        raise SystemExit("旧周报沿用原来的修改方式。")
    token = _preparing.set(True)
    try:
        with redirect_stdout(io.StringIO()) as stream:
            status = intake.main(original)
    finally:
        _preparing.reset(token)
    output = json.loads(stream.getvalue())
    if "package" in output:
        add_review(output, review.confirm_removed_scopes or "")
        if output["local_check"]["status"] != "PASS":
            status = 1
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return status
