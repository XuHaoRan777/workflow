# 开发环境与验证入口

本文件只记录环境事实和命令。规则在 [`AGENTS.md`](../../AGENTS.md)，操作步骤在 [`../howto/`](../howto/README.md)。

## 环境

- 运行时与包管理器：
- 应用与包：
- 本地数据库 / 缓存 / 端口：
- 部署验证环境（是否含真实数据、授权边界）：
- 常驻进程起停脚本（AGENTS.md 第 12 节）：命令形如 `<起停脚本> start|stop <服务> --slot N`、`status` 列出在跑的；有哪些服务；PID 与日志放在哪个忽略目录。
- 测试槽位（用并行组时）：槽位数、每个槽位的库、存储目录和端口规则。
- 新工作树拿到被忽略文件（env、本地配置）的方式（用并行组时；接力在主目录做，不需要）：执行器的复制机制（如 Codex 的 `.worktreeinclude`）或用户手动放入。

## 配置

键名和每个键的属性只在各端 `.env.example` 里，本节只写"哪一层、谁加载"，不列键。值一律由用户填；键只经某条 AC 点名才新增（AGENTS.md 第 8 节）。

| 子项目 | 模板 | 本地文件与加载者（路径相对谁） | 服务器 | CI |
| --- | --- | --- | --- | --- |
| <子项目> | `<子项目>/.env.example` | `<子项目>/.env`，由 <框架或脚本> 加载（相对 <启动目录或模块文件>） | <如 `deploy/.env` 经 compose 透传，或无> | <无，或 CI 的 secret 名> |

- 属性注释：每个键上方一行 `# 凭据：是|否；缺失：启动失败|用默认值|功能关闭；<一句说明>`（校验器 `env-attr`）。
- 新增或改名一个键，同一次改动同步三处：所属 `.env.example`（带属性注释）、消费层引用（yml、compose、配置类等）、点名它的 AC。删键同样三处都删（`env-dead-key`、`env-missing-key`）。
- 同一个键在不同层由不同解析器读（如 properties 与 compose），值里的引号、空格、`#` 处理不同；带这类字符的值在两层都试一次。
- 本地文件缺不缺键：`<DOC_VALIDATION_COMMAND> --env-keys`，只打印键名。

## 验证命令

| 范围 | 命令 |
| --- | --- |
| 文档 | `<DOC_VALIDATION_COMMAND>`；归档前 `--archive-gate`；改校验器、钩子或 `scripts/workflow.conf` 后 `python -m unittest discover -s scripts/tests -t scripts` |
| 机器门 | `python scripts/gate.py [名字…]`，`--status` 只看记录；命令登记在 `scripts/workflow.conf` 的 `gate` 行，下面写每个门查什么、哪类改动要跑 |
| 全量 | `python scripts/gate.py` |

## 已知偏差

- 
