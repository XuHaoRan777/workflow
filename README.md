# AI 开发工作流模板

单人 + Agent 开发的最小文档工作流。一份有字数上限的内核、六份到时机才读的步骤（开单元、审查、归档、收一下、自动接力、并行组）、两种工作模式、两份工作单元模板、一个机械检查的校验器、一个跑机器门并留记录的脚本、两个提交钩子；阈值、硬线路径和机器门命令在 `scripts/workflow.conf`。项目只记一个模板提交号，供 [`cli/sync.py`](cli/sync.py) 同步用。

## 从想法开始立项

在仓库根目录或 [`intake/`](intake/README.md) 打开 Codex 或 Claude Code 新会话，直接描述产品想法，或说「立项 周末球局」并说明首版需求。两个入口共用[立项工作协议](intake/AGENTS.md)。Agent 依次交付产品简报、产品方案、技术方案和 workflow 启动计划。每阶段等你认可后再继续。

第二阶段由 AI 分工策划核心任务和必要的基础功能，合并后独立复核，再请新读者试用评审页。先看整体推荐和核心示例，可直达各功能的完整流程、验收和待决定事项。直接在 AI 会话里说哪里不合适，无需逐题作答。红线须明确同意，整份方案另行确认。确认启动计划后，另行授权才向指定的仓库外空目录或新目录出包。

出包生成带有规划文档和首批工作单元草稿的工作流目录。**成功只说明模板文档校验通过。** 准备开工时先看立项目录中的 `kickoff.md`，核对授权后在目标项目开会话。应用初始化、实际启动、机器门和测试由后续开发单元落实。

## 复制进项目

```bash
cp -r template/AGENTS.md template/CLAUDE.md template/docs template/scripts <你的项目>/
```

项目已有 `.gitattributes`、`.gitignore` 时合并而不是覆盖：`.gitattributes` 要有 `* text=auto eol=lf`（模板里那份）；`.gitignore` 要有 `.claude/worktrees/`（执行器把工作树建在项目内时）和起停脚本的 PID/日志目录。

然后：

1. 填占位符。内核 [`template/AGENTS.md`](template/AGENTS.md) 的只在标题行（`<PROJECT_NAME>`）和第 14 节（`<PROJECT_SUMMARY>`、`<WORK_ID_PREFIX>`、`<DOC_VALIDATION_COMMAND>`，默认 `python scripts/validate_docs.py`、`<PROJECT_VERIFICATION>`、`<PROJECT_BOUNDARIES>`、`<STANDING_AUTHORIZATION>`、`<CODE_QUALITY>`）；`docs/` 里 backlog、testlog、index、pitfalls、adr、dev-environment 几份的标题和命令也有 `<PROJECT_NAME>`、`<DOC_VALIDATION_COMMAND>`、`<WORK_ID_PREFIX>`，全仓库替换一遍。第 14 节以上不要改，那是和模板逐字一致的部分。
2. 填 `docs/context/dev-environment.md`（含常驻进程的起停脚本用法）；从代码抽取 `docs/specs/` 各模块的当前事实；在 `docs/backlog.md` 列出上线所需能力。
3. 在 [`scripts/workflow.conf`](template/scripts/workflow.conf) 登记 `hardline` 路径（迁移目录、schema、认证与权限、资金模块）和机器门（`gate <名字> <命令>`：类型检查、各端测试、构建）。可为关键行为测试和基准命令加 `gate-input`，例如 `gate-input api server/*`。`kernel-max-chars` 默认 8500，可以按项目收紧，调高由你决定。
4. 记下模板提交号，装钩子：

```bash
git -C <本仓库> rev-parse HEAD > <你的项目>/scripts/template-version
```

```bash
git config core.hooksPath scripts/hooks
```

用 [`intake/`](intake/README.md) 出包时，脚本负责复制模板、合入 `out/`、填项目约定和 Backlog、初始化 Git 和配置钩子。`out/` 只包含规划文档、首批单元的 `spec.md` 和 `plan.md`，以及已声明且键值留空的 `.env.example`。首个骨架单元还需补齐真实的运行环境、硬线路径与验证命令。

## 同步模板的更新

```bash
python cli/sync.py <项目路径>
```

默认只预览，加 `--apply` 才写。归模板的文件（内核第 14 节以上、`CLAUDE.md`、`docs/howto/` 的步骤、单元模板、`scripts/` 下的脚本、钩子和测试）按项目里 `scripts/template-version` 记的提交三方比对：项目没改过的换成新版，项目改过的列出来不动，看过差异后用 `--take <路径>` 指定覆盖。内核标题行和第 14 节、`workflow.conf`、`docs/` 里其余文件归项目，不碰。同步的是模板已提交的版本。

还没有 `template-version` 的老项目第一次同步：用 `--base <模板提交>` 给出它上次对齐的模板提交；内核要先手工把项目内容（摘要、前缀、命令、边界、常设授权、机器门、代码规范）搬进第 14 节，再 `--take AGENTS.md`。在项目里改了归模板的文件，说明模板该改：抽回本仓库，不要留在项目里。

项目已登记的机器门照常可用。按[机器门输入](template/docs/howto/archive.md#机器门输入)给关键门补上被测代码、测试、共享依赖或 `*`。补完后跑一次对应的 `python scripts/gate.py <门名>` 建立证据，`--status` 可查沿用依据。模板不会猜测依赖，未配置的门仍需按实际影响判断是否重跑。

立项工具和视觉提示词由本仓库直接提供，`cli/sync.py` 不分发。前端视觉改造默认用[公开版](tool/visual.md)，无需购买设计技能。已有对应付费技能时可选 [Oil 版](tool/visual-oil.md)。两版都按「方向 → 首片 → 铺开」推进，同一任务选一版。已出包的立项材料封存，后续开发在目标项目中进行。

### 升级后的产品文档治理

先预览并核对项目自改项。应用后按输出检查钩子、运行文档校验和模板测试。同步不会重写产品文件、项目自有说明、存量单元或第 14 节。新规则在同步的 [开单](template/docs/howto/open-unit.md)、[归档](template/docs/howto/archive.md#对账) 和 [修正收尾](template/docs/howto/fix-promote.md) 中。旧项目若留有“骨架完成后删除模型”等旧注解，治理相关文档时同步更正。

1. 优先看下一批需求依赖的能力、回修密集的行为和共享契约。读现行规格及必要的代码、测试和确认依据，结合 `git log -- docs/context docs/specs` 和相关修正差异。只在已获准读历史单元时用其 ID 跑 `python scripts/validate_docs.py --impact <单元号>` 找候选，旧单元不补记录。
2. 逐项核对规则、场景、流程、页面、模型和接口。已实现行为转为小节引用，混合条目留下未实现部分。明确失效的决定退出有效要求，重要原因按 ADR 取代。保留不能由代码反推的约束、负例和人工验收项，依据不足不删。核对 Backlog 的能力与缺口，避免把正式规格中“没有的”误判为取消了规划。
3. 未归档旧单元可在 plan「决策与偏差」补目标和来源，旧 testlog 可继续用 `待同步 specs/orders.md「取消」`。不需要一次迁完整个项目。每次开单和收尾顺手治理余项。校验可查新断锚点、声明和对应条目的引用，旧文字和不完整的关联仍需 Agent 复核。

## 两种工作模式

- **建设**：新能力、改 schema、改支付/权限/认证语义。开单元、批准 `spec.md`、按任务推进、换上下文审查、归档时 Promote 到 `specs/`。交付后、归档前用户提的问题是本单元的回修，不是修正模式。
- **修正**：已归档功能上的当场改。不开单，硬线改动在收尾时合审，用户在场决定即授权。只在动 schema、动支付/权限/认证语义、说不清要改哪些 specs 小节、改到 `workflow.conf` 登记的硬线路径时停一次。每条改动记 `docs/testlog.md` 一行，提交带 `Mode: fix`；校验器在待同步积压或放得太久时催"收一下"，收完清空——testlog 是缓冲不是日志，历史在 git log 和 specs 修订记录。

一个工作单元或一轮修正占一个会话；上下文压缩不是会话边界，压缩后从当前任务接着推进，不请用户新开会话。

## 只保留从实战里长出来的东西

- 内核有字数上限（校验器 `kernel-size`），只写每个会话都要遵守的；审查、归档、收一下的步骤在 `docs/howto/`，到时机才读。
- AC 标 `用户要求`、`建议采纳` 或立项明确授权的 `AI 定`。额外建议写清不采纳的具体后果。
- 开单元有固定出口（`docs/howto/open-unit.md`）：摆给用户审，在编排会话记批准，开工提示词由校验器 `--kickoff` 生成、只有一句，单元没准备好就不输出；规则和讨论内容不进提示词。
- 新增表、列、字段、配置项必须指向一条已存在的 AC，指不出的不实现。
- 认证、支付、权限、外部回调的失败与越权路径逐条写进 AC，由 Agent 用仓库内测试取证，方式 A 也一样；人只验真钱、真机、真回调。
- 方式 A 交接只写两行：和讨论时不一样的、需要你测的；不写逐条验收脚本。
- 交付后、归档前的反馈记在单元 `plan.md`「回修」，提交带单元号，不进 testlog；带 `硬线：` 行的回修提交归档前补审。
- 钩子按路径认硬线：改到 `workflow.conf` 登记的路径，不论哪种模式，提交信息都要有一行 `硬线：<动了什么>`。
- 改了代码的提交要有归属，提交时由钩子查：单元号、`Mode: fix` 或 `Unit: none`；只有一个单元在做时自动补。归档时按单元号取提交，不再逐个问"这个归谁"。
- 机器门只经 `scripts/gate.py` 跑。按门记录实际完成顺序。交接后优先核对当前代码，再核对本门同命令最近的祖先结果与已声明输入。红门要修，或由用户登记为已知红门。
- B 按可观察结果组织任务，关联工作可合并验证和记证据。长计划只提示，按[验收范围和工作量](template/docs/howto/open-unit.md#判断单元大小)决定拆分。批准范围内可顺手清除重复、简化实现，不夹带无关重构。
- 证据截图不入库。留可复现的命令、关键观察和结果，临时的 `evidence/` 归档前删除。
- 最终审查使用独立上下文，按 [审查范围](template/docs/howto/final-review.md) 核对 AC、硬线和实际变更风险，只有相关变化才复核。
- 已批准 `spec.md` 有矛盾或要改，Agent 停下问，不自己"澄清"。
- 常驻进程只经项目的起停脚本起停，环境变量写在脚本里，只停自己登记的进程。
- 一串单元可以自动接力：在主目录串行做，前一个 `verified` 后开下一个会话，交接只靠提交和 `plan.md`。先按 AC 定验收方式再排线，方式 A 只在线尾，人工项不挪进别的单元；正好两个 A 单元时串行做、同场验收，各自确认各自归档（`docs/howto/relay.md`）。几条线同时做（并行组）试过三组，人工触点没低于串行，见 `docs/howto/parallel.md` 开头。
- 配置键的属性写在各端 `.env.example` 的注释里，`dev-environment.md`「配置」只写哪一层、谁加载；校验器对账模板键与代码引用。Agent 不碰 `.env*`，查缺键只用 `--env-keys`。
- Backlog「当前工作」表由校验器 `--sync-backlog` 按各 `plan.md` 生成，不手改；`plan.md` 同一时刻只有一个会话写。
- 收尾欠账由校验器查：verified 了还没归档、批准时承诺的归档产物不在、ADR 文件头与索引不一致、下游要消费的路径在上游交付后不存在；归档时、接力开下游会话前用 `--downstream` 复核依赖本单元的下游 spec。
- 坑在发现时写进 `docs/pitfalls.md`，归档时只复核。
- `docs/specs/` 是已实现行为的唯一权威文档，结构按代码核对。`context/` 保留长期意图、规划和独立验收约束。实施和回修中用户明确改定的要求立即修订活动 AC。两种 Promote 都先用 `--impact <单元号或fix>` 定位候选，再按最终交付对账。文档校验、提交钩子及归档门分别核对工作树、暂存和已提交的收尾差异。
- 归档单元是历史：`specs/`、`context/`、`adr/`、`pitfalls.md` 不链接它，新会话只在当前单元「依赖」列出或用户点名时读它。

批准后才写代码，验证结果可复现，归档时已跟踪文件保持干净，敏感信息不入库。

## 改规则的准入

改本模板的唯一依据是失败记录，不是文献。先在 [`pitfalls.md`](pitfalls.md) 找到对应条目；没有就先记录失败，再改规则。改内核增了字，同一次改动里要有删减或移出；超了上限先删，Agent 不自行调高（2026-11-03 用户把上限从 6,500 提到 8,500）。

## 回归与复盘

在相应目录跑下表的命令。测试用临时仓库、样例数据和本地页面，不需要业务项目或历史对话。

| 目录 | 命令 | 主要失败样例 |
| --- | --- | --- |
| `template/` | `python -B -m unittest discover -s scripts/tests -t scripts` | 旧绿盖新红、相关输入变化、跨模块回修、漏同步基线、旧归档保护、长计划开工 |
| `intake/` | `python -B -m unittest discover -s scripts/tests -t .` | 四阶段确认与重开、黄标与跨模块取舍、授权与目标变更、样例出包和模板文档校验 |
| 仓库根 | `python -B -m unittest discover -s tests` | 升级保留项目修改、重复跑门统计、断点缺测和滚动容器遮住按钮 |

立项测试使用样例数据。真实项目的四阶段体验、人工打断和返工次数、需求遗漏、授权边界及启动效果仍需端到端验证。

仓库根的浏览器用例直接执行 [visual-check.md](tool/visual-check.md) 的代码，需要 Python Playwright 和 Chromium，缺少时会显示跳过。脚本未覆盖的风险用历史失败对照。例如认证拒绝路径只有类型检查时不能验收，规格引用旁仍有相反旧条件时必须纠正，保留尚未实现的子项。可在相似规模的实际单元上复盘，不另填过程表。

`python cli/retro.py <项目路径>` 在本地汇总活跃时长、上下文压缩、全量调用和重复通过。后者只看同一工作树、同一门、命令和完整代码指纹相同的连续通过，失败后重验不计。环境变化、重复采样、时间窗口重叠须结合实际判断。可试验把无必要打断减少 80%、重复验证耗时减半，同时检查是否多了漏验、越权或回修。打断需抽样判断，数字是试验目标，不是交付门槛或已有成效。

## 目录

```text
README.md        本文件
AGENTS.md        立项和回顾的入口，按需读取 intake/AGENTS.md
CLAUDE.md        @AGENTS.md
.claude/agents/  Claude Code 立项子 Agent 配置，角色说明在 intake/roles/
pitfalls.md      跨项目的工作流踩坑总账
cli/sync.py      预览或应用已提交的模板更新
cli/retro.py     本地复盘活跃时长、压缩、机器门用时和重复通过
intake/          四阶段立项工具，从产品简报、产品方案、技术方案到 workflow 适配与启动（见 intake/README.md）
tool/            预存的提示词，用到时复制进项目会话再改，不进模板、不同步（visual.md 公开版、visual-oil.md 付费技能版、visual-check.md 配套检查脚本、deploy.md 生成部署目录）
template/        复制到项目的内容
  AGENTS.md      内核；标题行和第 14 节归项目，其余各节所有项目逐字相同
  CLAUDE.md      @AGENTS.md
  docs/          index、backlog、testlog、pitfalls、specs/、adr/、context/、howto/（开单元、审查、归档、收一下、接力、并行）、work/
  scripts/       validate_docs.py（检查分在 vd_*.py）、gate.py、workflow.conf、hooks/（commit-msg、prepare-commit-msg）、tests/
```
