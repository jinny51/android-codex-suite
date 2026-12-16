# Android Knowledge Base & Engineering Suite

AKBS 的正式名称是 **Android Knowledge Base System**。这是其成员端和 Android 工程端共用的
Codex 插件仓库 `android-codex-suite`。工程能力覆盖 Android 的 application、platform、native、HAL、kernel、
device 与 build 层。

## 目标插件

| 插件 | 职责 | 是否必需 |
| --- | --- | --- |
| [akbs-member-ops](plugins/akbs-member-ops/README.md) | 成员设置、知识检索、合并复核、日报、周报、Android 补丁和独立文档提交 | 使用 AKBS 的成员安装 |
| [android-engineering-ops](plugins/android-engineering-ops/README.md) | Android 总工作流、内置共享策略、跨平台源码接入、远程执行、构建交付和本地补丁采集 | 处理 Android 工程任务的成员安装 |
| [jinny-android-practices](plugins/jinny-android-practices/README.md) | 可选的 Jinny Android 多智能体编排实现 | 按成员选择安装 |

## Skill 结构

```text
akbs-member-ops
├── akbs-member-setup
├── akbs-knowledge-search
├── akbs-knowledge-merge-review
├── akbs-daily-report
├── akbs-weekly-report
├── akbs-patch-submit
└── akbs-doc-submit

android-engineering-ops
├── android-change-workflow
├── android-source-access
├── android-remote-channel
├── android-remote-build-deploy
└── android-patch-capture

jinny-android-practices
├── jinny-android-orchestrator
└── jinny-android-coding-practices
```

## 边界

- `android-change-workflow` 是 Android 工程总流程；当前用户任务负责集成和最终答复。
- 强制变更策略是 `android-engineering-ops` 内部共享合同和校验模块，由 workflow 在修改前应用、capture 在打包时校验；成员不需要单独选择或调用一个 policy Skill。
- `akbs-patch-submit` 面向所有受支持的 Android change domain，不把补丁业务限定为 Framework。
- `android-source-access` 自动识别原生 Windows、WSL 或 macOS，并使用同一插件内的适配器。原生 Windows 使用已映射的 SMB 共享和可用的 OpenSSH 连接来登记项目。
- 日报、周报、知识检索和补丁提交属于 AKBS 成员能力；源码修改、构建和本地材料采集属于 Android 工程能力。
- 独立技术文档由 `akbs-doc-submit` 直接提交真实原件给 AKBS，不依赖 Git、LincHub 或工程插件。Patch/App 配套 README 不因另存成文件就变成独立 Doc；Doc 经管理端审校沉淀后，通过现有知识搜索查看方法、限制及原文，不另建搜索入口。
- 当前产品源码补丁材料默认由远端通道一步生成最新快照并原子打包，避免人工衔接命令导致快照仅因等待而过期；独立 App 的本地开发不套用这条补丁采集路径。
- 旧配置、材料和合法历史 v1 包按声明只读；所有当前入站统一写入正式 v2 包。
- `android-patch-capture` 生成逐仓 patch 和工程证据，`akbs-patch-submit` 据此构造、检查并提交唯一的 `knowledge-incoming-package/2/android_change` 包；七层分类由 `components[].layer` 记录。
- Patch 默认按首次提交成功的北京时间计入当天和当月。只有成员明确指定补交日期时，才在 `--prepare` 或 `--upload` 时使用 `--backfill-date YYYY-MM-DD`。制包、采集或开发日期不改变归属。
- Patch 的每份 diff 必须来自目标 Android 产品源码的 Git 仓。独立 App 源码保留在实际所属的 LincHub 个人或 SysPros 仓库，由现有 curation 自动流程读取已关联仓库的提交并整理知识；成员不额外提交 App 材料。已发布 App 可通过统一搜索读取用途、条件和准确 commit，按本人 LincHub 权限取得源码并显式反馈真实使用结果。七层只给合格的 Patch 分类，不能作为来源证明。
- 管理员提交本人 Patch 时，成员 Skill 只复用本地准备和校验，由可用的本地 `akbs-curation-maintainer` 确认服务端权限与作者绑定，在同一会话连续提交、比较知识和完成正式沉淀判断；普通成员路径不变，仅制作或暂存不触发生产写。

## 可选扩展

成员有三种合法选择：

1. `none`：默认值；核心在当前任务中直接执行。
2. `jinny`：显式选择 `jinny-android-practices` 的真实多智能体编排。
3. `custom`：选择成员自己的插件，实现相同的最小扩展协议。

选择写在 `$CODEX_HOME/android-engineering-ops.toml`；项目可用
`<project>/.codex/android-engineering.toml` 覆盖。扩展只通过固定路径
`contracts/android-orchestration-extension/v1/extension.json` 声明一个 orchestrator
Skill。公共协议不包含模型、角色、任务分类、worker 文档或阶段状态。显式选择的插件缺失
或损坏时 fail closed；没有配置时核心完全不读取它。

默认直接使用核心，不需要创建配置文件；也可以显式写出：

```toml
[extension]
mode = "none"
```

选择官方 Jinny：

```toml
[extension]
mode = "jinny"
```

选择成员自己实现的扩展：

```toml
[extension]
mode = "custom"
plugin_name = "my-android-orchestrator"
```

项目配置优先于用户配置。安装 Jinny 插件本身不会改变默认行为，只有上述显式配置或用户
直接调用 `jinny-android-orchestrator` 时才生效。

Jinny 实现中，简单任务直接完成，复杂任务才按需创建 investigator、implementer、
verifier、researcher 或 reviewer。每种角色包含可复用的任务边界和交付合同；当前任务
仍负责架构、集成与最终验收。根任务模型保持人工选择，角色模型只是 Jinny 的默认建议，
不属于核心协议，也不会自动轮换或退休当前任务。

两个典型例子：

- “修改一个已知位置的 Settings 文案并运行相关测试”：当前任务直接修改和验证，不创建子智能体。
- “调查偶现的开机卡死，问题可能横跨 system_server、SystemUI 和设备日志”：可以先让
  investigator 分别读取日志和源码；当前任务确定根因和方案后，再把互不重叠的修改交给
  implementer，最后按需要使用 verifier 或 reviewer。当前任务始终负责整合和最终答复，
  不会把所有角色机械地创建一遍。

## 安装与升级

在实际运行 Codex 的宿主内安装和更新。原生 Windows 使用 Windows Codex，WSL 使用其 Linux Codex。两端使用同一份 marketplace 和同两个插件，配置与缓存按各自的 Codex 后端保存。

首次安装 marketplace 和两个必需插件：

```bash
codex plugin marketplace add jinny51/android-codex-suite --ref main --json
codex plugin add akbs-member-ops@android-codex-suite --json
codex plugin add android-engineering-ops@android-codex-suite --json
```

只有确定选择 `mode="jinny"` 的成员才安装可选插件：

```bash
codex plugin add jinny-android-practices@android-codex-suite --json
```

以后更新 marketplace 并刷新已安装插件：

```bash
codex plugin marketplace upgrade android-codex-suite --json
codex plugin add akbs-member-ops@android-codex-suite --json
codex plugin add android-engineering-ops@android-codex-suite --json
codex plugin list --json
```

选择了 Jinny 的成员在更新时再执行一次对应的 `codex plugin add`。安装或更新只刷新磁盘
文件，不会热加载已经打开任务中的 Skill；按提示新建任务或重启 Codex 后再使用新版本。

成员端和工程端共用一份通用更新源码，分别随插件打包并校验一致性，不新增更新插件或运行时依赖。日报、周报、补丁继续使用成员内核的版本门禁；工程任务由五个公开 Skill 共用的启动入口检查更新，同一任务后续步骤不反复联网或中途切换版本。自动更新后按提示重启 Codex。旧工程版本需先升级一次，才具备这一启动检查能力。

当前 marketplace 只发布三个正式插件。旧 `android-framework-codex-suite` 安装族不与新安装族混用；
成员升级时先添加 `android-codex-suite`、安装并确认所需的新插件可用，再卸载旧插件和旧 marketplace，随后重启 Codex。
旧配置、v1 材料和历史包继续兼容读取；旧仓库的当前分支保留稳定 1.x 版本，仅作为参考和回退来源，不再承载新版本发布。

## 配置和身份

成员身份来自已选择 profile 的 `member_alias`，不是 Git author、示例人名或事项号。新 Codex
代码在支持 `//` 注释的文件里使用成对标记：

```text
//<member_alias> <yyyyMMdd>@{
...
//<member_alias> <yyyyMMdd>@}
```

新成员配置写入 `$CODEX_HOME/akbs-member-ops.toml`。只要这个权威文件存在，解析器就不再
打开或合并任何旧成员配置；文件损坏、没有选中 profile 或 profile 不存在都会 fail closed。
只有权威文件完全不存在时，才读取用户目录下旧
`android-knowledge-intake.toml`、`android-knowledge-search.toml` 和报告配置作为永久只读
兼容输入，且多个旧来源的 alias 必须一致。仓库内 `.codex/report.toml` 永远不能提供或覆盖
成员身份。

不使用 AKBS 的独立工程成员可以在 `$CODEX_HOME/android-engineering-ops.toml` 的
`[identity].member_alias` 提供身份；项目级 `.codex/android-engineering.toml` 只允许选择
extension，不能声明身份。AKBS 身份与独立工程身份同时存在时必须一致；命令行或环境中的
profile 只能选择已经存在的 AKBS profile，不能凭空生成身份。凭据、token、cookie、私钥和
本地成员配置不得提交到本仓库。
成员请求只发送 `member_alias` 作为业务身份，不把个人长期 token 写入插件配置；服务端访问
授权仍以部署侧的固定工作站来源 IP 和服务端策略为准，插件不能自行扩大授权范围。

## 维护和验证

普通成员通过 marketplace 安装和更新，不手工同步 Skill。维护者只在隔离 worktree 中修改，
并通过统一验证入口检查插件元数据、Skill/agent/docs 一致性、迁移拓扑、混装负例、脚本回归和
服务端合同兼容：

```bash
cd /home/test35/akbs/workspace
python3 -B maintainer/scripts/run_akbs_validation.py plugin-full \
  --akbs-root "$PWD" --workspace-id "${AKBS_PLUGIN_WORKSPACE_ID:?}"
```

在 test35 上使用登记的插件工作区 ID。发布前、还原后，另从已核验的当前工具目录对实际
解压的成员插件运行独立检查。成员插件根目录须直接包含 `.codex-plugin/plugin.json`。
组件查新使用隔离清单，提交只截取测试包，不连接业务服务或更改用户安装。

```bash
python3 -B "${AKBS_PLUGIN_TOOL_ROOT:?}/scripts/validate_incoming_contract_gate.py" \
  --distribution-root "${AKBS_MEMBER_DISTRIBUTION:?}"
```

每个公开 Skill 都必须同时存在：

```text
plugins/<plugin>/skills/<skill>/SKILL.md
plugins/<plugin>/skills/<skill>/agents/openai.yaml
docs/skills/<plugin>/<skill>/README.md
```

Runtime Skill 目录不放 README；GitHub 说明统一放在 `docs/skills/`。涉及 Windows 或 WSL 兼容的发布，要在实际 Windows 和 WSL Codex 后端分别验收同一候选的冷装、旧版升级及受影响的工作流。macOS、构建服务器和设备按本次受影响范围验收。
