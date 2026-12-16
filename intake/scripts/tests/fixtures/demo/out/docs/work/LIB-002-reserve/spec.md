# 读者预约与取消

> ID：`LIB-002`
>
> 状态：`draft`

## 目标

读者能在网页上预约和取消图书，管理员能上架图书。

## 非目标

- 不做取书、归还和超时取消。

## 验收标准

场景见 [借阅场景](../../context/scenarios-loan.md)，接口见 [借阅接口](../../context/api-loan.md)，规则见 [借阅规则](../../context/rules-loan.md)。

- AC-01（`用户要求`）：预约成功生成待取书单，库存减一（S-LOAN-01）。
- AC-02（`用户要求`）：达到限额或没有库存时拒绝预约，不创建借阅单，不改库存（S-LOAN-02、S-LOAN-03）。
- AC-03（`建议采纳`）：取书前取消自己的预约后归还库存（S-LOAN-04）。
- AC-04（`用户要求`）：管理员上架的图书及库存可在列表查看（S-LOAN-09）。
- AC-05（`用户要求`）：读者调用上架接口被拒绝，错误码 `FORBIDDEN`；读者取消别人的借阅单被拒绝，错误码 `FORBIDDEN`。

## 验收方式

`B Agent 验收`

## 涉及的当前事实

- Promote `specs/loan.md#预约与取消` ← `context/rules-loan.md#R-LOAN-01`、`context/rules-loan.md#R-LOAN-02`、`context/rules-loan.md#R-LOAN-05`
- Promote `specs/loan.md#预约与取消` ← `context/scenarios-loan.md#S-LOAN-01`、`context/scenarios-loan.md#S-LOAN-02`、`context/scenarios-loan.md#S-LOAN-03`、`context/scenarios-loan.md#S-LOAN-04`
- Promote `specs/loan.md#图书上架` ← `context/rules-loan.md#R-LOAN-06`、`context/scenarios-loan.md#S-LOAN-09`

## 依赖

- LIB-001

## 批准记录

- 批准依据：
- 批准时间：
- 特殊授权：无
