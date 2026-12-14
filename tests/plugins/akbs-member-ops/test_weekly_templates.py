from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "akbs-member-ops"
SKILL = PLUGIN / "skills" / "akbs-weekly-report"


class WeeklyTemplatesTest(unittest.TestCase):
    def query(self, *args: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, "-B", "-I", "-X", "utf8",
                 str(SKILL / "scripts" / "akbs_weekly_report.py"), "--templates", *args],
                cwd=directory,
                encoding="utf-8",
                capture_output=True,
                check=False,
            )
            self.assertEqual(list(Path(directory).iterdir()), [])
            return result

    def test_readonly_examples_from_unrelated_directory(self):
        guide = (SKILL / "references" / "weekly-templates.md").read_text(encoding="utf-8")
        full = self.query()
        self.assertEqual(full.returncode, 0, full.stderr)
        self.assertEqual(full.stdout.strip(), guide.strip())
        self.assertIn("初始清单 7 − 全员完成 4 ＝ 项目剩余 3。", full.stdout)
        self.assertIn("全员完成：主责 3 ＋ 协作 2 ＝ 5 项。", full.stdout)
        self.assertIn("| 需求时间、来源 | 确认 | 继承 | — |", full.stdout)
        self.assertIn("🟠 **成员确认**", full.stdout)
        self.assertIn("🔵 **系统整理**", full.stdout)
        self.assertIn("🟢 **系统自动**", full.stdout)
        self.assertNotIn("## 三、下周计划", full.stdout)
        for role, expected in (
            ("opening", "初始清单：7 项"),
            ("main", "项目总数：13 项（初始 7、累计新增 6）"),
            ("collaborator", "个人完成：2 项"),
        ):
            with self.subTest(role=role):
                result = self.query(role)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.count("## 一、本周概述"), 1)
                self.assertIn(expected, result.stdout)
                self.assertIn("## 二、项目详情", result.stdout)
                self.assertIn("重点说明", result.stdout)
                self.assertIn("有剩余事项时，正式周报还要写下周计划", result.stdout)
                self.assertIn("无需提供需求日期或来源", result.stdout)
                if role == "collaborator":
                    overview = result.stdout.split("## 一、本周概述", 1)[1].split("## 二、项目详情", 1)[0]
                    self.assertEqual([line.split("：", 1)[0] for line in overview.splitlines() if line.startswith("- ")],
                                     ["- 项目角色", "- 个人完成"])

    def test_template_lookup_rejects_actions_and_unknown_roles(self):
        for args in (("--prepare",), ("main", "--submit-latest"), ("../private",)):
            with self.subTest(args=args):
                result = self.query(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
