---
name: akbs-daily-report
description: "Use when generating, revising, checking, or submitting a member personal daily report package through AKBS incoming. Do not use for weekly reports, patch packages, administrator summaries, or knowledge curation decisions."
---

# AKBS Daily Report

Use this member-facing skill for personal 日报包（daily report package） work. It answers one question: 今天干了什么、怎么干的、结果是什么.

This skill owns the daily command entrypoint `scripts/akbs_daily_report.py`.
It routes to the shared member incoming v2 kernel, so member identity, server submission,
manifest protocol, replacement metadata, plugin version gate, session cache gate,
duplicate guard, and local validation remain shared with weekly and patch intake. The old
umbrella `android_knowledge_intake.py ... daily` command remains compatible.

## Active Install Family

Before reading report inputs, writing direct daily facts, generating a package, or
performing any check/prepare/submit action, run:

```bash
python3 "../akbs-member-setup/scripts/akbs_member_setup.py" preflight-install-family
```

Only pure `--help` may bypass it. Continue only on exit 0 with JSON `status=PASS`.
This check must happen before creating a daily-facts file; a later CLI doctor cannot
retroactively authorize an earlier write.

## Boundary

- Owns personal daily generation, `reports/daily.md`, `materials/display/report_view.json`, daily date rules, explicit daily revision, and daily submission.
- Does not generate weekly reports, patch packages, administrator summaries, curation decisions, database writes, knowledge repository writes, or UI changes.
- Daily reports are archive material. They do not become knowledge repository materialization candidates.

## 日报如何衔接周报

- 每天按实际工作生成。已确认的项目型号、直接客户、Android 版本、工作类型和应用名沿用同一写法。客户的客户和产品选填；同一型号确有多款产品时，按已有证据分别记录，无法判断归属才询问。不要自行补写产品。
- 同一问题跨天继续处理，尽量沿用原事项名称或已有编号，更新当天结果和状态。不同应用、不同问题分别记录。需要复测的工作保留复测条件，不把计划当成实际完成。
- 独立的 Camera 调优按项目 Other 记录，GMS 保留独立测试信息。普通定制项目的相机功能开发仍按实际工作类型记录。
- 生成日报、补交和修改都不要求填写周报的主责、协作、需求来源、首批清单和项目总数。周报在生成时核对这些内容。
- 成员修改某一项后，重新展示整份日报，保留其他项目和应用。只有成员明确要求删除时才移除。

## Report Model

Generate `reports/daily.md` with the Codex office daily template:

- 今日概况
- 今日工作
- 重点说明
- 依赖 / 需协调
- 明日计划

Each `今日工作` item contains `做了什么`, `怎么做的`, `结果`, and `状态`.
`状态` is required and must be exactly one of `已完成`, `处理中`, `待验证`,
or `阻塞`. Split independent work items even when they occurred in one Codex
session. Merge repeated handling of the same item across sessions, keep the
latest result/status, and deduplicate identical process evidence. Describe the
actual handling method from authorized messages, sanitized command categories,
and outcomes; never use a fixed sentence that merely says the report was
organized from Codex records.

In `reports/daily.md`, bold the project name every time it appears, including
headings and body text. Bold only the project name, for example
`**TVE1091U** AOC 福建移动高清`; keep the customer chain unbolded. This is a
Markdown presentation rule only. Keep project and customer values in
`report_view.json` as plain text without Markdown markers.

Generate the same-source UI read model at `materials/display/report_view.json`. Required daily payload fields include `schema=akbs-report-view-human-v1`, `report_type=daily`, `report_date`, `display_date`, `material_name`, `material_summary`, `projects[]`, `documents[]`, `standalone_work[]`, and `tomorrow_plan`; at least one of the three today arrays must be non-empty. Every project-bound today row belongs in `projects[]` and contains `project`, `project_version`, direct `customer`, optional `downstream_customer` (客户的客户), `today_topic`, `current_result`, `work_items[]`, `key_points[]`, and `dependencies[]`. Project work uses `Patch`, `App`, `GMS`, `Doc`, or `Other`. Only a non-project document belongs in `documents[]` with `work_type=Doc` and `document_name`. A non-project, non-document activity belongs in `standalone_work[]` with `work_type=Other` and `work_name`. Historical `Document` remains readable as `Doc`. Every work item contains `name`, `did[]`, `how[]`, `result`, and fixed-enum `status`.

Every current GMS project row also records `gms_release_type`
(IR/MR/SMR/ESMR/EMR/LR), an Android major-version `gms_target` written as
`A<digits>` (for example `A14`), cycle status, current
`self_test` or `submission` stage, cumulative self-test round/result, and
cumulative formal-submission count/result. The two counters are independent:
multiple self-test rounds may lead to the first submission, and the first
submission may pass. A submission requires the latest self-test result to be
passed; a returned submission moves the current stage back to self-test. Keep
GMS problems and fixes in ordinary `work_items[]`; do not introduce a separate
processing-cycle or issue model. GMS scope identity is project + customer +
release type + target.

`tomorrow_plan` is independent from today's work and contains its own parallel
`projects[]`, `documents[]`, and `standalone_work[]` arrays. Project plans carry
project/customer/work type, optional downstream customer or App name, and a
non-empty `plan_items[]`; non-project document and Other plans carry their
concrete name plus `plan_items[]`. Plan rows never carry `today_topic`,
`current_result`, `work_items`, `key_points`, `dependencies`, or status. A
project or task that has not started belongs only in `tomorrow_plan`, even if it
does not appear anywhere in today's scopes. Never create a completed or
in-progress today item merely to give a plan an identity. If there is no plan,
keep all three plan arrays empty and render `无。`.

A GMS tomorrow plan carries its release type and target but does not claim a
cycle status, stage, self-test round, or submission count before work occurs.

Every daily scope, including non-project Doc and Other, carries `key_points[]`
and `dependencies[]`. `key_points` records explicit project news, scope
changes, or a key difficulty overcome today. `dependencies` records explicit
external dependencies or coordination needs. Both arrays are required in the
normalized report but may be empty; an empty array must not block generation or
submission. Do not invent either field from an ordinary unfinished item. In
Markdown, render `无。` when all scopes are empty for that section.

Each daily row is one work scope. The five visible categories are exactly
`Patch`, `App`, `GMS`, `Doc`, and `Other`. Patch and App keep their existing
meaning; App requires `app_name`. GMS is always project-bound. A project-bound
Doc or Other row also stays in `projects[]`. Only a non-project Doc uses
`documents[]`; only a non-project Other uses `standalone_work[]`. A shared GMS
ATS environment with no customer project is `Other` standalone work, not GMS.
Resolve it in this order:

1. An explicit type or App name stated by the member in the current development
   context wins.
2. Otherwise use high-confidence development evidence: Android system source or
   Framework module paths, changed files, patch artifacts, standalone App
   modules, Gradle application builds, and APK/AAB outputs.
3. Explicit document actions such as 编写、整理、更新 or 完善 a named document
   resolve to `Doc` when no project development scope conflicts.
4. Explicit GMS testing or certification evidence resolves to project-bound
   `GMS`; explicit non-project work outside documentation resolves to `Other`.
5. Never decide from vague work-item wording alone. If evidence conflicts, App
   is clear but its name is not, or a standalone category is clear but its name is not, ask
   only for the unresolved fact.

SystemUI, Launcher, Settings, framework services, and other Android system-tree
changes are `Patch`, even when the module itself is an Android application.
`App` means a separately delivered application or demo. Separate sessions with
consistent evidence may automatically split the same project into one Patch and
multiple named Apps. A mixed session is not split unless each item can be bound
to a scope without guessing. The same Patch or same App must not be repeated.
An unfinished today item does not automatically create a tomorrow plan: record
a plan only when the member or authorized current evidence actually states
one. Conversely, a stated plan may target any valid project-bound, document,
or standalone scope and does not need a matching today row. Text such as
“尚未开始，明日执行” is plan evidence, not today-progress evidence.

Run normal generation first and let the shared kernel infer scope from the
authorized evidence. Use `akbs-daily-work-facts-v4` under
`$CODEX_HOME/artifacts/akbs-member-ops/daily-facts/` only to complete
an unresolved scope, correct an inference, preserve explicit key points or
dependencies, or make an explicit member override;
pass it with `--daily-facts`. Read
`../../internal/incoming-v2/references/daily-facts-contract.md`. Explicit facts
take precedence over inferred scope. For multiple unresolved scopes under one
project, assign each work item to its scope explicitly.

Daily card identity is not the date. Project identity includes the version and customer chain, such as `TVE1086U A16（青鸾云）` or `TVE1091U A17（AOC → 福建移动高清）`; non-project documents and standalone work use their concrete names. Multiple scopes use `、`. `material_summary` summarizes today's actual progress; tomorrow-only scopes do not enter the card identity or today's summary. The current read model emits `material_name`, `material_summary`, `projects`, `documents`, `standalone_work`, and `tomorrow_plan`; it does not emit `display_title`, `ui_card`, `one_line_summary`, top-level `work_items`, `risks`, or `outputs`.

Each project-bound work and tomorrow-plan row requires `project`, the confirmed `project_version`, and direct `customer`. Use `downstream_customer` when the customer's customer is known. Record the Android system version of the project, including for an App, as A16 or A17. Keep the APK release, firmware release and GMS certification target separate. Ask only for missing facts, and keep different versions and confirmed customer chains in their own scopes. Independent documents and standalone work use their own names.

Set the optional project field `product_variant` only when the member or a
structured source identifies the product. Use it on today's work and
tomorrow's project plans. For example, `TVI2343R A12（海信）` can have separate
`Soundbar` and `全息屏` rows. Keep the product separate from the customer,
Android version and App name. Omit it if unknown. Earlier reports can omit
both Android version and product. Use them as written; confirm a missing
identity only for the current scope when it matters. Confirm the product for each
row independently and show it as `产品` when present.
For one App that runs on multiple Android versions or products, keep its App
identity. Record common work once. Use separate delivery rows for independently
tracked adaptations.

Before running `--prepare`, `--upload`, or `--submit-latest`, first decide
whether the work is project-bound, a non-project document, or other non-project
work. All project-bound types require a recognized project, version and direct customer.
Non-project Doc requires a document name; non-project Other requires a work
name. GMS also requires its project version and customer. Only when
neither a valid project scope nor a valid standalone scope can be established should Codex stop
and reply:

```text
请补齐项目名、项目 Android 版本、客户中缺失的字段。
例如：TVE1086U｜Android 版本：A16｜客户：青鸾云
有客户的客户时再加一栏，例如：TVE1091U｜Android 版本：A17｜客户：AOC｜客户的客户：福建移动高清

建议后续按正确流程开展：先创建项目，再在项目下创建开发会话。

如果本次工作是独立文档整理，请改为提供具体文档名称，例如：
Doc，Android Framework Orchestrator 功能介绍文档。
```

This fallback requests only the minimum project or document identity needed by
the daily report. Do not ask for weekly fields such as project role, requirement date,
requirement source, project total, or remaining count. After the member supplies
the identity, continue daily generation.

If identity exists but the evidence still cannot resolve the scope, ask only:

```text
请确认这项工作属于 Patch、App、GMS、Doc 还是 Other；如果挂靠项目，请提供项目和客户；如果是 App，请提供 App 名称；无项目文档请提供文档名称，其他无项目工作请提供具体工作名称。
```

Do not put raw commands, plugin cache paths, Codex session names, JSON fragments, shell output, package keys, case ids, or source paths into UI display fields. If evidence is missing, write clear human text such as `需补充`, not fabricated facts.

`reports/daily.md` and `report_view.json` are deterministic views of the same
normalized facts. A render-binding evidence file covers both outputs and the
fact hash. Never repair only Markdown or only JSON; update the facts and
regenerate. `--prepare` returns failure when local validation fails,
`--submit-latest` revalidates before HTTP, and an invalid report must not be
described as successfully generated or submitted.

An explicit report request or a member-configured recurring task authorizes generation within its stated scope. A scheduled task such as "each workday, summarize today's records, generate and retain a daily report, do not submit" is continuing authorization; do not ask again on each scheduled run. Derive this run's date and pass only the needed `--session-consent` fields (`work_summary`, `command_summary`, `project_hint`, and `work_scope_hint` normally). Add `patch_discovery` only when needed; it requires `project_hint`. Do not read sessions without an applicable request or scheduled instruction. Complete `--daily-facts` input is used directly without reading sessions or requiring session-consent flags; Codex must include the actual work items in that facts file, not ask the member to edit JSON. Keep the existing date/field limits and privacy checks whenever sessions are read.

Partial daily facts may use the existing single-project work-item fallback only
with authorized session access for this run; the facts file itself is not consent.

Generation is not submission or revision authorization. A generate-only task calls `--prepare`, returns the report content/link, and must not call `--upload`, `--submit-latest`, or a replacement option. Submit or revise only when explicitly included in the member's instructions. Project paths, branches and Git output may identify a project, never a customer. Use the member's same-line declaration (for example `TVI2343R｜Android 版本：A16｜客户：海信`) or structured facts for version and customer identity; do not convert an inferred candidate into "confirmed identity".

## Commands

```bash
python3 "scripts/akbs_daily_report.py" --profile <member_alias> --session-consent --session-field work_summary --session-field command_summary --session-field project_hint --session-field work_scope_hint --prepare
python3 "scripts/akbs_daily_report.py" --profile <member_alias> --submit-latest
python3 "scripts/akbs_daily_report.py" --profile <member_alias> --daily-facts "$CODEX_HOME/artifacts/akbs-member-ops/daily-facts/<report-date>.json" --prepare
python3 "scripts/akbs_daily_report.py" --profile <member_alias> --session-consent --session-field work_summary --session-field command_summary --session-field project_hint --session-field work_scope_hint --prepare --replace-daily-run-id <old_run_id>
```

Future dates are blocked. For a date with no existing effective report, the first
submission is ordinary when submitted by its deadline and is a late submission
when submitted after the deadline. If an effective daily report already exists,
every later version is a revision, never a late submission, even when revised on
a later date. Require the member to request that revision explicitly and target
the current effective run with `--replace-daily-run-id`; retain the old version
in history.

For punctuality and scoring, use the server deadline policy and the first valid
server receipt, not package generation time or the curation run time. Daily
reports dated 2026-10-29 onward are due by that day's 24:00, before the next
00:00, in Asia/Shanghai. Earlier report dates retain their original 20:00 cutoff;
later submission or revision does not move them to the new rule. Do not add a
member-side cutoff calculation or change existing report points.

## 核对验证范围

日报预览时，检查 local_check.warnings。若验证记录提到其他机型，在正文之外就该条向成员核对实际测试机及目标机状态。已明确是移植来源、对比机或目标机待测时沿用事实，不要求补填新字段。只在有实测依据时写目标机通过。不要把本地提交、单编部署写成整机已集成或客户已验收。修改事实后重新生成。
