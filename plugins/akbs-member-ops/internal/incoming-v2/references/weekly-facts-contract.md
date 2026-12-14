# Weekly Work Facts Contract

Before creating or replacing any weekly facts file, run
`akbs_member_setup.py preflight-install-family` and require exit 0 with JSON
`status=PASS`. Do not write facts first and rely on a later prepare/doctor gate.

Select by the Monday in the report period. Use `confirmed_work` for Patch/App
reports from 2026-12-21, including revisions of those weeks. Through 2026-12-20,
use the existing explicit v6 layout, even for a late first submission or revision.
Never turn an old project into a new opening merely because its first role-based
week has arrived. Preserve its confirmed balance once via `carry_in`. Collect current
effective daily and weekly facts before asking the member. Ask only for
missing facts or decisions that the available evidence cannot settle.

Daily `tomorrow_plan` rows are plan context, not weekly progress evidence. A
scope present only in a daily tomorrow plan does not enter `projects[]`,
`documents[]`, or `standalone_work[]` in the weekly facts. The latest plan may
be attached only to a matching scope already proven by actual daily work or the
effective previous-week ledger.

Write the completed JSON under:

```text
$CODEX_HOME/artifacts/akbs-member-ops/weekly-facts/<week-range>.json
```

Do not write runtime facts into the plugin, skill, or plugin-cache directory.

## Patch 和 App 的填写方法

旧周报按原模板查看、补正和汇总。不得根据旧稿重建新版清单，或要求成员按新规则重交。
旧项目第一次使用新模板时，先把上次总数、Android 剩余及 BSP 跟踪数列给主责核对。
确认后只在新一周的 `confirmed_work.carry_in` 中记录当周期初值，不修改旧周报。
例如 Patch 用 `{"total":{"bug":5,"demand":2},"remaining":{"bug":2,"demand":1},"bsp_pending":{}}`，
App 用 `{"total":7,"remaining":3}`。切换时不填 `initial`，不追算首批和累计新增。
后续由系统结转。协作无需核对项目数字。

同一范围由协作转为主责时，请先与原主责核清上周末项目总数、剩余、适用的 BSP 跟踪数，以及项目的原始需求日期和来源。本周明确填主责、原始日期及来源，用一次 `confirmed_work.carry_in` 记录项目结转数。不要填 `initial`、`baseline`，不要沿用个人剩余或把协作包当作项目基线。仅在原主责明确确认后，才在这次的 `carry_in` 中多写一项 `"confirmed_by":"原主责"`。不能自动勾选或根据个人记录推断。未交接清楚时保留草稿。

草稿里的 `weekly_role_draft` 表示此项仍待核对，不能带进正式事实。有剩余工作时，先从同一客户、产品、系统版本和应用的记录里整理尚未完成的下一步，交成员核对后写入 `next_week_plan`。缺少依据时只问具体下一步，不把“继续推进”当成计划。协作只核对自己的计划。

- 每个项目按型号、Android 版本、客户、下游客户、产品类型、工作类别区分。App 另填应用名。范围明确时沿用原记录。首次参与时确认范围和角色。需求时间和来源由主责确认。协作不需要填写这两项，系统仅从已确认事实或同范围、同角色的有效记录继承，可各自省略确实不明的字段。
- 需求来源填 CR、TL、PM、TE、BSP。PM、TE、BSP 可加姓名，如 `TE（姓名）`。保留项目原始来源，后续新增事项分别写明实际来源。姓名只在明确提供时填写。
- 主责首次建账时把当周确认纳入的全部事项计入 `initial`，`additions` 填 `[]`。后续各周省略 `initial`，在 `additions` 中按来源填写本周新增。没有新增时明确填 `[]`。其余变化按需写入 `changes`，包括重新打开、无需修改关闭、移出、转 BSP 和 BSP 关闭。
- `completed` 只列本人本周完成的事项。主责的 `remaining` 列项目剩余事项，包含已交给其他成员处理的工作。协作的 `remaining` 只列本人仍在处理的事项。两项清单都要提供，空清单写 `[]`，有剩余要列下周计划。重复反馈的同一事项只写一次。
- Patch 的每一项都写 `type` 和 `text`，类型选 `demand`、`migration` 或 `bug`。App 直接列文本，初始数量和新增数量用整数。协作只提交个人清单，无需主责或其他成员的结果。
- 使用 `confirmed_work` 时，数量、`ledger` 和 `weekly_tracking` 由系统生成。不要再写旧式手填数量、`completed_items` 或 `remaining_items`。其他字段如 `key_points` 和 `next_week_plan` 仍放在项目行。
- 同一项目以前未填产品、本周补上产品时，先核对确实属于原清单。必要时用 `confirmed_work.baseline` 指向原有效包，如 `{"package_key":"原有效包键","week_range":"20260525-20260531"}`。必须使用实际返回的包键和周期。普通匹配省略此字段。

首周主责和首次参与的协作示例（两个独立项目）：

```json
{
  "schema": "akbs-weekly-work-facts-v6",
  "week_range": "20261221-20261227",
  "projects": [
    {
      "project": "TVE1001M",
      "project_version": "A16",
      "customer": "示例客户甲",
      "work_type": "Patch",
      "project_role": "主责",
      "requirement_date": "2026-12-01",
      "requirement_source": "TL",
      "confirmed_work": {
        "initial": {"demand": 1, "bug": 1},
        "additions": [],
        "completed": [{"type": "bug", "text": "修复图标重叠，横竖屏切换通过。"}],
        "remaining": [{"type": "demand", "text": "桌面布局锁定待开发。"}]
      },
      "key_points": ["首版已交测试。"],
      "risks": [],
      "dependencies": [],
      "next_week_plan": ["完成桌面布局锁定。"]
    },
    {
      "project": "TVI1002R",
      "project_version": "A16",
      "customer": "示例客户乙",
      "work_type": "App",
      "app_name": "示例播放器",
      "project_role": "协作",
      "confirmed_work": {
        "completed": ["完成播放列表排序，真机验证通过。"],
        "remaining": ["本地播放进度保存待验证。"]
      },
      "key_points": ["无"],
      "risks": [],
      "dependencies": [],
      "next_week_plan": ["验证退出后能否恢复播放进度。"]
    },
    {
      "project": "TVE1065M",
      "project_version": "A16",
      "customer": "韩富友",
      "work_type": "GMS",
      "project_role": "主责",
      "requirement_date": "2026-12-01",
      "requirement_source": "TE",
      "gms_release_type": "IR",
      "gms_target": "A14",
      "gms_cycle_status": "active",
      "gms_current_stage": "submission",
      "gms_self_test_round": 3,
      "gms_self_test_result": "passed",
      "gms_submission_count": 1,
      "gms_submission_result": "under_review",
      "week_summary": "完成第 3 轮自测并发起第 1 次正式送测。",
      "completed_items": ["完成第 3 轮自测"],
      "remaining_items": ["等待正式送测结果"],
      "key_points": ["最新自测结果已通过"],
      "risks": [],
      "dependencies": [],
      "next_week_plan": ["跟进第 1 次正式送测结果"]
    }
  ],
  "documents": [
    {
      "work_type": "Doc",
      "document_name": "Android Framework Orchestrator 功能介绍文档",
      "week_summary": "本周完成功能介绍文档整理并进入评审。",
      "completed_this_week": 1,
      "remaining": 0,
      "completed_items": ["整理组件职责、调用流程和使用边界"],
      "remaining_items": [],
      "key_points": ["统一组件职责和使用边界"],
      "risks": [],
      "dependencies": [],
      "next_week_plan": []
    }
  ],
  "standalone_work": [
    {
      "work_type": "Other",
      "work_name": "团队共用 GMS ATS 环境搭建",
      "week_summary": "完成双 Worker 压测并进入分片联调。",
      "completed_this_week": 1,
      "remaining": 1,
      "completed_items": ["完成双 Worker 压测"],
      "remaining_items": ["跨 Worker 分片联调"],
      "key_points": ["无"],
      "risks": [],
      "dependencies": ["依赖分片能力"],
      "next_week_plan": ["继续联调"]
    }
  ]
}
```

次周续报时，以上一个 Patch 项目为例。沿用原项目身份，将以下内容放入该项目的 `confirmed_work` 中，并更新项目行里的下周计划。此例收到测试反馈的两个新问题，原来的桌面布局锁定功能已完成。

```json
{
  "additions": [{"source": "TE（姓名）", "counts": {"bug": 2}}],
  "completed": [{"type": "demand", "text": "完成桌面布局锁定并通过验证。"}],
  "remaining": [
    {"type": "bug", "text": "快速切换后状态栏闪烁。"},
    {"type": "bug", "text": "锁屏返回时图标错位。"}
  ]
}
```

## 兼容和校验规则

- `week_range` must equal the generated weekly period.
- `projects[]`, `documents[]`, and `standalone_work[]` are arrays; at least one
  must be non-empty.
- `project` must be a recognized TVD/TVE/TVA/TVI company project.
- `project_version` is the required, confirmed Android system version of the project, including for App rows, written as A16 or A17. Keep APK, firmware and GMS certification versions separate.
- `customer` is the required direct customer. Optional `downstream_customer`
  means the direct customer's customer.
- `product_variant` is the optional confirmed product name as a string. Trim
  surrounding whitespace. An empty value is equivalent to omission. Identity
  ignores letter case and display preserves the supplied spelling.
- Project `work_type` is `Patch`, `App`, `GMS`, `Doc`, or `Other`; the five visible categories
  are `Patch`, `App`, `GMS`, `Doc`, and `Other`. `App` requires `app_name`;
  other project types must not provide it. Current GMS rows require release
  type, target, cycle status, current stage, self-test round/result, and formal
  submission count/result.
  GMS/Doc/Other project rows do not carry Patch/App total or ledger fields.
- Each scope appears once. The project, version, direct customer, known downstream customer and stated product identify the project scope. Work type, App name and GMS release/target keep their existing distinctions. Plans and ledger totals stay in their matching scope. A historical row without a version may provide the baseline only when the matching scope is unambiguous. A single matching prior scope with an empty downstream customer continues its existing ledger when the customer is added.
- A non-project document belongs in `documents[]`, uses only `work_type=Doc`,
  and requires `document_name`. Other non-project work belongs in
  `standalone_work[]`, uses only `work_type=Other`, and requires `work_name`.
  GMS is always project-bound. Project/customer/App fields are forbidden in
  both non-project arrays. Historical `Document` normalizes to `Doc`.
  Non-project work does not require project
  role, requirement date, requirement source, or project total.
- Non-project `completed_this_week` and `remaining` are non-negative integer work
  counts. Positive counts require matching item arrays, and positive remaining
  requires `next_week_plan`.
- Normalized project rows require a project role. Legacy rows, lead rows and
  other work types retain their existing date/source requirements. New Patch/App
  collaborator rows may omit unknown date and source individually. Record either
  field only when confirmed evidence or matching effective history provides it.
  Dates use YYYY-MM-DD and sources use CR/TL/PM/TE/BSP.
- For Patch and App, `completed_this_week` and `remaining` are generated
  from the two confirmed lists. Legacy count-based rows supply them directly.
  GMS/Doc/Other project rows use progress and item arrays.
- GMS self-test rounds and formal submission attempts are independent
  cumulative facts. Several self-test rounds may precede one submission; the
  first submission may pass. A submission stage requires the latest self-test
  result `passed`; when submission returns, switch the current stage back to
  `self_test`. Keep discovered problems and fixes in ordinary progress/item
  arrays rather than inventing a processing-cycle or issue subsystem.
- The normalized main carries `requirement_structure` for Patch or integer
  `work_total` for App. Collaborators omit project totals.
- Patch 项目总量、本周完成和 Android 当前剩余只使用 `demand`、
  `migration`、`bug`。`BSP` 是责任状态，不是事项类型；转 BSP 后保留原始
  需求/移植/Bug 分类，并写入 `ledger.bsp_pending`。
- `需求` means a customer requirement the team has not implemented before;
  `移植` means reusing or porting a requirement already implemented before;
  `Bug` means defect work.
- The generated v2 `ledger` remains required in every normalized v6 Patch/App
  project. Older count-based inputs provide it explicitly. New inputs use
  `confirmed_work`; the plugin builds the ledger.
- A main row for a new scope uses `opening=true`, provides the initial total,
  and leaves the baseline fields empty. Existing scopes use `opening=false`
  and bind `baseline_package_key` and `baseline_week_range` to the actual
  effective report for each matching Patch/App scope. The four complete weeks
  before the target week are checked newest first. A versionless legacy row
  can be selected only where it is unambiguous. If a current scope has no
  match and the member identifies an earlier period, pass
  `--ledger-history-period YYYY-MM` or `--ledger-history-period YYYYMMDD-YYYYMMDD`
  to the same command. A month includes weeks that touch it. An explicitly
  named period does not override a recent match or resolve ambiguous scope
  identity. A historical row may omit the Android version, the product, or
  both. If the member confirms that it is the same ledger, bind its actual
  effective package and week as above. For a named product, the latest available
  row of an unnamed ledger needs that explicit link. A legacy ledger can be
  inherited only once, even if it appears in several weekly reports. Keep a
  known existing scope pending if no report can be verified.
  Use `opening=true` only for a confirmed new scope.
- For one App that runs on multiple Android versions or products, keep its App
  identity. Record common work once. Use separate delivery rows for independently
  tracked adaptations.
- Only the main may provide non-zero ledger changes. Collaborators keep every
  change at zero and report only personal completion and remaining work.
- For new rows the plugin derives `project_completed` from the prior open
  items (or opening list), changes and the main's confirmed remaining list.
  The team reporter checks this against the sum of all submitted personal
  completions. Legacy rows retain the explicit main-confirmed total.
- `added` increases project total and Android remaining. `reopened` increases
  Android remaining without changing total. `closed_without_change` closes an
  accepted item without counting it as Android completion. `removed` removes
  an open duplicate/invalid/out-of-scope item from both total and remaining.
  `transferred_to_bsp` removes work from Android remaining and adds it to BSP
  tracking. `bsp_closed` closes BSP-tracked work without adding Android
  completion.
- Existing-scope totals and remaining counts are calculated and checked as:

```text
current total = previous total + added - removed
current Android remaining = previous Android remaining + added + reopened
                            - project_completed - closed without change
                            - removed - transferred to BSP
current BSP pending = previous BSP pending + transferred to BSP - BSP closed
```

- Explicit legacy v5/v4/v3 facts may open a scope only when no previous scope exists.
  They cannot replace an existing scope because that would bypass the selected
  historical baseline. Use v6 for an existing scope.
- Automatic rolling writes unmatched existing-scope work to
  `weekly_fact_sources.scope_change_candidates`. Ask the main to classify only
  those exact items before producing v6 facts.
- A positive count line must contain at least one positive `demand`,
  `migration`, or `bug`.
- Zero categories may be omitted. The generated line total is always the sum
  of its categories.
- Old `custom` or `定制` counts are invalid. They cannot be split into
  `需求` and `移植` automatically; the member must confirm the split.
- App ledger changes use non-negative integers. App does not support BSP
  tracking. Patch and App quantities are never added together.
- `key_points` records external project news, scope changes, or a key
  difficulty overcome this week. Use `["无"]` when there is none.
- Current effective daily `key_points[]` are merged and deduplicated by work
  scope as the default weekly key points. Do not carry the previous week's key
  points forward.
- Daily `dependencies[]`, legacy dependency keyword matches, and unresolved
  dependencies from the previous weekly report are candidates, not final
  weekly facts. Review `weekly_fact_sources.attention_review_candidates` with
  the member and write the confirmed current dependencies here. An explicit
  empty `dependencies[]` means the member confirmed that none remain.
- When completed or remaining count is positive, provide the corresponding
  item list. When remaining is positive, provide `next_week_plan`.
- When there is no next-week action, use `next_week_plan: []`. Do not use `无`,
  `暂无`, or another placeholder; the Markdown plan section omits that project.
- Markdown and `report_view.json` are regenerated from this same object. Do not
  repair only one representation.

Generate with:

```bash
python3 "<akbs-weekly-report skill>/scripts/akbs_weekly_report.py" \
  --profile <member_alias> \
  --weekly-facts "$CODEX_HOME/artifacts/akbs-member-ops/weekly-facts/<week-range>.json" \
  --prepare
```

If an earlier local package for the same week already exists, use the explicit
replacement option named by the duplicate guard.
