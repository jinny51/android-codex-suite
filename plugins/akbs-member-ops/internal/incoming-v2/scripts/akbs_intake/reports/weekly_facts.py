from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

from akbs_member_ops.http_client import HttpClientFailure, request_json
from akbs_member_ops.knowledge_rules import find_company_project

from ..config import expanded_path, local_now, parse_bool, submission_api_base_url
from ..io_utils import read_json_file
from ..report_sessions import (
    clean_report_customer_name,
    normalize_report_customer_context,
    report_customer_context_for_project,
)
from .common import iter_local_manifests, replacement_run_id
from .document_work import (
    DOCUMENT_WORK_TYPE,
    clean_document_name,
    normalize_standalone_work_type,
    standalone_work_name,
    validate_weekly_documents,
    validate_weekly_standalone_work,
)
from .gms import GMS_CURRENT_FIELDS, normalize_gms_fields, validate_gms_fields
from .scope import (
    PROJECT_WORK_TYPES, normalize_project_android_version, product_variant, product_variant_fields,
    project_version, report_scope_key, report_scope_customer_context,
)
from .weekly_roles import (
    confirmed_baseline, expand_confirmed_work, is_confirmed_collaborator, lookup_row,
    explicit_issue_id, valid_requirement_date,
)
from .weekly_ledger import (
    BUSINESS_COUNT_KEYS,
    LEDGER_CHANGE_KEYS,
    WEEKLY_LEDGER_SCHEMA,
    is_missing_product_baseline,
    ledger_scope_label,
    matching_previous_scope,
    normalize_weekly_ledger,
    validate_v5_project_ledger,
    weekly_scope_identity,
)


WEEKLY_FACTS_SCHEMA = "akbs-weekly-work-facts-v6"
PREVIOUS_WEEKLY_FACTS_SCHEMA = "akbs-weekly-work-facts-v5"
LEGACY_WEEKLY_FACTS_SCHEMA = "akbs-weekly-work-facts-v4"
OLDEST_WEEKLY_FACTS_SCHEMA = "akbs-weekly-project-facts-v3"
WEEKLY_FACT_SOURCES_SCHEMA = "akbs-weekly-fact-sources-v4"
PREVIOUS_WEEKLY_FACT_SOURCES_SCHEMA = "akbs-weekly-fact-sources-v3"
LEGACY_WEEKLY_FACT_SOURCES_SCHEMA = "akbs-weekly-fact-sources-v2"
OLDEST_WEEKLY_FACT_SOURCES_SCHEMA = "akbs-weekly-fact-sources-v1"
COUNT_KEYS = ("demand", "migration", "bug", "bsp")
ALLOWED_PROJECT_ROLES = {"主责", "协作"}
ALLOWED_SOURCES = {"CR", "TL", "PM", "TE", "BSP"}
MISSING_VALUES = {"", "unknown", "需成员确认", "需成员补充", "待确认"}
EMPTY_ITEM_VALUES = {
    "无",
    "无。",
    "暂无",
    "暂无。",
    "无下周计划",
    "暂无下周计划",
    "暂无明确完成项",
    "无明确剩余项",
    "无超过 3 天无进展事项。",
    "无外部依赖事项。",
}
COUNT_PART_RE = re.compile(
    r"(需求|新增功能|功能添加|移植|Buglist|Bug|BSP)\s*(\d+)",
    re.IGNORECASE,
)
LEGACY_CUSTOM_RE = re.compile(r"(?:定制(?:需求)?)\s*(\d+)", re.IGNORECASE)
LEGACY_CUSTOM_KEYS = {"custom", "定制", "定制需求", "feature_add"}


@dataclass(frozen=True)
class WeeklyFactsResult:
    projects: list[dict[str, Any]]
    documents: list[dict[str, Any]]
    standalone_work: list[dict[str, Any]]
    evidence: dict[str, Any]


def clean_text(value: Any, fallback: str = "") -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text or fallback


def prefer_fact(value: Any, fallback: str) -> str:
    text = clean_text(value)
    return fallback if text in MISSING_VALUES else text


def clean_list(value: Any) -> list[str]:
    rows = value if isinstance(value, list) else [value] if value else []
    result: list[str] = []
    for row in rows:
        text = clean_text(row)
        if not text or text in EMPTY_ITEM_VALUES or text in result:
            continue
        result.append(text)
    return result


def attention_scope_key(row: dict[str, Any]) -> tuple[str, ...]:
    return report_scope_key(row)[1:]


def daily_scope_attention(daily_meta: dict[str, Any], row: dict[str, Any]) -> dict[str, list[str]]:
    scopes = daily_meta.get("attention_by_scope")
    if not isinstance(scopes, dict):
        return {"key_points": [], "dependencies": []}
    value = scopes.get(attention_scope_key(row))
    if not isinstance(value, dict):
        return {"key_points": [], "dependencies": []}
    return {
        "key_points": clean_list(value.get("key_points")),
        "dependencies": clean_list(value.get("dependencies")),
    }


def daily_scope_plan(daily_meta: dict[str, Any], row: dict[str, Any]) -> list[str]:
    scopes = daily_meta.get("plan_by_scope")
    return clean_list(scopes.get(attention_scope_key(row))) if isinstance(scopes, dict) else []


def append_attention_values(target: dict[str, Any], field: str, value: Any) -> None:
    rows = target.setdefault(field, [])
    if not isinstance(rows, list):
        rows = []
        target[field] = rows
    for item in clean_list(value):
        add_unique(rows, item)


def weekly_summary(value: Any, completed_items: list[str], remaining_items: list[str]) -> str:
    explicit = clean_text(value)
    if explicit and explicit not in MISSING_VALUES:
        return explicit
    items = completed_items or remaining_items
    if items:
        label = "本周完成" if completed_items else "本周持续推进"
        summary = "、".join(item.rstrip("。；，、; ") for item in items[:3])
        if not completed_items and summary.startswith(("完成", "已完成", "本周完成")):
            label = "待处理："
        elif summary.startswith("本周"):
            label = ""
        elif summary.startswith(("完成", "已完成", "持续推进")):
            label = "本周"
        return label + summary + ("等事项。" if len(items) > 3 else "。")
    return "本周无新增处理事项。"


def count_field_present(value: Any) -> bool:
    return isinstance(value, dict) or bool(clean_text(value))


def zero_counts() -> dict[str, int]:
    return {key: 0 for key in COUNT_KEYS}


def normalize_counts(value: Any) -> dict[str, int]:
    if isinstance(value, dict):
        result = zero_counts()
        aliases = {
            "demand": "demand",
            "requirement": "demand",
            "需求": "demand",
            "新增功能": "demand",
            "功能添加": "demand",
            "migration": "migration",
            "port": "migration",
            "移植": "migration",
            "feature_port": "migration",
            "bug": "bug",
            "Bug": "bug",
            "buglist": "bug",
            "Buglist": "bug",
            "bsp": "bsp",
            "BSP": "bsp",
        }
        for raw_key, raw_value in value.items():
            key = aliases.get(str(raw_key))
            if not key:
                continue
            try:
                result[key] = max(0, int(raw_value))
            except (TypeError, ValueError):
                continue
        return result
    text = clean_text(value)
    result = zero_counts()
    for label, raw_count in COUNT_PART_RE.findall(text):
        normalized_label = label.lower()
        if normalized_label in {"需求", "新增功能", "功能添加"}:
            key = "demand"
        elif normalized_label == "移植":
            key = "migration"
        elif normalized_label in {"bug", "buglist"}:
            key = "bug"
        else:
            key = "bsp"
        result[key] += int(raw_count)
    return result


def legacy_custom_count(value: Any) -> int:
    if isinstance(value, dict):
        total = 0
        for raw_key, raw_value in value.items():
            if str(raw_key) not in LEGACY_CUSTOM_KEYS:
                continue
            try:
                total += max(0, int(raw_value))
            except (TypeError, ValueError):
                continue
        return total
    return sum(int(raw_count) for raw_count in LEGACY_CUSTOM_RE.findall(clean_text(value)))


def count_total(counts: dict[str, int]) -> int:
    return sum(int(counts.get(key, 0) or 0) for key in COUNT_KEYS)


def scalar_count_present(value: Any) -> bool:
    return (isinstance(value, int) and not isinstance(value, bool)) or bool(clean_text(value))


def normalize_scalar_count(value: Any) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return max(0, value)
    match = re.fullmatch(r"(?:(?:共|本周完成|当前剩余)\s*)?(\d+)\s*项?", clean_text(value))
    return int(match.group(1)) if match else 0


def row_count(row: dict[str, Any], field: str) -> int:
    scalar_fields = {
        "requirement_structure_counts": "work_total",
        "completed_this_week_counts": "completed_this_week_total",
        "remaining_counts": "remaining_total",
    }
    if row.get("work_type") == "App":
        return int(row.get(scalar_fields[field], 0) or 0)
    return count_total(normalize_counts(row.get(field)))


def item_category(text: str, *, completed: bool = False) -> str:
    lowered = text.lower()
    if not completed and re.search(r"\bBSP\b", text, re.IGNORECASE):
        return "bsp"
    if any(token in lowered for token in ("bug", "问题", "缺陷", "报错", "失败", "异常", "修复")):
        return "bug"
    if any(token in lowered for token in ("移植", "复用", "port")):
        return "migration"
    return "demand"


def progress_completed(value: Any) -> bool:
    text = clean_text(value)
    if any(token in text for token in ("阻塞", "失败", "未完成", "待处理", "处理中", "进行中", "待验证", "验证中")):
        return False
    return bool(re.search(r"(?:^|[^0-9])100\s*%|已完成|已解决|验证完成|测试通过|构建通过|修复完成", text))


def item_key(value: str) -> str:
    text = re.sub(r"TV[DEAI][A-Za-z0-9]+", "", value, flags=re.IGNORECASE)
    return re.sub(r"[^A-Za-z0-9\u4e00-\u9fff]+", "", text).lower()


_ISSUE_WIDTH = str.maketrans("＃０１２３４５６７８９［］", "#0123456789[]")
_ISSUE_TOKEN = re.compile(
    r"[\[【](#[0-9]+|[A-Za-z][A-Za-z0-9]*-[0-9]+)[\]】]|#[0-9]+"
)


def _legacy_issue_id(text: str) -> str:
    """Only a single unambiguous issue number at either edge is an identity."""
    value = " ".join(text.split()).translate(_ISSUE_WIDTH).rstrip(" 。．.，,；;！!？?、…")
    matches = list(_ISSUE_TOKEN.finditer(value))
    if len(matches) != 1:
        return ""
    match = matches[0]
    if match.start() and match.end() != len(value):
        return ""
    if match[1]:
        return match[1].upper()
    other = value[:match.start()][-1:] or value[match.end():][:1]
    if other and not re.fullmatch(r"[\s:：、，,；;\u4e00-\u9fff]", other):
        return ""
    return match[0]


def same_item(left: str, right: str) -> bool:
    left_id, right_id = _legacy_issue_id(left), _legacy_issue_id(right)
    if left_id or right_id:
        return left_id == right_id
    # Don't use substring matching for ambiguous or multi-issue notes.
    if any(_ISSUE_TOKEN.search(value.translate(_ISSUE_WIDTH)) for value in (left, right)):
        return " ".join(left.split()) == " ".join(right.split())
    a = item_key(left)
    b = item_key(right)
    if not a or not b:
        return False
    return a == b or (min(len(a), len(b)) >= 8 and (a in b or b in a))


def add_unique(rows: list[str], value: str) -> None:
    if value and not any(same_item(value, existing) for existing in rows):
        rows.append(value)


def unwrap_report_view(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    if value.get("kind") == "report_view" and isinstance(value.get("payload"), dict):
        return dict(value["payload"])
    return dict(value)


def report_item_view(item: dict[str, Any]) -> dict[str, Any]:
    for key in ("standard_view", "report_view"):
        view = unwrap_report_view(item.get(key))
        if view:
            return view
    return {}


def _api_enabled(config: dict[str, str]) -> bool:
    return parse_bool(config.get("weekly_history_api_enabled", "true"))


def _api_timeout(config: dict[str, str]) -> float:
    try:
        return max(0.5, min(10.0, float(config.get("weekly_history_api_timeout_seconds", "3"))))
    except ValueError:
        return 3.0


def fetch_current_report_items(config: dict[str, str], package_kind: str, month: str) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode({"page": 1, "page_size": 100, "kind": package_kind, "month": month})
    url = f"{submission_api_base_url(config).rstrip('/')}/member/me/packages?{query}"
    request = urllib.request.Request(
        url,
        method="GET",
        headers={"Accept": "application/json", "X-AKBS-User": config["member_alias"]},
    )
    payload = request_json(request, timeout=_api_timeout(config))
    items = payload.get("items")
    if not isinstance(items, list):
        raise ValueError("AKBS member report history response missing items")
    return [item for item in items if isinstance(item, dict)]


def _manifest_report_view(package_dir: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    files = manifest.get("files") if isinstance(manifest.get("files"), dict) else {}
    display = files.get("display") if isinstance(files.get("display"), list) else []
    for rel in display:
        path = package_dir / str(rel)
        if path.is_file():
            return unwrap_report_view(read_json_file(path))
    return {}


def local_current_report_items(
    config: dict[str, str],
    package_kind: str,
    identities: set[str],
) -> list[dict[str, Any]]:
    candidates: list[tuple[Path, dict[str, Any], str]] = []
    for bucket, package_dir, manifest in iter_local_manifests(config):
        if bucket != "submitted" or manifest.get("member_alias") != config.get("member_alias"):
            continue
        if manifest.get("package_kind") != package_kind:
            continue
        identity = str(manifest.get("date") if package_kind == "daily_trace" else manifest.get("week_range") or "")
        if identity not in identities:
            continue
        candidates.append((package_dir, manifest, identity))
    superseded = {replacement_run_id(manifest) for _, manifest, _ in candidates if replacement_run_id(manifest)}
    rows: list[dict[str, Any]] = []
    for package_dir, manifest, identity in candidates:
        run_id = str(manifest.get("run_id") or package_dir.name)
        if run_id in superseded:
            continue
        view = _manifest_report_view(package_dir, manifest)
        if not view:
            continue
        rows.append(
            {
                "package_key": f"local:{identity}:{run_id}",
                "package_kind": package_kind,
                "report_date": identity if package_kind == "daily_trace" else "",
                "week_range": identity if package_kind == "weekly_trace" else "",
                "report_view": view,
            }
        )
    return rows


def _target_months(dates: Iterable[dt.date]) -> list[str]:
    return sorted({date.strftime("%Y-%m") for date in dates})


def _week_key(week_start: dt.date) -> str:
    return f"{week_start:%Y%m%d}-{week_start + dt.timedelta(days=6):%Y%m%d}"


def _ledger_history_weeks(period: str, start: dt.date) -> list[dt.date]:
    """Return the extra earlier weeks named by the member."""
    if not period:
        return []
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}", period):
            first = dt.date.fromisoformat(f"{period}-01")
            week = first - dt.timedelta(days=first.weekday())
            candidates = [week + dt.timedelta(weeks=offset) for offset in range(6)]
            if first >= start:
                raise ValueError("future month")
            weeks = [day for day in candidates if day <= first or day.month == first.month]
        elif re.fullmatch(r"[0-9]{8}-[0-9]{8}", period):
            week = dt.datetime.strptime(period[:8], "%Y%m%d").date()
            if week.weekday() != 0 or period != _week_key(week) or week >= start:
                raise ValueError("not an earlier complete week")
            weeks = [week]
        else:
            raise ValueError("invalid period")
    except (ValueError, OverflowError):
        raise SystemExit("--ledger-history-period 必须指定目标周之前的月份 YYYY-MM 或完整周 YYYYMMDD-YYYYMMDD") from None
    return [week for week in weeks if week < start - dt.timedelta(weeks=4)]


def _fetch_report_months(
    config: dict[str, str], kind: str, months: list[str],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    items: list[dict[str, Any]] = []
    failures: dict[str, str] = {}
    for month in months:
        try:
            items.extend(fetch_current_report_items(config, kind, month))
        except (HttpClientFailure, ValueError) as error:
            failures[month] = error.result.code if isinstance(error, HttpClientFailure) else "invalid_success_response"
    return items, failures


def _fetch_weekly_items(
    config: dict[str, str], weeks: list[dt.date],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    week_months = {
        _week_key(week): set(_target_months((week, week + dt.timedelta(days=6)))) for week in weeks
    }
    if not _api_enabled(config):
        return local_current_report_items(config, "weekly_trace", set(week_months)), {}
    months = sorted({month for bounds in week_months.values() for month in bounds})
    results, failures = _fetch_report_months(config, "weekly_trace", months)
    items: dict[tuple[str, str], dict[str, Any]] = {}
    for item in results:
        week = clean_text(item.get("week_range"))
        package = clean_text(item.get("package_key"))
        if week in week_months and package:
            items.setdefault((week, package), item)
    available = {week for week, _ in items}
    fallback = {week for week, bounds in week_months.items() if week not in available and bounds & failures.keys()}
    effective = list(items.values())
    if fallback:
        effective.extend(local_current_report_items(config, "weekly_trace", fallback))
    return effective, failures


def load_history(
    config: dict[str, str],
    start: dt.date,
    end: dt.date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    current_dates = {start + dt.timedelta(days=offset) for offset in range((end - start).days + 1)}
    current_date_keys = {date.isoformat() for date in current_dates}
    prior_weeks = [start - dt.timedelta(weeks=offset) for offset in range(1, 5)]
    previous_key = _week_key(prior_weeks[0])
    daily_errors: dict[str, str] = {}
    daily_months = _target_months(current_dates)
    source = "local_submitted"
    if _api_enabled(config):
        daily_items, daily_errors = _fetch_report_months(config, "daily_trace", daily_months)
        daily_items = [item for item in daily_items if clean_text(item.get("report_date")) in current_date_keys]
        if daily_errors:
            daily_items.extend(local_current_report_items(
                config, "daily_trace", {day for day in current_date_keys if day[:7] in daily_errors},
            ))
        source = "akbs_api"
    else:
        daily_items = local_current_report_items(config, "daily_trace", current_date_keys)
    weekly_items, weekly_errors = _fetch_weekly_items(config, prior_weeks)
    weekly_months = {
        month for week in prior_weeks for month in _target_months((week, week + dt.timedelta(days=6)))
    }
    if set(daily_errors) == set(daily_months) and weekly_errors.keys() == weekly_months:
        source = "local_submitted"
    provenance = {
        "source": source,
        "api_errors": sorted(set(daily_errors.values()) | set(weekly_errors.values())),
        "daily_package_keys": sorted({clean_text(item.get("package_key")) for item in daily_items if item.get("package_key")}),
        "previous_weekly_package_keys": sorted({
            clean_text(item["package_key"]) for item in weekly_items
            if item.get("package_key") and item.get("week_range") == previous_key
        }),
        "previous_week_range": previous_key,
    }
    return daily_items, weekly_items, provenance


def _weekly_project_row(value: dict[str, Any]) -> dict[str, Any]:
    project = find_company_project(clean_text(value.get("project"))) or clean_text(value.get("project"), "需成员补充项目名")
    customer = clean_text(value.get("customer") or value.get("customer_name"), "需成员补充客户名")
    downstream_customer = clean_text(
        value.get("downstream_customer")
        or value.get("customer_of_customer")
        or value.get("end_customer")
        or value.get("客户的客户")
    )
    raw_structure = value.get("requirement_structure_counts", value.get("requirement_structure"))
    raw_completed = value.get("completed_this_week_counts", value.get("completed_this_week"))
    raw_remaining = value.get("remaining_counts", value.get("remaining"))
    work_type = clean_text(value.get("work_type") or value.get("type"), "需成员确认")
    ledger = normalize_weekly_ledger(value.get("ledger"), work_type)
    requirement_default = "" if is_confirmed_collaborator(value) else "需成员确认"
    raw_work_total = value.get("work_total")
    completed_items = clean_list(value.get("completed_items"))
    remaining_items = clean_list(value.get("remaining_items"))
    row = {
        "project": project,
        "project_version": normalize_project_android_version(project_version(value)) or project_version(value),
        **product_variant_fields(value),
        "customer": customer,
        "customer_name": customer,
        "downstream_customer": downstream_customer,
        "work_type": work_type,
        "app_name": clean_text(value.get("app_name")),
        "current_stage": clean_text(value.get("current_stage")),
        "project_role": clean_text(value.get("project_role"), "需成员确认"),
        "week_summary": weekly_summary(value.get("week_summary"), completed_items, remaining_items),
        "requirement_date": clean_text(value.get("requirement_date") or value.get("received_date"), requirement_default),
        "requirement_source": clean_text(value.get("requirement_source") or value.get("source"), requirement_default),
        "requirement_structure_present": count_field_present(raw_structure),
        "requirement_structure_counts": normalize_counts(raw_structure),
        "work_total_present": scalar_count_present(raw_work_total),
        "work_total": normalize_scalar_count(raw_work_total),
        "completed_this_week_counts": normalize_counts(raw_completed),
        "remaining_counts": normalize_counts(raw_remaining),
        "completed_this_week_total": normalize_scalar_count(raw_completed),
        "remaining_total": normalize_scalar_count(raw_remaining),
        "ledger_present": isinstance(value.get("ledger"), dict),
        **({"weekly_tracking": value["weekly_tracking"]} if "weekly_tracking" in value else {}),
        "ledger": ledger,
        "bsp_pending_counts": ledger["bsp_pending"],
        "legacy_custom_counts": {
            "requirement_structure": legacy_custom_count(raw_structure),
            "completed_this_week": legacy_custom_count(raw_completed),
            "remaining": legacy_custom_count(raw_remaining),
        },
        "completed_items": completed_items,
        "remaining_items": remaining_items,
        "key_points": clean_list(value.get("key_points")) or ["无"],
        "risks": clean_list(value.get("risks")) or ["无超过 3 天无进展事项。"],
        "dependencies": clean_list(value.get("dependencies")) or ["无外部依赖事项。"],
        "next_week_plan": clean_list(value.get("next_week_plan")),
    }
    row.update(normalize_gms_fields(value))
    if work_type == "Patch":
        row["work_total_present"] = row["requirement_structure_present"]
        row["work_total"] = count_total(row["requirement_structure_counts"])
        row["completed_this_week_total"] = count_total(row["completed_this_week_counts"])
        row["remaining_total"] = count_total(row["remaining_counts"])
    elif work_type == "App":
        row["bsp_pending_counts"] = 0
    elif work_type in {"GMS", "Doc", "Other"}:
        row.update(
            {
                "requirement_structure_present": False,
                "requirement_structure_counts": zero_counts(),
                "work_total_present": False,
                "work_total": 0,
                "completed_this_week_counts": zero_counts(),
                "remaining_counts": zero_counts(),
                "completed_this_week_total": 0,
                "remaining_total": 0,
                "ledger_present": False,
                "ledger": {},
                "bsp_pending_counts": zero_counts(),
            }
        )
    return row


def _weekly_document_row(value: dict[str, Any]) -> dict[str, Any]:
    completed_items = clean_list(value.get("completed_items"))
    remaining_items = clean_list(value.get("remaining_items"))
    completed = normalize_scalar_count(value.get("completed_this_week"))
    remaining = normalize_scalar_count(value.get("remaining"))
    work_type = normalize_standalone_work_type(value.get("work_type")) or DOCUMENT_WORK_TYPE
    row = {
        "work_type": work_type,
        "week_summary": weekly_summary(value.get("week_summary"), completed_items, remaining_items),
        "completed_this_week": completed,
        "remaining": remaining,
        "completed_items": completed_items,
        "remaining_items": remaining_items,
        "key_points": clean_list(value.get("key_points")) or ["无"],
        "risks": clean_list(value.get("risks")) or ["无超过 3 天无进展事项。"],
        "dependencies": clean_list(value.get("dependencies")) or ["无外部依赖事项。"],
        "next_week_plan": clean_list(value.get("next_week_plan")),
    }
    if work_type == DOCUMENT_WORK_TYPE:
        row["document_name"] = clean_document_name(value.get("document_name") or value.get("work_name"))
    else:
        row["work_name"] = standalone_work_name({**value, "work_type": work_type})
    platform = clean_text(value.get("platform")).upper()
    if platform:
        row["platform"] = platform
    return row


def project_customer_identity_conflicts(
    projects: list[dict[str, Any]],
    expected_project_customers: dict[str, Any],
) -> list[dict[str, str]]:
    conflicts: list[dict[str, str]] = []
    for row in projects:
        project = find_company_project(clean_text(row.get("project")))
        raw_context = report_scope_customer_context(row, expected_project_customers, projects)
        context = normalize_report_customer_context(
            raw_context
        )
        if not project or not context:
            continue
        actual_customer = clean_text(row.get("customer") or row.get("customer_name"))
        actual_downstream = clean_text(row.get("downstream_customer"))
        expected_customer = clean_text(context.get("customer_name"))
        expected_downstream = clean_text(context.get("downstream_customer"))
        direct_conflict = actual_customer != expected_customer
        downstream_is_explicit = (
            report_scope_key(row) in expected_project_customers
            or isinstance(raw_context, dict) and "downstream_customer" in raw_context
        )
        downstream_conflict = (downstream_is_explicit or bool(expected_downstream)) and actual_downstream != expected_downstream
        if direct_conflict or downstream_conflict:
            conflicts.append(
                {
                    "project": project,
                    "project_version": project_version(row),
                    **product_variant_fields(row),
                    "actual_customer": actual_customer,
                    "actual_downstream_customer": actual_downstream,
                    "expected_customer": expected_customer,
                    "expected_downstream_customer": expected_downstream,
                }
            )
    return conflicts


def load_explicit_facts(
    path: Path,
    week_key: str,
    *,
    expected_project_customers: dict[str, Any] | None = None,
    include_documents: bool = False,
    include_all_scopes: bool = False,
    previous_projects: dict[str, list[dict[str, Any]]] | None = None,
    extra_previous_projects: Callable[[], dict[str, list[dict[str, Any]]]] | None = None,
) -> (
    list[dict[str, Any]]
    | tuple[list[dict[str, Any]], list[dict[str, Any]]]
    | tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]
):
    payload = read_json_file(path)
    if payload.get("schema") == "akbs-weekly-project-facts-v1":
        raise SystemExit(
            "weekly facts v1 的定制分类不能自动拆成需求和移植；请由成员确认后改用 "
            f"{WEEKLY_FACTS_SCHEMA}"
        )
    if payload.get("schema") == "akbs-weekly-project-facts-v2":
        raise SystemExit(
            "weekly facts v2 缺少 Patch/App 类型；请由成员确认类型后改用 "
            f"{WEEKLY_FACTS_SCHEMA}"
        )
    schema = payload.get("schema")
    if schema not in {
        WEEKLY_FACTS_SCHEMA,
        PREVIOUS_WEEKLY_FACTS_SCHEMA,
        LEGACY_WEEKLY_FACTS_SCHEMA,
        OLDEST_WEEKLY_FACTS_SCHEMA,
    }:
        raise SystemExit(f"weekly facts schema 必须是 {WEEKLY_FACTS_SCHEMA}")
    if clean_text(payload.get("week_range")) != week_key:
        raise SystemExit(f"weekly facts week_range 必须等于 {week_key}")
    projects = payload.get("projects")
    documents = payload.get("documents", [])
    standalone_work = payload.get("standalone_work", [])
    if not isinstance(projects, list):
        raise SystemExit("weekly facts projects 必须是数组")
    if not isinstance(documents, list):
        raise SystemExit("weekly facts documents 必须是数组")
    if not isinstance(standalone_work, list):
        raise SystemExit("weekly facts standalone_work 必须是数组")
    if schema == OLDEST_WEEKLY_FACTS_SCHEMA and (documents or standalone_work):
        raise SystemExit(f"非项目工作必须改用 {WEEKLY_FACTS_SCHEMA}")
    if not projects and not documents and not standalone_work:
        raise SystemExit("weekly facts projects、documents 和 standalone_work 至少提供一项")
    normalized: list[dict[str, Any]] = []
    errors: list[str] = []
    seen_scopes: dict[tuple[str, ...], int] = {}
    claimed_previous_scopes: set[tuple[str, ...]] = set()
    # Both matching passes must see the same complete set of claims, even
    # when a new product appears before the continuation in the input.
    lookups = []
    for item in projects:
        try:
            lookups.append(lookup_row(item) if isinstance(item, dict) else item)
        except ValueError as error:
            raise SystemExit(f"weekly facts 校验失败: {ledger_scope_label(item)} {error}") from error
    for index, item in enumerate(projects):
        if not isinstance(item, dict):
            errors.append(f"projects[{index}] 必须是对象")
            continue
        confirmed = "confirmed_work" in item
        if "weekly_tracking" in item:
            errors.append(f"projects[{index}].weekly_tracking 由系统生成")
            continue
        if confirmed:
            if schema != WEEKLY_FACTS_SCHEMA:
                errors.append(f"projects[{index}].confirmed_work 仅用于 {WEEKLY_FACTS_SCHEMA}")
                continue
            history = previous_projects or {}
            project = weekly_scope_identity(item)[0]
            lookup = lookups[index]
            previous, ambiguous = matching_previous_scope(lookup, history, lookups, confirmed_legacy=True)
            if previous is None and extra_previous_projects:
                older = extra_previous_projects()
                combined = {project: [*history.get(project, []), *older.get(project, [])]}
                previous, ambiguous = matching_previous_scope(lookup, combined, lookups, confirmed_legacy=True)
            if ambiguous:
                errors.append(f"{ledger_scope_label(item)} 请确认原周报、产品和版本，无法唯一续报")
                continue
            if previous and not item.get("project_role"):
                item = {**item, "project_role": previous["project_role"]}
            try:
                confirmed_previous = confirmed_baseline(item, previous)
                item = expand_confirmed_work(item, confirmed_previous)
            except ValueError as error:
                errors.append(f"{ledger_scope_label(item)} {error}")
                continue
        raw_project = clean_text(item.get("project"))
        project = find_company_project(raw_project) or f"projects[{index}]"
        if project.startswith("projects["):
            errors.append(f"{project}.project 必须是公司项目名")
        elif raw_project.upper() != project.upper():
            errors.append(
                f"{project}.project 只能填写规范项目编号 {project}；其他内容请写入事项字段"
            )
        if not isinstance(item.get("product_variant", ""), str):
            errors.append(f"projects[{index}].product_variant 如提供则必须是字符串")
        if not normalize_project_android_version(project_version(item)):
            errors.append(f"projects[{index}].project_version 必须填写项目 Android 版本（如 A16）")
        optional_collaborator_metadata = is_confirmed_collaborator(item)
        required_fields = ("customer", "work_type", "project_role")
        if not optional_collaborator_metadata:
            required_fields += ("requirement_date", "requirement_source")
        for field in required_fields:
            if clean_text(item.get(field)) in MISSING_VALUES:
                errors.append(f"{project}.{field} 必须提供")
        customer = clean_text(item.get("customer"))
        if customer not in MISSING_VALUES and not clean_report_customer_name(customer):
            errors.append(
                f"{project}.customer 必须是有效的直接客户名称"
            )
        downstream_value = (
            item.get("downstream_customer")
            or item.get("customer_of_customer")
            or item.get("end_customer")
            or item.get("客户的客户")
        )
        if downstream_value is not None and clean_text(downstream_value) in MISSING_VALUES:
            errors.append(f"{project}.downstream_customer 如提供则必须是有效的客户名称")
        downstream_customer = clean_text(downstream_value)
        if downstream_customer and downstream_customer not in MISSING_VALUES and not clean_report_customer_name(downstream_customer):
            errors.append(
                f"{project}.downstream_customer 必须是有效的客户的客户名称"
            )
        work_type = clean_text(item.get("work_type"))
        app_name = clean_text(item.get("app_name"))
        if work_type not in PROJECT_WORK_TYPES:
            errors.append(f"{project}.work_type 只能是 Patch、App、GMS、Doc 或 Other")
        if work_type == "App" and not app_name:
            errors.append(f"{project}.app_name 类型为 App 时必须提供")
        if work_type != "App" and app_name:
            errors.append(f"{project}.app_name 仅类型为 App 时允许提供")
        if work_type == "GMS":
            if schema == WEEKLY_FACTS_SCHEMA:
                errors.extend(validate_gms_fields(item, prefix=project))
            elif not clean_text(item.get("current_stage")) and not clean_text(item.get("gms_cycle_status")):
                errors.append(f"{project}.current_stage 历史 GMS 行必须提供")
        if item.get("display_name") or item.get("model"):
            errors.append(f"{project}.display_name/model 不属于项目身份；请使用项目名、版本号和客户链")
        if not project.startswith("projects["):
            scope = report_scope_key(item)
            previous_scope_index = seen_scopes.get(scope)
            if previous_scope_index is not None:
                label = f"App {app_name}" if work_type == "App" else work_type
                errors.append(
                    f"{project} {label} 在 projects[{previous_scope_index}] 和 projects[{index}] 重复；"
                    "同一统计对象只能有一行"
                )
            else:
                seen_scopes[scope] = index
        if ("requirement_date" in item or not optional_collaborator_metadata) and not valid_requirement_date(
            clean_text(item.get("requirement_date"))
        ):
            errors.append(f"{project}.requirement_date 必须是 YYYY-MM-DD")
        if item.get("project_role") not in ALLOWED_PROJECT_ROLES:
            errors.append(f"{project}.project_role 只能是主责或协作")
        if ("requirement_source" in item or not optional_collaborator_metadata) and item.get(
            "requirement_source"
        ) not in ALLOWED_SOURCES:
            errors.append(f"{project}.requirement_source 只能是 CR、TL、PM、TE 或 BSP")
        if "下周继续" in clean_text(item.get("week_summary")):
            errors.append(f"{project}.week_summary 不得用下周计划代替本周进展")
        completed_total = 0
        remaining_total = 0
        if work_type in {"GMS", "Doc", "Other"}:
            if any(item.get(field) not in (None, "", {}, 0) for field in ("requirement_structure", "work_total", "ledger")):
                errors.append(f"{project} {work_type} 不得填写 Patch/App 总账字段")
        elif work_type == "App":
            if item.get("requirement_structure") is not None:
                errors.append(f"{project}.requirement_structure 类型为 App 时不得提供")
            raw_app_counts = {
                "work_total": item.get("work_total"),
                "completed_this_week": item.get("completed_this_week"),
                "remaining": item.get("remaining"),
            }
            if item.get("project_role") == "主责" and raw_app_counts["work_total"] is None:
                errors.append(f"{project}.work_total App 主责必须提供")
            if item.get("project_role") == "协作" and raw_app_counts["work_total"] is None:
                raw_app_counts.pop("work_total")
            scalar_counts: dict[str, int] = {}
            for field, raw in raw_app_counts.items():
                if not isinstance(raw, int) or isinstance(raw, bool) or raw < 0:
                    errors.append(f"{project}.{field} App 计数必须是非负整数")
                    continue
                scalar_counts[field] = raw
            completed_total = scalar_counts.get("completed_this_week", 0)
            remaining_total = scalar_counts.get("remaining", 0)
            if "work_total" in scalar_counts and completed_total + remaining_total > scalar_counts["work_total"]:
                errors.append(f"{project} App 本周完成加当前剩余不能超过 App 总量")
        else:
            raw_count_fields = {
                "requirement_structure": item.get("requirement_structure"),
                "completed_this_week": item.get("completed_this_week"),
                "remaining": item.get("remaining"),
            }
            if item.get("project_role") == "主责" and not isinstance(raw_count_fields["requirement_structure"], dict):
                errors.append(f"{project}.requirement_structure 主责必须提供（Patch）")
            if item.get("project_role") == "协作" and raw_count_fields["requirement_structure"] is not None and not isinstance(raw_count_fields["requirement_structure"], dict):
                errors.append(f"{project}.requirement_structure 如提供则必须是对象")
            count_fields: dict[str, dict[str, int]] = {}
            for field, raw in raw_count_fields.items():
                if field == "requirement_structure" and item.get("project_role") == "协作" and raw is None:
                    continue
                if field != "requirement_structure" and not isinstance(raw, dict):
                    errors.append(f"{project}.{field} Patch 必须提供分类对象")
                    raw = {}
                counts = normalize_counts(raw)
                count_fields[field] = counts
                if not isinstance(raw, dict):
                    continue
                unknown_keys = sorted(str(key) for key in raw if str(key) not in COUNT_KEYS)
                if unknown_keys:
                    errors.append(
                        f"{project}.{field} 含非法分类 {','.join(unknown_keys)}；定制不能自动拆分，"
                        "只允许 demand/migration/bug/bsp"
                    )
                invalid_counts = any(
                    key in raw
                    and (not isinstance(raw.get(key), int) or isinstance(raw.get(key), bool) or int(raw.get(key)) < 0)
                    for key in COUNT_KEYS
                )
                if invalid_counts:
                    errors.append(f"{project}.{field} 计数必须是非负整数")
                if count_total(counts) > 0 and not any(counts[key] > 0 for key in BUSINESS_COUNT_KEYS):
                    errors.append(f"{project}.{field} 至少要有一项需求、移植或 Bug，不能只填 BSP")
            completed = count_fields.get("completed_this_week", zero_counts())
            remaining = count_fields.get("remaining", zero_counts())
            total = count_fields.get("requirement_structure")
            completed_total = count_total(completed)
            remaining_total = count_total(remaining)
            if completed["bsp"]:
                errors.append(f"{project}.completed_this_week.bsp 必须为 0；Android 团队完成项只能归入需求、移植或 Bug")
            if total is not None:
                for key in COUNT_KEYS:
                    if completed[key] + remaining[key] > total[key]:
                        errors.append(f"{project}.{key} 本周完成加当前剩余不能超过项目总量")
        completed_items = clean_list(item.get("completed_items"))
        remaining_items = clean_list(item.get("remaining_items"))
        if completed_total > 0 and not completed_items:
            errors.append(f"{project}.completed_items 本周完成大于 0 时必须提供")
        if remaining_total > 0 and not remaining_items:
            errors.append(f"{project}.remaining_items 当前剩余大于 0 时必须提供")
        if remaining_total > 0 and not clean_list(item.get("next_week_plan")):
            errors.append(f"{project}.next_week_plan 还有剩余事项，请核对已有安排或补充下一步")
        normalized_row = _weekly_project_row(item)
        if confirmed and not completed_items and remaining_items and clean_text(item.get("week_summary")) in MISSING_VALUES:
            # The lead confirms project-wide backlog even when the member
            # did not work on every remaining item this week.
            normalized_row["week_summary"] = f"仍有 {len(remaining_items)} 项待处理。"
        history = previous_projects or {}
        confirmed_legacy = schema == WEEKLY_FACTS_SCHEMA
        previous, previous_ambiguous = matching_previous_scope(
            normalized_row, history, lookups, confirmed_legacy=confirmed_legacy,
        )
        if work_type in {"Patch", "App"} and previous is None and extra_previous_projects:
            reference = normalized_row["ledger"]["baseline_week_range"]
            should_search = not previous_ambiguous or (
                confirmed_legacy and reference
                and reference not in {clean_text(row.get("_week_range")) for row in history.get(project, [])}
            )
            if should_search:
                extra = extra_previous_projects()
                combined = {project: [*history.get(project, []), *extra.get(project, [])]}
                previous, previous_ambiguous = matching_previous_scope(
                    normalized_row, combined, lookups, confirmed_legacy=confirmed_legacy,
                )
        if previous is not None and work_type in {"Patch", "App"}:
            previous_scope = weekly_scope_identity(previous)
            previous_source = (*previous_scope, previous["_week_range"], previous["_package_key"])
            if previous_scope[-1] and not weekly_scope_identity(normalized_row)[-1]:
                errors.append(f"projects[{index}].downstream_customer 不得清空已确认的客户的客户")
            if previous_source in claimed_previous_scopes:
                errors.append(f"projects[{index}].ledger 多个当前范围不能使用同一份历史台账")
            claimed_previous_scopes.add(previous_source)
        if schema == WEEKLY_FACTS_SCHEMA and work_type in {"Patch", "App"}:
            validate_v5_project_ledger(
                item,
                normalized_row,
                confirmed_previous if confirmed else previous,
                previous_ambiguous=previous_ambiguous,
                errors=errors,
            )
        elif work_type in {"Patch", "App"} and (previous is not None or previous_ambiguous):
            errors.append(
                f"{project}.ledger 已有历史台账的项目必须使用 {WEEKLY_FACTS_SCHEMA}；"
                "旧显式事实不得绕过历史基线"
            )
        normalized.append(normalized_row)
    # A manually edited new-format report must not turn a missing label
    # into a second set of counts. Keep the member's choices explicit here.
    named_scopes = {
        report_scope_key({**row, "product_variant": ""})
        for row in normalized if row.get("weekly_tracking") and product_variant(row)
    }
    for row in normalized:
        if not product_variant(row) and report_scope_key(row) in named_scopes:
            errors.append(f"{ledger_scope_label(row)} 请将未填产品的事项并入对应产品，或确认不同的产品名称")
    for conflict in project_customer_identity_conflicts(normalized, expected_project_customers or {}):
        errors.append(
            f"{conflict['project']}.customer 客户链与当前会话已确认的项目身份不一致；"
            "请保持项目、直接客户和客户的客户各自独立"
        )
    if errors:
        raise SystemExit("weekly facts 校验失败: " + "；".join(errors))
    document_errors = validate_weekly_documents(documents)
    if document_errors:
        raise SystemExit("weekly facts 校验失败: " + "；".join(document_errors))
    normalized_documents = [
        _weekly_document_row(item)
        for item in documents
        if isinstance(item, dict)
    ]
    if len(normalized_documents) != len(documents):
        raise SystemExit("weekly facts 校验失败: documents 中每一项都必须是对象")
    standalone_errors = validate_weekly_standalone_work(standalone_work)
    if standalone_errors:
        raise SystemExit("weekly facts 校验失败: " + "；".join(standalone_errors))
    normalized_standalone_work = [
        _weekly_document_row(item)
        for item in standalone_work
        if isinstance(item, dict)
    ]
    if len(normalized_standalone_work) != len(standalone_work):
        raise SystemExit("weekly facts 校验失败: standalone_work 中每一项都必须是对象")
    if include_all_scopes:
        return normalized, normalized_documents, normalized_standalone_work
    return (normalized, normalized_documents) if include_documents else normalized


def _resolve_daily_products(items: list[dict], previous: dict, missing: list[str]) -> list[dict]:
    """Resolve optional product names before collecting progress, attention and plans.

    Only actual work supplies a name. Never change input views or claim an
    unnamed historical ledger on the basis of a daily product label.
    """
    names: dict[tuple[str, ...], dict[str, str]] = {}

    def scope(row: dict) -> tuple[str, ...]:
        return report_scope_key({**row, "product_variant": ""})

    def remember(row: dict) -> None:
        if isinstance(row, dict) and row.get("work_type") in {"Patch", "App"}:
            if name := product_variant(row):
                names.setdefault(scope(row), {}).setdefault(name.casefold(), name)

    views = [report_item_view(item) for item in items]
    for view in views:
        if isinstance(view.get("projects"), list):
            for row in view["projects"]:
                remember(row)
    for project, rows in previous.items():
        for row in rows:
            remember({**row, "project": project})

    def resolved(row: dict, *, planned: bool = False) -> dict:
        if not isinstance(row, dict) or product_variant(row) or row.get("work_type") not in {"Patch", "App"}:
            return row
        choices = names.get(scope(row), {})
        if len(choices) == 1:
            return dict(row, product_variant=next(iter(choices.values())))
        if choices and not planned:
            message = f"{ledger_scope_label(row)} 请确认未填产品的日报属于哪个产品（{'、'.join(choices.values())}）"
            if message not in missing:
                missing.append(message)
        return row

    result = []
    for item, view in zip(items, views):
        if isinstance(view.get("projects"), list):
            view["projects"] = [resolved(row) for row in view["projects"]]
        plan = view.get("tomorrow_plan")
        if isinstance(plan, dict) and isinstance(plan.get("projects"), list):
            view["tomorrow_plan"] = {**plan, "projects": [resolved(row, planned=True) for row in plan["projects"]]}
        result.append({**item, "standard_view": view})
    return result


def _daily_project_records(
    items: list[dict[str, Any]], *, role_drafts: bool = False,
) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, str]]]]:
    metadata: dict[str, dict[str, Any]] = {}
    records: dict[str, dict[tuple[str, ...], dict[str, str]]] = {}
    for item in sorted(items, key=lambda row: (clean_text(row.get("report_date")), clean_text(row.get("package_key")))):
        report_date = clean_text(item.get("report_date"))
        view = report_item_view(item)
        projects = view.get("projects") if isinstance(view.get("projects"), list) else []
        for raw_project in projects:
            if not isinstance(raw_project, dict):
                continue
            project = find_company_project(clean_text(raw_project.get("project")))
            if not project:
                continue
            project_meta = metadata.setdefault(project, {})
            work_type = clean_text(raw_project.get("work_type"))
            app_name = clean_text(raw_project.get("app_name"))
            gms_fields = normalize_gms_fields(raw_project)
            downstream_customer = clean_text(
                raw_project.get("downstream_customer")
                or raw_project.get("customer_of_customer")
                or raw_project.get("end_customer")
            )
            scope = attention_scope_key({**raw_project, **gms_fields, "downstream_customer": downstream_customer})
            identity_by_scope = project_meta.setdefault("identity_by_scope", {})
            identity_by_scope[scope] = {
                "customer": clean_text(raw_project.get("customer") or raw_project.get("customer_name")),
                "project_version": project_version(raw_project),
                "downstream_customer": downstream_customer,
            }
            if len(identity_by_scope) == 1:
                project_meta.update(identity_by_scope[scope])
            else:
                project_meta.pop("customer", None)
                project_meta.pop("project_version", None)
                project_meta.pop("downstream_customer", None)
            focuses = clean_list(raw_project.get("tomorrow_focus"))
            if focuses:
                project_meta.setdefault("plan_by_scope", {})[scope] = focuses
            work_items = raw_project.get("work_items") if isinstance(raw_project.get("work_items"), list) else []
            attention_by_scope = project_meta.setdefault("attention_by_scope", {})
            scope_attention = attention_by_scope.setdefault(
                scope,
                {"key_points": [], "dependencies": []},
            )
            append_attention_values(scope_attention, "key_points", raw_project.get("key_points"))
            append_attention_values(scope_attention, "dependencies", raw_project.get("dependencies"))
            for work_item in work_items:
                if not isinstance(work_item, dict):
                    continue
                name = clean_text(work_item.get("name"))
                did = clean_list(work_item.get("did"))
                text = name or (did[0] if did else "")
                if not text:
                    continue
                result = " ".join(
                    value
                    for value in (
                        clean_text(work_item.get("status")),
                        clean_text(work_item.get("result") or raw_project.get("current_result")),
                    )
                    if value
                )
                # Records are oldest first. Title changes must not leave an
                # earlier status alive alongside the latest one, or vice versa.
                if role_drafts and work_type in {"Patch", "App"}:
                    issue = explicit_issue_id(text)
                    if issue:
                        record_key = (*scope, "issue", issue)
                    elif _ISSUE_TOKEN.search(text.translate(_ISSUE_WIDTH)):
                        record_key = (*scope, "literal", text)
                    else:
                        record_key = (*scope, "title", item_key(text) or text)
                else:
                    record_key = (*scope, item_key(text) or text)
                record = {
                    "date": report_date,
                    "text": text,
                    "progress": result,
                    "work_type": work_type,
                    "app_name": app_name,
                    "customer": str(raw_project.get("customer") or raw_project.get("customer_name") or "").strip(),
                    "project_version": project_version(raw_project),
                    **product_variant_fields(raw_project),
                    "downstream_customer": downstream_customer,
                }
                record.update(gms_fields)
                records.setdefault(project, {})[record_key] = record
        tomorrow_plan = view.get("tomorrow_plan") if isinstance(view.get("tomorrow_plan"), dict) else {}
        planned_projects = (
            tomorrow_plan.get("projects")
            if isinstance(tomorrow_plan.get("projects"), list)
            else []
        )
        for raw_plan in planned_projects:
            if not isinstance(raw_plan, dict):
                continue
            project = find_company_project(clean_text(raw_plan.get("project")))
            if not project:
                continue
            project_meta = metadata.setdefault(project, {})
            scope = attention_scope_key(raw_plan)
            planned_identities = project_meta.setdefault("planned_identity_by_scope", {})
            planned_identities[scope] = {
                "customer": clean_text(raw_plan.get("customer") or raw_plan.get("customer_name")),
                "project_version": project_version(raw_plan),
                "downstream_customer": clean_text(raw_plan.get("downstream_customer")),
            }
            plans = clean_list(raw_plan.get("plan_items"))
            if plans:
                project_meta.setdefault("plan_by_scope", {})[scope] = plans
    return metadata, {project: list(project_records.values()) for project, project_records in records.items()}


def _daily_non_project_records(
    items: list[dict[str, Any]],
    *,
    collection: str,
    name_field: str,
) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, str]]]]:
    metadata: dict[str, dict[str, Any]] = {}
    records: dict[str, dict[str, dict[str, str]]] = {}
    for item in sorted(items, key=lambda row: (clean_text(row.get("report_date")), clean_text(row.get("package_key")))):
        report_date = clean_text(item.get("report_date"))
        view = report_item_view(item)
        rows = view.get(collection) if isinstance(view.get(collection), list) else []
        for raw_document in rows:
            if not isinstance(raw_document, dict):
                continue
            name = (
                clean_document_name(raw_document.get(name_field))
                if name_field == "document_name"
                else clean_text(raw_document.get(name_field))
            )
            if not name:
                continue
            focuses = clean_list(raw_document.get("tomorrow_focus"))
            if focuses:
                metadata.setdefault(name, {})["latest_focus"] = focuses
            row_meta = metadata.setdefault(name, {})
            append_attention_values(row_meta, "key_points", raw_document.get("key_points"))
            append_attention_values(row_meta, "dependencies", raw_document.get("dependencies"))
            work_items = raw_document.get("work_items") if isinstance(raw_document.get("work_items"), list) else []
            for work_item in work_items:
                if not isinstance(work_item, dict):
                    continue
                item_name = clean_text(work_item.get("name"))
                did = clean_list(work_item.get("did"))
                text = item_name or (did[0] if did else "")
                if not text:
                    continue
                result = " ".join(
                    value
                    for value in (
                        clean_text(work_item.get("status")),
                        clean_text(work_item.get("result") or raw_document.get("current_result")),
                    )
                    if value
                )
                key = item_key(text) or text
                records.setdefault(name, {})[key] = {
                    "date": report_date,
                    "text": text,
                    "progress": result,
                }
        tomorrow_plan = view.get("tomorrow_plan") if isinstance(view.get("tomorrow_plan"), dict) else {}
        planned_rows = (
            tomorrow_plan.get(collection)
            if isinstance(tomorrow_plan.get(collection), list)
            else []
        )
        for raw_plan in planned_rows:
            if not isinstance(raw_plan, dict):
                continue
            name = (
                clean_document_name(raw_plan.get(name_field))
                if name_field == "document_name"
                else clean_text(raw_plan.get(name_field))
            )
            plans = clean_list(raw_plan.get("plan_items"))
            if name and plans:
                metadata.setdefault(name, {})["latest_plan"] = plans
    return metadata, {name: list(document_records.values()) for name, document_records in records.items()}


def _daily_document_records(
    items: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, str]]]]:
    return _daily_non_project_records(items, collection="documents", name_field="document_name")


def _daily_standalone_records(
    items: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, str]]]]:
    return _daily_non_project_records(items, collection="standalone_work", name_field="work_name")


def _previous_week_projects(items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        view = report_item_view(item)
        projects = view.get("projects") if isinstance(view.get("projects"), list) else []
        for raw_project in projects:
            if not isinstance(raw_project, dict):
                continue
            row = _weekly_project_row(raw_project)
            # A legacy scalar may lack a Bug/requirement split. Preserve
            # the follow-up for review without inventing a classification.
            if row["work_type"] == "Patch" and normalize_scalar_count(raw_project.get("remaining")):
                row["_legacy_remaining"] = True
            project = find_company_project(row["project"])
            if project:
                row["project"] = project
                row["_package_key"] = clean_text(item.get("package_key"))
                row["_week_range"] = clean_text(item.get("week_range"))
                result.setdefault(project, []).append(row)
    return result


def _rolling_ledger_row(prior: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    return {
        **prior,
        "project_version": project_version(current),
        **product_variant_fields(current),
        "downstream_customer": current["downstream_customer"] or prior["downstream_customer"],
        "risks": [],
        "dependencies": [],
        "next_week_plan": [],
    }


def _previous_week_documents(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for item in items:
        view = report_item_view(item)
        documents = view.get("documents") if isinstance(view.get("documents"), list) else []
        for raw_document in documents:
            if not isinstance(raw_document, dict):
                continue
            row = _weekly_document_row(raw_document)
            name = clean_document_name(row.get("document_name"))
            if name:
                result[name] = row
    return result


def _previous_week_standalone_work(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for item in items:
        view = report_item_view(item)
        rows = view.get("standalone_work") if isinstance(view.get("standalone_work"), list) else []
        for raw_row in rows:
            if not isinstance(raw_row, dict):
                continue
            row = _weekly_document_row(raw_row)
            name = clean_text(row.get("work_name"))
            if name:
                result[name] = row
    return result


def _project_independent_work(items: list[dict], alias: str) -> list[dict]:
    """Read identity-bound profile markers without changing signed input views."""
    result = []
    for item in items:
        view = report_item_view(item)
        owners = {clean_text(source.get("member_alias")).casefold() for source in (item, view)} - {""}
        if not alias or owners != {alias.casefold()}:
            result.append(item)
            continue

        def independent_camera(row: dict) -> bool:
            policy = row.get("independent_reporting") or view.get("member_reporting")
            if (row.get("work_type") != "Patch" or not isinstance(policy, dict)
                    or policy.get("profile_id") != "independent-gms-camera"
                    or policy.get("numeric_scope") != "independent"):
                return False
            return any(re.search(r"camera[\s_-]*(?:tun(?:e|ing)|调优)|摄像头调优", clean_text(row.get(k)), re.I)
                       for k in ("work_name", "today_topic", "week_summary"))

        projects = view.get("projects")
        if not isinstance(projects, list):
            result.append(item)
            continue
        rows = [dict(row, work_type="Other") if isinstance(row, dict) and independent_camera(row)
                else row for row in projects]
        result.append({**item, "standard_view": {**view, "projects": rows}})
    return result


def _has_backlog(prior: dict[str, Any]) -> bool:
    # A named BSP follow-up and an active GMS cycle outlive Android's own
    # queue. A future plan by itself does not prove an open assignment.
    return bool(
        any(item.rstrip("。") not in EMPTY_ITEM_VALUES for item in clean_list(prior.get("remaining_items")))
        or prior.get("remaining_total") or prior.get("remaining") or prior.get("_legacy_remaining")
        or count_total(normalize_counts(prior.get("bsp_pending_counts")))
        or (prior.get("legacy_custom_counts") or {}).get("remaining")
        or prior.get("gms_cycle_status") == "active"
    )


def _history_document_row(
    document_name: str,
    previous: dict[str, Any] | None,
    daily_meta: dict[str, Any],
    daily_records: list[dict[str, Any]],
) -> dict[str, Any]:
    prior = dict(previous or {})
    prior_remaining = clean_list(prior.get("remaining_items"))
    current_remaining = list(prior_remaining)
    completed_items: list[str] = []
    current_unfinished: list[str] = []
    for record in sorted(daily_records, key=lambda item: item.get("date", "")):
        text = record["text"]
        matched = next((item for item in current_remaining if same_item(text, item)), "")
        if progress_completed(record.get("progress")):
            add_unique(completed_items, text)
            if matched:
                current_remaining = [item for item in current_remaining if not same_item(item, matched)]
        else:
            add_unique(current_unfinished, text)
    for item in current_unfinished:
        add_unique(current_remaining, item)
    risks = clean_list(prior.get("risks"))
    key_points = clean_list(daily_meta.get("key_points"))
    dependencies = clean_list(prior.get("dependencies"))
    for item in clean_list(daily_meta.get("dependencies")):
        add_unique(dependencies, item)
    for record in daily_records:
        progress = record.get("progress", "")
        if re.search(r"阻塞|失败|等待|依赖", progress):
            add_unique(risks, record["text"])
        if re.search(r"依赖|等待|评审|确认|反馈", f"{record['text']} {progress}"):
            add_unique(dependencies, record["text"])
    plans = (
        clean_list(daily_meta.get("latest_plan"))
        or clean_list(daily_meta.get("latest_focus"))
        or clean_list(prior.get("next_week_plan"))
    )
    if not plans and current_remaining:
        plans = ["继续推进：" + "、".join(current_remaining[:3])]
    return {
        "work_type": DOCUMENT_WORK_TYPE,
        "document_name": document_name,
        "week_summary": weekly_summary("", completed_items, current_remaining),
        "completed_this_week": len(completed_items),
        "remaining": len(current_remaining),
        "completed_items": completed_items,
        "remaining_items": current_remaining,
        "key_points": key_points or ["无"],
        "risks": risks or ["无超过 3 天无进展事项。"],
        "dependencies": dependencies or ["无外部依赖事项。"],
        "next_week_plan": plans,
        "_dependency_review_candidates": list(dependencies),
    }


def _history_standalone_row(
    work_name: str,
    previous: dict[str, Any] | None,
    daily_meta: dict[str, Any],
    daily_records: list[dict[str, str]],
) -> dict[str, Any]:
    row = _history_document_row(work_name, previous, daily_meta, daily_records)
    row["work_type"] = "Other"
    row.pop("document_name", None)
    row["work_name"] = work_name
    return row


def _history_project_row(
    project: str,
    previous: dict[str, Any] | None,
    daily_meta: dict[str, Any],
    daily_records: list[dict[str, Any]],
    *,
    period_start: dt.date,
    as_of: dt.date,
    role_draft: bool = False,
) -> tuple[dict[str, Any], list[str]]:
    prior = dict(previous or {})
    work_type = clean_text(prior.get("work_type"), "需成员确认")
    carry_only = role_draft and not daily_records and bool(previous)
    role_draft = role_draft and work_type in {"Patch", "App"}
    needs_origin = not role_draft or prior.get("project_role") == "主责"
    latest_gms_fields: dict[str, Any] = {}
    if work_type == "GMS":
        latest_gms = next(
            (
                record
                for record in sorted(
                    daily_records,
                    key=lambda item: item.get("date", ""),
                    reverse=True,
                )
                if normalize_gms_fields(record).get("gms_release_type")
                and normalize_gms_fields(record).get("gms_target")
            ),
            prior,
        )
        latest_gms_fields = normalize_gms_fields(latest_gms)
    total_counts = normalize_counts(prior.get("requirement_structure_counts"))
    remaining_counts = normalize_counts(prior.get("remaining_counts"))
    completed_counts = zero_counts()
    work_total = int(prior.get("work_total", 0) or 0)
    completed_total = 0
    remaining_total = int(prior.get("remaining_total", 0) or 0)
    prior_remaining = clean_list(prior.get("remaining_items"))
    current_remaining = list(prior_remaining)
    completed_items: list[str] = []
    current_unfinished: list[str] = []
    unmatched_existing_scope = False
    scope_change_candidates: list[str] = []

    for record in sorted(daily_records, key=lambda item: item.get("date", "")):
        text = record["text"]
        is_completed = progress_completed(record.get("progress"))
        issue = explicit_issue_id(text) if role_draft else ""
        if issue:
            matched = next((item for item in prior_remaining if explicit_issue_id(item) == issue), "")
        else:
            matched = next((item for item in prior_remaining if same_item(text, item)), "")
        if matched and not is_completed and issue:
            # Update the description of a carried, still-open item in place.
            current_remaining = [text if item == matched else item for item in current_remaining]
        if previous and not matched and work_type in {"Patch", "App"}:
            unmatched_existing_scope = True
            add_unique(scope_change_candidates, text)
        if work_type in {"GMS", "Doc", "Other"}:
            if is_completed:
                add_unique(completed_items, text)
                if matched:
                    current_remaining = [item for item in current_remaining if not same_item(item, matched)]
            else:
                add_unique(current_unfinished, text)
            continue
        if work_type == "App":
            if is_completed:
                add_unique(completed_items, text)
                completed_total += 1
                if matched:
                    current_remaining = [item for item in current_remaining if not same_item(item, matched)]
                    remaining_total = max(0, remaining_total - 1)
                else:
                    work_total += 1
            else:
                add_unique(current_unfinished, text)
                if not matched:
                    work_total += 1
                    remaining_total += 1
            continue
        category = item_category(text, completed=is_completed)
        if is_completed:
            matched_category = item_category(matched) if matched else ""
            if matched_category and matched_category != "bsp":
                category = matched_category
            add_unique(completed_items, text)
            completed_counts[category] += 1
            if matched:
                current_remaining = [item for item in current_remaining if not same_item(item, matched)]
                if matched_category == "bsp":
                    if total_counts["bsp"] > 0:
                        total_counts["bsp"] -= 1
                    total_counts[category] += 1
                if remaining_counts[matched_category] > 0:
                    remaining_counts[matched_category] -= 1
            else:
                total_counts[category] += 1
        else:
            add_unique(current_unfinished, text)
            if not matched:
                total_counts[category] += 1
                remaining_counts[category] += 1
    for item in current_unfinished:
        add_unique(current_remaining, item)

    identity_by_scope = daily_meta.get("identity_by_scope", {})
    planned_identities = daily_meta.get("planned_identity_by_scope", {})
    record_customers = {
        str(record.get("customer") or "").strip()
        for record in daily_records if str(record.get("customer") or "").strip()
    }
    scope_customer = str(prior.get("customer") or prior.get("customer_name") or "").strip()
    if not scope_customer and len(record_customers) == 1:
        scope_customer = next(iter(record_customers))
    record_downstreams = {clean_text(record.get("downstream_customer")) for record in daily_records}
    scope_downstream = clean_text(prior.get("downstream_customer"))
    if not scope_downstream and len(record_downstreams) == 1:
        scope_downstream = next(iter(record_downstreams))
    scope_row = {
        **prior, **latest_gms_fields, "work_type": work_type,
        "customer": scope_customer, "downstream_customer": scope_downstream,
    }
    identity_scope = attention_scope_key(scope_row)
    daily_identity = identity_by_scope.get(identity_scope, planned_identities.get(identity_scope, {}))
    if not identity_by_scope and not planned_identities:
        daily_identity = daily_meta
    customer = clean_text(prior.get("customer") or daily_identity.get("customer"), "需成员补充客户名")
    downstream_customer = clean_text(
        daily_identity.get("downstream_customer")
        if "downstream_customer" in daily_identity else prior.get("downstream_customer")
    )
    summary = "上周结转，本周暂无处理记录。" if carry_only else weekly_summary("", completed_items, current_remaining)
    blocked = [record["text"] for record in daily_records if re.search(r"阻塞|失败|等待|依赖", record.get("progress", ""))]
    risks = clean_list(prior.get("risks"))
    for item in blocked:
        add_unique(risks, item)
    for item in current_remaining:
        recorded_dates: list[dt.date] = []
        for record in daily_records:
            if not same_item(item, record.get("text", "")):
                continue
            try:
                recorded_dates.append(dt.date.fromisoformat(record.get("date", "")))
            except ValueError:
                continue
        if carry_only or (role_draft and not recorded_dates):
            # The last day of the old week is not a known date of activity.
            continue
        last_progress = max(recorded_dates) if recorded_dates else period_start - dt.timedelta(days=1)
        if (as_of - last_progress).days > 3:
            add_unique(risks, f"超过 3 天无进展：{item}（最后记录 {last_progress.isoformat()}）")
    scope_row = {**scope_row, "customer": customer, "downstream_customer": downstream_customer}
    attention = daily_scope_attention(daily_meta, scope_row)
    key_points = clean_list(attention.get("key_points"))
    if carry_only:
        add_unique(key_points, summary)
        if (role_draft and current_remaining and not row_count(prior, "remaining_counts")
                and not prior.get("_legacy_remaining")
                and not count_total(normalize_counts(prior.get("bsp_pending_counts")))):
            add_unique(key_points, "上周剩余数为 0，但详情仍有未完成事项，请确认是否已处理。")
    dependencies = clean_list(prior.get("dependencies"))
    for item in clean_list(attention.get("dependencies")):
        add_unique(dependencies, item)
    for record in daily_records:
        if re.search(r"依赖|等待|客户确认|外部|第三方|\bBSP\b|测试反馈", f"{record['text']} {record.get('progress', '')}", re.IGNORECASE):
            add_unique(dependencies, record["text"])
    plans = daily_scope_plan(daily_meta, scope_row)
    prior_plans = clean_list(prior.get("next_week_plan"))
    if role_draft:
        # Historical plans are suggestions only while the same backlog is
        # still open and no newer work was recorded. Never submit a draft.
        if not plans and prior_remaining and not daily_records:
            plans = [item for item in prior_plans if not item.startswith("继续推进：")]
    else:
        plans = plans or prior_plans
        if not plans and current_remaining:
            plans = ["继续推进：" + "、".join(current_remaining[:3])]

    row = {
        "project": project,
        "project_version": project_version(prior),
        **product_variant_fields(prior),
        "customer": customer,
        "customer_name": customer,
        "downstream_customer": downstream_customer,
        "work_type": work_type,
        "app_name": clean_text(prior.get("app_name")),
        "current_stage": clean_text(prior.get("current_stage")),
        "project_role": clean_text(prior.get("project_role"), "需成员确认"),
        "week_summary": summary,
        "requirement_date": clean_text(prior.get("requirement_date"), "需成员确认"),
        "requirement_source": clean_text(prior.get("requirement_source"), "需成员确认"),
        "requirement_structure_present": bool(prior.get("requirement_structure_present")),
        "requirement_structure_counts": total_counts,
        "work_total_present": bool(prior.get("work_total_present")),
        "work_total": work_total,
        "completed_this_week_counts": completed_counts,
        "remaining_counts": remaining_counts,
        "completed_this_week_total": completed_total if work_type == "App" else count_total(completed_counts),
        "remaining_total": remaining_total if work_type == "App" else count_total(remaining_counts),
        "completed_items": completed_items,
        "remaining_items": current_remaining,
        "key_points": key_points or ["无"],
        "risks": risks or ["无超过 3 天无进展事项。"],
        "dependencies": dependencies or ["无外部依赖事项。"],
        "next_week_plan": plans,
        "_scope_change_candidates": scope_change_candidates,
        "_dependency_review_candidates": list(dependencies),
    }
    row.update(latest_gms_fields)
    if role_draft:
        row["weekly_role_draft"] = True
        if not needs_origin:
            if not valid_requirement_date(row["requirement_date"]):
                row.pop("requirement_date")
            if row["requirement_source"] not in ALLOWED_SOURCES:
                row.pop("requirement_source")
    missing: list[str] = []
    if not normalize_project_android_version(project_version(row)):
        missing.append(f"{project}.project_version")
    required = ("customer", "work_type", "project_role")
    if needs_origin:
        required += ("requirement_date", "requirement_source")
    for field in required:
        if clean_text(row.get(field)) in MISSING_VALUES or clean_text(row.get(field)).startswith("需成员补充"):
            missing.append(f"{project}.{field}")
    if row["work_type"] not in PROJECT_WORK_TYPES:
        missing.append(f"{project}.work_type")
    if row["work_type"] == "App" and not row["app_name"]:
        missing.append(f"{project}.app_name")
    if row["work_type"] == "GMS":
        for field in GMS_CURRENT_FIELDS:
            if field == "gms_current_stage" and row.get("gms_cycle_status") in {
                "approved",
                "cancelled",
            }:
                continue
            if row.get(field) in (None, ""):
                missing.append(f"{project}.{field}")
    if row["project_role"] not in ALLOWED_PROJECT_ROLES:
        missing.append(f"{project}.project_role")
    if needs_origin and row["requirement_source"] not in ALLOWED_SOURCES:
        missing.append(f"{project}.requirement_source")
    if row["project_role"] == "主责":
        if row["work_type"] == "App" and not row["work_total_present"]:
            missing.append(f"{project}.work_total")
        elif row["work_type"] == "Patch" and not row["requirement_structure_present"]:
            missing.append(f"{project}.requirement_structure")
    for field, count in (prior.get("legacy_custom_counts") or {}).items():
        if int(count or 0) > 0:
            missing.append(f"{project}.{field}_category_split")
    if not row["next_week_plan"] and (
        bool(current_remaining)
        if work_type in {"GMS", "Doc", "Other"}
        else bool(row_count(row, "remaining_counts"))
    ):
        missing.append(f"{project}.next_week_plan")
    if previous and row_count(prior, "remaining_counts") > len(prior_remaining) and daily_records:
        missing.append(f"{project}.remaining_item_identity")
    if unmatched_existing_scope and needs_origin:
        missing.append(f"{project}.scope_change_classification")
    if dependencies:
        scope = clean_text(row.get("work_type"), "unknown")
        app = f".{clean_text(row.get('app_name'))}" if scope == "App" else ""
        missing.append(f"{project}.{scope}{app}.dependencies_confirmation")
    return row, missing


def _project_missing_fields(row: dict[str, Any]) -> list[str]:
    project = clean_text(row.get("project"), "unknown")
    missing: list[str] = []
    if not normalize_project_android_version(project_version(row)):
        missing.append(f"{project}.project_version")
    optional_collaborator_metadata = is_confirmed_collaborator(row)
    required_fields = ("customer", "work_type", "project_role")
    if not optional_collaborator_metadata:
        required_fields += ("requirement_date", "requirement_source")
    for field in required_fields:
        value = clean_text(row.get(field))
        if value in MISSING_VALUES or value.startswith("需成员补充"):
            missing.append(f"{project}.{field}")
    if row.get("work_type") not in PROJECT_WORK_TYPES:
        missing.append(f"{project}.work_type")
    if row.get("work_type") == "App" and not clean_text(row.get("app_name")):
        missing.append(f"{project}.app_name")
    if row.get("work_type") == "GMS":
        for field in GMS_CURRENT_FIELDS:
            if field == "gms_current_stage" and row.get("gms_cycle_status") in {
                "approved",
                "cancelled",
            }:
                continue
            if row.get(field) in (None, ""):
                missing.append(f"{project}.{field}")
    if row.get("project_role") not in ALLOWED_PROJECT_ROLES:
        missing.append(f"{project}.project_role")
    if (row.get("requirement_source") or not optional_collaborator_metadata) and row.get(
        "requirement_source"
    ) not in ALLOWED_SOURCES:
        missing.append(f"{project}.requirement_source")
    if row.get("project_role") == "主责":
        if row.get("work_type") == "App" and not row.get("work_total_present"):
            missing.append(f"{project}.work_total")
        elif row.get("work_type") == "Patch" and not row.get("requirement_structure_present"):
            missing.append(f"{project}.requirement_structure")
    for field, count in (row.get("legacy_custom_counts") or {}).items():
        if int(count or 0) > 0:
            missing.append(f"{project}.{field}_category_split")
    if not clean_list(row.get("next_week_plan")) and (
        bool(clean_list(row.get("remaining_items")))
        if row.get("work_type") in {"GMS", "Doc", "Other"}
        else bool(row_count(row, "remaining_counts"))
    ):
        missing.append(f"{project}.next_week_plan")
    return missing


def _session_fallback_projects(
    start: dt.date,
    items: dict[str, list[tuple[str, str]]],
    project_customers: dict[str, Any],
    *,
    synthetic: bool,
) -> tuple[list[dict[str, Any]], list[str]]:
    projects: list[dict[str, Any]] = []
    missing: list[str] = []
    for raw_project, entries in sorted(items.items()):
        project = find_company_project(raw_project)
        if not project:
            continue
        total_counts = zero_counts()
        completed_counts = zero_counts()
        remaining_counts = zero_counts()
        completed_items: list[str] = []
        remaining_items: list[str] = []
        for description, progress in entries:
            is_completed = progress_completed(progress)
            category = item_category(description, completed=is_completed)
            total_counts[category] += 1
            if is_completed:
                completed_counts[category] += 1
                add_unique(completed_items, description)
            else:
                remaining_counts[category] += 1
                add_unique(remaining_items, description)
        summary = weekly_summary("", completed_items, remaining_items)
        customer_context = report_customer_context_for_project(project, project_customers)
        row = {
            "project": project,
            "project_version": "A16" if synthetic else "",
            "customer": customer_context["customer_name"],
            "customer_name": customer_context["customer_name"],
            "downstream_customer": customer_context.get("downstream_customer", ""),
            "work_type": "Patch" if synthetic else "需成员确认",
            "app_name": "",
            "project_role": "主责" if synthetic else "需成员确认",
            "week_summary": summary,
            "requirement_date": start.isoformat() if synthetic else "需成员确认",
            "requirement_source": "TL" if synthetic else "需成员确认",
            "requirement_structure_present": synthetic,
            "requirement_structure_counts": total_counts,
            "work_total_present": synthetic,
            "work_total": count_total(total_counts),
            "completed_this_week_counts": completed_counts,
            "remaining_counts": remaining_counts,
            "completed_this_week_total": count_total(completed_counts),
            "remaining_total": count_total(remaining_counts),
            "completed_items": completed_items,
            "remaining_items": remaining_items,
            "key_points": ["无"],
            "risks": ["无超过 3 天无进展事项。"],
            "dependencies": ["无外部依赖事项。"],
            "next_week_plan": ["继续推进：" + "、".join(remaining_items[:3])] if remaining_items else [],
        }
        projects.append(row)
        if not synthetic:
            missing.extend(_project_missing_fields(row))
    return projects, missing


def project_rows_to_items(projects: list[dict[str, Any]]) -> dict[str, list[tuple[str, str]]]:
    result: dict[str, list[tuple[str, str]]] = {}
    for row in projects:
        project = clean_text(row.get("project"), "需成员补充项目名")
        entries: list[tuple[str, str]] = []
        entries.extend((item, "已完成") for item in clean_list(row.get("completed_items")))
        entries.extend((item, "进行中") for item in clean_list(row.get("remaining_items")))
        if not entries:
            entries.append((clean_text(row.get("week_summary"), "未形成有效工作记录"), "进行中"))
        result.setdefault(project, []).extend(entries)
    return result


def assign_daily_records_to_scopes(
    prior_rows: list[dict[str, Any]],
    records: list[dict[str, str]],
) -> tuple[list[list[dict[str, str]]], bool]:
    assigned: list[list[dict[str, str]]] = [[] for _ in prior_rows]
    ambiguous = False
    for record in records:
        text = clean_text(record.get("text"))
        record_work_type = clean_text(record.get("work_type"))
        record_app_name = clean_text(record.get("app_name"))
        record_gms_release_type = clean_text(record.get("gms_release_type")).upper()
        record_gms_target = clean_text(record.get("gms_target")).casefold()
        record_customer = str(record.get("customer") or "").strip()
        record_version = project_version(record)
        record_version = normalize_project_android_version(record_version) or record_version
        record_downstream = clean_text(record.get("downstream_customer"))
        record_product = product_variant(record).casefold()
        customer_candidates = [
            index for index, row in enumerate(prior_rows)
            if (normalize_project_android_version(project_version(row)) or project_version(row)) == record_version
            and clean_text(row.get("downstream_customer")) == record_downstream
            and product_variant(row).casefold() == record_product
            and (
                not record_customer
                or str(row.get("customer") or row.get("customer_name") or "").strip() == record_customer
            )
        ]
        exact_candidates = [
            index
            for index, row in enumerate(prior_rows)
            if index in customer_candidates
            and record_work_type
            and clean_text(row.get("work_type")) == record_work_type
            and (
                record_work_type != "App"
                or clean_text(row.get("app_name")).casefold() == record_app_name.casefold()
            )
            and (
                record_work_type != "GMS"
                or (
                    clean_text(row.get("gms_release_type")).upper() == record_gms_release_type
                    and clean_text(row.get("gms_target")).casefold() == record_gms_target
                )
            )
        ]
        if len(exact_candidates) == 1:
            assigned[exact_candidates[0]].append(record)
            continue
        if record_work_type:
            ambiguous = True
            continue
        if len(customer_candidates) == 1:
            assigned[customer_candidates[0]].append(record)
            continue
        candidates: list[int] = []
        for index in customer_candidates:
            row = prior_rows[index]
            app_name = clean_text(row.get("app_name"))
            known_items = [
                *clean_list(row.get("completed_items")),
                *clean_list(row.get("remaining_items")),
            ]
            if (app_name and app_name.casefold() in text.casefold()) or any(
                same_item(text, item) for item in known_items
            ):
                candidates.append(index)
        if len(candidates) == 1:
            assigned[candidates[0]].append(record)
        else:
            ambiguous = True
    return assigned, ambiguous


def daily_scope_seed_rows(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, ...]] = set()
    for record in records:
        work_type = clean_text(record.get("work_type"))
        app_name = clean_text(record.get("app_name"))
        gms_fields = normalize_gms_fields(record)
        key = attention_scope_key({**record, **gms_fields})
        if work_type not in PROJECT_WORK_TYPES or key in seen:
            continue
        seen.add(key)
        row = {
                "work_type": work_type,
                "app_name": app_name,
                "customer": str(record.get("customer") or "").strip(),
                "project_version": normalize_project_android_version(project_version(record)),
                **product_variant_fields(record),
                "downstream_customer": clean_text(record.get("downstream_customer")),
                "project_role": "需成员确认",
                "requirement_date": "需成员确认",
                "requirement_source": "需成员确认",
                "requirement_structure_present": False,
                "work_total_present": False,
            }
        row.update(gms_fields)
        rows.append(row)
    return rows


def facts_hash(
    projects: list[dict[str, Any]],
    documents: list[dict[str, Any]],
    standalone_work: list[dict[str, Any]],
) -> str:
    payload = json.dumps(
        {"projects": projects, "documents": documents, "standalone_work": standalone_work},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_weekly_facts(
    config: dict[str, str],
    start: dt.date,
    end: dt.date,
    week_key: str,
    *,
    explicit_path: str = "",
    synthetic: bool = False,
    fallback_items: dict[str, list[tuple[str, str]]] | None = None,
    project_customers: dict[str, Any] | None = None,
    history: tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]] | None = None,
    ledger_history_period: str = "",
    role_drafts: bool = False,
) -> WeeklyFactsResult:
    missing_fields: list[str] = []
    extra_weeks = _ledger_history_weeks(ledger_history_period, start)
    extra_projects: dict[str, list[dict[str, Any]]] | None = None
    selected_package_keys: set[str] = set()
    extra_errors: dict[str, str] = {}

    def extra_previous_projects() -> dict[str, list[dict[str, Any]]]:
        nonlocal extra_projects, extra_errors
        if extra_projects is None:
            if not extra_weeks or synthetic:
                extra_projects = {}
                return extra_projects
            extra_items, extra_errors = _fetch_weekly_items(config, extra_weeks)
            extra_projects = _previous_week_projects(extra_items)
        return extra_projects

    if explicit_path:
        _, weekly_items, history_provenance = load_history(config, start, end)
        previous = _previous_week_projects(weekly_items)
        projects, documents, standalone_work = load_explicit_facts(
            expanded_path(explicit_path),
            week_key,
            expected_project_customers=project_customers,
            include_all_scopes=True,
            previous_projects=previous,
            extra_previous_projects=extra_previous_projects if extra_weeks else None,
        )
        provenance = {
            **history_provenance,
            "source": "explicit_weekly_facts",
        }
        for row in projects:
            missing_fields.extend(_project_missing_fields(row))
            if key := clean_text(row["ledger"].get("baseline_package_key")):
                selected_package_keys.add(key)
    elif synthetic:
        provenance = {"source": "synthetic_fixture", "daily_package_keys": [], "previous_weekly_package_keys": []}
        projects, synthetic_missing = _session_fallback_projects(
            start,
            fallback_items or {},
            project_customers or {},
            synthetic=True,
        )
        documents = []
        standalone_work = []
        missing_fields.extend(synthetic_missing)
    else:
        daily_items, weekly_items, provenance = history if history is not None else load_history(config, start, end)
        provenance = dict(provenance)
        as_of = min(end, local_now(config).date())
        if role_drafts:
            alias = clean_text(config.get("member_alias"))
            daily_items = _project_independent_work(daily_items, alias)
            weekly_items = _project_independent_work(weekly_items, alias)
        history_projects = _previous_week_projects(weekly_items)
        previous_key = _week_key(start - dt.timedelta(weeks=1))
        weekly_items = [item for item in weekly_items if clean_text(item.get("week_range")) == previous_key]
        previous = _previous_week_projects(weekly_items)
        if role_drafts:
            daily_items = _resolve_daily_products(daily_items, previous, missing_fields)
        daily_meta, daily_records = _daily_project_records(daily_items, role_drafts=role_drafts)
        for project, rows in list(previous.items()):
            confirmed = [{**row, "project": project} for row in daily_scope_seed_rows(daily_records.get(project, []))]
            context = (project_customers or {}).get(project, {})
            if isinstance(context, dict) and (version := normalize_project_android_version(project_version(context))):
                confirmed.extend({**row, "project_version": version} for row in rows)
            confirmed.extend(
                {**row, "project_version": key[-2], "downstream_customer": key[-1]}
                for key in (project_customers or {}) if isinstance(key, tuple)
                for row in rows if weekly_scope_identity(row)[:-2] == key[:-2]
            )
            versioned = [row for row in rows if normalize_project_android_version(project_version(row))]
            for prior in rows:
                if project_version(prior):
                    continue
                candidates = [row for row in confirmed if matching_previous_scope(row, previous, confirmed) == (prior, False)]
                scopes = {weekly_scope_identity(row) for row in candidates}
                if len(scopes) == 1 and not any(weekly_scope_identity(row) in scopes for row in versioned):
                    resolved = candidates[0]
                    winning_baseline, needs_confirmation = matching_previous_scope(resolved, history_projects, confirmed)
                    if needs_confirmation:
                        missing_fields.append(f"{project}.ledger_baseline_confirmation")
                        versioned.append(prior)
                    elif winning_baseline and winning_baseline["_week_range"] != previous_key:
                        if winning_baseline["downstream_customer"] and not resolved.get("downstream_customer"):
                            missing_fields.append(f"{project}.ledger_baseline_confirmation")
                            continue
                        versioned.append(_rolling_ledger_row(winning_baseline, resolved))
                    else:
                        versioned.append({**prior, "project_version": project_version(resolved),
                                          "downstream_customer": resolved.get("downstream_customer", "")})
                elif not any(weekly_scope_identity(row)[:-2] == weekly_scope_identity(prior)[:-2] for row in versioned):
                    versioned.append(prior)
            previous[project] = versioned
        daily_document_meta, daily_document_records = _daily_document_records(daily_items)
        previous_documents = _previous_week_documents(weekly_items)
        daily_standalone_meta, daily_standalone_records = _daily_standalone_records(daily_items)
        previous_standalone_work = _previous_week_standalone_work(weekly_items)
        session_supplements: list[str] = []
        for raw_project, entries in sorted((fallback_items or {}).items()):
            project = find_company_project(raw_project)
            if not project or project in daily_records:
                continue
            daily_records[project] = [
                {"date": as_of.isoformat(), "text": description, "progress": progress}
                for description, progress in entries
            ]
            customer_context = report_customer_context_for_project(project, project_customers)
            if customer_context["customer_name"] != "需成员补充客户名":
                daily_meta.setdefault(project, {})["customer"] = customer_context["customer_name"]
            if customer_context.get("downstream_customer"):
                daily_meta.setdefault(project, {})["downstream_customer"] = customer_context["downstream_customer"]
            session_supplements.append(project)
        provenance["session_supplement_projects"] = session_supplements
        if not daily_items and not weekly_items and session_supplements:
            provenance["source"] = "session_fallback"
        projects = []
        project_names = sorted(set(previous) | set(daily_records))
        for project in project_names:
            prior_rows = list(previous.get(project, []))
            records = daily_records.get(project, [])
            seeds = daily_scope_seed_rows(records)
            scopes = [{**seed, "project": project} for seed in seeds]
            used_older_sources: set[tuple[str, ...]] = set()
            for seed in scopes:
                if seed["work_type"] not in {"Patch", "App"}:
                    continue
                adjacent, _ = matching_previous_scope(seed, {project: prior_rows}, scopes)
                if adjacent is not None:
                    continue
                older, ambiguous = matching_previous_scope(seed, history_projects, scopes)
                if older is None and not ambiguous and extra_weeks:
                    older, ambiguous = matching_previous_scope(seed, extra_previous_projects(), scopes)
                if ambiguous:
                    missing_fields.append(f"{ledger_scope_label(seed)}.ledger_baseline_confirmation")
                    # The unresolved history remains in its original package. Do not roll it
                    # into this draft as an additional scope alongside its named candidate.
                    prior_rows = [
                        candidate for candidate in prior_rows
                        if not is_missing_product_baseline(seed, candidate)
                        or any(weekly_scope_identity(current) == weekly_scope_identity(candidate) for current in scopes)
                    ]
                if older:
                    source = (*weekly_scope_identity(older), older["_week_range"], older["_package_key"])
                    if source in used_older_sources or (older["downstream_customer"] and not seed["downstream_customer"]):
                        missing_fields.append(f"{project}.ledger_baseline_confirmation")
                        continue
                    used_older_sources.add(source)
                    prior_rows.append(_rolling_ledger_row(older, seed))
            if not prior_rows:
                seeded_rows = seeds
                prior_rows = seeded_rows or [None]
                records_by_scope, ambiguous_scope = (
                    assign_daily_records_to_scopes(prior_rows, records)
                    if seeded_rows
                    else ([records], False)
                )
            else:
                existing_scopes = {attention_scope_key(row) for row in prior_rows}
                daily_scope_keys = {attention_scope_key(row) for row in seeds}
                prior_rows = list(prior_rows)
                for row in seeds:
                    key = attention_scope_key(row)
                    if key in existing_scopes:
                        continue
                    blank = (*key[:-1], "")
                    # One daily scope can enrich one blank prior customer chain.
                    if key[-1] and blank in existing_scopes and sum(
                        candidate[:-1] == key[:-1] for candidate in daily_scope_keys
                    ) == 1:
                        indexes = [index for index, prior in enumerate(prior_rows) if attention_scope_key(prior) == blank]
                        if len(indexes) == 1:
                            index = indexes[0]
                            prior_rows[index] = {**prior_rows[index], "downstream_customer": row["downstream_customer"]}
                            continue
                    prior_rows.append(row)
                records_by_scope, ambiguous_scope = assign_daily_records_to_scopes(prior_rows, records)
            for prior, scope_records in zip(prior_rows, records_by_scope):
                # Match first so a closed scope receiving fresh daily work
                # retains its identity and previously confirmed total.
                if role_drafts and prior and not scope_records and not _has_backlog(prior):
                    continue
                if prior and (key := clean_text(prior.get("_package_key"))):
                    selected_package_keys.add(key)
                row, project_missing = _history_project_row(
                    project,
                    prior,
                    daily_meta.get(project, {}),
                    scope_records,
                    period_start=start,
                    as_of=as_of,
                    role_draft=role_drafts,
                )
                projects.append(row)
                missing_fields.extend(project_missing)
            if ambiguous_scope:
                missing_fields.append(f"{project}.work_scope_assignment")
        documents = [
            _history_document_row(
                document_name,
                previous_documents.get(document_name),
                daily_document_meta.get(document_name, {}),
                daily_document_records.get(document_name, []),
            )
            for document_name in sorted(set(previous_documents) | set(daily_document_records))
            if not role_drafts or daily_document_records.get(document_name)
            or _has_backlog(previous_documents.get(document_name, {}))
        ]
        standalone_work = [
            _history_standalone_row(
                work_name,
                previous_standalone_work.get(work_name),
                daily_standalone_meta.get(work_name, {}),
                daily_standalone_records.get(work_name, []),
            )
            for work_name in sorted(set(previous_standalone_work) | set(daily_standalone_records))
            if not role_drafts or daily_standalone_records.get(work_name)
            or _has_backlog(previous_standalone_work.get(work_name, {}))
        ]
        if role_drafts:
            for row in documents + standalone_work:
                records = (daily_document_records.get(row["document_name"]) if "document_name" in row
                           else daily_standalone_records.get(row["work_name"]))
                if not records:
                    row["week_summary"] = "上周结转，本周暂无处理记录。"
                    row["key_points"] = [row["week_summary"]]
    if role_drafts and not (projects or documents or standalone_work or fallback_items):
        # A week of closed historical rows is not a source of current work.
        # Keep the actual source and ask for facts rather than a fabricated row.
        missing_fields.append("本周未找到实际工作记录，请核对本周日报或补充实际工作")
    elif not projects and not documents and not standalone_work:
        projects, fallback_missing = _session_fallback_projects(
            start,
            fallback_items or {},
            project_customers or {},
            synthetic=synthetic,
        )
        missing_fields.extend(fallback_missing)
        provenance["source"] = "session_fallback" if not synthetic else "synthetic_fixture"
    for row in documents:
        if clean_list(row.get("_dependency_review_candidates")):
            missing_fields.append(f"Doc:{clean_text(row.get('document_name'), 'unknown')}.dependencies_confirmation")
    for row in standalone_work:
        if clean_list(row.get("_dependency_review_candidates")):
            missing_fields.append(f"Other:{clean_text(row.get('work_name'), 'unknown')}.dependencies_confirmation")
    identity_conflicts = project_customer_identity_conflicts(projects, project_customers or {})
    missing_fields.extend(
        f"{conflict['project']}.customer_identity_conflict"
        for conflict in identity_conflicts
    )
    if selected_package_keys:
        provenance["previous_weekly_package_keys"] = sorted(
            set(provenance.get("previous_weekly_package_keys", [])) | selected_package_keys
        )
    if extra_errors:
        provenance["api_errors"] = sorted(set(provenance.get("api_errors", [])) | set(extra_errors.values()))
    evidence = {
        "schema": WEEKLY_FACT_SOURCES_SCHEMA,
        "week_range": week_key,
        **provenance,
        "project_count": len({clean_text(row.get("project")) for row in projects}),
        "document_count": len(documents),
        "standalone_work_count": len(standalone_work),
        "work_scope_count": len(projects) + len(documents) + len(standalone_work),
        "missing_fields": sorted(set(missing_fields)),
        "identity_conflicts": identity_conflicts,
        "scope_change_candidates": [
            {
                "project": clean_text(row.get("project")),
                "project_version": project_version(row),
                **product_variant_fields(row),
                "customer": clean_text(row.get("customer")),
                "downstream_customer": clean_text(row.get("downstream_customer")),
                "work_type": clean_text(row.get("work_type")),
                "app_name": clean_text(row.get("app_name")),
                "items": clean_list(row.get("_scope_change_candidates")),
            }
            for row in projects
            if clean_list(row.get("_scope_change_candidates"))
        ],
        "attention_review_candidates": [
            {
                "scope": " / ".join(
                    value
                    for value in (
                        clean_text(row.get("project")),
                        project_version(row),
                        product_variant(row),
                        clean_text(row.get("customer")),
                        clean_text(row.get("downstream_customer")),
                        clean_text(row.get("work_type")),
                        clean_text(row.get("app_name")),
                    )
                    if value
                ),
                "dependencies": clean_list(row.get("_dependency_review_candidates")),
            }
            for row in projects
            if clean_list(row.get("_dependency_review_candidates"))
        ]
        + [
            {
                "scope": f"Doc / {clean_text(row.get('document_name'))}",
                "dependencies": clean_list(row.get("_dependency_review_candidates")),
            }
            for row in documents
            if clean_list(row.get("_dependency_review_candidates"))
        ]
        + [
            {
                "scope": f"Other / {clean_text(row.get('work_name'))}",
                "dependencies": clean_list(row.get("_dependency_review_candidates")),
            }
            for row in standalone_work
            if clean_list(row.get("_dependency_review_candidates"))
        ],
        "facts_sha256": facts_hash(projects, documents, standalone_work),
    }
    return WeeklyFactsResult(projects, documents, standalone_work, evidence)
