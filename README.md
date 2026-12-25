# AI 开发工作流模板

这套[模板](template/)适合独立开发者和编码 Agent 一起维护项目。换了会话，对照现行规格和产品规划，就能分清哪些规则已生效、哪些还在计划中。从[当前工作](template/docs/backlog.md#当前工作)找到对应的工作单元，就知道上次做到哪一步、接下来做什么。

[开发协议](template/AGENTS.md)用 Markdown 编写，不绑定特定 Agent。本地需要 Git 和 Python 3。

**[已有项目接入](#已有项目接入)** · **[新项目立项](#从想法开始立项)** · [模板升级](#同步模板的更新) · [立项工具](#立项工具) · [配套工具](#配套工具)

## 工作流目录结构

```text
template/
├── AGENTS.md       # 开发协议与授权范围
├── docs/           # 项目文档
│   ├── specs/      # 现行规则
│   ├── context/    # 产品目标、约束与规划
│   ├── index.md    # 文档入口
│   ├── backlog.md  # 当前工作与待办
│   ├── work/       # 工作单元的规格、进度与证据
│   ├── adr/        # 架构决策及依据
│   ├── reports/    # 用户要求保存的独立报告，按需创建
│   ├── testlog.md  # 待收尾的修正
│   ├── pitfalls.md # 已知问题
│   └── howto/      # 操作指南
└── scripts/        # 文档校验、自动检查与 Git 钩子
```

## 工作流模板

**默认在会话中交付结论。** 除流程规定的记录外，只有你明确要求写入文件时，Agent 才生成文档。独立报告保存在 `docs/reports/YYYY-MM-DD-<主题>.md`，仅供回查。已采纳的决定按[文档职责](template/AGENTS.md#13-文档职责)更新到对应记录。

`docs/` 根目录只允许新增 `index.md`、`backlog.md`、`testlog.md` 和 `pitfalls.md`。文档校验和提交钩子以项目当前提交为基准检查新增文件，已有项目可继续维护已提交的其他文件。

每个**工作单元**交付一个用户能观察到的结果。相关的页面、接口和测试都归在同一个单元里。

开发新功能时，**没批规格不写代码，没证据不算做完。**

1. 你和 Agent 在 `spec.md` 里写清这次做什么、不做什么、怎样算通过，并约定由谁验收。
2. 你批准规格后，Agent 实现并验证功能，在 `plan.md` 里更新进度和下一步，记录测试命令和实际结果。
3. 验收通过后，Agent 把已生效的规则写入[现行规格](template/docs/specs/README.md)，未交付的需求留在规划里。单元的 `spec.md` 和 `plan.md` 一起归档，只供回查。

### 两种工作模式

- **建设**用于新增能力、跨端流程、数据结构或支付、认证、权限语义变化。先[开单](template/docs/howto/open-unit.md)，批准后再写代码。交付后、归档前的反馈仍记在本单元的 `plan.md` 里。
- **修正**用于已归档功能的当场调整。每项记入 [`testlog.md`](template/docs/testlog.md)，说「收一下」时再[合并审查并更新规格](template/docs/howto/fix-promote.md)。涉及受保护的路径、敏感行为或规格范围不清时，先确认影响。

建设时按验收条件选方式。**A 人工验收**由 Agent 先跑检查，把差异和需要你测的内容交给你。**B Agent 验收**由 Agent 为全部验收条件取证，再按规则审查归档。两种方式都要用行为测试覆盖认证、支付、权限和外部回调的失败与越权路径。

<details>
<summary>开发时怎样交接、验证和收尾</summary>

- 规格把用户要求、已采纳建议和立项明确授权的 AI 决定分开。新增字段、接口、配置等必须有获批的验收条件支持。批准内容有冲突时先澄清。
- 开工前用[文档校验器](template/scripts/validate_docs.py)检查准备情况。`python scripts/validate_docs.py --kickoff <单元号>` 生成开工提示，`--sync-backlog` 根据活动计划更新「当前工作」。上下文压缩后继续当前任务。
- 在 `scripts/workflow.conf` 登记类型检查、测试和构建等自动检查，统称「机器门」。通过 [`python scripts/gate.py`](template/scripts/gate.py) 执行，`--status` 查看已有结果。按[机器门输入](template/docs/howto/archive.md#机器门输入)声明相关代码、测试和共享依赖，避免误用旧结果。只有用户能登记已知失败。
- 代码提交带单元号、`Mode: fix` 或单独一行 `Unit: none`。改到 `hardline` 登记的路径，还要写一行 `硬线：<改动>`。[提交钩子](template/scripts/hooks/)检查归属和相关记录。
- [最终审查](template/docs/howto/final-review.md)按验收条件和实际风险复核。证据留命令、观察和结果，临时截图不入库。按[归档指南](template/docs/howto/archive.md)核对最终实现、现行规格和剩余规划，提交后再跑 `--archive-gate`。
- 有连续任务时可用[自动接力](template/docs/howto/relay.md)，能分开交付的多条线可用[并行组](template/docs/howto/parallel.md)。先定各单元的验收方式，再安排顺序。

</details>

### 已有项目接入

**已有代码的项目可以直接接入模板，无需重新立项。** 本地需要 Git 和 Python 3。第一次接入先检查同名文件和已有 Git 钩子，避免覆盖原来的协作规则。

可以在已有项目的会话里这样开始，先把工作流仓库路径换成实际位置。

> 我想把 `<工作流仓库>/template/` 接入当前项目。先只读检查现有的开发约定、文档、脚本、提交钩子和测试命令。列出可以直接新增的文件、同名冲突和建议的合并方式，等我确认再写入。

确认合并范围后，优先整理下一次需求会碰到的模块。把已核实的行为写进 `docs/specs/`，把缺口放进 `docs/backlog.md`，其余模块随开发补齐。

<details>
<summary>手动接入步骤和验证命令</summary>

先确认使用的模板与本仓库已提交版本一致。下文的「工作流仓库」指本仓库，「目标项目」指已有代码的 Git 仓库。

1. 在目标项目检查 `git status --short`、`git config --get core.hooksPath` 和现有钩子。逐项合并模板的 [`AGENTS.md`](template/AGENTS.md)、[`CLAUDE.md`](template/CLAUDE.md)、[`docs/`](template/docs/) 和 [`scripts/`](template/scripts/)。保留原有项目约定、文档和脚本。核对模板中有关本地提交、整体验收后推送的授权是否适合该项目，冲突先处理。
2. 合并 [`.gitattributes`](template/.gitattributes) 的换行规则，保留钩子的可执行位。项目内建工作树时，把 `.claude/worktrees/` 加进目标 `.gitignore`，另行忽略起停脚本产生的 PID 和日志。
3. 只在引入的模板文件中填占位符。开发协议的标题和[第 14 节](template/AGENTS.md#14-项目专属)填写项目名称、摘要、单元前缀、验证命令、边界、常设授权与代码规范。第 1 至 13 节保持与模板一致。同步替换模板文档中的 `<PROJECT_NAME>`、`<DOC_VALIDATION_COMMAND>` 和 `<WORK_ID_PREFIX>`。
4. 填写[开发环境](template/docs/context/dev-environment.md)，登记服务起停方式。在 [`workflow.conf`](template/scripts/workflow.conf) 里把项目原有的检查登记为 `gate`，补上适用的 `hardline`、`gate-input` 和跨单元检查起始日 `cross-unit-ac-since`。检查配置缺键用 `--env-keys`，不要把真实凭据写进文档。
5. 在**工作流仓库根目录**执行 `git rev-parse HEAD`，将输出的完整提交号单独一行保存到目标项目的 `scripts/template-version`，供后续升级比对。
6. 模板的[钩子校验](template/scripts/vd_repo.py)要求 `core.hooksPath` 指向 `scripts/hooks`。已有钩子或管理器时，先确认怎样从这个目录继续调用原有检查，解决冲突后再切换。在**目标项目根目录**执行以下命令。

```bash
git config --local core.hooksPath scripts/hooks
python scripts/validate_docs.py
python -B -m unittest discover -s scripts/tests -t scripts
python scripts/gate.py
```

最后一条运行已登记的检查，尚未配置 `gate` 时会报错。检查原有构建、测试和钩子仍然有效。文档校验通过只说明工作流文件符合约定，业务验证以实际执行的项目检查为准。

</details>

### 同步模板的更新

已经接入过模板的项目，在**工作流仓库根目录**运行 [`cli/sync.py`](cli/sync.py)。以下用相邻的 `my-app` 项目举例。

```bash
python cli/sync.py "../my-app"
```

默认只预览。脚本比较上次记录的模板版本、当前项目文件和模板最新提交。确认差异后再写入。

```bash
python cli/sync.py "../my-app" --apply
```

项目自行改过的文件会列为冲突，其他可更新的文件仍可能写入。看过差异后才用 `--take <路径>` 指定覆盖。同步后按输出复查钩子，运行目标项目的文档校验和模板测试。

<details>
<summary>同步范围、老项目基线和升级后的规格核对</summary>

- 随模板升级的有开发协议共用部分、`CLAUDE.md`、工作流步骤、单元模板、脚本、钩子和相关测试。项目标题、第 14 节、`workflow.conf`、产品文档和已有单元由项目维护。`intake/` 与 `tool/` 留在工作流仓库。
- 以前套过模板但缺少 `scripts/template-version` 时，用 `--base <上次对齐的模板提交>` 指定真实基线。旧版开发协议里的项目专属内容要先移入第 14 节，再决定是否用 `--take AGENTS.md`。
- 升级后优先核对近期需求、反复回修的行为与共享契约。用 `python scripts/validate_docs.py --impact <单元号或fix>` 找候选，按[对账步骤](template/docs/howto/archive.md#对账)核对代码、测试和已确认决定。现行行为写在 `docs/specs/`，长期意图、独立约束和未交付规划保留在 `docs/context/`。已归档单元不补写历史记录。

</details>

### 回归与复盘

在仓库根目录运行 [`python cli/retro.py "../my-app"`](cli/retro.py)，从本机的 Codex、Claude Code 会话日志和项目检查记录汇总各单元的活跃时间、上下文压缩和重复验证。统计只用于定位值得复查的环节，环境变化或并行工作也会影响结果。

<details>
<summary>维护本仓库时怎样改规则、跑回归</summary>

改模板规则先在[踩坑记录](pitfalls.md)找对应的实际失败，没有就先记录。开发协议默认上限为 8,500 字符，增加内容时同步删减或把步骤移进操作指南。提高上限由用户决定。

| 执行目录 | 回归命令 | 主要覆盖 |
| --- | --- | --- |
| [模板](template/) | `python -B -m unittest discover -s scripts/tests -t scripts` | 验证结果复用、规格同步、钩子与归档 |
| 仓库根目录 | `python -B -m unittest discover -s tests` | 模板升级、复盘统计、浏览器渲染与交互 |
| [立项工具](intake/) | `python -B -m unittest discover -s scripts/tests -t .` | 阶段确认、重开、授权、出包与模板校验 |

回归使用临时仓库、样例数据和本地页面。浏览器用例需要 Python Playwright 和 Chromium，缺少时会跳过。真实项目的返工、打断和交付质量仍要单独评估。

</details>

## 从想法开始立项

还没有代码、想先把产品想清楚时，在仓库根目录或 [`intake/`](intake/README.md) 打开 Codex 或 Claude Code 新会话。可以直接描述想法，也可以提供需求文档。

> 立项 周末球局。小区居民能发起羽毛球活动、报名、取消和候补。组织者要知道谁会来，第一版不收钱。

每阶段先看一份可评审的成果，你明确认可后才进入下一阶段。

| 阶段 | 你要判断什么 | 以周末球局为例 |
| --- | --- | --- |
| [产品简报](intake/stages/1-brief.md) | 给谁用，首版解决什么问题 | 先服务小区内的活动，暂不收费 |
| [产品方案](intake/stages/2-product.md) | 主流程、例外和验收条件是否符合预期 | 有人取消后，候补直接递补还是先确认？ |
| [技术方案](intake/stages/3-technical.md) | 客户端、数据、运行成本和风险 | 两人同时报名时，怎样避免超员？ |
| [适配与启动](intake/stages/4-launch.md) | 先做哪些工作单元，怎么验收，允许写入哪里 | 哪些报名场景可自动验证，哪些要用手机试？ |

第二阶段会分别策划核心任务和必要的配套功能，再复核流程与规则，并让新读者试用评审页。打开 `view.html` 看推荐方案、示例和待决定事项，回到会话直接反馈。页面只供浏览。涉及钱、权限、数据或不可逆操作等取舍，需要你明确决定。

## 立项工具

仓库根目录和 `intake/` 共用[立项工作协议](intake/AGENTS.md)。根目录的 [`AGENTS.md`](AGENTS.md) 和 [`CLAUDE.md`](CLAUDE.md) 负责引导立项，[Claude Code 子 Agent](.claude/agents/) 和通用子 Agent 共用[角色说明](intake/roles/)。完整操作见[立项工具说明](intake/README.md)。

- **继续上次的项目**。在任一入口说「立项 周末球局」，Agent 会从 `intake/projects/周末球局/ledger.md` 的下一步继续。材料和评审页保存在同一项目目录，详见[文件约定](intake/formats/README.md)。
- **检查和预览**。通常由 Agent 运行脚本。手动检查时，在仓库根目录运行 `python intake/scripts/intake.py check 周末球局`。生成评审页用 `python intake/scripts/intake.py render 周末球局`。其他命令见[脚本说明](intake/README.md#脚本与验证范围)。
- **出包和开工**。确认启动计划后，还要单独授权写入仓库外的新目录或空目录。脚本复制开发模板，合入规划文档、首批工作单元草稿和已声明的空值配置模板，初始化 Git、配置钩子并校验文档。出包成功后立项封存，应用骨架、依赖和运行测试留给开发阶段。先核对立项目录中 `kickoff.md` 的授权范围，再到目标项目开会话。
- **回顾**。初版交付后可回到工作流仓库说「回顾 周末球局」，按[回顾步骤](intake/stages/retro.md)核对立项时遗漏的需求和决定。

## 配套工具

[`tool/`](tool/README.md) 里的文件按需使用。把当前步骤的提示词复制到项目会话，替换尖括号中的路径和需求。两套视觉设计流程选一套，跨会话记下所选流程、样板和已确认的决定。

### [前端视觉设计](tool/visual.md)

围绕用户的核心任务设计布局、配色、字体和交互。你可以对比多个方案，也可以让 Agent 选定方向。先实现一个代表页，再把设计应用到同类页面。无需购买设计技能。

### [前端视觉设计（oil-ui-pro）](tool/visual-oil.md)

适合已购买 Oil 设计技能的使用者。沿用相同的设计步骤和验收规则，按任务调用界面设计、交互走查、艺术稿和动效技能。

### [视觉检查脚本](tool/visual-check.md)

检查页面横向溢出、文字裁切、按钮被遮挡和实际操作结果。两版共用第三、四节，对比页和动效按所选版本看对应示例。前两节可单独检查 Figma 页面稿和组件。

### [生成部署目录](tool/deploy.md)

首次准备部署时使用。先核对服务、网络、反向代理和运行配置，替换示例中的本机路径与服务器约定。产出各服务的 Dockerfile、Compose 配置、打包脚本、本地验证方法和部署说明。实际发布另行授权。
