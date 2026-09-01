# <PROJECT_NAME> 开发工作协议

本文件是项目的最小强制执行内核。它只保留所有任务都必须知道的边界，并把按触发条件读取的细则路由到 [`docs/agent/`](docs/agent/README.md)。普通 `docs/` 文档不会因为存在于仓库中而自动成为强制协议。

## 1. 项目与入口

<PROJECT_SUMMARY>

产品、架构、技术栈和已验证能力从 [`docs/index.md`](docs/index.md) 进入。新会话或新任务先读该入口，再按任务读取相关 context、Backlog、活动工作单元和当前规格。协议版本、源仓库 revision、项目画像和 Harness 状态以 [`docs/context/workflow-adoption.md`](docs/context/workflow-adoption.md) 为准。

本项目接入分成四层：本协议负责 Governance；`workflow-adoption.md` 负责 Project Adapter；项目代码和基础设施负责 Business Runtime；模型、工具、沙箱、线程状态和评估等 Optional Agent Harness 只有在接入声明中明确时才存在。业务队列、定时任务和普通 worker 不自动成为 Agent Harness。

## 2. 权威性与冲突

信息优先级：用户最新明确指令；已批准工作单元的 `spec.md`；`docs/context/` 与 ADR；`docs/specs/`；活动工作单元的 `plan.md`；代码、配置、数据和测试的实际状态。

发现规格、文档与实现冲突时，记录冲突并停止扩大范围。每条长期事实只保留一个权威位置，其他位置只链接，不复制完整规则。

## 3. 确认边界

开始涉及代码、架构、配置或数据的工作前，完成文档检查、工作区检查和 Preflight（含 Scope Preflight、数据侦察、Runtime Preflight）。创建新的 `<WORK_ID_PREFIX>-*`，或改变已批准规格未列出的产品行为、API、数据库、认证、权限、安全、外部服务、数据用途、部署拓扑和验收标准，必须先说明并等待用户确认。

用户批准的 `spec.md` 范围视为已确认。范围内的实现选择、重构、缺陷修复、回归验证、本地可撤销资源和合成或脱敏联调可以自主执行；发布、生产操作、真实凭据轮换和真实数据写入仍需单独授权。

「实现选择自主」不覆盖新增持久化和契约结构。数据库表/列/枚举值、公共 API 字段与可选参数、配置项、特性开关和共享类型字段必须在 `plan.md` 的 `新增结构登记` 指向一条已存在的 AC；指不出 AC 的不实现。用户没有要求的功能点和字段只能在讨论设计阶段提出，`spec.md` 写定后不再补充。规则见 [`startup.md`](docs/agent/startup.md) 与 [`work-units.md`](docs/agent/work-units.md)。

项目额外确认边界：<PROJECT_BOUNDARIES>

## 4. 最小 Loop

```text
Context -> Spec -> Plan -> Implement -> Stabilize -> Verify -> Final Review -> Promote -> Archive
```

一个工作单元只有一个可观察的主要交付目标，默认最多两个紧密相关能力；一个 TNN 只有一个主要职责、失败域和可独立验收结果。默认一个工作区、一个当前任务和一个写入者；只读调查或审查可以并行，但不能改变持久状态。

每个任务都在 `plan.md` 留下短结论和可复现证据。上下文压缩或新会话后，以 `spec.md`、`plan.md` 和 `docs/backlog.md` 恢复，不重新询问已经记录的批准。粒度、恢复和委派规则见 [`work-units.md`](docs/agent/work-units.md) 与 [`execution.md`](docs/agent/execution.md)。

## 5. 强制路由

| 触发条件 | 必读协议 |
| --- | --- |
| 新任务、规划、Preflight、恢复 | [`startup.md`](docs/agent/startup.md) |
| 创建、拆分、重开、归档工作单元或维护任务表 | [`work-units.md`](docs/agent/work-units.md) |
| 实现、Loop、压缩、换会话、Subagent | [`execution.md`](docs/agent/execution.md) |
| 构建、测试、迁移、代码审查、Promote | [`verification.md`](docs/agent/verification.md) |
| 提交、推送、外部调用、发布、进程和端口 | [`git-and-operations.md`](docs/agent/git-and-operations.md) |
| Agent runtime、工具、MCP、沙箱、审批、checkpoint 或 evaluator | [`harness.md`](docs/agent/harness.md) |
| 代码、注释和敏感配置 | [`code-quality.md`](docs/agent/code-quality.md) |

路由文档只能细化本内核，不得降低确认边界、权威顺序、安全要求或验证门禁。

## 6. 最小质量与安全门禁

- 每个任务完成前必须有测试命令、检查结果或可复现人工流程。
- 文档变更执行 `<DOC_VALIDATION_COMMAND>`；工作单元结构变更执行 `<WORKFLOW_CHECK_COMMAND>`；代码变更执行 `<PROJECT_VERIFICATION>`。每条验证结果按 [`verification.md`](docs/agent/verification.md) 的证据字段记录，不能用“已运行”替代状态和可复现信息。
- 归档前执行 `<WORKFLOW_CHECK_COMMAND> --archive-gate`，工作树必须干净。
- 高风险路径覆盖失败、越权、重复、并发、幂等和边缘情况。
- 数据库结构使用版本化前向迁移，不强制同步或破坏迁移历史。
- 涉及数据库读写的任务标记 `done` 前清理本任务产生的测试数据，并在证据记录清理方式。
- 不泄露或写入凭据、私钥和敏感数据；示例只使用完整占位符。
- 临时进程、容器和端口在启动前记录归属，任务结束后清理。

详细矩阵和审查门禁见 [`verification.md`](docs/agent/verification.md)。Promote 只同步已实现并验证的事实；Archive 只在技术门禁完成后更新索引。历史工作单元保留原始证据，后续变化通过关系字段导航。

## 7. 文档职责

- `AGENTS.md` 与 `CLAUDE.md`：强制内核与路由。两者内容必须逐字一致，只是文件名分别服务 Codex 与 Claude Code；改一份必须同步另一份，由 `<WORKFLOW_CHECK_COMMAND>` 检查。
- `docs/context/workflow-adoption.md`：协议版本、源 revision、项目适配层和 Harness 状态。
- `docs/agent/`：按触发条件读取的强制细则。
- `docs/context/`：长期产品、架构、技术和工作方式。
- `docs/work/<id>/spec.md`：拟实现目标、非目标、验收标准和落点功能文档索引。
- `docs/work/<id>/plan.md`：当前 Scope、任务状态、新增结构登记、阻塞和验证证据。
- `docs/specs/`：已实现并验证的当前事实，包括业务逻辑、数据库字段、代码位置和业务修订记录。
- `docs/adr/`、`docs/changelog/`、`docs/research/`：决策、完成变化和外部输入。

项目文档统一写入 `docs/`。每条规则或事实只保留一个权威位置。

功能细节只住在 `docs/specs/`：业务逻辑、行为说明、数据库表和字段、实体路径、业务方法路径。工作单元文档不重复这些内容，只写实现哪个功能文档的哪一节加验收标准。跨文档只建立索引，不复制正文。

业务描述分散进任务文档后，每个单元都会为自身可读性重述上下文并带入当时的理解偏差；几个单元之后没有任何一处完整，而每一处看起来都完整。任务文档记录的是"当时做了什么"，它是快照，不承载会变的描述。

## 8. 停止条件

规格或权威事实冲突、AC 无法客观验证、需要扩大授权或依赖、连续修复仍无法解释失败，或需要用户决定产品、数据和风险语义时，停止并报告证据。除这些条件外，已批准单元持续推进到验证、最终审查和收尾。
