# 开发环境与验证入口

本文件只记录环境事实和命令。规则在 [`AGENTS.md`](../../AGENTS.md)，操作步骤在 [`../howto/`](../howto/README.md)。

## 环境

- 运行时与包管理器：
- 应用与包：
- 本地数据库 / 缓存 / 端口：
- 部署验证环境（是否含真实数据、授权边界）：

## 验证命令

| 范围 | 命令 |
| --- | --- |
| 文档 | `<DOC_VALIDATION_COMMAND>`；归档前 `--archive-gate`；改校验器、钩子或 `scripts/workflow.conf` 后 `python -m unittest discover -s scripts/tests -t .` |
| 全量 | `<PROJECT_VERIFICATION>` |

## 已知偏差

- 
