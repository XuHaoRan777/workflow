# -*- coding: utf-8 -*-
"""Promote 的可核对部分。只解析显式声明、标题、表格首列和相对链接，不猜业务语义。"""
from __future__ import annotations

import posixpath
import re
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple
from urllib.parse import unquote

from vd_common import (
    ARCHIVE_STATUS_PATTERN, HTML_COMMENT_PATTERN, TESTLOG_DATE_PATTERN, WORK_STATUS_PATTERN,
    WORK_UNIT_DIRECTORY_PATTERN, Issue, find_unit_dir, iter_markdown_link_targets, link_destination,
    markdown_section, markdown_without_fenced_code, read_text, split_table_row, table_rows,
)

FACTS = "涉及的当前事实"
LOG = "docs/testlog.md"
HEADING = re.compile(r"^(#{1,6})[ \t]+(\S[^\n]*)$", re.MULTILINE)
# 声明中的路径相对 docs/。# 后为小节锚点，来源也可以是表格首列或标题开头的 ID。
REF = r"`((?:[\w.-]+/)+[\w.-]+\.md#[^`#\s/]+)`"
ROUTE = re.compile(rf"{REF}(?:\s*←\s*{REF}(?:\s*、\s*{REF})*)?")
LEGACY = re.compile(r"`?(?:docs/)?(?:specs/)?([\w./-]+\.md)`?\s*「([^」]+)」")
# 仅提取跨文档编号。AC-01 是单元内编号，XX-001 是单元归属，都不表示共享产品事实。
ITEM_ID = re.compile(r"(?<![A-Za-z0-9_-])(?:[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+|[DG])-\d+(?![A-Za-z0-9_-])")
# 只认 AC 中按立项格式括注的验收场景。普通文字、回归参考链接不宣告交付。
SCENARIO = r"S-[A-Z][A-Z0-9]{1,5}-\d{2}"
SCENARIO_REF = rf"(?:`{SCENARIO}`|{SCENARIO})"
AC_SOURCES = re.compile(rf"[（(]\s*({SCENARIO_REF}(?:\s*[、,，]\s*{SCENARIO_REF})*)\s*[）)]")
UNIT_FILE = re.compile(r"docs/work/([^/]+)/(spec|plan)\.md")
EXAMPLE = "Promote `specs/orders.md#取消` ← `context/rules.md#R-ORD-03`"


class Route(NamedTuple):
    target: str
    sources: tuple[str, ...] = ()
    # testlog 的原记录及列内位置，用于区分修订待同步目标和移除待办。
    pending_key: tuple[str, ...] = ()


def prose(text: str) -> str:
    return HTML_COMMENT_PATTERN.sub(lambda m: "\n" * m[0].count("\n"), markdown_without_fenced_code(text))


def anchor(title: str) -> str:
    # 约定用简单的 ATX 标题，保留中英文、数字、连字符和下划线。
    return re.sub(r"[^\w -]", "", title.strip().lower()).replace(" ", "-")


def sections(text: str):
    """生成小节锚点、标题、正文（含子节）。同名标题用 -1、-2 消歧。"""
    headings = list(HEADING.finditer(text))
    used = set()
    for i, match in enumerate(headings):
        title = match[2].strip()
        base = key = anchor(title)
        n = 0
        while key in used:
            n += 1
            key = f"{base}-{n}"
        used.add(key)
        end = next((h.start() for h in headings[i + 1:] if len(h[1]) <= len(match[1])), len(text))
        yield key, title, len(match[1]), text[match.end():end].strip()


def locate(text: str, ref: str, *, delivery=False) -> str | None:
    """返回命中的唯一条目。表格里其他列提到的 ID 不算定义。"""
    path, key = ref.split("#", 1)
    baseline = path.startswith("context/")
    content = prose(text)
    hits = []
    for slug, title, level, body in sections(content):
        if delivery and (level == 1 or anchor(title) == "修订记录"):
            continue
        if key == slug or (baseline and title.split()[0].strip("`") == key):
            hits.append(body)
    if baseline:
        for line in content.splitlines():
            if line.startswith("|") and split_table_row(line)[0].strip("`") == key:
                hits.append(line)
    return hits[0] if len(hits) == 1 else None


def spec_links(path: str, body: str):
    """归一到 docs/ 相对路径。只认内联相对链接，忽略围栏、注释和行内代码示例。"""
    for raw in iter_markdown_link_targets(re.sub(r"`[^`\n]*`", "", prose(body))):
        name, _, fragment = link_destination(raw).partition("#")
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), unquote(name))) if name else path
        if resolved.startswith("docs/specs/") and resolved.endswith(".md"):
            yield resolved[5:] + ("#" + unquote(fragment) if fragment else "")


def parse_route(value: str, where: str, issues: list[Issue]) -> Route | None:
    if ROUTE.fullmatch(value):
        target, *sources = re.findall(REF, value)
        if (target.startswith("specs/") and all(s.startswith("context/") for s in sources)
                and all(posixpath.normpath(p) == p for p in (target, *sources))):
            return Route(target, tuple(sources))
    issues.append(Issue("promote-format", where, f"目标或来源格式有误，例：{EXAMPLE}"))
    return None


def unit_routes(spec: str, plan: str, directory: str, issues: list[Issue], *, require_scope=False):
    """同一目标可多行，追加来源不用重写原清单。descoped 只交付 plan 明列的保留部分。"""
    work = WORK_STATUS_PATTERN.search(plan)
    descoped = work and work[1] == "descoped"
    facts = markdown_section(prose(spec), FACTS)
    decisions = markdown_section(prose(plan), "决策与偏差")
    result = []
    for name, body in (("spec", "" if descoped else facts), ("plan", decisions)):
        path = f"{directory}/{name}.md"
        for line in body.splitlines():
            if re.match(r"^-\s*Promote\b", line):
                route = parse_route(re.sub(r"^-\s*Promote\b", "", line).strip(), path, issues)
                if route:
                    result.append(route)
    if require_scope and not descoped:
        if not result and facts.strip() != "- 无":
            issues.append(Issue("promote-scope", directory, f"缺少 Promote 目标，确无目标单列「- 无」。旧活动单元可在 plan「决策与偏差」补：- {EXAMPLE}"))
        sources = {ref.partition("#")[2].upper() for route in result for ref in route.sources}
        for line in markdown_section(prose(spec), "验收标准").splitlines():
            if not re.match(r"^- AC-\d+", line):
                continue
            for group in AC_SOURCES.findall(line):
                for key in re.findall(SCENARIO, group):
                    if key not in sources:
                        issues.append(Issue("promote-source", directory, f"AC 括注的验收场景 {key} 未关联 Promote 目标"))
    return result


def fix_routes(text: str, issues: list[Issue]) -> list[Route]:
    result = []
    for row in table_rows(prose(text)):
        if len(row) < 5 or not TESTLOG_DATE_PATTERN.fullmatch(row[0]):
            continue
        cell = row[4].strip()
        if not cell.startswith("待同步"):
            continue
        for index, part in enumerate(cell.removeprefix("待同步").split("；")):
            value = part.strip()
            old = LEGACY.fullmatch(value)
            if old:
                value = f"`specs/{old[1]}#{anchor(old[2])}`"
            route = parse_route(value, f"{LOG} {row[0]}", issues)
            if route:
                result.append(route._replace(pending_key=(*row[:4], str(index))))
    return result


def group_routes(routes: list[Route]) -> dict[str, set[str]]:
    """同一目标的记录可以分行、补充或合并，处理范围以来源并集为准。"""
    grouped: dict[str, set[str]] = {}
    for route in routes:
        grouped.setdefault(route.target, set()).update(route.sources)
    return grouped


def git(root: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=root, capture_output=True)
    except OSError:
        return None
    if result.returncode == 0:
        return result.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n")
    return None


class Snapshot:
    """同一套检查分别读取工作树、暂存区（空字符串）和提交。缓存限于一次运行。"""

    def __init__(self, root: Path, rev: str | None = None):
        self.root = root
        self.rev = rev
        self.read = lru_cache(None)(self._read)
        self.item = lru_cache(None)(self._item)

    def _read(self, path: str) -> str:
        if self.rev is not None:
            return git(self.root, "show", f"{self.rev}:{path}") or ""
        file = self.root / path
        if not file.is_file() or (self.root / "docs").resolve() not in file.resolve().parents:
            return ""
        return read_text(file)

    def _item(self, ref: str, *, delivery=False) -> str | None:
        return locate(self.read("docs/" + ref.partition("#")[0]), ref, delivery=delivery)


def carried_over(previous: Snapshot, target: str, body: str, reasons: str) -> bool:
    """允许同场验收、接力或抵消修正沿用已有事实，引用的历史提交必须真的有相同小节。"""
    evidence = re.search(
        rf"^- 沿用 `{re.escape(target)}` `([0-9a-f]{{7,40}})`[：:][ \t]*\S", prose(reasons), re.MULTILINE
    )
    if not evidence or git(previous.root, "merge-base", "--is-ancestor", evidence[1], previous.rev) is None:
        return False
    return Snapshot(previous.root, evidence[1]).item(target, delivery=True) == body


def check_routes(routes: list[Route], where: str, current: Snapshot, issues: list[Issue],
                 previous: Snapshot | None = None, reasons: str = "") -> None:
    """活动时检查来源，收尾再查落点与来源条目上的实际引用。"""
    for target, sources in group_routes(routes).items():
        if previous:
            body = current.item(target, delivery=True)
            if not body:
                issues.append(Issue("promote-target", where, f"{target} 需要非空规格小节，不能用文档标题或修订记录"))
            elif body == previous.item(target, delivery=True) and not carried_over(previous, target, body, reasons):
                issues.append(Issue("promote-unchanged", where, f"{target} 正文未变，核实交付。沿用须写含相同小节的祖先提交和理由，见 archive.md"))
        for source in sorted(sources):
            item = current.item(source)
            if item is None:
                issues.append(Issue("promote-source", where, f"来源不存在或不唯一：{source}"))
            elif previous and target not in spec_links("docs/" + source.split("#")[0], item):
                issues.append(Issue("promote-link", where, f"{source} 条目内缺少指向 {target} 的现行依据"))


def check_fragments(current: Snapshot, previous: Snapshot | None, path: str, text: str, issues: list[Issue]) -> None:
    """只阻断新断开的长期文档 → 正式规格小节。旧项目既存的断锚点可在触及时治理。"""
    if not path.startswith(("docs/context/", "docs/specs/", "docs/adr/", "docs/backlog.md", "docs/pitfalls.md")):
        return
    for ref in sorted(set(spec_links(path, text))):
        if "#" not in ref or current.item(ref) is not None:
            continue
        if previous and ref in spec_links(path, previous.read(path)) and previous.item(ref) is None:
            continue
        issues.append(Issue("spec-anchor", path, f"正式规格小节不存在：{ref}"))


def check_transition(before: Snapshot, after: Snapshot, paths: list[str], issues: list[Issue]) -> None:
    """只检查本次进入归档和从缓冲移走的目标。归档后不让快照约束未来事实。"""
    if LOG in paths:
        old_errors: list[Issue] = []
        prior = fix_routes(before.read(LOG), old_errors)
        pending = fix_routes(after.read(LOG), issues)
        old, new = group_routes(prior), group_routes(pending)
        if not new:
            issues.extend(old_errors)
        # 只改原记录中的定位且保留来源时，允许先纠错再另行收尾。不能拿另一笔待办抵销。
        replacements = {r.pending_key: r for r in pending if r.target not in old}
        removed = []
        for target, sources in old.items():
            if target not in new:
                if len(new) >= len(old) and all(
                    r.pending_key in replacements and set(r.sources).issubset(replacements[r.pending_key].sources)
                    for r in prior if r.target == target
                ):
                    continue
                removed.append(Route(target, tuple(sources)))
            else:
                for source in sorted(sources - new[target]):
                    if before.item(source) is not None:
                        issues.append(Issue("promote-scope", LOG, f"待同步 {target} 丢失来源：{source}"))
        check_routes(removed, LOG, after, issues, before, before.read(LOG))
    for path in paths:
        match = UNIT_FILE.fullmatch(path)
        if not match or match[2] != "plan" or not WORK_UNIT_DIRECTORY_PATTERN.fullmatch(match[1]):
            continue
        plan = after.read(path)
        state = ARCHIVE_STATUS_PATTERN.search(plan)
        if not state or state[1] != "archived":
            continue
        old_plan = before.read(path)
        old_state = ARCHIVE_STATUS_PATTERN.search(old_plan)
        if old_state and old_state[1] == "archived":
            continue
        directory = path.rsplit("/", 1)[0]
        spec_path = directory + "/spec.md"
        # 回放时区分升级前的旧归档和绕过钩子的新归档，前者不要求补写范围。
        require_scope = after.rev != "HEAD" or bool(before.read("scripts/vd_promote.py"))
        routes = unit_routes(after.read(spec_path), plan, directory, issues, require_scope=require_scope)
        # 防止归档提交把原有声明一起删掉。范围改动应在确认变更时落到活动规格。
        if old_state and not re.search(r"^- 工作单元状态：`descoped`", plan, re.MULTILINE):
            scope = group_routes(routes)
            for old in unit_routes(before.read(spec_path), old_plan, directory, issues):
                if old.target not in scope or not scope[old.target].issuperset(old.sources):
                    issues.append(Issue("promote-scope", directory, f"归档时丢失了原声明：{old.target} {'、'.join(old.sources)}"))
        check_routes(routes, directory, after, issues, before, markdown_section(plan, "决策与偏差"))


def check_promote(root: Path, states: dict, issues: list[Issue], *, archive_gate=False, staged=False) -> None:
    """工作树相对 HEAD，钩子检查暂存区，归档门再复核刚提交的差异。"""
    current = Snapshot(root, "" if staged else None)
    baseline = None
    if (root / ".git").exists():
        base = "HEAD^" if archive_gate else "HEAD"
        diff_args = (base, "HEAD") if archive_gate else (("--cached", base) if staged else (base,))
        paths = git(root, "diff", "--no-renames", "--name-only", *diff_args, "--", "docs")
        if paths is None:
            # 初始出包还没有提交，首个提交没有父提交。
            if git(root, "rev-parse", "--git-dir") is None or git(root, "rev-parse", "--verify", base):
                issues.append(Issue("promote-git", ".", "读不到 Git 对账差异，检查仓库和权限"))
        else:
            baseline = Snapshot(root, base)
            end = Snapshot(root, "HEAD") if archive_gate else current
            check_transition(baseline, end, paths.splitlines(), issues)
    if staged:
        return
    for name, (archive, _) in states.items():
        if archive == "active":
            directory = f"docs/work/{name}"
            routes = unit_routes(current.read(directory + "/spec.md"), current.read(directory + "/plan.md"), directory, issues)
            check_routes(routes, directory, current, issues)
    # testlog 中尚未收尾的声明也要早查来源，避免等到清空才发现写错编号。
    log_issues = []
    pending = fix_routes(current.read(LOG), log_issues)
    issues.extend(issue for issue in log_issues if not any(str(issue) == str(other) for other in issues))
    check_routes(pending, LOG, current, issues)
    for directory in ("context", "specs", "adr"):
        for file in sorted((root / "docs" / directory).rglob("*.md")):
            path = file.relative_to(root).as_posix()
            check_fragments(current, baseline, path, current.read(path), issues)
    for path in ("docs/backlog.md", "docs/pitfalls.md"):
        check_fragments(current, baseline, path, current.read(path), issues)


def report_impact(root: Path, subject: str) -> int:
    """候选只给位置和匹配依据。即使没有结果也不能据此判定产品语义。"""
    issues: list[Issue] = []
    current = Snapshot(root)
    if subject == "fix":
        source = current.read(LOG)
        routes = fix_routes(source, issues)
        titles = git(root, "log", "--format=%H %s", "--grep=收一下") or ""
        start = next((line.split()[0] for line in titles.splitlines() if "收一下" in line), "")
        history = [f"{start}..HEAD"] if start else []
        history += ["-i", "--grep=mode: *fix"]
    else:
        unit = find_unit_dir(root, subject) if re.fullmatch(r"[A-Z][A-Z0-9]{1,5}-\d{3}", subject) else None
        if not unit:
            print(f"找不到单元 {subject}")
            return 1
        directory = unit.relative_to(root).as_posix()
        spec, plan = current.read(directory + "/spec.md"), current.read(directory + "/plan.md")
        routes = unit_routes(spec, plan, directory, issues)
        source = spec + "\n" + markdown_section(plan, "决策与偏差") + "\n" + markdown_section(plan, "回修")
        history = ["--grep=" + subject]
    print("对账候选（按差异复核，未列出也可能受影响）")
    for issue in issues:
        print(issue)
    for route in routes:
        print("目标", route.target, *route.sources)
    changed = git(root, "log", "--format=", "--name-only", *history, "--", "docs/context", "docs/specs", "docs/adr",
                  "docs/pitfalls.md", "docs/backlog.md") if (root / ".git").exists() else None
    if changed is None:
        print("无可用提交范围，另核对实际差异")
    else:
        for path in sorted(set(changed.splitlines()) - {""}):
            print("相关提交", path)
    targets = {route.target for route in routes}
    ids = set(ITEM_ID.findall(prose(source)))
    declared = {s for route in routes for s in route.sources}
    paths = [root / "docs/backlog.md", root / "docs/pitfalls.md"]
    if subject != "fix":
        paths.append(root / LOG)
    for directory in ("context", "specs", "adr"):
        paths.extend((root / "docs" / directory).rglob("*.md"))
    for plan_path in (root / "docs/work").glob("*/plan.md"):
        if not WORK_UNIT_DIRECTORY_PATTERN.fullmatch(plan_path.parent.name) or plan_path.parent.name.startswith(subject + "-"):
            continue
        state = ARCHIVE_STATUS_PATTERN.search(read_text(plan_path))
        if state and state[1] == "active":
            paths.extend([plan_path, plan_path.with_name("spec.md")])
    for file in sorted(paths):
        path = file.relative_to(root).as_posix()
        hits = []
        for number, line in enumerate(prose(current.read(path)).splitlines(), 1):
            match = targets.intersection(spec_links(path, line)) | ids.intersection(ITEM_ID.findall(line))
            if path.startswith("docs/work/") or path == LOG:
                match.update((targets | declared).intersection(re.findall(REF, line)))
            if match:
                hits.append(f"{number}（{'、'.join(sorted(match))}）")
        if hits:
            print(f"关联 {path}:" + "、".join(hits))
    return int(bool(issues))
