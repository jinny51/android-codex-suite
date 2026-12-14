from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path
from typing import Callable


def add_report_arguments(parser: argparse.ArgumentParser, report_type: str) -> None:
    if report_type == "weekly":
        parser.add_argument(
            "--weekly-facts",
            default="",
            help="authoritative akbs-weekly-work-facts-v6 JSON for unresolved project, GMS progress, ledger, or document facts",
        )
        parser.add_argument(
            "--ledger-history-period",
            default="",
            help="weekly ledger fallback after the last four weeks: YYYY-MM or YYYYMMDD-YYYYMMDD",
        )
        parser.add_argument(
            "--replace-weekly-run-id",
            default="",
            help="explicitly generate a revised weekly package for the current report and write supersedes metadata",
        )
    elif report_type == "daily":
        parser.add_argument(
            "--daily-facts",
            default="",
            help="authoritative akbs-daily-work-facts-v4 JSON with today scopes, GMS progress, and an independent tomorrow_plan",
        )
        parser.add_argument(
            "--replace-daily-run-id",
            default="",
            help="explicitly generate a revised daily package for the current report and write supersedes metadata",
        )


def prepare_report_from_args(
    args: argparse.Namespace,
    date: dt.date,
    config: dict[str, str],
    schema_version: str,
    *,
    prepare_package: Callable[..., Path],
) -> Path:
    if args.report_type == "weekly":
        from .weekly_review import require_preview_entry
        require_preview_entry(date)
    return prepare_package(
        args.report_type,
        date,
        config,
        args.run_id,
        schema_version,
        getattr(args, "replace_daily_run_id", "") or getattr(args, "replace_weekly_run_id", ""),
        getattr(args, "daily_facts", ""),
        getattr(args, "weekly_facts", ""),
        getattr(args, "ledger_history_period", ""),
    )
