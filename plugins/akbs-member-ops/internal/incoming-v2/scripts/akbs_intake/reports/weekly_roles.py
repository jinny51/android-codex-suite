"""Turn confirmed work into the existing v2 counts without asking for peer totals."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

from .weekly_ledger import (
    BUSINESS_COUNT_KEYS, LEDGER_CHANGE_KEYS, WEEKLY_LEDGER_SCHEMA,
    clean_text, counts_total, normalize_ledger_count,
    raw_ledger_count_errors,
)

SOURCES = {"CR", "TL", "PM", "TE", "BSP"}
NAMED_SOURCES = {"PM", "TE", "BSP"}
COUNT_FIELDS = {"ledger", "requirement_structure", "work_total", "completed_this_week",
                "remaining", "completed_items", "remaining_items", "weekly_tracking",
                "requirement_structure_counts", "completed_this_week_counts", "remaining_counts"}


ROLE_WEEK_START = dt.date(2026, 12, 21)


def uses_role_template(week_range: str) -> bool:
    """Use the report's Monday even for a later submission or a correction."""
    if not isinstance(week_range, str) or not re.fullmatch(r"[0-9]{8}-[0-9]{8}", week_range):
        raise ValueError("周报周期必须是 YYYYMMDD-YYYYMMDD")
    start, end = (dt.datetime.strptime(day, "%Y%m%d").date() for day in week_range.split("-"))
    if start.weekday() or (end - start).days != 6:
        raise ValueError("周报周期必须是同一自然周的周一至周日")
    return start >= ROLE_WEEK_START


def is_role_draft(row: dict) -> bool:
    return row.get("weekly_role_draft") is True and row.get("work_type") in {"Patch", "App"}


def is_confirmed_collaborator(row: dict) -> bool:
    return (
        row.get("project_role") == "协作"
        and row.get("work_type") in {"Patch", "App"}
        and isinstance(row.get("weekly_tracking"), dict)
    )


def valid_requirement_date(value: str) -> bool:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        dt.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def split_source(source: str, name: str = "") -> tuple[str, str]:
    if not isinstance(source, str) or not isinstance(name, str):
        raise ValueError("来源和姓名必须是文本")
    match = re.fullmatch(r"([A-Za-z]+)\s*(?:（([^（）]+)）|\(([^()]+)\))?", source.strip())
    if not match or match[1].upper() not in SOURCES:
        raise ValueError("需求来源只能选 CR、TL、PM、TE 或 BSP")
    code = match[1].upper()
    person = (match[2] or match[3] or name).strip()
    if name and (match[2] or match[3]) and name.strip() != person:
        raise ValueError("来源人姓名冲突")
    if person and code not in NAMED_SOURCES:
        raise ValueError(f"{code} 只写缩写，只有 PM、TE、BSP 可注明姓名")
    if (match[2] or match[3]) and not person:
        raise ValueError("来源人姓名不能为空格")
    if len(person) > 40 or not person.isprintable() or re.search(r"[()（）|｜]", person):
        raise ValueError("来源人姓名格式错误")
    return code, person


def checked_count(value: Any, work_type: str, field: str) -> dict | int:
    errors = raw_ledger_count_errors(value, work_type=work_type, field_path=field)
    if errors:
        raise ValueError("，".join(errors))
    return normalize_ledger_count(value, work_type)


def size(value: dict | int) -> int:
    return value if isinstance(value, int) else counts_total(value)


def balance(label: str, start: dict | int, *, plus=(), minus=()) -> dict | int:
    def calculate(key: str | None) -> int:
        def count(value):
            return value if key is None else value[key]

        result = count(start) + sum(map(count, plus)) - sum(map(count, minus))
        if result < 0:
            raise ValueError(f"{label} {key or ''} 计算为 {result}，请核对本周变化和剩余清单")
        return result

    if isinstance(start, int):
        return calculate(None)
    return {key: calculate(key) for key in BUSINESS_COUNT_KEYS}


_ISSUE_WIDTH = str.maketrans("＃０１２３４５６７８９［］（）．", "#0123456789[]().")
_ISSUE_TOKEN = re.compile(
    r"[\[【(](#[0-9]+|[A-Za-z][A-Za-z0-9]*-[0-9]+)[\]】)]|#[0-9]+"
)


def explicit_issue_id(text: str) -> str:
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
    # A dot can introduce a title ("#318. 修复"), but "#318.2" is not "#318".
    tail = value[match.end():]
    if re.match(r"\.[\s\u4e00-\u9fff]", tail):
        return match[0]
    other = value[:match.start()][-1:] or tail[:1]
    if other and not re.fullmatch(r"[\s:：、，,；;。()\u4e00-\u9fff]", other):
        return ""
    return match[0]


def issue_key(text: str) -> tuple[str, str]:
    issue = explicit_issue_id(text)
    return ("issue", issue) if issue else ("text", text)


def confirmed_items(items: Any, work_type: str, field: str) -> tuple[list[str], dict | int]:
    if not isinstance(items, list):
        raise ValueError(f"{field} 请提供逐项确认的清单，无事项填 []")
    texts = []
    counts = dict.fromkeys(BUSINESS_COUNT_KEYS, 0)
    for item in items:
        if work_type == "Patch":
            if not isinstance(item, dict) or item.get("type") not in BUSINESS_COUNT_KEYS:
                raise ValueError(f"{field} 每项都需明确 demand、migration 或 bug")
            counts[item["type"]] += 1
            item = item.get("text")
        if not isinstance(item, str) or clean_text(item) in {"", "无", "无。", "暂无明确完成项", "无明确剩余项"}:
            raise ValueError(f"{field} 存在空事项，请使用实际内容")
        texts.append(clean_text(item))
    if len(texts) != len({issue_key(text) for text in texts}):
        raise ValueError(f"{field} 有重复事项，请核对后再计数")
    return texts, counts if work_type == "Patch" else len(texts)


def addition_batches(values: Any, work_type: str) -> list[dict]:
    if not isinstance(values, list):
        raise ValueError("主责请确认本周新增及来源，无新增填 additions: []")
    batches = []
    for entry in values:
        if not isinstance(entry, dict) or set(entry) - {"source", "name", "counts"}:
            raise ValueError("新增事项按来源和数量填写")
        source, name = split_source(entry.get("source", ""), entry.get("name", ""))
        counts = checked_count(entry.get("counts"), work_type, "additions.counts")
        if size(counts) == 0:
            raise ValueError("新增事项的数量必须大于 0")
        batches.append({"source": source, "name": name, "counts": counts})
    return batches


def tracked_totals(previous: dict | None, initial: int, added: int, removed: int) -> dict:
    if previous is None:
        return {"initial_total": initial, "added_total": added, "removed_total": removed}
    history = previous.get("weekly_tracking") or {}
    if not isinstance(history, dict):
        raise ValueError("历史角色跟踪格式不完整，请核对有效周报")
    first, cumulative_added, cumulative_removed = (
        history.get(key) for key in ("initial_total", "added_total", "removed_total")
    )
    if all(value is None for value in (first, cumulative_added, cumulative_removed)):
        return {"initial_total": None, "added_total": None, "removed_total": None}
    if any(type(value) is not int or value < 0 for value in (first, cumulative_added, cumulative_removed)):
        raise ValueError("历史角色跟踪计数不完整，请核对有效周报")
    return {"initial_total": first, "added_total": cumulative_added + added,
            "removed_total": cumulative_removed + removed}


def check_progress_text(row: dict, *, completed: int, remaining: int, total: int | None) -> None:
    """Catch explicit current counts left over after an edit, never rewrite free text."""
    labels = {"个人完成": completed, "我本周完成": completed}
    if row.get("project_role") == "主责":
        labels.update({"项目剩余": remaining, "当前剩余": remaining, "项目总数": total})
    else:
        labels["个人剩余"] = remaining
    for field in ("key_points", "week_summary"):
        values = row.get(field, [])
        if isinstance(values, str):
            values = [values]
        if not isinstance(values, list):
            continue
        for text in values:
            if not isinstance(text, str):
                continue
            if remaining and row.get("project_role") == "主责":
                # A later week can still have additions or reopened work outstanding.
                # Only a fresh opening guarantees the entire balance is first-batch work.
                labels_done = "项目|项目清单|项目事项"
                if (row.get("ledger") or {}).get("opening") is True:
                    labels_done += r"|首批(?:清单|事项|需求及问题|\s*\d+\s*项(?:工作|事项)?)"
                if re.search(r"(?:^|[。！？；，,;]\s*)(?:" + labels_done +
                             r")\s*(?:已全部|全部已|全部|均已|全都已)完成(?:[。！；，,;]|$)", text.strip()):
                    raise ValueError(f"说明写了全部完成，项目清单仍有 {remaining} 项，请核对剩余事项或修改说明")
            for match in re.finditer(
                r"(?:^|[。！？；，,;]\s*)(" + "|".join(labels) + r")\s*[：:]?\s*(\d+)\s*项(?=$|[，,、。；;！!（(\s]|均|全|都|中|为|已)",
                text.strip(),
            ):
                label, stated = match.groups()
                expected = labels[label]
                if expected is not None and int(stated) != expected:
                    where = "重点说明" if field == "key_points" else "本周概述"
                    raise ValueError(f"{where}写的是{label} {stated} 项，清单为 {expected} 项，请核对修改后的说明")


def validate_report_tracking(
    row: dict, completed_items: list[str], remaining_items: list[str],
    *, completed_total: int, remaining_total: int, project_total: int | None,
) -> None:
    """Check role metadata against the unchanged v2 machine counts."""
    kind = row["work_type"]
    role = row["project_role"]
    tracking = row["weekly_tracking"]
    fields = {"source_name"}
    totals = ("initial_total", "added_total", "removed_total")
    if role == "主责":
        fields.update((*totals, "additions"))
    if (
        kind not in {"Patch", "App"} or role not in {"主责", "协作"}
        or not isinstance(tracking, dict) or set(tracking) != fields
    ):
        raise ValueError("周报角色和跟踪字段不一致")
    if "requirement_source" in row or role == "主责":
        expected_source = split_source(row.get("requirement_source", ""), tracking["source_name"])
        if expected_source != (row.get("requirement_source"), tracking["source_name"]):
            raise ValueError("需求来源或姓名格式不一致")
    elif tracking["source_name"] != "":
        raise ValueError("未确认需求来源时不能填写来源姓名")
    if (
        completed_total != len(completed_items) or remaining_total != len(remaining_items)
        or len({issue_key(text) for text in (*completed_items, *remaining_items)})
        != completed_total + remaining_total
    ):
        raise ValueError("完成或剩余的逐项清单与计数不一致，或包含重复事项")

    check_progress_text(row, completed=completed_total, remaining=remaining_total, total=project_total)
    ledger = row.get("ledger")
    if not isinstance(ledger, dict) or not isinstance(ledger.get("changes"), dict):
        raise ValueError("角色跟踪必须对应有效项目台账")
    if role == "协作":
        return

    batches = addition_batches(tracking["additions"], kind)
    if batches != tracking["additions"]:
        raise ValueError("新增来源或计数没有使用标准格式")
    zero = normalize_ledger_count(None, kind)
    added = balance("本周新增", zero, plus=[entry["counts"] for entry in batches])
    ledger_added = checked_count(ledger["changes"].get("added"), kind, "台账新增")
    if added != ledger_added:
        raise ValueError("新增来源数量与台账本周新增不一致")

    initial, cumulative_added, cumulative_removed = (tracking[key] for key in totals)
    if all(value is None for value in (initial, cumulative_added, cumulative_removed)):
        if ledger.get("opening"):
            raise ValueError("首周必须记录首批数量")
        return
    if any(type(value) is not int or value < 0 for value in (initial, cumulative_added, cumulative_removed)):
        raise ValueError("初始、累计新增和累计移出须同时为非负整数或均留空")
    removed = checked_count(ledger["changes"].get("removed"), kind, "台账移出")
    if (
        initial + cumulative_added - cumulative_removed != project_total
        or cumulative_added < size(added) or cumulative_removed < size(removed)
        or (ledger.get("opening") and (cumulative_added or cumulative_removed))
    ):
        raise ValueError("初始、累计新增、累计移出与项目总数或本周变化不一致")


def confirmed_baseline(item: dict, previous: dict | None) -> dict | None:
    """Old totals are suggestions until the lead confirms this week's starting point."""
    work = item.get("confirmed_work")
    if not isinstance(work, dict):
        return previous
    lead = previous is not None and item.get("project_role") == "主责"
    handover = lead and previous.get("project_role") == "协作"
    legacy = lead and "weekly_tracking" not in previous
    if not (legacy or handover):
        if "carry_in" in work:
            raise ValueError("只有切换旧模板或协作转主责时才需要核对结转数")
        return previous
    if handover:
        if "baseline" in work or "initial" in work:
            raise ValueError("接手主责请确认项目结转数，不能从个人周报续账或重新建账")
        if not item.get("requirement_source") or not item.get("requirement_date"):
            raise ValueError("接手主责请确认项目原始需求日期和来源，不能沿用协作分工信息")
    kind = item["work_type"]
    carry = work.get("carry_in")
    fields = {"total", "remaining"} | ({"bsp_pending"} if kind == "Patch" else set())
    if handover:
        if not isinstance(carry, dict) or carry.get("confirmed_by") != "原主责":
            raise ValueError("协作转主责，需原主责明确确认交接范围和期初数字，不能沿用个人剩余")
        fields.add("confirmed_by")
    if not isinstance(carry, dict) or set(carry) != fields:
        reason = "协作转主责" if handover else "旧项目首次使用新模板"
        required = "项目总数、剩余和 BSP 跟踪数" if kind == "Patch" else "应用总数和剩余"
        raise ValueError(f"{reason}，请主责核对上周{required}")
    total = checked_count(carry["total"], kind, "结转总数")
    remaining = checked_count(carry["remaining"], kind, "结转剩余")
    pending = checked_count(carry.get("bsp_pending", 0), kind, "结转 BSP")
    balance("上周总数减去剩余和 BSP 跟踪", total, minus=[remaining, pending])
    if handover:
        # This is a newly confirmed project balance, not a revision or a
        # continuation of the contributor's personal list. Never point its
        # project baseline at the personal package or claim an opening split.
        if not size(total):
            raise ValueError("接手项目的总数必须大于 0")
        previous = {
            "project_role": "主责", "_package_key": "", "_week_range": "",
            "requirement_source": item["requirement_source"],
            "requirement_date": item["requirement_date"], "_handover": True,
        }
    return {**previous, "work_total": size(total), "remaining_total": size(remaining),
            "requirement_structure_counts": total, "remaining_counts": remaining,
            "bsp_pending_counts": pending}


def lookup_row(item: dict) -> dict:
    work = item.get("confirmed_work")
    if not isinstance(work, dict):
        return item
    if "baseline" not in work:
        # Project every sibling's intent before resolving any one row. The
        # ledger matcher can then tell a new product from a second claim.
        if "initial" in work and item.get("project_role") == "主责":
            return dict(item, ledger={"opening": True})
        return item
    ref = work["baseline"]
    if not isinstance(ref, dict) or set(ref) != {"package_key", "week_range"} or not all(
        isinstance(value, str) and value.strip() for value in ref.values()
    ):
        raise ValueError("请选定原周报的 package_key 和 week_range")
    return dict(item, ledger={"opening": False, "baseline_package_key": ref["package_key"],
                              "baseline_week_range": ref["week_range"]})


def expand_confirmed_work(item: dict, previous: dict | None) -> dict:
    work = item["confirmed_work"]
    kind = item.get("work_type")
    role = item.get("project_role")
    if kind not in {"Patch", "App"} or role not in {"主责", "协作"} or not isinstance(work, dict):
        raise ValueError("confirmed_work 需要明确 Patch 或 App 和主责或协作")
    if COUNT_FIELDS.intersection(item):
        raise ValueError("确认事项时不能再填写手算数量、旧台账或重复清单")
    allowed = {"completed", "remaining", "baseline"}
    if "baseline" in work and (not previous or work["baseline"] != {
        "package_key": previous["_package_key"], "week_range": previous["_week_range"]
    }):
        raise ValueError("选定的周报和当前可续报的项目不一致")
    if role == "主责":
        allowed.update({"initial", "additions", "changes", "carry_in"})
    if set(work) - allowed:
        raise ValueError(f"{role} 工作清单含多余字段 {sorted(set(work) - allowed)}")
    row = dict(item)
    row.pop("confirmed_work")
    done, personal = confirmed_items(work.get("completed"), kind, "个人完成")
    left, remaining = confirmed_items(work.get("remaining"), kind, "剩余")
    if set(map(issue_key, done)) & set(map(issue_key, left)):
        raise ValueError("同一事项不能同时列入完成和剩余")
    row.update(completed_items=done, remaining_items=left,
               completed_this_week=personal, remaining=remaining)
    zero = normalize_ledger_count(None, kind)
    ledger = {
        "schema": WEEKLY_LEDGER_SCHEMA,
        "opening": previous is None and role == "主责",
        "baseline_package_key": previous["_package_key"] if previous else "",
        "baseline_week_range": previous["_week_range"] if previous else "",
        "changes": {}, "bsp_pending": zero, "project_completed": zero,
    }
    row["ledger"] = ledger
    row["weekly_tracking"] = {"source_name": ""}
    if role == "协作":
        if previous and previous["project_role"] == role:
            if valid_requirement_date(previous["requirement_date"]):
                row.setdefault("requirement_date", previous["requirement_date"])
            if "requirement_source" not in row and previous["requirement_source"] in SOURCES:
                row["requirement_source"] = previous["requirement_source"]
                row["weekly_tracking"]["source_name"] = (previous.get("weekly_tracking") or {}).get("source_name", "")
        if row.get("requirement_source"):
            row["requirement_source"], row["weekly_tracking"]["source_name"] = split_source(
                row["requirement_source"], row["weekly_tracking"]["source_name"])
        return row

    if previous:
        if previous["project_role"] != "主责":
            raise ValueError("请核对原主责的项目清单，协作个人剩余无法用作项目基线")
        if "initial" in work:
            raise ValueError("已建账，沿用历史清单，无需再次填写初始数量")
        source = previous["requirement_source"]
        person = (previous.get("weekly_tracking") or {}).get("source_name", "")
        if "carry_in" in work:
            if item.get("requirement_source"):
                source, person = split_source(item["requirement_source"])
            row["requirement_date"] = item.get("requirement_date") or previous["requirement_date"]
        elif item.get("requirement_source") and split_source(item["requirement_source"]) != (source, person):
            raise ValueError("首次需求来源与历史记录不一致，请将新来源写到本周新增")
        elif item.get("requirement_date", previous["requirement_date"]) != previous["requirement_date"]:
            raise ValueError("首次需求时间与历史记录不一致")
        row.setdefault("requirement_date", previous["requirement_date"])
        total = previous["work_total"] if kind == "App" else previous["requirement_structure_counts"]
        backlog = previous["remaining_total"] if kind == "App" else previous["remaining_counts"]
        pending = previous["bsp_pending_counts"] if kind == "Patch" else 0
        if previous.get("_handover"):
            points = row.get("key_points", [])
            if not isinstance(points, list):
                raise ValueError("重点说明须使用列表")
            label = "项目" if kind == "Patch" else "应用"
            note = f"本周接手主责，已与原主责核对上周{label}总数 {size(total)} 项、剩余 {size(backlog)} 项"
            if size(pending):
                note += f"、BSP 跟踪 {size(pending)} 项"
            row["key_points"] = [note + "。", *(v for v in points if v not in ("无", "无。"))]
    else:
        source, person = split_source(item.get("requirement_source", ""))
        total = checked_count(work.get("initial"), kind, "首批清单")
        backlog, pending = total, zero
    row["requirement_source"] = source
    batches = addition_batches(work.get("additions"), kind)
    if not previous and batches:
        raise ValueError("首次建账请把本周收到的事项全部计入首批清单，新增填空列表")
    transitions = work.get("changes", {})
    if not isinstance(transitions, dict) or (set(transitions) - (set(LEDGER_CHANGE_KEYS) - {"added"})):
        raise ValueError("新增必须按来源写到 additions，其他变化使用规定的流转类型")
    changes = {key: checked_count(transitions.get(key, zero), kind, key) for key in LEDGER_CHANGE_KEYS}
    changes["added"] = balance("本周新增", zero, plus=[entry["counts"] for entry in batches])
    added, removed = changes["added"], changes["removed"]
    current = balance("项目总数", total, plus=[added], minus=[removed])
    row["work_total" if kind == "App" else "requirement_structure"] = current
    # The v2 wire value is the total implied by the lead's confirmed remaining
    # list. Only team aggregation can verify it against everyone's actual work.
    ledger["project_completed"] = balance(
        "按主责剩余清单推算的全员完成", backlog, plus=[added, changes["reopened"]],
        minus=[remaining, changes["closed_without_change"], removed, changes["transferred_to_bsp"]],
    )
    ledger["changes"] = changes
    ledger["bsp_pending"] = balance(
        "BSP 跟踪", pending, plus=[changes["transferred_to_bsp"]], minus=[changes["bsp_closed"]],
    )
    row["weekly_tracking"] = {
        **tracked_totals(previous, size(total), size(added), size(removed)),
        "source_name": person, "additions": batches,
    }
    return row
