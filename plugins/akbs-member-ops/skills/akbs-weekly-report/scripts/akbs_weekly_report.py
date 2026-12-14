#!/usr/bin/env python3
"""Show weekly templates or handle a member weekly report through incoming v2."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = SKILL_ROOT.parents[1]
TEMPLATE_ROLES = {
    "opening": "# 模板一｜首周主责（新项目建账）",
    "main": "# 模板二｜第二周主责（项目持续推进）",
    "collaborator": "# 模板三｜第二周协作",
}


def show_templates(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description="查看成员周报模板", allow_abbrev=False)
    parser.add_argument("--templates", nargs="?", choices=TEMPLATE_ROLES, required=True)
    role = parser.parse_args(arguments).templates
    guide = (SKILL_ROOT / "references" / "weekly-templates.md").read_text(encoding="utf-8")
    if not role:
        print(guide.rstrip())
        return 0
    introduction, *sections = guide.split("\n---\n")
    heading = TEMPLATE_ROLES[role]
    for section in sections:
        if section.strip().partition("\n")[0] == heading:
            print(introduction.rstrip() + "\n\n" + section.strip())
            return 0
    parser.error(f"模板缺少章节 {heading}")


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if "--templates" in arguments:
        return show_templates(arguments)
    if arguments in (["--help"], ["-h"]):
        print("确认本版后提交：--date YYYY-MM-DD --run-id ID --submit-latest --review-sha256 SHA256")
        print("查看成员周报模板：--templates [opening|main|collaborator]")
        print("确认移除上一稿中的项目后重新生成：--prepare --confirm-removed-scopes TOKEN")

    for path in (PLUGIN_ROOT / "lib", PLUGIN_ROOT / "internal" / "incoming-v2" / "scripts"):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))

    from akbs_member_ops.incoming_v2.cli import route_arguments
    from akbs_intake.reports.weekly_review import weekly_main
    import akbs_member_intake as intake

    return weekly_main(route_arguments("weekly", arguments), intake)


if __name__ == "__main__":
    raise SystemExit(main())
