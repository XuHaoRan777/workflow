#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""工作流协议确定性校验器。

只检查可机械判定的约束，不做语义判断。退出码 0 表示通过，1 表示存在错误。

用法：
    python scripts/check_workflow.py [--root DIR] [--archive-gate]

`--archive-gate` 在归档工作单元前运行：要求工作树干净。
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

SPEC_STATUS = {"draft", "approved"}
UNIT_STATUS = {"draft", "approved", "in_progress", "blocked", "verified"}
ARCHIVE_STATUS = {"active", "archived"}
TASK_STATUS = {"pending", "in_progress", "blocked", "done"}
SCOPE_CONCLUSION = {"pending", "保留", "拆分"}
EVIDENCE_STATUS = {"passed", "failed", "blocked", "not-run", "skipped"}
SIZES = {"S", "M", "L"}
SIZE_WEIGHT = {"S": 1, "M": 3, "L": 8}
DEVIATION_LIMIT = 1.5

SCOPE_CARD_FIELDS = (
    "交付物",
    "输入",
    "输出",
    "主失败域",
    "写入路径",
    "非目标",
    "AC 映射",
    "验证",
    "失败/修复归属",
)
EVIDENCE_FIELDS = ("status", "command", "exit_code", "artifact")
PUSH_KEYWORDS = ("提交", "推送", "发布")
EMPTY_VALUES = {"", "-", "无", "待填", "tbd", "todo", "n/a", "pending"}

REVIEW_CONTEXT = {"新会话", "独立 Subagent", "同会话"}


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def error(self, where: str, message: str) -> None:
        self.errors.append(f"{where}: {message}")

    def warn(self, where: str, message: str) -> None:
        self.warnings.append(f"{where}: {message}")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def field_value(text: str, name: str) -> str | None:
    """读取 `- 字段：值` 或 `- `字段`：值` 形式的行内值。"""
    pattern = rf"^[-*]\s+`?{re.escape(name)}`?\s*[：:]\s*(.*)$"
    match = re.search(pattern, text, re.MULTILINE)
    if match is None:
        return None
    return match.group(1).strip()


def strip_code_marks(value: str) -> str:
    return value.replace("`", "").strip()


def first_enum(value: str) -> str:
    """取 `a|b|c` 形式中的实际取值；模板占位符原样返回。"""
    return strip_code_marks(value).strip()


def is_empty(value: str | None) -> bool:
    if value is None:
        return True
    return strip_code_marks(value).lower() in EMPTY_VALUES


def is_placeholder(value: str) -> bool:
    """模板骨架里的枚举占位符（含 `|`）或角括号占位符不参与取值校验。"""
    bare = strip_code_marks(value)
    return "|" in bare or bare.startswith("<")


@dataclass
class Task:
    tid: str
    name: str
    deps: list[str]
    status: str
    parallel_group: str
    estimate: str
    actual: str
    row: int


def parse_table_rows(text: str, header_key: str) -> list[list[str]]:
    """提取以 `header_key` 开头的 Markdown 表格数据行。"""
    rows: list[list[str]] = []
    in_table = False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            in_table = False
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if not cells:
            continue
        if cells[0] == header_key:
            in_table = True
            continue
        if not in_table:
            continue
        if set(cells[0]) <= {"-", ":"}:
            continue
        rows.append(cells)
    return rows


def parse_tasks(text: str, report: Report, where: str) -> list[Task]:
    tasks: list[Task] = []
    for cells in parse_table_rows(text, "ID"):
        tid = strip_code_marks(cells[0])
        if not re.fullmatch(r"T\d{2,}", tid):
            continue
        if len(cells) < 9:
            report.error(where, f"{tid} 任务表列数为 {len(cells)}，需要 9 列（含并行组、预估、实际）")
            continue
        deps_raw = strip_code_marks(cells[2])
        deps = [d.strip() for d in re.split(r"[,，、]", deps_raw) if d.strip() and d.strip() != "-"]
        tasks.append(
            Task(
                tid=tid,
                name=cells[1].strip(),
                deps=deps,
                status=strip_code_marks(cells[3]),
                parallel_group=strip_code_marks(cells[4]),
                estimate=strip_code_marks(cells[5]),
                actual=strip_code_marks(cells[6]),
                row=len(tasks),
            )
        )
    return tasks


def check_task_graph(tasks: list[Task], report: Report, where: str) -> None:
    """检查 2/3：依赖存在、不自指、不成环；最终审查唯一且在末位。"""
    ids = {t.tid for t in tasks}
    for task in tasks:
        if task.status and not is_placeholder(task.status) and task.status not in TASK_STATUS:
            report.error(where, f"{task.tid} 状态 `{task.status}` 不在 {sorted(TASK_STATUS)}")
        for dep in task.deps:
            if dep == task.tid:
                report.error(where, f"{task.tid} 依赖自身")
            elif dep not in ids:
                report.error(where, f"{task.tid} 依赖不存在的 `{dep}`")

    graph = {t.tid: [d for d in t.deps if d in ids] for t in tasks}
    state: dict[str, int] = {}

    def visit(node: str, trail: list[str]) -> None:
        if state.get(node) == 2:
            return
        if state.get(node) == 1:
            cycle = " -> ".join(trail[trail.index(node):] + [node])
            report.error(where, f"任务依赖成环：{cycle}")
            return
        state[node] = 1
        for nxt in graph.get(node, []):
            visit(nxt, trail + [node])
        state[node] = 2

    for task in tasks:
        visit(task.tid, [])

    reviews = [t for t in tasks if "最终" in t.name and "审查" in t.name]
    if len(reviews) > 1:
        report.error(where, f"存在 {len(reviews)} 个最终代码审查任务，只允许一个")
    if reviews and tasks and reviews[0].tid != tasks[-1].tid:
        report.error(where, f"最终代码审查 {reviews[0].tid} 不是任务表最后一项")


def check_estimates(tasks: list[Task], text: str, report: Report, where: str) -> None:
    """检查 4/5：预估/实际填写完整，偏差超限时必须有偏差记录。"""
    for task in tasks:
        if task.estimate and not is_placeholder(task.estimate) and task.estimate not in SIZES:
            report.error(where, f"{task.tid} 预估 `{task.estimate}` 不在 {sorted(SIZES)}")
        if task.status != "done":
            continue
        if is_empty(task.estimate):
            report.error(where, f"{task.tid} 已 done 但预估为空")
        if is_empty(task.actual):
            report.error(where, f"{task.tid} 已 done 但实际量为空")

    planned = sum(SIZE_WEIGHT.get(t.estimate, 0) for t in tasks)
    done = [t for t in tasks if t.status == "done"]
    actual = 0
    for task in done:
        match = re.search(r"\d+", task.actual)
        if match:
            actual += int(match.group())
    if planned and actual:
        # 预估权重按 100 行/点折算为可比标度。
        ratio = actual / (planned * 100)
        if ratio >= DEVIATION_LIMIT and is_empty(field_value(text, "偏差记录")):
            report.error(
                where,
                f"实际量已达预估 {ratio:.1f} 倍（超过 {DEVIATION_LIMIT}），`偏差记录` 不能为空",
            )


def parse_scope_cards(text: str) -> dict[str, str]:
    """按 `### TNN 任务范围卡` 切分正文。"""
    cards: dict[str, str] = {}
    pattern = re.compile(r"^###\s+(T\d{2,})\s+任务范围卡\s*$", re.MULTILINE)
    matches = list(pattern.finditer(text))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        cards[match.group(1)] = text[match.end():end]
    return cards


def check_scope_cards(tasks: list[Task], text: str, report: Report, where: str) -> None:
    """检查 6：实现/验证 TNN 有范围卡且 9 个字段齐全。"""
    cards = parse_scope_cards(text)
    for task in tasks:
        if "最终" in task.name and "审查" in task.name:
            continue
        card = cards.get(task.tid)
        if card is None:
            report.error(where, f"{task.tid} 缺少 `### {task.tid} 任务范围卡`")
            continue
        for name in SCOPE_CARD_FIELDS:
            if field_value(card, name) is None:
                report.error(where, f"{task.tid} 范围卡缺少字段 `{name}`")


def check_parallel_groups(tasks: list[Task], text: str, report: Report, where: str) -> None:
    """检查 7：同一并行组内写入路径两两不相交，且组内无相互依赖。"""
    cards = parse_scope_cards(text)
    groups: dict[str, list[Task]] = {}
    for task in tasks:
        group = task.parallel_group
        if is_empty(group) or is_placeholder(group):
            continue
        groups.setdefault(group, []).append(task)

    for group, members in groups.items():
        if len(members) < 2:
            continue
        seen: dict[str, str] = {}
        for task in members:
            for dep in task.deps:
                if any(dep == other.tid for other in members):
                    report.error(where, f"并行组 `{group}` 内 {task.tid} 依赖同组 {dep}")
            card = cards.get(task.tid, "")
            raw = field_value(card, "写入路径") or ""
            if is_empty(raw) or is_placeholder(raw):
                continue
            for path in re.split(r"[,，、\s]+", strip_code_marks(raw)):
                if not path:
                    continue
                owner = seen.get(path)
                if owner and owner != task.tid:
                    report.error(
                        where,
                        f"并行组 `{group}` 内 {owner} 与 {task.tid} 写入路径冲突：`{path}`",
                    )
                seen[path] = task.tid


def check_statuses(text: str, report: Report, where: str) -> None:
    """检查 8：工作单元与归档状态枚举。"""
    checks = (
        ("工作单元状态", UNIT_STATUS),
        ("归档状态", ARCHIVE_STATUS),
    )
    for name, allowed in checks:
        raw = field_value(text, name)
        if raw is None:
            report.error(where, f"缺少字段 `{name}`")
            continue
        if is_placeholder(raw):
            continue
        value = first_enum(raw)
        if value not in allowed:
            report.error(where, f"`{name}` 取值 `{value}` 不在 {sorted(allowed)}")

    scope = field_value(text, "结论")
    if scope is not None and not is_placeholder(scope):
        value = first_enum(scope)
        if value and value not in SCOPE_CONCLUSION:
            report.error(where, f"Scope 结论 `{value}` 不在 {sorted(SCOPE_CONCLUSION)}")


def check_evidence(text: str, report: Report, where: str) -> None:
    """检查 9：证据行字段完整；非 passed 必须有 reason。"""
    for line in text.splitlines():
        if "status" not in line or "command" not in line:
            continue
        if not line.strip().startswith(("-", "*", "|")):
            continue
        for name in EVIDENCE_FIELDS:
            if not re.search(rf"`?{name}`?\s*[：:=]", line):
                report.error(where, f"证据行缺少字段 `{name}`：{line.strip()[:60]}")
        match = re.search(r"`?status`?\s*[：:=]\s*`?([a-z-]+)`?", line)
        if match and match.group(1) in EVIDENCE_STATUS - {"passed"}:
            if not re.search(r"`?reason`?\s*[：:=]\s*\S", line):
                report.error(
                    where,
                    f"status=`{match.group(1)}` 的证据行缺少 `reason`：{line.strip()[:60]}",
                )


def check_review_context(text: str, report: Report, where: str) -> None:
    """检查 12：代码变更单元的最终审查必须声明审查上下文；`同会话` 必须有理由。"""
    change = field_value(text, "代码变更")
    if change is None or first_enum(change) != "yes":
        return

    raw = field_value(text, "审查上下文")
    if raw is None:
        report.error(where, "代码变更为 yes 但缺少字段 `审查上下文`")
        return
    if is_placeholder(raw):
        return

    # 取值可带括号理由，先切出首个反引号段；无反引号时退回整值。
    match = re.match(r"\s*`([^`]+)`(.*)$", raw)
    value, rest = (match.group(1).strip(), match.group(2)) if match else (raw.strip(), "")
    if value not in REVIEW_CONTEXT:
        report.error(where, f"`审查上下文` 取值 `{value}` 不在 {sorted(REVIEW_CONTEXT)}")
        return
    if value == "同会话" and len(strip_code_marks(rest).strip(" （()")) < 8:
        report.error(where, "`审查上下文：同会话` 必须写明无法换上下文的原因")


def check_authorization_conflict(spec: str, plan: str, report: Report, where: str) -> None:
    """检查 10：spec 非目标与 plan 授权字段对同一动作说反话。"""
    non_goal = ""
    match = re.search(r"^##\s*3\.\s*非目标\s*$(.*?)(?=^##\s|\Z)", spec, re.MULTILINE | re.DOTALL)
    if match:
        non_goal = match.group(1)
    if not non_goal.strip():
        return
    grant = field_value(plan, "提交/推送/发布授权") or ""
    if is_empty(grant) or is_placeholder(grant):
        return
    for word in PUSH_KEYWORDS:
        forbids = re.search(rf"不{word}", non_goal)
        allows = word in grant and not re.search(rf"不{word}", grant)
        if forbids and allows:
            report.error(
                where,
                f"`spec.md` 非目标写「不{word}」，`plan.md` 授权写「{grant}」，两处冲突",
            )


def check_structure_registry(spec: str, plan: str, report: Report, where: str) -> None:
    """检查 14：`新增结构登记` 引用的 AC 编号必须在 `spec.md` 中定义。

    字段级扩张不触发确认边界，是范围控制的实际漏洞。本检查只能确认登记表
    指向的 AC 存在，不能确认该 AC 真的需要这项结构，也不能发现漏登记的字段。
    """
    declared = set(re.findall(r"AC-(\d+)", spec))
    for cells in parse_table_rows(plan, "结构"):
        if len(cells) < 3:
            continue
        structure = strip_code_marks(cells[0])
        if not structure or is_placeholder(cells[0]):
            continue
        refs = re.findall(r"AC-(\d+)", cells[2])
        if not refs:
            report.error(where, f"`新增结构登记` 的 `{structure}` 未指向任何 AC 编号")
            continue
        for ref in refs:
            if ref not in declared:
                report.error(
                    where,
                    f"`新增结构登记` 的 `{structure}` 指向 `AC-{ref}`，但 `spec.md` 未定义该 AC",
                )


def check_links(path: Path, root: Path, report: Report) -> None:
    """检查 11：Markdown 内部相对链接可达。"""
    text = read(path)
    where = str(path.relative_to(root))
    for match in re.finditer(r"\[[^\]]*\]\(([^)]+)\)", text):
        target = match.group(1).split("#", 1)[0].strip()
        if not target or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
            continue
        if target.startswith("<") or "PLACEHOLDER" in target:
            continue
        resolved = (path.parent / target).resolve()
        if not resolved.exists():
            report.error(where, f"链接目标不存在：`{target}`")


def check_worktree_clean(root: Path, report: Report) -> None:
    """检查 1（归档门）：归档前工作树必须干净。"""
    try:
        result = subprocess.run(
            ["git", "status", "--short"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        report.warn("archive-gate", f"无法执行 git status：{exc}")
        return
    if result.returncode != 0:
        report.warn("archive-gate", f"git status 退出码 {result.returncode}，跳过检查")
        return
    dirty = [line for line in result.stdout.splitlines() if line.strip()]
    if dirty:
        listed = "; ".join(dirty[:10])
        report.error(
            "archive-gate",
            f"工作树非干净，禁止归档（{len(dirty)} 项）：{listed}",
        )


def check_kernel_sync(root: Path, report: Report) -> None:
    """检查 13：AGENTS.md 与 CLAUDE.md 同为强制内核，内容必须一致（忽略行尾）。

    两个文件名服务不同 harness（Codex 读 AGENTS.md，Claude Code 读 CLAUDE.md），
    不是文档冗余；但内容漂移会让两个 harness 执行不同协议。
    """
    agents = root / "AGENTS.md"
    claude = root / "CLAUDE.md"
    if not agents.exists() or not claude.exists():
        return
    if read(agents).replace("\r\n", "\n") != read(claude).replace("\r\n", "\n"):
        report.error(
            "AGENTS.md",
            "与 CLAUDE.md 内容不一致：两者是同一强制内核的双 harness 副本，修改后必须同步",
        )


def check_unit(unit: Path, root: Path, report: Report) -> None:
    plan_path = unit / "plan.md"
    spec_path = unit / "spec.md"
    if not plan_path.exists():
        report.error(str(unit.relative_to(root)), "缺少 plan.md")
        return
    plan = read(plan_path)
    where = str(plan_path.relative_to(root))

    # 已归档单元按迁移边界保持历史原文，不为补字段而回写；结构检查对它们无意义。
    # 只校验归档状态本身合法，其余检查跳过——否则历史单元的报错会淹没当前单元的结果。
    archive = field_value(plan, "归档状态")
    if archive is not None and not is_placeholder(archive) and first_enum(archive) == "archived":
        check_statuses(plan, report, where)
        return

    tasks = parse_tasks(plan, report, where)
    if not tasks:
        report.warn(where, "任务表为空或未解析到 TNN 行")
    check_task_graph(tasks, report, where)
    check_estimates(tasks, plan, report, where)
    check_scope_cards(tasks, plan, report, where)
    check_parallel_groups(tasks, plan, report, where)
    check_statuses(plan, report, where)
    check_evidence(plan, report, where)
    check_review_context(plan, report, where)

    if spec_path.exists():
        spec = read(spec_path)
        spec_where = str(spec_path.relative_to(root))
        status = field_value(spec, "状态")
        if status is not None and not is_placeholder(status):
            value = first_enum(status)
            if value not in SPEC_STATUS:
                report.error(spec_where, f"规格状态 `{value}` 不在 {sorted(SPEC_STATUS)}")
        check_authorization_conflict(spec, plan, report, where)
        check_structure_registry(spec, plan, report, where)
    else:
        report.error(str(unit.relative_to(root)), "缺少 spec.md")


def main() -> int:
    parser = argparse.ArgumentParser(description="工作流协议确定性校验器")
    parser.add_argument("--root", default=".", help="仓库根目录，默认当前目录")
    parser.add_argument(
        "--archive-gate",
        action="store_true",
        help="归档门：要求 git 工作树干净",
    )
    args = parser.parse_args()

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    root = Path(args.root).resolve()
    report = Report()

    docs = root / "docs"
    if not docs.is_dir():
        print(f"未找到 {docs}，请在项目根目录运行。", file=sys.stderr)
        return 1

    work = docs / "work"
    units = []
    if work.is_dir():
        units = sorted(p for p in work.iterdir() if p.is_dir() and p.name != "_template")
    for unit in units:
        check_unit(unit, root, report)

    template = work / "_template"
    if template.is_dir():
        check_unit(template, root, report)

    for md in sorted(docs.rglob("*.md")):
        check_links(md, root, report)
    agents = root / "AGENTS.md"
    if agents.exists():
        check_links(agents, root, report)
    check_kernel_sync(root, report)

    if args.archive_gate:
        check_worktree_clean(root, report)

    for warning in report.warnings:
        print(f"WARN  {warning}")
    for error in report.errors:
        print(f"ERROR {error}")

    checked = len(units) + (1 if template.is_dir() else 0)
    print(
        f"\n检查 {checked} 个工作单元，"
        f"{len(report.errors)} 个错误，{len(report.warnings)} 个警告。"
    )
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
