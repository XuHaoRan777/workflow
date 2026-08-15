# 工作单元

较大的功能、重构、跨模块缺陷或外部服务集成使用工作单元目录：

```text
docs/work/<id>/
  README.md
  spec.md
  plan.md
  tNN-*.md  # 可选的长契约、状态机、实验或失败记录
```

[`_template/`](_template/) 提供基础文件。`README.md` 只负责入口和历史导航；`spec.md` 保存批准范围；`plan.md` 保存唯一动态 Scope、任务状态和证据。

目录、状态、粒度、依赖、重开和归档约束见 [`work-units.md`](../agent/work-units.md)，验证和收尾见 [`verification.md`](../agent/verification.md)。

创建新单元时：

1. 从 `_template/` 复制三个文件。
2. 替换 `<WORK_ID_PREFIX>`、名称、日期和所有占位符。
3. 在 `spec.md` 完成目标、非目标、AC、风险与批准记录。
4. 在 `plan.md` 完成 Scope Review 和 TNN 范围卡。
5. 将活动单元登记到 `docs/backlog.md`。

新契约不追溯扫描或改写归档单元。旧活动单元只在真实恢复或重开时迁移。
