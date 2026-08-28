# 启动、读取与 Preflight

本文件是新任务、规划和恢复会话时的强制清单。

## 读取顺序

1. 读取根 [`AGENTS.md`](../../AGENTS.md) 和 [`docs/index.md`](../index.md)。
2. 读取 [`context/workflow-adoption.md`](../context/workflow-adoption.md)，确认协议版本、源 revision、项目画像、允许路径、验证命令、环境依赖和 Harness 状态。
3. 按任务读取 context、当前规格、ADR、[`pitfalls.md`](../pitfalls.md) 和 research。
4. 读取 [`docs/backlog.md`](../backlog.md)，确认活动单元、状态和依赖。
5. 读取目标单元的 `README.md`、`spec.md` 和 `plan.md`；按当前 TNN 链接读取补充材料。
6. 执行 `<DOC_VALIDATION_COMMAND>`，检查 `git status --short`、基线 commit 和相关差异，保护已有修改。

只读调查和明确的文档初始化可以不创建工作单元；涉及代码、架构、配置或数据的独立目标必须归入已批准工作单元。新目标先说明范围、非目标、依赖和风险，获得用户同意后才能创建 `<WORK_ID_PREFIX>-*`。

## 多工作单元规划

一次规划多个独立目标时，在功能编码前集中确认产品语义、用户流程、架构边界、技术栈、数据模型、外部服务和部署方式。按依赖拆分并分别完成 `spec.md`、登记 Backlog；跨单元长期契约写入 context 或 ADR。未解决的语义和风险取舍保持 `draft`，集中请求用户决定。

## Preflight

Preflight 是编码前的唯一前置检查，分 `Scope Preflight`（范围）、`数据侦察`（既有数据）和 `Runtime Preflight`（运行条件）三节，全部写入 `plan.md`。全文只使用这三个名称。

### Scope Preflight

编码前在 `plan.md` 完成 Scope Preflight。`spec.md` 只保存用户批准的目标、能力、非目标、高风险边界和 AC；`plan.md` 是 Scope Review、失败域、恢复边界、所有者和任务范围卡的唯一动态事实源。

Scope Preflight 必须说明：

- 一个可观察的主要交付目标，以及按用户或系统结果定义的能力清单。
- 主要失败域、唯一事实源、恢复或回滚边界、共同验收环境。
- 公共契约、数据库、权限、队列、外部适配器和 UI 的所有者。
- 每个实现或验证 TNN 的唯一范围卡位置。

触发条件、`保留|拆分` 结论要求、预估与并行分组规则见 [`work-units.md`](work-units.md)。`拆分` 时保持当前单元 `draft|blocked`、Preflight 为 `blocked`，获得用户批准后才能创建新单元。

### 数据侦察

涉及既有数据的工作单元，在写 `spec.md` 之前先跑只读统计：受影响记录量、空值/零值分布、孤儿引用和需要用户决定的数据语义。结果写入 `plan.md` 的数据侦察节，并同步到 `spec.md` 的「当前状态 / 数据实况」。

数据状态语义无法靠讨论前置——只能先看一眼。批准前暴露的数据问题由用户一次决定；留到实现阶段才发现的数据问题会直接阻塞任务。

### Runtime Preflight

记录工具链和依赖、配置完整性、敏感文件跟踪状态、服务可用性、端口和临时资源、数据库迁移策略、外部接收方及允许数据、Git/发布授权、基线 commit、允许修改路径、批准引用、用户待处理事项和残余风险。若接入声明存在 Agent Harness，再记录其 runtime、工具/沙箱策略、checkpoint、事件/观测和 evaluator；`agent_harness: none` 时明确标记为不适用。

`Preflight 状态：passed` 只有在 Scope Review 为 `保留`、适用 TNN 都有完整范围卡且运行条件完成后才能开始功能编码。动态依赖在实际启动前再次检查；失败按已记录恢复策略处理或标记 `blocked`。

请求批准前集中提出所有影响产品、契约、安全、数据和风险语义的问题，不把可前置解决的确认分散到开发过程。
