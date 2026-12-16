# 项目骨架与共享模型

> ID：`LIB-001`
>
> 状态：`draft`

## 目标

一条命令起 `server` 和 `web`，健康检查通过；共享模型的表、枚举和错误码就位，后面的单元直接用。

## 非目标

- 不做任何业务接口和页面。

## 验收标准

- AC-01（`用户要求`）：按 [部署契约](../../context/deploy.md) 起 `server` 与 `web`，两个模块的健康检查都返回成功。
- AC-02（`AI 定`）：[共享模型](../../context/model.md) 的实体、枚举、错误码原样建成表、类型和常量；迁移可以重复执行。
- AC-03（`AI 定`）：`server/.env.example` 的键都被启动配置读取，`scripts/workflow.conf` 登记了 `env-group`，文档校验通过。
- AC-04（`AI 定`）：起停脚本和 e2e 测试设施就位，有一条能跑通的冒烟用例。

## 验收方式

`B Agent 验收`

## 涉及的当前事实

- Promote `specs/loan.md#数据契约归档时再生成` ← `context/model.md#实体`、`context/model.md#枚举`、`context/model.md#错误码`

## 依赖

- 无

## 批准记录

- 批准依据：
- 批准时间：
- 特殊授权：无
