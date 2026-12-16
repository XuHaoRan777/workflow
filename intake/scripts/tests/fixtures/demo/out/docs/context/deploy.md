# 部署契约

> 立项只定契约。初版的单元在本机用起停脚本起各模块进程，不做容器化；要上服务器时按工作流仓库的 `tool/deploy.md` 生成部署目录。数据库、中间件等外部依赖由用户自备。

## 模块

| 模块 | 类型 | 目录 | 端口 | 健康检查 | 配置模板 |
| --- | --- | --- | --- | --- | --- |
| server | 后端 | `server/` | 3000 | `GET /health` 返回 200 | `server/.env.example` |
| web | 前端 | `web/` | 8080 | `GET /` 返回 200 | - |

## 外部依赖（用户自备）

| 依赖 | 用途 | 配置键 |
| --- | --- | --- |
| PostgreSQL | 业务数据 | `DATABASE_URL` |
| 短信服务 | 取书通知 | `SMS_API_KEY` |

## 测试隔离

集成测试用 `DATABASE_URL` 的库名加 `_test`，由测试脚本自己推出来，不加键、不加文件。

## 配置键

| 模块 | 段 | 键 | 出处 |
| --- | --- | --- | --- |
| server | 服务 | `PORT` | server |
| server | 数据库 | `DATABASE_URL` | PostgreSQL |
| server | 短信 | `SMS_API_KEY` | 短信服务 |
