# 工作流接入声明

本文件是项目适配层的唯一事实源。它记录项目采用哪个工作流协议、如何运行验证以及是否存在 Agent Harness；不复制产品规格、工作单元状态或业务运行时规则。

## 接入元数据

- `workflow_protocol_version`：`<WORKFLOW_PROTOCOL_VERSION>`
- `source_repository`：`<WORKFLOW_SOURCE_REPOSITORY>`
- `source_revision`：`<WORKFLOW_SOURCE_REVISION>`
- `adopted_at`：`<WORKFLOW_ADOPTED_AT>`
- `adoption_status`：`provisional|active|superseded`
- `project_profile`：`<PROJECT_PROFILE>`
- `agent_harness`：`<AGENT_HARNESS>`（没有运行时填写 `none`）

## 四层映射

| 层 | 项目入口 | 责任边界 |
| --- | --- | --- |
| Governance | 本仓库协议版本和 `docs/agent/` | 生命周期、批准、任务所有权、验证和历史关系 |
| Project Adapter | `AGENTS.md`、本文件、`docs/index.md` | 项目入口、技术命令、环境、允许路径和本地扩展 |
| Business Runtime | `<BUSINESS_RUNTIME_ENTRY>` | 产品代码、数据、队列、API、UI 和部署 |
| Optional Agent Harness | `<HARNESS_ENTRY_OR_NONE>` | 模型、工具、沙箱、状态、审批、观测和评估 |

## 本地扩展

- 文档校验：`<DOC_VALIDATION_COMMAND>`
- 工作流结构校验：`<WORKFLOW_CHECK_COMMAND>`（默认 `python scripts/check_workflow.py`）
- 项目验证：`<PROJECT_VERIFICATION>`
- 边界或结构检查：`<BOUNDARY_CHECK_COMMAND_OR_NONE>`
- 环境依赖：`<ENVIRONMENT_DEPENDENCIES>`
- 允许修改路径：`<ALLOWED_PATHS>`
- 提交/推送/发布：`<GIT_OPERATION_AUTHORIZATION>`

## Harness 状态

若 `agent_harness: none`，写明：

- 本项目仍采用 Governance 和 Project Adapter 层；
- 业务 runtime 的队列、worker、session、审计、日志和 health 不属于 Agent Harness；
- 未实现模型-工具 loop、thread/checkpoint、sandbox/tool policy、MCP、evaluator 或 harness-specific event stream；
- 任何未来接入都必须补齐 [`harness.md`](../agent/harness.md) 的最小记录，并重新检查权限、数据和外部服务边界。

若存在 Harness，按 [`harness.md`](../agent/harness.md) 记录 runtime、tools、permissions、state、context、observability、evaluation、recovery 和 data，且给出可复现入口。

## 已知偏差与迁移边界

- 当前声明只描述接入，不追溯改写历史工作单元。
- 版本升级直接适用于新工作单元；活动单元只在真实恢复或重开时记录采用版本和变更清单；归档 `docs/work/` 保持原文。
- 文档、计划和代码不一致时，记录文件、基线 commit、实际行为和待处理决定；本声明不把冲突自动改成“已解决”。
