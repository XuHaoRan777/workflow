# Agent 协议路由

根 [`AGENTS.md`](../../AGENTS.md) 是最小强制内核。本目录的文件按触发条件提供细则，不得降低根协议的确认边界、权威顺序、安全要求或质量门禁。

| 文档 | 读取时机 | 负责内容 |
| --- | --- | --- |
| [`startup.md`](startup.md) | 新任务、规划、Preflight、恢复 | 读取顺序、工作区检查、批准前置条件 |
| [`work-units.md`](work-units.md) | 工作单元、任务表、拆分、重开、归档 | 粒度、Scope、状态、依赖和历史关系 |
| [`execution.md`](execution.md) | 实现、Loop、压缩、换会话、Subagent | 单任务推进、恢复和委派边界 |
| [`verification.md`](verification.md) | 构建、测试、迁移、审查、Promote | 风险驱动验证、最终审查和收尾 |
| [`git-and-operations.md`](git-and-operations.md) | Git、外部服务、进程、端口、发布 | 授权、清理和不可逆操作 |
| [`harness.md`](harness.md) | Agent runtime、工具、MCP、沙箱、审批、checkpoint、观测或 evaluator | 可选 Harness 的边界和接入契约 |
| [`code-quality.md`](code-quality.md) | 编码、审查、注释、敏感配置 | 可读性、边界和安全要求 |

工作单元字段见 [`docs/work/README.md`](../work/README.md)。
