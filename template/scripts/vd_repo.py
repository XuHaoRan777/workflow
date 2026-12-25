# -*- coding: utf-8 -*-
"""仓库状态：工作树、钩子、机器门记录（`validate_docs.py` 的一部分，入口和检查清单在那里）。"""
from __future__ import annotations

import ast
import datetime as _dt
import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

from vd_common import *  # noqa: F403


DOCS_ROOT_FILES = {"docs/index.md", "docs/backlog.md", "docs/testlog.md", "docs/pitfalls.md"}
# 只在工作树忽略系统自动写入的元数据。主动暂存时仍按新增文件检查。
LOCAL_DOCS_METADATA = {"docs/.DS_Store", "docs/Thumbs.db", "docs/desktop.ini"}


def _git_docs_root(root: Path, staged: bool) -> set[str] | None:
    """返回暂存新增路径或 HEAD 已有路径。无仓库、未提交时没有旧文件。"""
    if not (root / ".git").exists():
        return None if staged else set()
    args = (
        ["diff", "--cached", "--no-renames", "--diff-filter=A", "--name-only", "-z"]
        if staged else ["ls-tree", "-rz", "--name-only", "HEAD"]
    )
    try:
        result = subprocess.run(["git", *args, "--", "docs/"], cwd=root, capture_output=True)
        if result.returncode == 0:
            paths = result.stdout.decode("utf-8", errors="surrogateescape").split("\0")
            return {path for path in paths if path.count("/") == 1}
        if not staged:
            head = subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=root, capture_output=True)
            if head.returncode == 1:
                return set()
    except OSError:
        pass
    return None


def check_docs_root(root: Path, issues: list[Issue], *, staged: bool = False) -> None:
    """工作树含未跟踪文件，提交钩子只看暂存新增。旧文件按项目 HEAD 的原路径兼容。"""
    if staged:
        added = _git_docs_root(root, staged=True)
    else:
        docs = root / "docs"
        if not docs.is_dir():
            return
        files = {relative(p, root) for p in docs.iterdir() if p.is_file() or p.is_symlink()}
        files -= LOCAL_DOCS_METADATA
        if files <= DOCS_ROOT_FILES:
            return
        existing = _git_docs_root(root, staged=False)
        added = None if existing is None else files - existing
    if added is None:
        issues.append(Issue("docs-root", "docs/", "无法读取 Git 路径，检查仓库和权限"))
        return
    for path in sorted(added - DOCS_ROOT_FILES):
        issues.append(Issue(
            "docs-root", path, "docs/ 根目录不允许新增此文件。临时结果直接回复，用户明确要求留存的独立报告用 docs/reports/YYYY-MM-DD-<主题>.md",
        ))


def check_worktree_clean(root: Path, issues: list[Issue]) -> None:
    """工作树检查只拦已跟踪改动。新增文件的位置由 check_docs_root 单独检查。"""
    error, dirty = worktree_changes(root)
    if error:
        issues.append(Issue("archive-gate", ".", error))
        return
    tracked = [line for line in dirty if not line.startswith("??")]
    untracked = [line[3:] for line in dirty if line.startswith("??")]
    if tracked:
        issues.append(
            Issue("archive-gate", ".", f"已跟踪文件有未提交改动，禁止归档（{len(tracked)} 项）：{'; '.join(tracked[:10])}")
        )
    if untracked:
        print(f"[提示] 未跟踪文件 {len(untracked)} 个，本单元该提交的先提交：{'; '.join(untracked[:10])}")


def check_hooks_installed(root: Path, issues: list[Issue]) -> None:
    """仓库带着提交钩子却没装（新克隆、换机器）时报错。"""
    if not (root / "scripts/hooks/commit-msg").is_file():
        return
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=root, capture_output=True, text=True, check=False)
        if top.returncode != 0 or Path(top.stdout.strip()).resolve() != root.resolve():
            return
        configured = subprocess.run(
            ["git", "config", "--get", "core.hooksPath"], cwd=root, capture_output=True, text=True, check=False
        ).stdout.strip()
    except OSError:
        return
    if configured.replace("\\", "/").rstrip("/") != "scripts/hooks":
        issues.append(Issue("hooks", "scripts/hooks", "钩子没装：git config core.hooksPath scripts/hooks"))


def check_gate_records(root: Path, issues: list[Issue]) -> None:
    """登记了机器门时，当前代码（或交接时的祖先提交）要有 `scripts/gate.py` 记下的全绿记录。只认它的记录，不认 plan 里手写的。"""
    if not read_workflow_conf_rows(root, "gate"):
        return
    path = Path(__file__).with_name("gate.py")
    if not path.is_file():
        issues.append(Issue("archive-gate", WORKFLOW_CONF, "登记了 gate 行，但没有 scripts/gate.py"))
        return
    spec = importlib.util.spec_from_file_location("workflow_gate", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    problems, notes = module.archive_gate_report(root)
    for note in notes:
        print(f"[提示] {note}")
    for problem in problems:
        issues.append(Issue("archive-gate", ".", problem))
