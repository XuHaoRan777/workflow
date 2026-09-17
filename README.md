# AI 开发工作流模板

单人 + Agent 开发的最小文档工作流。一份 100 行的内核、两份 30 行的工作单元模板、一个五项机械检查的校验器。没有版本号、没有迁移指南、没有研究义务。

## 复制进项目

```bash
cp -r template/AGENTS.md template/CLAUDE.md template/docs template/scripts <你的项目>/
```

然后替换 [`template/AGENTS.md`](template/AGENTS.md) 里的 8 个占位符：`<PROJECT_NAME>`、`<PROJECT_SUMMARY>`、`<WORK_ID_PREFIX>`、`<PROJECT_BOUNDARIES>`、`<STANDING_AUTHORIZATION>`、`<DOC_VALIDATION_COMMAND>`（默认 `python scripts/validate_docs.py`）、`<PROJECT_VERIFICATION>`、`<CODE_QUALITY>`；填 `docs/context/dev-environment.md`；从代码抽取 `docs/specs/` 各模块的当前事实；在 `docs/backlog.md` 列出上线所需能力。

## 只保留四样从实战里长出来的东西

- 每条 AC 标 `用户要求` 或 `建议采纳`，建议用两栏格式呈现并写明"不加会怎样"。
- 新增表、列、字段、配置项必须指向一条已存在的 AC，指不出的不实现。
- 最终代码审查换上下文执行，逐项走完七个失败域。
- `docs/specs/` 是唯一的"现在是什么"：行为与不变量是权威，数据契约和代码路径标"归档时再生成"。

其余全部是常识：批准后才写代码、每个任务留可复现证据、归档门工作树干净、敏感信息不入库。

## 改规则的准入

改本模板的唯一依据是失败记录，不是文献。先在 [`pitfalls.md`](pitfalls.md) 找到对应条目；没有就先记录失败，再改规则。

## 目录

```text
README.md        本文件
pitfalls.md      跨项目的工作流踩坑总账
template/        复制到项目的内容
  AGENTS.md      内核
  CLAUDE.md      @AGENTS.md
  docs/          index、backlog、pitfalls、specs/、adr/、context/、howto/、work/
  scripts/       validate_docs.py 及测试
```
