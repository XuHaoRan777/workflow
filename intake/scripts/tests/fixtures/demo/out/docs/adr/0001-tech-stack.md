# 0001. 技术栈

- 状态：`accepted`
- 日期：`2026-11-12`
- 来源工作单元：立项（D-007）
- 取代：`-`

## 背景

单人加 Agent 开发的小项目，两个模块，自备 PostgreSQL。

## 决策

后端 Node.js（TypeScript）加 PostgreSQL，前端 React；`server` 和 `web` 各一个 docker 镜像。

## 后果

前后端同一种语言，共享模型的类型可以放进一个共享包。

## 被否决的方案及原因

- Java 后端：对这个规模偏重，启动和构建慢。
