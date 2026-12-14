# akbs-weekly-report

说“生成周报”就能先看稿。需要修改时可以直接说“把第二项移回未完成”，核对新稿以后再说“提交”。想查示例时说“查看周报模板”，也可以单独查首周主责、续报主责或协作。

按周报所属周选格式。2026 年 12 月 21 日起按以下三种情况填写。12 月 20 日及以前的周报，包括以后补交和修订的，继续用原格式。 切换时仍在做的项目沿用上次进度，主责核对项目剩余，协作只核对个人事项。

> GitHub 说明页。Runtime skill 文件位于 [../../../../plugins/akbs-member-ops/skills/akbs-weekly-report](../../../../plugins/akbs-member-ops/skills/akbs-weekly-report)。

成员可以对 Codex 说“查看周报模板”“查看首周主责模板”“查看第二周主责模板”或“查看协作周报模板”。[三个完整示例](../../../../plugins/akbs-member-ops/skills/akbs-weekly-report/references/weekly-templates.md) 标出了需要确认、核对和自动计算的内容。也可在 Skill 目录执行 `python3 scripts/akbs_weekly_report.py --templates`，加 `opening`、`main` 或 `collaborator` 查看单个模板。查模板仅使用本地插件文件，离线可用。

成员个人周报入口。它只负责生成、修订、检查和提交周报包（weekly report package），通过周报专用入口复用共享 incoming v2 内核和上传协议。成员侧不生成、不理解团队汇总报告；管理端汇总是管理员侧能力。

读取周报输入、创建/修改 weekly-facts 或执行生成、检查、提交前，必须先运行
`akbs_member_setup.py preflight-install-family`；只有返回码 0 且 JSON
`status=PASS` 才继续，后续 doctor 不能补授权此前的 facts 写入。

周报回答“这一周完成多少、还剩多少、风险和依赖是什么”。日报记录当天做了什么、怎么做、结果是什么；周报不复述每天流水，只做一周总结。新周报包生成：

- `reports/weekly.md`
- `materials/display/report_view.json`
- `materials/evidence/work_findings.json`
- `materials/evidence/weekly_fact_sources.json`

周报统计周期固定为周一至周日，起止日期都纳入统计；首次补交日期或后续修订日期都不改变报告所属周期，也不能导致周一日报被漏掉。周报事实优先读取 AKBS 中本周当前有效日报和上一周当前有效周报；API 不可用时回退到本机 `submitted` 包，并按修订链只选当前叶节点。Codex session 只补充有效日报未覆盖的事项，不能再把“一段会话”统计成“一项需求”。跨日长会话按消息日期和文件活跃时间补扫。

展示日期按包含节假日、调休的周期最后工作日计算，不改变自然周或截止规则。日历来自随插件分发的服务端只读数据，日期计算不新增联网；当前覆盖2026年。缺失、损坏或未覆盖年度时先更新插件，不猜周五、不生成错误包。全休周不新增应交；明确生成的材料仍用自然周期末日展示。

当前日报已携带项目范围、无项目 Doc 和无项目 Other 的数组归属。周报按该归属归并，不再根据事项文字重新猜类型；GMS 始终是项目范围。

日报顶层 `tomorrow_plan` 只提供计划参考，不代表项目已经开工，也不构成本周进展。仅出现在明日计划中的项目、文档或独立工作不会生成周报范围、完成量、剩余量或项目总量；只有同一范围已经由本周实际日报或上一周有效台账证明存在时，最新计划才可作为下周计划参考。

新版日报还为每个范围提供可为空的 `key_points[]` 和 `dependencies[]`。周报按范围汇总并去重本周重点说明，不再沿用上周重点说明；日报依赖、旧日报关键词命中和上周未解除依赖只作为候选，写入 `weekly_fact_sources.attention_review_candidates`，由成员确认仍然有效后再形成最终周报依赖。

初次生成 Patch/App 周报时，日报与历史台账只生成候选，确认前的本地草稿不可提交。成员核对后使用结构化 `confirmed_work` 生成。已有周报按原格式读取、校验和修订。若类型、App 名称（仅 App）、GMS 送测类别/Android 主版本/阶段事实（仅 GMS，目标版本固定为 `A<数字>`，例如 `A14`）、文档名称（仅 Doc）、项目角色、主责的需求时间和来源、主责总量、项目流转或剩余事项身份仍缺失，本地检查会列出准确字段并阻止上传。成员只确认缺失事实，Codex 将其写入 `$CODEX_HOME/artifacts/akbs-member-ops/weekly-facts/` 下的 `akbs-weekly-work-facts-v6` JSON，再通过 `--weekly-facts <path>` 重新生成；不要求成员手改 JSON 或 Markdown。v6 显式事实必须绑定上一份有效周报，不能绕过上周台账重新填写总量。

`report_view.json` 是同一份周报正文的 UI 读模型。Patch/App 项目继续使用项目台账；项目 GMS 使用送测类别 + 目标、周期状态、自测轮次/结果、正式送测次数/结果和普通进展信息，项目 Doc/Other 也保留项目客户身份并使用进展信息；无项目 Doc 使用 `documents[]`，无项目 Other 使用 `standalone_work[]`。GMS、Doc、Other 不并入 Patch/App 数量。周报包只归档，不进入知识库沉淀候选。

五个分类固定为 `Patch`、`App`、`GMS`、`Doc`、`Other`。Patch/App 使用兼容原有接收台账的角色布局；GMS 项目不填写 Patch/App 总量，标题使用“项目型号 Android 版本 客户｜GMS：送测类别（`A<数字>` 目标版本）”。自测轮次和送测次数独立累计；送测前自测必须通过，送测退回后回到自测，问题/修复仍是普通进展事项。无项目 Doc/Other 使用各自数组，禁止独立 GMS。生成和 `--submit-latest` 都会在 HTTP 前重新执行校验。

Patch 不再保留“定制”父分类，直接使用需求、移植和 Bug：以前没做过的客户需求计需求，以前做过并复用或移植的客户需求计移植，缺陷处理计 Bug。BSP 是责任状态而不是事项类型；转 BSP 后保留原需求/移植/Bug 分类，从 Android 当前剩余中扣除，并单独显示 `BSP 跟踪`。App 使用简单总量、完成量和剩余量，不套用 Patch 分类；两类数量不得相加。

首次参与项目时确认范围和角色。需求时间和来源由主责确认；协作有明确事实时自动继承，缺失可以留空。主责核对首批清单或本周变化以及项目剩余。协作只核对本人完成和剩余，两方可独立提交。项目总量按上期总量与本周新增、移出计算。团队汇总时才以全员完成和主责剩余清单逐项核对。来源可选 CR、TL、PM、TE、BSP，其中 PM、TE 和 BSP 可附姓名。

`reports/weekly.md` 中项目名每次出现都加粗，包括概况正文、完成项、剩余项、风险、依赖和下周计划，不只处理标题；只加粗项目名，客户链保持普通文字。`report_view.json` 的项目与摘要字段保持纯文本，不写 Markdown 标记。

Markdown、`report_view.json` 和周报事实由 `report_render_binding` 绑定。只手改其中一份会导致校验失败；应修改结构化事实后重新生成。`--prepare` 本地校验失败时返回非零，提交前还会再次执行相同校验。

提交分类先看同一成员、同一周期是否已有有效周报：没有旧周报时，截止前首次提交是正常提交，截止后首次提交才是补交；已有有效周报后再次提交一律叫修订，不再叫补交。修订必须明确指向当前有效版本，新版生效后旧版保留在历史记录中。

准时计分以服务端截止规则和首次有效接收时间为准，不按本地制包时间或自动评分运行时间判断。应交日期仍为该周最后工作日次日、最晚本周日；原应交日期从2026-10-29起，截止延至当天24:00（次日00:00前），采用北京时间。此前应交日期仍保留原20:00规则，周周期、计分月份和既定分值不变。

周报卡片不使用周范围当标题。`material_name` 写项目、项目 Android 版本和客户链路，例如 `TVE1086U A16（青鸾云）` 或 `TVE1091U A17（AOC → 福建移动高清）`；多项目时每个项目都带自己的客户链路。`material_summary` 写各项目本周完成、剩余、风险或依赖，例如 `TVE1086U：本周完成 5 项，剩余 3 项，有风险。`。

生成或提交前，先从当前请求或明确的会话事实确认项目名、项目 Android 版本和客户。App 填写其所属项目的 Android 版本。缺哪项就补哪项，例如 `TVE1086U｜Android 版本：A16｜客户：青鸾云`。

成员明确设置的定时生成任务属于持续授权，无需每次重新询问。完整 `--weekly-facts`、当前有效日报与上周台账直接用于生成，不读取本机会话，不要求会话授权。没有报告来源、且请求明确允许从会话补充时，才对本次周范围传入 `--session-consent --session-field work_summary`；必要时加其他派生字段。缺少业务事实时只问缺失字段，不强求读取会话。“只生成”只调用 `--prepare` 并返回内容和链接，不包含提交或修订授权。Git 分支、路径和日志只能识别项目，客户必须来自成员同一行的声明或结构化范围事实。

常用命令：

```bash
python3 "scripts/akbs_weekly_report.py" --profile <member_alias> --prepare
python3 "scripts/akbs_weekly_report.py" --profile <member_alias> --submit-latest
python3 "scripts/akbs_weekly_report.py" --profile <member_alias> --session-consent --session-field work_summary --prepare --replace-weekly-run-id <old_run_id>
python3 "scripts/akbs_weekly_report.py" --profile <member_alias> --weekly-facts "$CODEX_HOME/artifacts/akbs-member-ops/weekly-facts/<week>.json" --prepare
```
