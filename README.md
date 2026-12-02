# AI 开发工作流模板

单人 + Agent 开发的最小文档工作流。一份有字数上限的内核、六份到时机才读的步骤（开单元、审查、归档、收一下、自动接力、并行组）、两种工作模式、两份工作单元模板、一个机械检查的校验器、一个跑机器门并留记录的脚本、两个提交钩子；阈值、硬线路径和机器门命令在 `scripts/workflow.conf`。没有协议版本、没有迁移指南、没有研究义务；项目只记一个模板提交号，供 `sync.py` 同步用。

## 复制进项目

```bash
cp -r template/AGENTS.md template/CLAUDE.md template/docs template/scripts <你的项目>/
```

项目已有 `.gitattributes`、`.gitignore` 时合并而不是覆盖：`.gitattributes` 要有 `* text=auto eol=lf`（模板里那份）；`.gitignore` 要有 `.claude/worktrees/`（执行器把工作树建在项目内时）和起停脚本的 PID/日志目录。

然后：

1. 填占位符。内核 [`template/AGENTS.md`](template/AGENTS.md) 的只在标题行（`<PROJECT_NAME>`）和第 14 节（`<PROJECT_SUMMARY>`、`<WORK_ID_PREFIX>`、`<DOC_VALIDATION_COMMAND>`，默认 `python scripts/validate_docs.py`、`<PROJECT_VERIFICATION>`、`<PROJECT_BOUNDARIES>`、`<STANDING_AUTHORIZATION>`、`<CODE_QUALITY>`）；`docs/` 里 backlog、testlog、index、pitfalls、adr、dev-environment 几份的标题和命令也有 `<PROJECT_NAME>`、`<DOC_VALIDATION_COMMAND>`、`<WORK_ID_PREFIX>`，全仓库替换一遍。第 14 节以上不要改，那是和模板逐字一致的部分。
2. 填 `docs/context/dev-environment.md`（含常驻进程的起停脚本用法）；从代码抽取 `docs/specs/` 各模块的当前事实；在 `docs/backlog.md` 列出上线所需能力。
3. 在 [`scripts/workflow.conf`](template/scripts/workflow.conf) 登记 `hardline` 路径（迁移目录、schema、认证与权限、资金模块）和机器门（`gate <名字> <命令>`：类型检查、各端测试、构建）；`kernel-max-chars` 默认 8500，可以按项目收紧，调高由你决定。
4. 记下模板提交号，装钩子：

```bash
git -C <本仓库> rev-parse HEAD > <你的项目>/scripts/template-version
```

```bash
git config core.hooksPath scripts/hooks
```

用 [`intake/`](intake/README.md) 出包的项目，这四步由出包脚本做完。

## 同步模板的更新

```bash
python sync.py <项目路径>
```

默认只预览，加 `--apply` 才写。归模板的文件（内核第 14 节以上、`CLAUDE.md`、`docs/howto/` 的步骤、单元模板、`scripts/` 下的脚本、钩子和测试）按项目里 `scripts/template-version` 记的提交三方比对：项目没改过的换成新版，项目改过的列出来不动，看过差异后用 `--take <路径>` 指定覆盖。内核标题行和第 14 节、`workflow.conf`、`docs/` 里其余文件归项目，不碰。同步的是模板已提交的版本。

还没有 `template-version` 的老项目第一次同步：用 `--base <模板提交>` 给出它上次对齐的模板提交；内核要先手工把项目内容（摘要、前缀、命令、边界、常设授权、机器门、代码规范）搬进第 14 节，再 `--take AGENTS.md`。在项目里改了归模板的文件，说明模板该改：抽回本仓库，不要留在项目里。

## 两种工作模式

- **建设**：新能力、改 schema、改支付/权限/认证语义。开单元、批准 `spec.md`、按任务推进、换上下文审查、归档时 Promote 到 `specs/`。交付后、归档前用户提的问题是本单元的回修，不是修正模式。
- **修正**：已归档功能上的当场改。无单元无审查，用户在场的话即授权；只在动 schema、动支付/权限/认证语义、说不清要改哪些 specs 小节、改到 `workflow.conf` 登记的硬线路径时停一次。每条改动记 `docs/testlog.md` 一行，提交带 `Mode: fix`；校验器在待同步积压或放得太久时催"收一下"，收完清空——testlog 是缓冲不是日志，历史在 git log 和 specs 修订记录。

一个工作单元或一轮修正占一个会话；上下文压缩不是会话边界，压缩后从当前任务接着推进，不请用户新开会话。

## 只保留从实战里长出来的东西

- 内核有字数上限（校验器 `kernel-size`），只写每个会话都要遵守的；审查、归档、收一下的步骤在 `docs/howto/`，到时机才读。
- 每条 AC 标 `用户要求` 或 `建议采纳`，建议用两栏格式呈现并写明"不加会怎样"。
- 开单元有固定出口（`docs/howto/open-unit.md`）：摆给用户审，在编排会话记批准，开工提示词由校验器 `--kickoff` 生成、只有一句，单元没准备好就不输出；规则和讨论内容不进提示词。
- 新增表、列、字段、配置项必须指向一条已存在的 AC，指不出的不实现。
- 认证、支付、权限、外部回调的失败与越权路径逐条写进 AC，由 Agent 用仓库内测试取证，方式 A 也一样；人只验真钱、真机、真回调。
- 方式 A 交接只写两行：和讨论时不一样的、需要你测的；不写逐条验收脚本。
- 交付后、归档前的反馈记在单元 `plan.md`「回修」，提交带单元号，不进 testlog；带 `硬线：` 行的回修提交归档前补审。
- 钩子按路径认硬线：改到 `workflow.conf` 登记的路径，不论哪种模式，提交信息都要有一行 `硬线：<动了什么>`。
- 改了代码的提交要有归属，提交时由钩子查：单元号、`Mode: fix` 或 `Unit: none`；只有一个单元在做时自动补。归档时按单元号取提交，不再逐个问"这个归谁"。
- 机器门的命令登记在 `workflow.conf`，只经 `scripts/gate.py` 跑，结果由它记录；归档门要求当前代码有一次全绿，记录按代码内容认，原样提交的不用重跑；每次运行另记一行 `history.jsonl` 供复盘。红门要么修，要么由用户登记成已知红门，不靠"既有错误"放行。
- B 验收单元按用户可观察的切片切任务，每个任务在任务内取自己那几条 AC 的证据，不设汇总验收任务。
- 证据截图不入库：`evidence/` 只在 B 验收取证时本地留，归档前删除；证据行写清看到了什么，不链接图片。
- 最终代码审查换上下文执行，按 `docs/howto/final-review.md` 逐项走完八个失败域。
- 已批准 `spec.md` 有矛盾或要改，Agent 停下问，不自己"澄清"。
- 常驻进程只经项目的起停脚本起停，环境变量写在脚本里，只停自己登记的进程。
- 一串单元可以自动接力：在主目录串行做，前一个 `verified` 后开下一个会话，交接只靠提交和 `plan.md`。先按 AC 定验收方式再排线，方式 A 只在线尾，人工项不挪进别的单元；正好两个 A 单元时串行做、同场验收，各自确认各自归档（`docs/howto/relay.md`）。几条线同时做（并行组）试过三组，人工触点没低于串行，见 `docs/howto/parallel.md` 开头。
- 配置键的属性写在各端 `.env.example` 的注释里，`dev-environment.md`「配置」只写哪一层、谁加载；校验器对账模板键与代码引用。Agent 不碰 `.env*`，查缺键只用 `--env-keys`。
- Backlog「当前工作」表由校验器 `--sync-backlog` 按各 `plan.md` 生成，不手改；`plan.md` 同一时刻只有一个会话写。
- 收尾欠账由校验器查：verified 了还没归档、批准时承诺的归档产物不在、ADR 文件头与索引不一致、下游要消费的路径在上游交付后不存在；归档时、接力开下游会话前用 `--downstream` 复核依赖本单元的下游 spec。
- 坑在发现时写进 `docs/pitfalls.md`，归档时只复核。
- `docs/specs/` 是唯一的"现在是什么"：行为与不变量是权威，数据契约和代码路径标"归档时再生成"。
- 归档单元是历史：`specs/`、`context/`、`adr/`、`pitfalls.md` 不链接它，新会话只在当前单元「依赖」列出或用户点名时读它。

其余全部是常识：批准后才写代码、每个任务留可复现证据、归档门工作树干净、敏感信息不入库。

## 改规则的准入

改本模板的唯一依据是失败记录，不是文献。先在 [`pitfalls.md`](pitfalls.md) 找到对应条目；没有就先记录失败，再改规则。改内核增了字，同一次改动里要有删减或移出；超了上限先删，Agent 不自行调高（2026-11-03 用户把上限从 6,500 提到 8,500）。

## 目录

```text
README.md        本文件
pitfalls.md      跨项目的工作流踩坑总账
sync.py          把模板更新同步进项目（tests/ 是它的测试：python -m unittest discover -s tests）
retro.py         复盘：读本机 Claude Code、Codex 会话日志，按单元汇总活跃时长、压缩次数、gate.py 调用次数（python retro.py <项目路径>）
intake/          立项工具：开工前把规则、共享模型、单元和线定完，出包成一个填好的项目目录（见 intake/README.md）
tool/            预存的提示词：用到时复制进项目会话再改，不进模板、不同步（visual.md 视觉改造三步、oil 按自己的路由走，visual-figma.md 存档的 Figma 六步版，visual-check.md 配套检查脚本，deploy.md 生成部署目录）
template/        复制到项目的内容
  AGENTS.md      内核；标题行和第 14 节归项目，其余各节所有项目逐字相同
  CLAUDE.md      @AGENTS.md
  docs/          index、backlog、testlog、pitfalls、specs/、adr/、context/、howto/（开单元、审查、归档、收一下、接力、并行）、work/
  scripts/       validate_docs.py（检查分在 vd_*.py）、gate.py、workflow.conf、hooks/（commit-msg、prepare-commit-msg）、tests/
```
