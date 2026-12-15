---
name: akbs-weekly-report
description: "Use to view 成员周报模板 (首周主责、续报主责、协作/次责) or to generate, revise, check, or submit a member personal weekly report package through AKBS incoming. Do not use for daily reports, patch packages, administrator summaries, or knowledge curation decisions."
---

# AKBS Weekly Report

Use this member-facing skill for personal 周报包（weekly report package） work. It answers one question: 这一周完成多少、还剩多少、风险和依赖是什么.

This skill owns the weekly command entrypoint `scripts/akbs_weekly_report.py`.
It routes to the shared member incoming v2 kernel, so member identity, server submission,
manifest protocol, replacement metadata, plugin version gate, session cache gate,
duplicate guard, and local validation remain shared with daily and patch intake. The old
umbrella `android_knowledge_intake.py ... weekly` command remains compatible for
legacy periods only. Always prepare, edit and submit role-based weekly reports
through this Skill's member entrypoint.

## 成员说“生成周报”时

按所报自然周的周一选模板。不要用生成日期、上传日期、工作日历的展示日或插件更新日期来选。

- 截至 2026-12-20 的周报沿用原格式。补交、修订也一样。保留原来的“本周概况、项目详情、下周计划”。沿用原来主责确认项目全员完成数、协作确认自己完成和剩余的规则，以及原来对需求日期和来源的要求。不要把新版确认字段补到这些周报里。
- 2026-12-21 至 12-27 是首个新格式周期，此后同样处理。每个 Patch / App 分别选[首周主责、续报主责、协作](references/weekly-templates.md)。老项目第一次按新格式填报仍是续报，先向主责列出上次总数、Android 剩余、BSP 跟踪，核对后结转。不清楚历史初始数和累计新增时只报可核实的项目总数，不能把旧总数当成首批清单。GMS、Doc、Other 沿用原有进展规则。
- 成员不需要选模板、编辑文件或运行命令。先从这周日报和有效历史整理内容，按项目呈现。先用已有事实填好，合并询问尚不清楚的地方。首周主责核对初始清单，续报主责核对新增及来源，两者都核对个人完成和项目剩余清单。协作只核对自己的工作。不要让主责先去统计别人的完成数，不等另一人先提交。
- 成员说“这两项还没好”“这个是测试新提的”等，直接修改本次事实，保留其余项目。说法有歧义时只确认具体对应哪一项。移回剩余的事项不重复新增。同步重算概述、更新详情，并核对重点说明、风险依赖和下周计划，去掉已经不成立的判断。举例，首批清单中两项改回未完成时，不得保留“首批均已完成”。有依据的进展继续保留。
- 每次修改后重新生成并展示完整周报，指出改了哪些内容。允许反复修改。已生成、已检查、成员说“改好了”都不代表授权上传。等成员明确说“提交”再上传。切换周之前的修订沿用原格式和原提交路径。

### 新周报的预览和提交

用本 Skill 的 `scripts/akbs_weekly_report.py`。不要直接调用底层入口。生成或更正调用 `--prepare`，用确认过的工作重生成时传入 `--weekly-facts`。查看 `weekly_review.markdown`，将实际生成的完整内容给成员看。若 `ready` 为 false，说明需要补充的事实，保留草稿，不上传。就绪时由助手保留返回的日期、run_id 和 sha256，成员不用处理这些字段。

新周报只有在成员确认这次展示的版本并明确要求提交后，才用同一份 `weekly_review` 返回的参数提交。改过后旧稿不能再交。确认记录丢失、周次不明或内容不一致时重新展示，不能改用默认最新稿或 `--upload`。已经提交过的周报按下面的修订规则处理，保留历史。

新版周报开始修改时，本人该周的旧稿即失效。即使生成中途报错，也要先修正并重新展示全文，不能沿用上一次确认参数。只改一项时，用原有完整清单改动该项，保留其他项目、App、文档和独立工作。

若返回 `weekly_review.removed_scopes`，把少掉的内容逐项列给成员看。漏项直接恢复，不能自行删除。成员明确同意移除这些项或确认更名后，用完整修订清单、一个新的 run_id 重新 `--prepare`，并附上 `--confirm-removed-scopes <weekly_review.removal_token>`。该确认只适用于这一次列出的范围。助手保管参数。仍需展示新稿，等成员另行确认提交。

## 查询周报模板

When a member asks for a 周报模板, 示例, or an explanation of how to fill one
in, return the requested section of [成员周报模板](references/weekly-templates.md)
from the installed Skill. A template query is local help. It reads only the
bundled guide and does not select a member, read reports, generate, or submit.
Use the weekly entry point directly if shell output is preferred.

```bash
python3 "scripts/akbs_weekly_report.py" --templates
python3 "scripts/akbs_weekly_report.py" --templates opening       # 首周主责
python3 "scripts/akbs_weekly_report.py" --templates main          # 第二周及以后主责
python3 "scripts/akbs_weekly_report.py" --templates collaborator  # 协作、次责
```

## Active Install Family

Before reading report inputs, writing direct weekly facts, generating a package, or
performing any check/prepare/submit action, run:

```bash
python3 "../akbs-member-setup/scripts/akbs_member_setup.py" preflight-install-family
```

Only pure `--help` or a standalone `--templates` help query may bypass it. Continue only on exit 0 with JSON `status=PASS`.
This check must happen before creating a weekly-facts file; a later CLI doctor cannot
retroactively authorize an earlier write.

## Boundary

- Owns personal weekly generation, `reports/weekly.md`, `materials/display/report_view.json`, weekly period rules, explicit weekly revision, and weekly submission.
- Does not generate daily reports, patch packages, administrator summaries, curation decisions, database writes, knowledge repository writes, or UI changes.
- Weekly reports are progress archives only. They do not become knowledge repository materialization candidates.

## Report Model

Daily reports record what happened today, how the member handled it, and the
current result. Weekly reports do not repeat daily execution details. They
summarize the week around project progress: completed count, remaining count,
risks, dependencies, and next-week closure plan.

The weekly period is Monday through Sunday, inclusive. Include current
effective daily reports on both boundary dates; a late upload date does not
redefine the reporting period or exclude Monday's report.

Weekly facts are resolved in this order:

1. Current effective daily reports for the target week from the member AKBS API.
2. For each current Patch/App scope, take the latest matching effective ledger
   in the four complete reporting weeks before the target week. A week without
   work for that scope can omit it. An older ledger only supplies the baseline
   of a current scope and does not add historical work to this week's report.
3. Local `submitted` report packages as an offline fallback, with replacement
   leaves taking precedence over the reports they supersede.
4. Sanitized Codex session summaries only as an authorized fallback when no
   effective report source exists. Normal history-based generation does not
   read local sessions.

自 2026-12-21 所属周起，先按本周实际工作匹配项目，再核对上周遗留。
已收尾且本周没做的项目不再列出，也不让成员重复确认。仍有剩余、BSP 跟踪
或 GMS 周期未结束，但本周没有处理记录的，标明上周结转，核对是否有变化。
不能把上周计划写成本周进展，也不能凭日期推断停滞。
成员有明确的独立职责记录时，Camera 调优用对应项目的 Other，GMS 单独记录。
普通成员的相机开发照日报原类型处理，不能按关键词改类。

新模板从日报整理 Patch 和 App 时，同一型号、客户链、Android 版本、工作类型和应用下，
只出现一个明确产品的，未填产品的日报归入该产品。结合上周记录仍有多个可能的，
保留未归属的事项，请成员指明。不能根据明日计划推断产品。
同一范围内有明确编号的事项按最后一天的状态列一次。例如周一写“#318 排查中”，
周三写“#318. 修复并验证”，只算完成一项。重新打开的问题仍算未完成。
成员确认的清单里同一编号有冲突时，先核对再提交。不同产品、不同 App 分开算。
检查修改稿时，之前预览里新增但尚未确认的项目和应用也要保留。

同型号拆成多个产品时，先确认未标产品的旧记录归属。续报的产品用
`confirmed_work.baseline` 指明原包和周次，第一次切换时核对结转数。
旧记录只能使用一次。另一个确属新开的产品单独填写 `initial`，排列顺序不限。

Current daily rows carry project-bound Patch/App/GMS/Doc/Other scopes,
non-project Doc scopes, and non-project Other scopes. Preserve the owning array when rolling daily work into the weekly ledger;
do not classify by item wording. Historical daily rows without scope remain
readable, but they do not prove `work_type`, so ask the member for that missing
weekly fact.

Current daily reports also carry a separate `tomorrow_plan`. It is planning
context only, never evidence that work started or progressed during the week.
A tomorrow-only project, document, or standalone scope must not create a weekly
progress row, completion count, remaining count, or project total. Its
`plan_items[]` may become the latest next-week plan only when the same work
scope already exists in this week's actual daily records or the effective
previous-week ledger. Historical nested `tomorrow_focus[]` is read only as the
legacy equivalent of that planning context.

Current daily rows also carry optional `key_points[]` and `dependencies[]`.
Merge and deduplicate this week's key points by work scope instead of carrying
last week's key points forward. Treat daily dependencies, legacy keyword
matches, and unresolved dependencies from the previous weekly report as
candidates only. List those candidates from
`weekly_fact_sources.attention_review_candidates` and ask the member which ones
remain valid before submission. The confirmed weekly `dependencies[]` wins;
never silently publish or discard an unconfirmed dependency. Historical daily
rows without these arrays may use the existing keyword scan only as a candidate
source.

Do not count Codex sessions as requirements. If the effective reports cannot establish the facts required for that role,
local check must identify those fields. The lead confirms the first requirement date, source, and opening scope or changes.
For collaborators, inherit date and source from confirmed facts when available and omit any unknown field. Never ask a
collaborator for either field, including when reviewing the first draft. Ask only about missing facts relevant to the
member's role. Write an `akbs-weekly-work-facts-v6` JSON file under
`$CODEX_HOME/artifacts/akbs-member-ops/weekly-facts/`, and regenerate
with `--weekly-facts`. Read `../../internal/incoming-v2/references/weekly-facts-contract.md`
when this fact-completion path is needed. Do not ask the member to repair a
large part of generated Markdown manually.

Use `需求`, `移植`, and `Bug` as the three business categories; do not retain a
`定制` parent category. `需求` means a customer requirement the team has not
implemented before. `移植` means reusing or porting a requirement already
implemented before. A migrated Bug fix remains `Bug`. `BSP` is a responsibility
state, not a business category: keep the original `需求`、`移植` or `Bug` type,
remove transferred work from Android remaining, and show it separately as
`BSP 跟踪`. Old `定制` totals cannot be split automatically; ask the member to
confirm `需求` versus `移植`.

## Patch and App reporting

From the week of 2026-12-21, use `confirmed_work` in v6 weekly facts for Patch/App submissions.
Keep the original format on historical reviews and corrections. Never rebuild a
past week with new confirmation rules. A first generation with current daily reports and effective history produces a
draft. If local-check lists pending `confirmed_work`, show the member the
affected scopes and the candidate items. Use the confirmed facts to generate the
final package with `--weekly-facts`. A draft with outstanding confirmation
cannot be submitted. Legacy revisions retain their original layout.
Follow [report rules](../../internal/incoming-v2/references/report-rules.md)
and the [weekly facts contract](../../internal/incoming-v2/references/weekly-facts-contract.md).
The three worked examples live in [成员周报模板](references/weekly-templates.md).
Keep review labels in the examples only. A row marked `weekly_role_draft`
remains pending. Never copy this marker or unconfirmed counts into final facts.
For unfinished work, first suggest next steps already recorded for the
same customer, product, version and app. Confirm they still apply to the
remaining items. If no action is known, ask only what the member will do next.
Write confirmed actions under `next_week_plan`, never infer a commitment
from a generic placeholder or copy a completed action from last week.

- On first participation, confirm the project identity and role. The leader
  confirms the actual requirement date and source. The collaborator checks
  only personal work. Carry forward verified date and source from the same
  scope and role when available and omit unknown collaborator metadata.
- On opening, include every item accepted that week in `initial` and leave
  `additions` empty. Starting with the next week, the main confirms changes
  by source, including newly accepted items and any reopenings,
  withdrawals, items closed without changes, BSP transfers or BSP closures.
  Reopening a known issue changes remaining work without adding another issue.
- From real weekly evidence propose this member's completed items, verification
  results, key points, active dependencies and plans. The main checks the
  project remaining list. The collaborator checks only their own remaining
  items, and passes any newly discovered work to the main for classification.
  Neither role needs the other members' submission or completion totals.
- Each confirmed item counts once. Preserve its type and identity across
  weeks. Coalesce repeated daily progress on the same item. If evidence does
  not identify the item or its status, ask the member to clarify it.
- Preserve the original date and source when new feedback arrives. Use CR,
  TL, PM, TE or BSP. Only PM, TE and BSP accept an optional name in parentheses
  (e.g. `TE（姓名）`). An addition records its own source.
- Show 本周变化 before totals. On first registration show 初始清单. For later
  main rows show 项目总数, including initial scope, cumulative additions and any
  cumulative removals when verified. With partial history show the known total
  alone. Always label the member's work 个人完成. Show 项目剩余 only for the main.
  A collaborator overview contains the heading, 项目角色 and 个人完成.
- Render an overview, project details (完成事项、剩余事项、重点说明、风险 / 依赖),
  non-project Doc/Other when present, then 下周计划. In each section use the
  same heading: `Patch｜**项目型号**｜客户 → 客户的客户｜Android 版本｜产品类型`,
  omitting absent optional fields. For App, use `App：应用名` in place of Patch.
  Bold only formal project names in Markdown, including prose. Structured
  fields stay plain text.
- Existing views without `weekly_tracking` retain their historical layout
  (本周概况, 本周完成, 当前剩余) and ledger checks. Preserve the original bytes
  when validating a bound historical package.
- When an existing project first switches to this layout, show the previous
  total, Android remaining and applicable BSP pending to the lead for a
  one-time check. Store only the confirmed starting values in
  `confirmed_work.carry_in`. Never infer initial or cumulative figures from
  legacy records. A collaborator never needs to confirm this handover.
- When a collaborator takes over as lead, confirm the original project
  requirement date and source, and the project-wide opening balances for
  this week with the outgoing lead. Use `confirmed_work.carry_in`
  once, including `confirmed_by: "原主责"` only after explicit confirmation.
  Never infer or prefill that confirmation. Never treat a personal balance as the project total, reference a
  personal package as the project baseline, or mark this as a new opening.

The five visible categories are exactly `Patch`, `App`, `GMS`, `Doc`, and
`Other`. Every project-bound category uses `projects[]`. `Patch` means system
source customization normally delivered as patches. `App` means application
or demo development and requires `App 名称`. Preserve the scope resolved by the
daily workflow; do not reclassify it from weekly item wording. Ask the member
only when the daily source is missing, conflicting, or lacks the App name.

GMS project rows use release type + Android target version in `A<digits>` form
(for example `A14`), cycle status, current self-test or
submission stage, cumulative self-test round/result, cumulative formal
submission count/result, weekly progress, key points, risks, dependencies, and
plans without Patch/App totals. Self-test rounds and submissions are
independent; submission requires the latest self-test result to have passed,
and a returned submission moves the stage back to self-test. Keep problems and
fixes in normal weekly progress items. Project-bound Doc and Other
also use progress details without Patch/App totals. A non-project Doc uses
`documents[]/document_name`; a non-project Other uses
`standalone_work[]/work_name`. GMS is never non-project. Historical `Document`
remains readable as `Doc`.
Never add GMS, Doc, or Other counts to Patch/App project demand totals.

Use `主责` or `协作` for `项目角色`. A required `需求时间` is YYYY-MM-DD.
The structured `需求来源` code is one of `CR`, `TL`, `PM`, `TE`, or `BSP`.
Patch counts use `需求`, `移植`, `Bug` and omit zero categories. App uses
plain counts plus its required App name. Use one block per scope.
Write 重点说明 for external news, a change affecting delivery or a key
difficulty overcome. Keep risks and dependencies separately in the facts.

Generate the same-source UI read model at `materials/display/report_view.json`. Required weekly payload fields include `schema=akbs-report-view-human-v1`, `report_type=weekly`, `week_range`, `display_date`, `material_name`, `material_summary`, `projects[]`, `documents[]`, and `standalone_work[]`; at least one array must be non-empty. Patch/App project rows keep the existing total and ledger fields. GMS project rows carry the minimal release/target, cycle, self-test, and submission facts plus progress, key points, risks, dependencies, and plans without Patch/App totals. Project GMS titles are `项目 版本号 客户｜GMS：送测类别（目标版本）`; `display_name`, `model`, `work_name`, and `document_name` never replace that identity. Project-bound Doc/Other are progress scopes. Non-project Doc and Other use their own arrays and concrete names.

Weekly card identity is not the week range. `material_name` must preserve the
customer chain, such as `TVE1086U A16（青鸾云）` or
`TVE1091U A17（AOC → 福建移动高清）`; multiple projects must keep each project
paired with its own customer chain. Standalone documentation uses
`Doc：<文档名称>`. `material_summary` must summarize each project's or
document's weekly completed and remaining state. The current read model emits
`material_name`, `material_summary`, `projects`, and `documents`; it does not
emit `display_title`, `ui_card`, `one_line_summary`, `project_ledgers`,
`weekly_progress_summary`, or `weekly_detail_sections`.

Each project row requires the project name, the confirmed `project_version`, and direct `customer`. Fill `downstream_customer` when the customer's customer is known. Record the Android system version of the project, including for an App, as A16 or A17. Keep the APK release, firmware release and GMS certification target separate. Resolve missing values in the structured facts.
Complete the structured weekly facts and regenerate so `reports/weekly.md` and
`report_view.json` remain the same-source views of one fact set. Any management-side
aggregation happens outside the member workflow and should not be exposed as a
member responsibility. Direct and downstream customer aliases must be resolved
within their own levels, never across the customer chain.

Set the optional project field `product_variant` only when the member or a
structured source identifies the product. For example, `TVI2343R A12（海信）`
can have separate `Soundbar` and `全息屏` rows. Show it as 产品类型 at the end of the new heading when present.

Use one `projects[]` row per project, Android version, direct customer,
downstream customer, product (if stated) and work scope. App adds `app_name`;
GMS adds release type and target. Record the role, counts, risks and next-week
actions in their own scope. Match daily work, plans and prior weekly baselines
only within the same product. A historical report may omit the version,
the product, or both. Read its original totals unchanged. Keep its named values
if present. When the member confirms that an unnamed historical row and a
named current row are the same ledger, set the optional
`confirmed_work.baseline` to the actual `package_key` and `week_range` of
the matching prior package. The generated ledger retains `baseline_package_key`
and `baseline_week_range`. Ask only about the affected scope if the link is
uncertain. One historical row can be inherited only once. When a sole matching
ledger gains a downstream customer,
continue that ledger with its existing totals. Keep feature names within work
items. Validation checks the canonical project, customer chain, product,
work scope and alignment with source evidence.
Generation and `--submit-latest` reject conflicts before HTTP.
An absent next-week action is an empty `next_week_plan[]`; do not write `无` and
do not render that project's block under `下周计划`.

`reports/weekly.md` and `report_view.json` are deterministic views of the same
normalized weekly facts. `report_render_binding` binds both files to the weekly
fact hash. Never repair only one file. Update the facts and regenerate.
`--prepare` returns failure when local validation fails, and submission always
revalidates before HTTP.

For a continuing project, carry forward the last confirmed total, add new
items and deduct removals. For Patch, track BSP separately. Check the submitted
project remaining list against all members' completed work at team aggregation.
The `project_completed` field remains machine-only. New rows derive it from
the remaining list and confirmed changes. Legacy rows keep their explicit
value. Do not ask a new-format main to collect anyone else's totals.

The baseline package key and week range must identify the actual effective
report selected for each scope. Compare project, direct customer, Android
version, work type and App identity. Check weeks newest first. Accept a
versionless legacy row only if the available history and current scopes identify
it unambiguously. If its product is missing too, use the confirmed link above
to fill it. Keep different confirmed Android versions and products separate.
When the rolling four weeks have no match for an existing scope, ask the
member for the approximate historical week or month and repeat the same command
with only that period as a fallback. Bind to the effective report found for
that scope. If the match is still missing or ambiguous, ask only to clarify
that scope and keep it pending. A missing week never confirms a new opening.
A mismatch, an unexplained count gap, a total reset, or a
legacy explicit facts file targeting an existing scope blocks package creation
and therefore also blocks upload.
When automatic rolling finds work that does not match an item remaining in
the effective baseline, `weekly_fact_sources.scope_change_candidates` lists the exact items.
Ask the main only whether each candidate is added, reopened, removed, or already
covered; do not ask them to reconstruct the full report.

Before running `--prepare`, `--upload`, or `--submit-latest`, distinguish
project-bound work from non-project Doc and Other work. Every project row
requires a recognized project, version and direct customer. A non-project document requires
`document_name`; other non-project work requires `work_name`. Ask only for missing project identity fields when
the unresolved work is project work, and reply:

```text
请补齐项目名、项目 Android 版本、客户中缺失的字段。例如 TVE1086U｜Android 版本：A16｜客户：青鸾云。有客户的客户时另填一栏。
```

If it is non-project documentation, ask only for the concrete document name and
use `Doc`. If it is non-project, non-document work, use `Other` with a concrete
work name. Never create GMS without a company project, project version and customer.

The weekly display date is the last workday of the period, including official holidays
and makeup workdays from the bundled read-only work calendar. It requires no runtime
calendar request. Missing, damaged or uncovered-year data stops before package creation;
update the plugin rather than guessing Friday. An all-rest week retains the period-end
display fallback for explicit material, without creating a reporting obligation.
A late weekly submission still displays the weekly period date, not the upload day.

An explicit report request or a member-configured recurring task authorizes generation within its stated scope; a scheduled generate-only request does not need a new human request on each run. Use complete `--weekly-facts` or current effective daily reports/effective weekly history directly without reading local sessions or requiring session-consent flags. If no report source exists and the instructions authorize session-derived supplementary work, pass `--session-consent --session-field work_summary` for this run's exact week window. Add other derived fields only when needed; `patch_discovery` requires `project_hint`. If the available facts are incomplete, ask only for the missing business facts, not blanket access to sessions. Existing date/field limits and privacy checks remain mandatory when sessions are actually read.

Generation is not submission or revision authorization. A generate-only task calls `--prepare`, returns the content/link, and must not call `--upload`, `--submit-latest`, or a replacement option. Submit or revise only when explicitly included in the member's instructions. Paths, branches and Git output may identify the project but never establish its customer. Preserve same-line member declarations and structured scope facts; an inferred candidate is not a confirmed identity.

## Commands

```bash
python3 "scripts/akbs_weekly_report.py" --profile <member_alias> --prepare
# Report weeks starting on 2026-12-21 and later, only after review
python3 "scripts/akbs_weekly_report.py" --profile <member_alias> --date <weekly_review.date> --run-id <weekly_review.run_id> --submit-latest --review-sha256 <weekly_review.sha256>
# Earlier weeks, only after review
python3 "scripts/akbs_weekly_report.py" --profile <member_alias> --date <report-date> --submit-latest
python3 "scripts/akbs_weekly_report.py" --profile <member_alias> --session-consent --session-field work_summary --prepare --replace-weekly-run-id <old_run_id>
python3 "scripts/akbs_weekly_report.py" --profile <member_alias> --weekly-facts "$CODEX_HOME/artifacts/akbs-member-ops/weekly-facts/<week>.json" --prepare
# After an existing scope was not found in the four default weeks, use the member's period.
python3 "scripts/akbs_weekly_report.py" --profile <member_alias> --ledger-history-period <YYYY-MM-or-YYYYMMDD-YYYYMMDD> --prepare
```

Future periods are blocked. For a week with no existing effective report, the
first submission is ordinary when submitted by its deadline and is a late
submission when submitted after the deadline. If an effective weekly report
already exists, every later version is a revision, never a late submission,
even when revised in a later week. Require an explicit revision targeting the
current effective run with `--replace-weekly-run-id`; retain the old version in
history.

For punctuality and scoring, use the server deadline policy and the first valid
server receipt, not package generation time or the curation run time. The due
date remains the day after the week's last workday, no later than that Sunday.
When that original due date is 2026-10-29 or later, the cutoff is its 24:00,
before the next 00:00, in Asia/Shanghai; earlier due dates retain 20:00. Keep the
weekly period and contribution month unchanged. Do not add a member-side cutoff
calculation or change existing report points.

## 核对验证范围

新模板周报预览时，检查 local_check.warnings。若验证记录提到其他机型，在正文之外就该条向成员核对实际测试机及目标机状态。已明确是移植来源、对比机或目标机待测时沿用事实，不要求补填新字段。只在有实测依据时写目标机通过。不要把本地提交、单编部署写成整机已集成或客户已验收。修改事实后重新生成。主责首周开单仍有剩余时，不能声称首批清单全部完成。续报的新增或重开项单独判断，协作只对个人清单负责。
