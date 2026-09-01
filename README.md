# AI 开发工作流

本仓库维护一套面向长周期 AI 编码任务的文档工作流。它把批准范围、任务边界、执行状态和验证证据持久化，使任务在新会话、上下文压缩、多人审查和后续修复中仍能恢复，并减少任务表持续膨胀、重复确认授权和历史文档被改写的问题。

当前仓库只维护工作流协议、文档模板、研究记录和可选的 Agent Harness 接入契约，不包含项目代码、产品规格或 Agent runtime。当前协议版本为 `1.3.2`；目标项目必须在 `docs/context/workflow-adoption.md` 固化实际采用版本、源仓库 revision 和接入日期。

## 目标

- 用一个主要交付目标和最多两个紧密相关能力约束工作单元。
- 用失败域、事实源、恢复边界和验收环境判断是否拆分，而不是机械计算任务数量。
- 让每个 `TNN` 都有明确输入、输出、非目标、AC 映射、验证方式和修复归属。
- 让上下文压缩或新会话从持久文档恢复，不重复询问已经记录的批准。
- 让代码审查 finding 回到原 `owner TNN`，避免每轮审查都增加新任务。
- 保留归档工作单元的历史证据，后续变化通过新单元和关系字段表达。

## 采用的理念

本工作流不是某个 Agent 框架的配套流程，也不预设必须使用 Graph、多代理或长时间自治。它综合 OpenAI、Anthropic 的公开实践和项目中已经观察到的失败模式，采用以下理念：

| 理念 | 在本工作流中的实现 |
| --- | --- |
| Context Engineering 与 Progressive Disclosure | 根 `AGENTS.md` 只保留最小强制内核和触发路由，细则按任务读取，减少始终占用上下文的低价值内容。链接本身不等于已经加载，因此启动和恢复协议明确要求实际读取。 |
| Spec-driven Development | 先在 `spec.md` 固化目标、非目标、验收标准和已批准边界，再规划实现；不能客观验证的 AC 不进入编码。 |
| Single Source of Truth | 批准范围、动态计划、当前事实和历史证据各有唯一权威位置，其他文档只引用，不复制长期规则。 |
| Durable Execution 与 Checkpoint | `spec.md`、`plan.md` 和 Backlog 保存批准、状态、结论、风险及验证证据。新会话和上下文压缩从持久状态恢复，压缩本身不被视为正确性保证。 |
| 简单、可组合的 Loop | 默认一次只推进一个可独立验收的 TNN，通过短 Loop 反复实现、验证和修复；只有已有证据表明简单流程不足时，才增加路由、Graph 或多代理编排。 |
| 按失败域拆分 | 任务边界由主要结果、事实源、失败域、恢复或回滚边界和验收环境共同决定。任务数只是 Scope Review 信号，不是拆分结论。 |
| Human-in-the-loop 风险门禁 | 人工确认集中在产品语义、授权扩大、高风险、不可逆和外部影响边界；已记录批准范围内的低风险实现不重复请求同一授权。 |
| 风险驱动验证与 Evaluator Feedback | 测试、构建、检查、人工流程或独立审查必须给出可复现证据；finding 返回原 `owner TNN` 闭环，而不是按审查轮次膨胀任务表。 |
| 有限并行与单一写入者 | 多代理优先用于独立、读密集的调查、测试和审查。主 Agent 保留用户意图、集成和最终验证，共享文件或状态同时只有一个写入者。 |
| 历史不可变与向前覆盖 | 归档单元保存当时的规格和证据；后续修正、扩展或替代通过新单元及关系字段表达，不回写历史正文。 |
| 分层接入与可选 Harness | Governance、Project Adapter、Business Runtime 和 Optional Agent Harness 分开记录。Harness 是模型/工具执行层，不是本生命周期的额外阶段，也不是项目必须购买的 Harness Inc 产品。 |

这些理念是可检验的设计假设，不是永久教条。是否增加或删除流程机制，应以任务耗时、压缩次数、返工原因、缺陷逃逸率、人工干预次数和可复现实验为依据。

## 生命周期

```mermaid
flowchart LR
    Context["Context<br/>长期事实"] --> Spec["Spec<br/>批准范围"]
    Spec --> Plan["Plan<br/>Scope 与任务"]
    Plan --> Implement["Implement<br/>单任务 Loop"]
    Implement --> Stabilize["Stabilize<br/>修复与回归"]
    Stabilize --> Verify["Verify<br/>验证证据"]
    Verify --> Review["Final Review<br/>完整差异审查"]
    Review --> Promote["Promote<br/>同步当前事实"]
    Promote --> Archive["Archive<br/>保存历史快照"]
    Review -->|"finding -> owner TNN"| Implement
```

各阶段的完成条件：

| 阶段 | 权威产物 | 完成条件 |
| --- | --- | --- |
| Context | `docs/context/`、ADR、当前规格 | 产品、架构和长期约束有唯一事实源 |
| Spec | `docs/work/<id>/spec.md` | 目标、非目标、AC、风险和授权得到批准 |
| Plan | `docs/work/<id>/plan.md` | Scope Review、数据侦察、预估、并行分组和任务范围卡可执行 |
| Implement | 代码、配置和迁移 | 当前 TNN 的交付物完成，`实际` 已记录 |
| Stabilize | 原 TNN 或 remediation TNN | 范围内缺陷修复且回归通过 |
| Verify | `plan.md` 证据摘要 | 适用测试、构建、检查或人工流程通过 |
| Final Review | 独立审查记录 | 在非编写上下文中走完失败域清单，完整差异无未处理 finding |
| Promote | `docs/specs/`、ADR、changelog | 只同步已实现并验证的当前事实 |
| Archive | 历史工作单元与索引 | 技术门禁完成，工作树干净，活动索引已更新 |

Agent Harness 与上述生命周期正交：工作流 Loop 管理批准目标、任务状态和工程证据；Agent Loop（若存在）管理模型、工具、上下文、审批和运行时状态。没有 Agent Harness 时，项目仍可完整采用本工作流，但必须把 `agent_harness: none` 写入接入声明；业务队列、定时任务或工作进程不能仅因“可恢复”而被称为 Agent Harness。

## 四层边界

| 层 | 负责什么 | 当前仓库是否实现 |
| --- | --- | --- |
| Governance | 生命周期、批准范围、任务所有权、验证门禁和历史关系 | 是，本文档与 `template/docs/agent/` |
| Project Adapter | 项目入口、技术命令、环境依赖、允许路径和本地扩展 | 由接入项目维护，模板见 `template/docs/context/workflow-adoption.md` |
| Business Runtime | 产品代码、数据库、队列、API、UI 和部署运行时 | 否，由目标项目维护 |
| Optional Agent Harness | 模型-工具循环、线程/检查点、沙箱、MCP、审批、观测和评估 | 否；按需接入，契约见 `template/docs/agent/harness.md` |

## 核心模型

### 工作单元

一个工作单元只有一个可观察的主要交付目标，默认最多包含两个紧密相关能力。能力按用户或系统结果定义，不按应用、包、技术名词或 CRUD 动作计数。

任务按工作量而非仅按逻辑边界划分。每个 TNN 记录 `预估`（`S=1`、`M=3`、`L=8`，折算标度 100 行手写 diff/点），完成时记录 `实际` 行数。任务条目数不再作为量级触发条件：条目数是静态且可辩论的，偏差是动态且可核对的。

已完成任务的累计 `实际` 达到 `预估总量` 的 `1.5` 倍时触发 Scope Review，在 `plan.md` 的 `偏差记录` 写明低估原因并重排剩余任务。偏差记录跨工作单元累积，用于校准后续预估——否则工作流对自身成本没有任何度量。

### Scope Review

除偏差触发外，增加高风险边界或出现第二个独立失败域时同样触发。Scope Review 使用以下问题判断工作是否仍应保留在同一个单元：

- 是否只有一个用户可观察的主要交付目标？
- 能力是否共享主要失败域、事实源、恢复或回滚策略？
- 是否能在共同验收环境中验证？
- 公共契约、数据库、权限、队列、外部适配器和 UI 分别由哪个 TNN 拥有？
- 新内容是否引入独立发布、回滚、权限或外部接收方边界？

结论为 `保留` 时，理由必须引用具体 AC 编号、代码路径或失败现象，说明拆分后哪个中间态不可交付；「不可独立发布」这类结论式表述不构成理由。结论为 `拆分` 时，只提出拆分方案，获得用户批准后才能创建新的工作单元。

任务划分本身是 Agent 的自主职责，不需要逐个任务向用户申请批准。Scope Review 的作用是让低估尽早暴露，而不是增加许可环节。

### 任务范围卡

每个实现或验证 TNN 都对应唯一任务范围卡：

```text
交付物 + 输入 + 输出 + 主失败域 + 写入路径 + 非目标
+ AC 映射 + 验证 + 失败/修复归属
```

最终代码审查使用独立审查契约，不伪装成普通实现任务。

### 并行分区

任务默认不串行。`主失败域` 不同、`写入路径` 两两不相交且互不依赖的任务分配同一 `并行组`，校验器检查组内写入路径是否冲突。串行化是成本而不是安全默认值；把明显独立的任务串成一条链需要在 Scope Preflight 说明原因。

### 结构默认拒绝

`spec.md` 约束可观察行为，字段不在其中。加一个 `metadata jsonb`、一个用不到的枚举值、一个"以后可能需要"的可选参数，都可以写成实现选择而不触发确认边界——结构性扩张会被拦住，字段级扩张不会。

因此数据库表/列/枚举值/索引/约束、公共 API 字段与可选参数、配置项、特性开关和共享类型字段必须在 `plan.md` 的 `新增结构登记` 逐行指向一条已存在的 AC，指不出的不实现。判断范围的标准是"这项结构离开本单元后是否还需要被维护"：迁移文件里的列需要登记，函数内的局部变量不需要。

配套的两条：用户没要求的功能点只能在讨论设计阶段提出，且默认不采纳（见 [`startup.md`](template/docs/agent/startup.md) 的建议边界）；每条 AC 标注 `用户要求` 或 `建议采纳`，后者在回顾时是首要删除候选。

校验器只能确认登记表指向的 AC 存在，**看不见漏登记的字段**——它不读迁移文件和 DTO。漏登记由最终审查的「范围与结构膨胀」失败域逐项核对差异发现。

### 单一复审层

任务级只运行机器门（受影响模块测试、构建、类型检查、静态检查、边界检查），不安排独立复审轮次。工作单元级最终审查是唯一的复审层，作为代价必须逐项走完失败域清单（认证与授权投影、越权与混淆代理、并发与幂等、数据解码与序列化、迁移与回滚、敏感数据与日志），见 [`verification.md`](template/docs/agent/verification.md)。

这一层必须在没有编写过这批代码的上下文中执行，并在 `plan.md` 记录 `审查上下文`。删掉分层复审省下的是墙钟，不是"审查者可以是作者"这个独立约束：写代码的上下文持有当时的判断依据，用它审查等于把实现意图当成正确性证据。同一层还需要取舍标准——只报改变行为、权限、数据正确性、失败模式或回滚可行性的问题，格式与命名类合并为一条且上限 5 项，无法判定的写成待验证假设而不是 finding。

### 修复归属

- 已有 AC、所有者和失败域不变：重开原 `owner TNN` 和最终审查。
- 同一所有者和失败域的多个 findings：合并处理。
- 跨多个已完成 TNN，且需要独立回滚、验收或失败归属：新增一个 remediation TNN。
- 引入独立交付目标、事实源、权限或验收环境：重新执行 Scope Review。

## 目录

```text
workflow/
  README.md
  template/
    AGENTS.md
    scripts/
      README.md
      check_workflow.py
    docs/
      index.md
      pitfalls.md
      backlog.md
      context/
        workflow-adoption.md
      agent/
        README.md
        startup.md
        work-units.md
        execution.md
        verification.md
        git-and-operations.md
        harness.md
        code-quality.md
      specs/
        README.md
      adr/
        README.md
      changelog/
        README.md
      research/
        README.md
      work/
        README.md
        _template/
          README.md
          spec.md
          plan.md
```

`template/` 是可复制到目标项目的规范源。它不包含任何具体产品、技术栈或编号前缀。

## 接入项目

1. 将 `template/AGENTS.md` 和 `template/docs/` 复制到目标项目根目录。
2. 将所有 `<...>` 占位符替换为项目真实值。
3. 在 `docs/context/workflow-adoption.md` 固化协议版本、源仓库 revision、接入日期、项目画像、Harness 状态、本地扩展和验证入口。
4. 在 `AGENTS.md` 中填写项目入口、工作单元编号前缀、确认边界和最小质量门禁。
5. 在 `docs/index.md` 中登记项目的 context、接入声明、当前规格和验证入口。
6. 根据项目技术栈补充 `code-quality.md` 与 `verification.md`，不把领域规则堆回根 `AGENTS.md`。
7. 新工作单元从 `docs/work/_template/` 创建；已有活动单元在真实恢复或重开时迁移。

必须替换的占位符：

| 占位符 | 含义 | 示例 |
| --- | --- | --- |
| `<PROJECT_NAME>` | 项目名称 | `Example Service` |
| `<PROJECT_SUMMARY>` | 一句话定位 | `面向团队的内部服务` |
| `<WORK_ID_PREFIX>` | 工作单元编号前缀 | `EX` |
| `<PROJECT_ENTRY>` | 项目事实入口 | `docs/context/product.md` |
| `<PROJECT_BOUNDARIES>` | 需确认的领域边界 | `认证、支付、外部服务` |
| `<PROJECT_VERIFICATION>` | 技术栈验证命令或链接 | `pnpm test && pnpm build` |
| `<DOC_VALIDATION_COMMAND>` | 文档校验命令 | `python scripts/validate_docs.py` |
| `<WORKFLOW_CHECK_COMMAND>` | 工作流结构校验命令 | `python scripts/check_workflow.py` |
| `<PROJECT_CODE_QUALITY>` | 项目代码规范与官方资料 | `docs/context/tech-stack.md` |
| `<ALLOWED_PATHS>` | 允许修改路径 | `apps/**, packages/**, docs/**` |
| `<BOUNDARY_CHECK_COMMAND_OR_NONE>` | 架构边界检查命令 | `pnpm run boundaries` 或 `none` |
| `<BUSINESS_RUNTIME_ENTRY>` | 业务运行时入口 | `apps/api`、`apps/web` |
| `<ENVIRONMENT_DEPENDENCIES>` | 环境与服务依赖 | `Node 24, PostgreSQL 17, Redis` |
| `<GIT_OPERATION_AUTHORIZATION>` | 提交/推送/发布授权 | `允许提交，不推送` |
| `<HARNESS_ENTRY_OR_NONE>` | Agent Harness 入口 | `none` |
| `<WORKFLOW_PROTOCOL_VERSION>` | 目标项目采用的协议版本 | `1.3.2` |
| `<WORKFLOW_SOURCE_REPOSITORY>` | 工作流协议源仓库 | `https://github.com/<owner>/<repo>` |
| `<WORKFLOW_SOURCE_REVISION>` | 接入时固定的 commit/tag | `<commit-or-tag>` |
| `<WORKFLOW_ADOPTED_AT>` | 接入日期 | `YYYY-MM-DD` |
| `<PROJECT_PROFILE>` | 项目运行时和交付形态 | `Node service / monorepo / ...` |
| `<AGENT_HARNESS>` | Agent Harness 名称、版本或 `none` | `none` |

## 迁移边界

### 1.3.1 -> 1.3.2 分区判定前置

本版只调整一条规则的位置和触发时机，不新增字段、检查项或机制。

`1.3.1` 及以前，`startup.md` 的多工作单元规划节以「一次规划多个独立目标时」为前提，规定了判定为多目标之后做什么，但没有任何一步要求先判定是不是多目标。粒度判据在 `work-units.md`，两节之间零交叉引用。默认行为因此偏向单单元：含多件事的需求顺着读取顺序走进单单元 Preflight，直到累计实际达预估 `1.5` 倍才由 Scope Review 判 `拆分`，退回事后补救。

| 变更 | 影响 |
| --- | --- |
| 多工作单元规划节增加判定前置句，并链接 `work-units.md` 的粒度判据 | 判据仍只在 `work-units.md` 一处；新增的是读取顺序上的接入点 |

迁移：复制新版 `docs/agent/startup.md` 的多工作单元规划节，在 `workflow-adoption.md` 更新版本。无破坏性变更，活动单元和归档单元都不需回写。

### 1.3.0 -> 1.3.1 收尾节修复

本版只删减和合并，不新增机制。修复 1.3.0 的一处断链：`plan.md` 的失败域清单少了第 7 项 `范围与结构膨胀`，而它是唯一核对 `新增结构登记` 的失败域。换上下文的审查者只读 `spec.md`、`plan.md` 和差异，按 6 项清单走完即认为完成，1.3.0 的结构登记在收尾侧没有对应核对动作。

| 变更 | 影响 |
| --- | --- |
| 失败域清单补齐第 7 项，改为 7 行表格逐项填结论 | 新建单元适用；旧单元不回写 |
| `审查上下文` 枚举 `新会话\|独立 Subagent\|同会话` -> `换上下文\|同会话` | **破坏性**：已写 `新会话` 或 `独立 Subagent` 的活动单元检查 12 失败 |
| 删除 `残余风险`、`剩余风险`，合并到 `当前风险` | 旧字段无害残留 |
| 删除单元级 `验证建议`（保留 finding 级）和 `审查范围` | 旧字段无害残留 |
| 明确审查者不读 `执行记录` 的实现者结论 | 无校验器强制 |

迁移：复制新版 `check_workflow.py` 和 `docs/work/_template/plan.md`，在 `workflow-adoption.md` 更新版本。已有活动单元只在真实恢复或重开时把 `审查上下文` 改为 `换上下文`；归档单元保持原文，校验器对 `archived` 只校验状态枚举。

### 1.2.0 -> 1.3.0 增量变更

无破坏性变更：旧 `plan.md` 缺少 `新增结构登记` 时校验器解析到空表，不报错。

| 变更 | 影响 |
| --- | --- |
| `plan.md` 新增 `新增结构登记`，字段级结构必须指向 AC | 新建单元适用；旧单元不回写 |
| `spec.md` 第 5 节改为「目标行为与覆盖范围」，指向 `docs/specs/` 落点 | 旧 `spec.md` 仍合法 |
| 每条 AC 标注 `用户要求` 或 `建议采纳` | 无校验器强制，回顾时用于筛删除候选 |
| 新增检查 14（登记表 AC 引用可达） | 只在存在登记表时生效 |
| 任务级新增测试数据清理门禁 | 涉及数据库读写的任务适用 |

迁移只需三步：复制新版 `check_workflow.py`、把 `docs/work/_template/` 换成 1.3.0 骨架、在 `workflow-adoption.md` 更新版本和检查项。已有单元不动。

### 1.1.0 -> 1.2.0 破坏性变更

| 变更 | 影响 |
| --- | --- |
| 任务表 7 列 -> 9 列（新增 `并行组`、`预估`、`实际`） | 旧 `plan.md` 结构校验失败 |
| 任务范围卡新增 `写入路径` | 旧范围卡缺字段 |
| 证据契约 9 字段 -> 4+1（移除 `commit_sha`、`run_id`、`environment`、`timestamp`） | 旧证据行仍合法，多余字段不报错 |
| 移除 `压缩恢复次数`、上下文预算字段 | 旧字段无害残留 |
| Scope Review 量级触发由任务数改为预估偏差 1.5 倍 | 需补 `预估总量` 才能判定 |
| 新增归档门 `--archive-gate` | 脏工作树不能归档 |
| 最终审查新增 `审查上下文` 字段 | 代码变更单元缺该字段校验失败 |

已接入项目按以下顺序迁移，**不要批量回写历史单元**：

1. 复制 `template/scripts/check_workflow.py`，在 `workflow-adoption.md` 登记 `<WORKFLOW_CHECK_COMMAND>`。
2. 校验器只扫描 `docs/work/` 下的活动单元。归档单元保持原文；若旧活动单元暂不迁移，先从 Backlog 确认其归档状态。
3. 新建单元直接使用 1.2.0 骨架。旧活动单元只在真实恢复或重开时补 `并行组`、`预估`、`实际` 和 `写入路径`。
4. 迁移完成后在 `workflow-adoption.md` 更新采用版本。

- 新契约直接用于新建工作单元。
- 旧活动单元只在以后真实恢复或重开时补 Scope 和范围卡。
- 归档单元保持历史原文，不为补字段而扫描、批量迁移或回写。
- 新行为明显不同于旧单元时创建后续工作单元，通过 `来源工作单元`、`变更类型` 和覆盖关系导航；不把旧正文标成“过期语法”。

## 工作流讨论与外部研究

讨论或调整本工作流时，不能只依据模型印象、二手总结或单次使用体验。涉及 Agent、Loop、Graph、上下文压缩、长期任务、多代理、评估和人工确认等主题时，执行以下研究要求：

1. 先检索 OpenAI 与 Anthropic 的官方文档、工程博客、研究文章、官方代码仓库和发布说明；两家都要覆盖，不能只用一家资料得出通用结论。
2. 再到 X 搜索相关研究员、工程师和产品负责人的原帖，以发现尚未沉淀进稳定文档的新实践。只接受可打开的作者原帖；截图、搜索摘要、转述、聚合站和无来源摘录只能作为线索。
3. 每条证据记录 URL、作者或组织、发布日期、访问日期、来源类型、可核验主张、适用范围和限制。滚动文档与时效性帖子在重要决策前重新打开核验。
4. 明确区分官方稳定说明、官方工程经验、员工个人观点、项目综合判断和待验证假设。X 帖子是时效性评论，不能与官方规范等同。
5. 重要原则至少在 OpenAI、Anthropic 两边交叉检查，并用当前项目的失败记录或实验验证。厂商特定的上下文、压缩、记忆、权限和子代理行为只能描述对应产品，不能直接升级为通用规则。
6. 从可复现问题出发选择最简单的有效机制。没有明确失败模式、评估收益或风险收益时，不增加 Graph 层级、Loop 层级、多代理数量和新的强制文档。

后续讨论仍需主动搜索 OpenAI、Anthropic 官网以及相关人员在 X 的最新原帖。

## 维护方式

工作流规则先在本仓库修改和审查，再按项目领域边界同步到使用方。同步时应保持语义一致，但允许目标项目补充技术栈、数据安全和外部服务规则。

每条规则只保留一个权威位置：根 `AGENTS.md` 保存所有任务都必须知道的内核；`docs/agent/` 按触发条件保存细则；`docs/context/workflow-adoption.md` 保存项目接入事实；模板只保留字段骨架并链接回协议。协议行为改变时提升版本号，并要求新接入或主动迁移的活动单元记录采用版本；历史 `docs/work/` 不因版本升级而批量回写。

机器校验器为 [`template/scripts/check_workflow.py`](template/scripts/check_workflow.py)，检查项和设计边界见 [`template/scripts/README.md`](template/scripts/README.md)。它只对 `docs/work/` 下的活动单元生效，不追溯扫描归档单元。

新增检查项的标准是完全确定性：任何需要判断"理由是否充分"的规则留在 `docs/agent/` 由执行者遵守，不进校验器。规则能编码为检查时优先编码，而不是继续加长 `AGENTS.md`。
