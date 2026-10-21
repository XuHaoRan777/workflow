# AI 开发工作流模板

单人 + Agent 开发的最小文档工作流。一份内核、两种工作模式、两份工作单元模板、一个七项机械检查的校验器、一个 commit-msg 钩子。没有版本号、没有迁移指南、没有研究义务。

## 复制进项目

```bash
cp -r template/AGENTS.md template/CLAUDE.md template/docs template/scripts <你的项目>/
```

然后替换 [`template/AGENTS.md`](template/AGENTS.md) 里的 8 个占位符：`<PROJECT_NAME>`、`<PROJECT_SUMMARY>`、`<WORK_ID_PREFIX>`、`<PROJECT_BOUNDARIES>`、`<STANDING_AUTHORIZATION>`、`<DOC_VALIDATION_COMMAND>`（默认 `python scripts/validate_docs.py`）、`<PROJECT_VERIFICATION>`、`<CODE_QUALITY>`；填 `docs/context/dev-environment.md`；从代码抽取 `docs/specs/` 各模块的当前事实；在 `docs/backlog.md` 列出上线所需能力；装钩子：

```bash
git config core.hooksPath scripts/hooks
```

## 两种工作模式

- **建设**：新能力、改 schema、改支付/权限/认证语义。开单元、批准 `spec.md`、按任务推进、换上下文审查、归档时 Promote 到 `specs/`。
- **修正**：真机测试中当场改。无单元无审查，用户在场的话即授权；只在动 schema、动支付/权限/认证语义、说不清要改哪些 specs 小节时停一次。每条改动记 `docs/testlog.md` 一行，提交带 `Mode: fix`；校验器在欠 5 条或 2 天未同步 specs 时催"收一下"，收完清空——testlog 是缓冲不是日志，历史在 git log 和 specs 修订记录。

一个工作单元或一轮修正占一个会话；上下文压缩不是会话边界，压缩后从当前任务接着推进，不请用户新开会话。

## 只保留从实战里长出来的东西

- 每条 AC 标 `用户要求` 或 `建议采纳`，建议用两栏格式呈现并写明"不加会怎样"。
- 新增表、列、字段、配置项必须指向一条已存在的 AC，指不出的不实现。
- B 验收单元按用户可观察的切片切任务，每个任务在任务内取自己那几条 AC 的证据，不设汇总验收任务。
- 证据截图不入库：`evidence/` 只在 B 验收取证时本地留，归档前删除；证据行写清看到了什么，不链接图片。
- 最终代码审查换上下文执行，逐项走完七个失败域。
- `docs/specs/` 是唯一的"现在是什么"：行为与不变量是权威，数据契约和代码路径标"归档时再生成"。
- 归档单元是历史：`specs/`、`context/`、`adr/`、`pitfalls.md` 不链接它，新会话只在当前单元「依赖」列出或用户点名时读它。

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
  docs/          index、backlog、testlog、pitfalls、specs/、adr/、context/、howto/、work/
  scripts/       validate_docs.py 及测试、hooks/commit-msg
```
