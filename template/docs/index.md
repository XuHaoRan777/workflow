# <PROJECT_NAME> 文档入口

## 阅读顺序

1. [`../AGENTS.md`](../AGENTS.md)：强制内核，每次会话必读。
2. [`specs/README.md`](specs/README.md)：唯一的"现在是什么"，按任务涉及的模块进入。
3. [`backlog.md`](backlog.md)：上线还缺什么、正在做什么、待人工验收什么。
4. 目标工作单元的 `spec.md`、`plan.md`。
5. 需要时：[`context/`](context/dev-environment.md)、[`adr/`](adr/README.md)、[`pitfalls.md`](pitfalls.md)、[`howto/`](howto/README.md)。

## 文档分层

| 位置 | 时间语义 | 用途 |
| --- | --- | --- |
| `specs/` | 当前事实 | 行为与不变量是权威；数据契约和代码路径归档时再生成 |
| `backlog.md` | 当前索引 | 上线能力清单、活动单元、待开缺口、待人工验收 |
| `work/<id>/` | 快照 | 一次交付的目标、任务、证据、决策；不承载业务描述 |
| `context/` | 长期基线 | 产品、技术栈、设计系统、开发环境 |
| `adr/` | 决策历史 | 为什么这样决定 |
| `pitfalls.md` | 累积经验 | 已证实仍适用的坑 |
| `howto/` | 操作步骤 | 项目专属、按触发条件读取 |

文档变更后运行 `<DOC_VALIDATION_COMMAND>`，归档前加 `--archive-gate`。历史变更看 `git log` 和各 spec 的修订记录。
