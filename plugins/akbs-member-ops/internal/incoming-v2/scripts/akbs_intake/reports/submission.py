from __future__ import annotations

from pathlib import Path
from typing import Any

from akbs_member_ops.knowledge_rules import canonical_company_project

from ..io_utils import read_referenced_json
from .daily_facts import DAILY_FACT_SOURCES_SCHEMA
from .scope import normalize_project_android_version
from .weekly_facts import WEEKLY_FACT_SOURCES_SCHEMA


def require_current_report_package(package_dir: Path, manifest: dict[str, Any]) -> None:
    _require_current_format(package_dir, manifest)
    if manifest.get("package_kind") == "weekly_trace":
        from .weekly_review import require_reviewed_submission
        require_reviewed_submission(package_dir, manifest)


def _require_current_format(package_dir: Path, manifest: dict[str, Any]) -> None:
    report = {
        "daily_trace": ("daily", "日报", DAILY_FACT_SOURCES_SCHEMA),
        "weekly_trace": ("weekly", "周报", WEEKLY_FACT_SOURCES_SCHEMA),
    }.get(manifest.get("package_kind"))
    declared = manifest.get("files")
    if not report or not isinstance(declared, dict):
        return
    report_type, label, schema = report
    evidence_kind = f"{report_type}_fact_sources"
    files = declared.get("evidence")
    if not isinstance(files, list):
        return
    for relative in files:
        evidence = read_referenced_json(package_dir, str(relative)) or {}
        facts = evidence.get("payload")
        if evidence.get("kind") == evidence_kind and isinstance(facts, dict):
            if facts.get("schema") == schema:
                return
            break
    else:
        return  # Existing contract validation reports absent or unreadable evidence.

    projects = []
    display = declared.get("display")
    for relative in display if isinstance(display, list) else []:
        view = read_referenced_json(package_dir, str(relative)) or {}
        payload = view.get("payload")
        if view.get("kind") != "report_view" or not isinstance(payload, dict):
            continue
        plan = payload.get("tomorrow_plan")
        for section in (payload, plan):
            rows = section.get("projects") if isinstance(section, dict) else None
            if isinstance(rows, list):
                projects.extend(rows)
    missing = sorted({
        project for row in projects
        if isinstance(row, dict) and not normalize_project_android_version(row.get("project_version"))
        if (project := canonical_company_project(row.get("project")))
    })
    details = f"，请补齐 {'、'.join(missing)} 的项目 Android 版本（如 A16）" if missing else ""
    raise SystemExit(f"当前{label}使用旧格式，请按新版重新生成{details}。")
