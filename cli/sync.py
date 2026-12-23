#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把模板的更新同步进一个已经套了模板的项目。

模板文件分两类。归模板的：内核 `AGENTS.md` 第 14 节以上（标题行除外）、`CLAUDE.md`、`docs/howto/` 的
工作流步骤、单元模板、`scripts/` 下的脚本、钩子和测试。归项目的：内核标题行和第 14 节、
`scripts/workflow.conf`、`docs/howto/README.md`、`docs/` 里其余的文件。本脚本只动归模板的。

每个文件按三方比对：项目里 `scripts/template-version` 记着上次同步到的模板提交（基线）。
- 项目文件和基线一样（没在项目里改过）→ 换成模板当前版本。
- 项目文件和模板当前版本一样 → 不动。
- 都不一样（项目里改过，或不知道基线）→ 列出来，不动；看过差异后用 `--take <路径>` 指定要覆盖的。
老项目的文件里占位符已经换成了项目的值，比对基线时把基线里的占位符当通配。

同步的是模板已提交的版本（HEAD），不读工作树。默认只预览，`--apply` 才写；要覆盖的文件在项目里有
未提交改动时不写。

用法：
    python cli/sync.py <项目路径>                         预览
    python cli/sync.py <项目路径> --apply                 写入，并更新 scripts/template-version
    python cli/sync.py <项目路径> --base <模板提交>       项目没有 template-version 时指定基线
    python cli/sync.py <项目路径> --apply --take docs/howto/relay.md
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

VERSION_FILE = "scripts/template-version"
KERNEL = "AGENTS.md"
MANAGED_PATTERNS = (
    "CLAUDE.md",
    "docs/howto/*.md",
    "docs/work/README.md",
    "docs/work/.gitignore",
    "docs/work/_template/*",
    "scripts/*.py",
    "scripts/hooks/*",
    "scripts/tests/*.py",
)
PROJECT_OWNED = {"docs/howto/README.md"}
KERNEL_PROJECT_SECTION = re.compile(r"^## 14\. ", re.MULTILINE)
LEGACY_PLACEHOLDER = re.compile(
    r"<(?:PROJECT_NAME|PROJECT_SUMMARY|WORK_ID_PREFIX|DOC_VALIDATION_COMMAND"
    r"|PROJECT_BOUNDARIES|STANDING_AUTHORIZATION|PROJECT_VERIFICATION|CODE_QUALITY)>"
)


def is_managed(path: str) -> bool:
    """模式里的 * 不跨目录：层数相同才比。"""
    if path in PROJECT_OWNED:
        return False
    return any(path.count("/") == pattern.count("/") and fnmatch.fnmatchcase(path, pattern) for pattern in MANAGED_PATTERNS)


def run_git(cwd: Path, *args: str) -> bytes | None:
    try:
        result = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=cwd, capture_output=True, check=False)
    except OSError:
        return None
    return result.stdout if result.returncode == 0 else None


def normalize(data: bytes | None) -> str | None:
    """按 UTF-8 文本比较，忽略换行风格；不存在返回 None。"""
    if data is None:
        return None
    return data.decode("utf-8", errors="replace").replace("\r\n", "\n")


class Template:
    """模板仓库某个提交里 `template/` 下的文件。"""

    def __init__(self, repo: Path, commit: str) -> None:
        self.repo = repo
        self.commit = commit
        listing = run_git(repo, "ls-tree", "-r", "--name-only", commit, "--", "template/")
        self.paths = sorted(
            line[len("template/") :] for line in (listing or b"").decode("utf-8").splitlines() if line.startswith("template/")
        )

    def read(self, path: str) -> str | None:
        return normalize(run_git(self.repo, "show", f"{self.commit}:template/{path}"))


def same_as_base(project: str, base: str | None) -> bool:
    """项目文件是不是基线原样；基线里的占位符在项目里已被换成具体值，当通配。"""
    if base is None:
        return False
    if project == base:
        return True
    if not LEGACY_PLACEHOLDER.search(base):
        return False
    pattern = ".+?".join(re.escape(part) for part in LEGACY_PLACEHOLDER.split(base))
    return re.fullmatch(pattern, project, re.DOTALL) is not None


def split_kernel(text: str) -> tuple[str, str, str] | None:
    """(标题行, 归模板的各节, 第 14 节起归项目的部分)。"""
    newline = text.find("\n")
    match = KERNEL_PROJECT_SECTION.search(text)
    if newline == -1 or not match or match.start() <= newline:
        return None
    return text[: newline + 1], text[newline + 1 : match.start()], text[match.start() :]


def decide(project: str | None, base: str | None, new: str) -> str:
    """add / same / update / conflict。"""
    if project is None:
        return "add" if base is None else "conflict"
    if project == new:
        return "same"
    return "update" if same_as_base(project, base) else "conflict"


def read_project(project: Path, path: str) -> str | None:
    file = project / path
    return normalize(file.read_bytes()) if file.is_file() else None


def write_project(project: Path, path: str, text: str) -> None:
    file = project / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(text.encode("utf-8"))
    if path.startswith("scripts/hooks/") and os.name != "nt":
        file.chmod(file.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def sync(project: Path, repo: Path, *, apply: bool = False, base: str | None = None, take: list[str] | None = None) -> tuple[int, list[str]]:
    """返回 (退出码, 输出行)。退出码 0：没有要人处理的；1：有冲突或没法同步。"""
    out: list[str] = []
    take = [path.replace("\\", "/") for path in (take or [])]
    head = run_git(repo, "rev-parse", "HEAD")
    if head is None or not (repo / "template" / KERNEL).is_file():
        return 1, [f"找不到模板仓库：{repo}"]
    head_commit = head.decode().strip()
    if not (project / KERNEL).is_file():
        return 1, [f"{project} 里没有 AGENTS.md：没套过模板的项目先按 README 复制，不用本脚本"]
    if run_git(repo, "status", "--porcelain", "--", "template/"):
        out.append(f"注意：模板有未提交改动，同步的是已提交的 {head_commit[:7]}。")

    recorded = read_project(project, VERSION_FILE)
    base_commit = base or (recorded.split()[0] if recorded and recorded.split() else None)
    if base_commit and run_git(repo, "cat-file", "-e", f"{base_commit}^{{commit}}") is None:
        return 1, [f"模板仓库里没有基线提交 {base_commit}"]
    new_tpl = Template(repo, head_commit)
    base_tpl = Template(repo, base_commit) if base_commit else None
    out.append(f"模板 {head_commit[:7]}，基线 {base_commit[:7] if base_commit else '未知（项目没有 ' + VERSION_FILE + '，也没给 --base）'}")

    writes: dict[str, str] = {}
    added: list[str] = []
    conflicts: list[tuple[str, str]] = []
    same = 0

    for path in [p for p in new_tpl.paths if is_managed(p)]:
        new = new_tpl.read(path)
        if new is None:
            continue
        current = read_project(project, path)
        old = base_tpl.read(path) if base_tpl else None
        verdict = decide(current, old, new)
        if verdict == "same":
            same += 1
        elif verdict == "add":
            writes[path] = new
            added.append(path)
        elif verdict == "update" or path in take:
            writes[path] = new
        elif current is None:
            conflicts.append((path, "项目里删掉了；要恢复就 --take"))
        else:
            conflicts.append((path, "项目里改过" if base_tpl else "基线未知，分不清是旧版本还是项目自己改的"))

    new_kernel = split_kernel(new_tpl.read(KERNEL) or "")
    current_kernel = split_kernel(read_project(project, KERNEL) or "")
    base_kernel = split_kernel(base_tpl.read(KERNEL) or "") if base_tpl else None
    if new_kernel is None:
        return 1, out + ["模板内核里找不到「## 14. 」，没法同步内核"]
    if current_kernel is None:
        conflicts.append((KERNEL, "项目内核里找不到「## 14. 」这一节，手工对照模板改"))
    elif current_kernel[1] == new_kernel[1]:
        same += 1
    elif same_as_base(current_kernel[1], base_kernel[1] if base_kernel else None) or KERNEL in take:
        writes[KERNEL] = current_kernel[0] + new_kernel[1] + current_kernel[2]
        if KERNEL in take:
            out.append("注意：AGENTS.md 第 14 节以上整段换成模板的；原来写在那里的项目内容（摘要、边界、常设授权）要搬进第 14 节，旧版在 git 里。")
    else:
        conflicts.append((KERNEL, "第 14 节以上和基线不一样：项目内容先搬进第 14 节（格式见模板第 14 节），其余改动抽回模板，再 --take AGENTS.md"))

    removed = []
    if base_tpl:
        gone = [p for p in base_tpl.paths if is_managed(p) and p not in new_tpl.paths and (project / p).is_file()]
        removed = sorted(gone)

    for path in sorted(writes):
        out.append(f"  {'新增' if path in added else '更新'}  {path}")
    for path, reason in conflicts:
        out.append(f"  没动  {path}：{reason}")
    for path in removed:
        out.append(f"  模板已删  {path}（项目里的可以删）")
    out.append(f"{len(writes)} 个要写，{same} 个已一致，{len(conflicts)} 个要人看。")
    if conflicts:
        out.append(f"看差异：git diff --no-index <项目文件> {(repo / 'template').as_posix()}/<同一路径>；确认要覆盖的加 --take <路径>。")

    if not apply:
        if writes or not recorded or recorded.split()[:1] != [head_commit]:
            out.append("预览，没有写入；加 --apply 写入。")
        elif not conflicts:
            out.append("没有差异。")
        return (1 if conflicts else 0), out

    existing = [path for path in writes if (project / path).is_file()]
    if existing and run_git(project, "rev-parse", "--git-dir") is not None:
        dirty = (run_git(project, "status", "--porcelain", "--", *existing) or b"").decode("utf-8", errors="replace").strip()
        if dirty:
            return 1, out + ["没有写入：下面这些要覆盖的文件在项目里有未提交改动，先提交或还原。", dirty]
    for path, text in writes.items():
        write_project(project, path, text)
    write_project(project, VERSION_FILE, head_commit + "\n")
    out.append(f"已写入，{VERSION_FILE} 记为 {head_commit[:7]}。")
    new_hooks = [path for path in added if path.startswith("scripts/hooks/")]
    if new_hooks:
        out.append("新钩子要带可执行位入库：git add --chmod=+x " + " ".join(new_hooks))
    out.append("接着在项目里：git config core.hooksPath scripts/hooks（装过的不用）；跑文档校验和 python -m unittest discover -s scripts/tests -t scripts；")
    out.append("scripts/workflow.conf 归项目。对照模板注释按需补配置，提交信息写 Unit: none。")
    if "scripts/gate.py" in writes:
        out.append("可用 gate-input 声明哪些代码变化必须重跑对应机器门，见 docs/howto/archive.md「机器门输入」。")
    if "scripts/vd_promote.py" in added:
        out.append("产品文档和历史单元保持原样。按 docs/howto/archive.md「对账」治理受影响条目，旧活动单元可在 plan 补 Promote 目标。")
    return (1 if conflicts else 0), out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="把模板更新同步进项目")
    parser.add_argument("project", type=Path, help="项目根目录")
    parser.add_argument("--apply", action="store_true", help="写入；不加只预览")
    parser.add_argument("--base", help="基线模板提交（项目没有 scripts/template-version 时用）")
    parser.add_argument("--take", nargs="+", default=[], metavar="路径", help="项目里改过、但确认要用模板版本覆盖的文件")
    parser.add_argument("--template-repo", type=Path, default=Path(__file__).resolve().parents[1], help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    code, lines = sync(args.project.resolve(), args.template_repo.resolve(), apply=args.apply, base=args.base, take=args.take)
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
