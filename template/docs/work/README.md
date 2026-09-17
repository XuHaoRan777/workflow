# 工作单元

一个工作单元 = 一个可验收的交付目标。目录布局：

```text
docs/work/<WORK_ID_PREFIX>-NNN-slug/
  spec.md      # 目标、非目标、验收标准、涉及的当前事实、批准记录
  plan.md      # 状态、任务表、证据、决策与偏差
  evidence/    # 可选，截图与日志
```

不需要 README。规则见 [`AGENTS.md`](../../AGENTS.md) 第 5 节，模板见 [`_template/`](_template/)。编号取现有最大号加一。

`plan.md` 是快照，只记"做了什么、怎么验证的"。业务事实写进 [`docs/specs/`](../specs/README.md)，不写在这里。
