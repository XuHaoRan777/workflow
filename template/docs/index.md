# <PROJECT_NAME> 文档入口

`docs/` 是项目唯一文档入口。

## 阅读顺序

1. [`../AGENTS.md`](../AGENTS.md)：项目强制内核与路由。
2. [`agent/`](agent/README.md)：按当前动作读取强制细则。
3. [`context/workflow-adoption.md`](context/workflow-adoption.md)：协议版本、项目适配层、环境和 Harness 状态。
4. `<PROJECT_ENTRY>`：项目定位、架构和技术基线。
5. [`backlog.md`](backlog.md)：活动工作单元和依赖。
6. 目标单元的 `README.md`、`spec.md`、`plan.md` 和当前 TNN 补充材料。
7. 与任务相关的当前规格、ADR、pitfalls、research 和 changelog。

## 文档分层

| 位置 | 时间语义 | 用途 |
| --- | --- | --- |
| `context/` | 长期基线 | 产品、架构、技术和工作方式 |
| `context/workflow-adoption.md` | 接入事实 | 协议版本、源 revision、项目画像、环境、验证命令和 Harness 状态 |
| `agent/` | 强制细则 | Agent 执行协议，不是产品事实 |
| `work/<id>/spec.md` | 拟实现 | 批准目标、非目标和 AC |
| `work/<id>/plan.md` | 当前执行 | Scope、任务、阻塞和证据 |
| `specs/` | 当前事实 | 已实现且验证过的行为和契约 |
| `backlog.md` | 当前索引 | 活动工作单元和依赖顺序 |
| `adr/` | 决策历史 | 重要取舍及原因 |
| `changelog/` | 完成历史 | 已完成的重要变化 |
| `research/` | 外部输入 | 调研、比较和实验 |
| `pitfalls.md` | 累积经验 | 已踩过且可能重复的具体问题 |

## 权威职责

- 根 `AGENTS.md` 是强制内核；`agent/` 保存按触发条件读取的强制细则。
- `spec.md` 保存批准范围；`plan.md` 是动态 Scope 和执行状态的唯一事实源。
- `specs/` 只保存已实现并验证的当前事实。
- `context/workflow-adoption.md` 只保存项目如何采用本协议，不复制产品规则或任务状态。
- `_template/` 只定义字段骨架，具体规则链接回协议。

## 项目验证

- 文档：`<DOC_VALIDATION_COMMAND>`
- 工作流结构：`<WORKFLOW_CHECK_COMMAND>`
- 项目：`<PROJECT_VERIFICATION>`
