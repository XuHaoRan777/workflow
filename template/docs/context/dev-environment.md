# 开发环境与验证入口

本文件只记录环境事实和命令。规则在 [`AGENTS.md`](../../AGENTS.md)，操作步骤在 [`../howto/`](../howto/README.md)。

## 环境

- 运行时与包管理器：
- 应用与包：
- 本地数据库 / 缓存 / 端口：
- 部署验证环境（是否含真实数据、授权边界）：
- 常驻进程起停脚本（AGENTS.md 第 12 节）：命令形如 `<起停脚本> start|stop <服务> --slot N`、`status` 列出在跑的；有哪些服务；PID 与日志放在哪个忽略目录。
- 测试槽位（用并行组或接力时）：槽位数、每个槽位的库、存储目录和端口规则。
- 新工作树拿到被忽略文件（env、本地配置）的方式（用并行组或接力时）：执行器的复制机制（如 Codex 的 `.worktreeinclude`）或用户手动放入。

## 验证命令

| 范围 | 命令 |
| --- | --- |
| 文档 | `<DOC_VALIDATION_COMMAND>`；归档前 `--archive-gate`；改校验器、钩子或 `scripts/workflow.conf` 后 `python -m unittest discover -s scripts/tests -t .` |
| 全量 | `<PROJECT_VERIFICATION>` |

## 已知偏差

- 
