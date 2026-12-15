"""Member-only questions. Never append draft questions to the signed report."""
from __future__ import annotations

import io
import json
import re
from contextlib import redirect_stdout
from pathlib import Path

_MODEL = re.compile(r"(?<![A-Za-z0-9])TV[A-Z0-9]*\d[A-Z0-9]+(?![A-Za-z0-9])", re.I)
_TEST = re.compile(r"复测|回归|验证|实测|测试|实机|真机|验收")
_RECORD = re.compile(r"记录|依据|引用|来自|沿用|采用|参考|用例|通过|实测|验证机|测试机|复测机|真机")
_LIMIT = re.compile(r"(?:待|未|需|无法|还要|尚需|还没|没有|不代表).{0,9}(?:复测|回归|验证|测试|验收|实测)|(?:验证|复测|测试)(?:待定|未完成)")
_SOURCE = re.compile(r"(?:移植|参考|对照|取自|来自|来源|基于|借鉴|适配自|合入).{0,6}$")


def _texts(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _texts(item)


def _evidence(row):
    for field in ("current_result", "key_points", "week_summary", "completed_items", "remaining_items"):
        yield from _texts(row.get(field))
    for item in row.get("work_items") or []:
        if isinstance(item, dict):
            for field in ("did", "how", "result"):
                yield from _texts(item.get(field))


def preview_notes(view: dict) -> list[str]:
    notes = []
    for row in view.get("projects") or []:
        if not isinstance(row, dict):
            continue
        target = str(row.get("project") or "").upper()
        if not target:
            continue
        label = " / ".join(str(v) for v in
                           (target, row.get("product_variant"), row.get("app_name")) if v)
        others = set()
        explicit_limit = False
        for text in _evidence(row):
            for sentence in re.split(r"[。！？；\n]", text):
                if not _TEST.search(sentence):
                    continue
                if _LIMIT.search(sentence) and ("目标机" in sentence or target in sentence.upper()):
                    explicit_limit = True
                for clause in re.split(r"[，,]", sentence):
                    if not _TEST.search(clause) or not _RECORD.search(clause) or _LIMIT.search(clause):
                        continue
                    for match in _MODEL.finditer(clause):
                        model = match.group().upper()
                        if model == target:
                            continue
                        if _SOURCE.search(clause[:match.start()]) and not re.search(
                            r"记录|依据|用例|实测|测试机|验证机|复测机", clause[match.end():]
                        ):
                            continue
                        others.add(model)
        if others and not explicit_limit:
            names = "、".join(sorted(others))
            notes.append(f"{label} 的验证说明提到了 {names}。请确认用的是哪台机器。"
                         "如果只参考了其他机型的记录，请写明目标机是否已测。")
    return list(dict.fromkeys(notes))


def add_preview_notes(output: dict) -> None:
    if not isinstance(output, dict) or not output.get("package") or not isinstance(output.get("local_check"), dict):
        return
    path = Path(output["package"]) / "materials/display/report_view.json"
    if not path.is_file():
        return
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        # Invalid packages retain the existing validator's error message.
        return
    view = raw.get("payload") if isinstance(raw, dict) else None
    if not isinstance(view, dict):
        return
    notes = preview_notes(view)
    if notes:
        warnings = output["local_check"].setdefault("warnings", [])
        warnings.extend(note for note in notes if note not in warnings)


def daily_main(arguments, incoming_main):
    if "--prepare" not in arguments or {"--help", "-h"} & set(arguments):
        return incoming_main(arguments)
    with redirect_stdout(io.StringIO()) as stream:
        status = incoming_main(arguments)
    try:
        output = json.loads(stream.getvalue())
    except ValueError:
        print(stream.getvalue(), end="")
        return status
    add_preview_notes(output)
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return status
