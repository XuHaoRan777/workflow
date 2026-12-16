# 工作单元

一个工作单元 = 一个可验收的交付目标。目录布局：

```text
docs/work/<前缀>-NNN-slug/
  spec.md      # 目标、非目标、验收标准、验收方式、结构与契约、正式规格目标和基线来源、依赖、批准记录
  plan.md      # 状态、任务表、证据、交接（方式 A）、回修、决策与偏差（含追加的 Promote 目标）
  evidence/    # 方式 B 取证时的本地截图与日志，不入库，归档前删除
```

不需要 README。规则见 [`AGENTS.md`](../../AGENTS.md) 第 6 节，模板见 [`_template/`](_template/)。编号取现有最大号加一；从讨论到开工的步骤见 [`howto/open-unit.md`](../howto/open-unit.md)。

`plan.md` 是快照，只记"做了什么、怎么验证的"。业务事实写进 [`docs/specs/`](../specs/README.md)，不写在这里。归档后的单元是历史：`specs/`、`context/`、`adr/`、`pitfalls.md` 不链接它（校验器检查），新会话只在当前单元「依赖」列出或用户点名时读它。单元归档前用户测出的问题是它的回修，记在本单元 `plan.md`「回修」；归档后真机测试中的零碎改动不开单元，记 [`docs/testlog.md`](../testlog.md)。收尾步骤见 [`howto/archive.md`](../howto/archive.md)。
