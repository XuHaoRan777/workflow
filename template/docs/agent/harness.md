# 可选 Agent Harness 接入契约

本文件只在项目接入声明中的 `agent_harness` 不是 `none`，或任务涉及 Agent runtime、模型工具调用、MCP、沙箱、checkpoint、thread/session、审批、事件流、观测或 evaluator 时读取。它描述运行时边界，不把 Harness Inc、OpenAI Codex harness、DeepSeek Harness 或任意框架变成默认依赖。

## 术语边界

- **工作流 Loop**：本协议的 `Context -> Spec -> Plan -> Implement -> Stabilize -> Verify -> Final Review -> Promote -> Archive`。
- **Agent Loop**：模型根据上下文决定是否调用工具，直到完成、暂停或达到停止条件的运行时循环。
- **Agent Harness**：包在 Agent Loop 外围、负责工具执行、权限/沙箱、线程状态、恢复、审批、观测和评估的系统。
- **业务 Runtime**：产品 API、数据库、队列、worker、定时任务和 UI。它们可以可靠，但不因此成为 Agent Harness。

## 最小接入记录

在 `docs/context/workflow-adoption.md` 记录：

| 能力 | 必须说明 |
| --- | --- |
| runtime | 名称、版本、启动入口和模型/供应商边界 |
| tools | 工具清单、参数契约、失败语义和幂等要求 |
| permissions | 沙箱、网络、文件路径、凭据和审批策略 |
| state | thread/session 标识、checkpoint、resume/fork/archive 和事件日志位置 |
| context | system prompt、项目地图、动态检索、compaction 和外部记忆边界 |
| observability | 日志、trace、指标、敏感字段脱敏和保留期限 |
| evaluation | evaluator、golden cases、通过阈值、人工复核和回归入口 |
| recovery | 超时、工具失败、重试、暂停、恢复、回滚和停止条件 |
| data | 允许读取/写入的项目数据、外部接收方和真实数据授权 |

没有这些证据时，接入状态保持 `provisional` 或 `blocked`，不得把“模型生成了代码”写成 Harness 已验证。

## 与工作流的连接

Harness 运行记录只能作为 `plan.md` 的输入证据，不能替代：

1. `spec.md` 的用户批准、非目标和验收标准；
2. `plan.md` 的 TNN 所有权、变更清单和恢复摘要；
3. `verification.md` 的统一验证证据；
4. `git-and-operations.md` 的路径、提交、外部调用和生产授权。

Agent Harness 需要改变项目权限、数据用途、部署拓扑或外部接收方时，先重新执行 Scope Review 并请求用户确认。Harness 运行时的自动恢复、重试和 evaluator 失败都必须映射到明确的工作流状态，不得静默推进到 Promote 或 Archive。
