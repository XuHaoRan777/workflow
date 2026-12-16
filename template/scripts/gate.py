#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""机器门：跑 `scripts/workflow.conf` 登记的命令，结果由脚本记录，不由 Agent 手写。

`workflow.conf` 里每行 `gate <名字> <命令>`。命令在仓库根由系统 shell 执行（Windows 上是 cmd），
退出码 0 算过；整行余下的部分都是命令，不能带行尾注释。输出写进日志文件，失败时只打印末尾，
不把整份输出灌进对话。

记录放在 git 目录里（不入库），按「代码指纹」存：指纹是工作区里 `docs/`、`*.md` 和
`scripts/workflow.conf` 之外的代码文件（已跟踪的，加未被忽略的新文件）的内容摘要，按 git 的换行规则求。
所以只改文档的提交（归档提交）不让记录失效；在未提交的代码上跑过、之后原样提交的，记录照样算数；
内容变化后只能按下述规则沿用。每次运行另外追加一行到 `history.jsonl`（时间、门、用时、是否全量），
只增不删，复盘用；它写在各工作树共用的 git 目录里。不带门名（全量）跑、`in_progress` 单元还有未完成的任务时
打印一行提示，照样跑。

`validate_docs.py --archive-gate` 用 `archive_gate_report` 核对：登记的每个门在当前代码上通过；当前代码上
没跑过的，认这个门最近一次的记录，前提是命令没改、通过、跑的时候的 HEAD 是当前 HEAD 的祖先（交接时跑过全量，
之后的回修按实际影响取证，AGENTS.md 第 10 节），并列出之后改过的代码文件。
配置了 `gate-input <名字> <路径模式>` 时，沿用还要求该门输入的内容和匹配范围未变。
当前代码上跑过但没过的，照样拦。
红门只有两条路：修，或由用户登记 `gate-known-red <名字> <日期与原因>`（照跑照报，不拦归档）。

用法：
    python scripts/gate.py              跑全部门
    python scripts/gate.py types api    只跑这几个
    python scripts/gate.py --status     当前代码上各门的记录，不跑
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import datetime as _dt
from fnmatch import fnmatchcase
import hashlib
import json
import locale
import os
import re
import subprocess
import sys
import time
from pathlib import Path

WORKFLOW_CONF = "scripts/workflow.conf"
GATE_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
# 失败时打印的日志行数，以及每个门各自保留多少个代码指纹的记录。
TAIL_LINES = 40
MAX_FINGERPRINTS = 20
HISTORY_FILE = "history.jsonl"
IN_PROGRESS_PLAN_PATTERN = re.compile(r"^- 工作单元状态：`in_progress`", re.MULTILINE)
TASK_STATUS_PATTERN = re.compile(r"^\|\s*(T\d+)\s*\|[^|\n]*\|\s*`?([a-z_]+)`?\s*\|", re.MULTILINE)


class ConfigError(Exception):
    pass


def git(root: Path, *args: str, stdin: str | None = None) -> str | None:
    """git 输出；命令失败或没有 git 时返回 None。"""
    try:
        result = subprocess.run(
            ["git", "-c", "core.quotepath=off", *args],
            cwd=root, input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
        )
    except OSError:
        return None
    return result.stdout if result.returncode == 0 else None


def read_gates(root: Path) -> tuple[list[tuple[str, str]], dict[str, str], dict[str, list[str]]]:
    """返回命令、已知红门和按门声明的代码输入。"""
    path = root / WORKFLOW_CONF
    gates: list[tuple[str, str]] = []
    known_red: dict[str, str] = {}
    inputs: dict[str, list[str]] = {}
    if not path.is_file():
        return gates, known_red, inputs
    fields = {"gate": "命令", "gate-known-red": "日期与原因", "gate-input": "路径模式"}
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        parts = raw.strip().split(None, 2)
        if not parts or parts[0] not in fields:
            continue
        where = f"{WORKFLOW_CONF}:{number}"
        if len(parts) < 3 or not GATE_NAME_PATTERN.fullmatch(parts[1]):
            raise ConfigError(f"{where}: 写成「{parts[0]} <名字> <{fields[parts[0]]}>」，名字只用字母、数字、_ . -")
        if parts[0] == "gate":
            if any(name == parts[1] for name, _ in gates):
                raise ConfigError(f"{where}: 门 {parts[1]} 登记了两次")
            gates.append((parts[1], parts[2].strip()))
        elif parts[0] == "gate-input":
            pattern = parts[2]
            if "\\" in pattern or ":" in pattern or any(p in {"", ".", ".."} for p in pattern.split("/")):
                raise ConfigError(f"{where}: gate-input 用仓库相对路径和 /，如 src/*")
            inputs.setdefault(parts[1], []).append(pattern)
        else:
            known_red[parts[1]] = parts[2].strip()
    for option, entries in (("gate-known-red", known_red), ("gate-input", inputs)):
        unknown = sorted(set(entries) - {name for name, _ in gates})
        if unknown:
            raise ConfigError(f"{WORKFLOW_CONF}: {option} 指向没登记的门：{' '.join(unknown)}")
    return gates, known_red, inputs


def is_code_path(path: str) -> bool:
    return not (path.startswith("docs/") or path.endswith(".md") or path == WORKFLOW_CONF)


def code_fingerprint(root: Path, inputs: dict[str, list[str]]) -> tuple[str, str, dict[str, str]] | None:
    """一次取内容号，返回全局指纹、HEAD 短号和各门输入指纹。失败时返回 None。

    只看工作区里代码文件的内容，不看提交没提交：`hash-object` 按 `.gitattributes` 的换行规则求号，
    和 `git add` 存进去的一致，所以原样提交前后指纹相同。
    """
    listing = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    if listing is None:
        return None
    paths = sorted({path for path in listing.split("\0") if path and is_code_path(path) and (root / path).is_file()})
    blobs = git(root, "hash-object", "--stdin-paths", stdin="".join(f"{path}\n" for path in paths)) if paths else ""
    hashes = (blobs or "").split()
    if len(hashes) != len(paths):
        return None
    lines = {path: f"{path}\0{blob}" for path, blob in zip(paths, hashes)}
    scoped = {}
    for name, patterns in inputs.items():
        patterns = sorted(set(patterns))
        matched = [line for path, line in lines.items() if any(fnmatchcase(path, p) for p in patterns)]
        if matched:  # 空匹配不能证明输入未变，此时只认全局指纹。
            payload = json.dumps([patterns, matched]).encode("utf-8")
            scoped[name] = hashlib.sha256(payload).hexdigest()[:16]
    head = git(root, "rev-parse", "--short", "HEAD")
    digest = hashlib.sha256("\n".join(lines.values()).encode("utf-8")).hexdigest()[:16]
    return digest, head.strip() if head else "无提交", scoped


def dirty_code_paths(root: Path) -> list[str]:
    """有未提交改动（含未跟踪）的代码路径。"""
    status = git(root, "status", "--porcelain", "--untracked-files=all")
    paths: list[str] = []
    for line in (status or "").splitlines():
        for part in line[3:].split(" -> "):
            path = part.strip().strip('"')
            if path and is_code_path(path):
                paths.append(path)
    return paths


def record_dir(root: Path) -> Path | None:
    git_dir = git(root, "rev-parse", "--git-dir")
    return (root / git_dir.strip() / "workflow").resolve() if git_dir else None


def append_history(root: Path, entry: dict) -> None:
    """每跑一个门追加一行到 `history.jsonl`，不覆盖、不清理，供事后复盘（`gate.json` 只留最近的指纹）。

    写在各工作树共用的 git 目录里，带上工作树名：并行组收组删工作树时，历史不跟着删。
    `gate.json` 仍按工作树分开存，因为新工作树里没有 `.env*`，同样的代码跑出的结果可能不同。
    """
    common = git(root, "rev-parse", "--git-common-dir")
    if not common:
        return
    directory = (root / common.strip() / "workflow").resolve()
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / HISTORY_FILE).open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps({"worktree": root.name, **entry}, ensure_ascii=False) + "\n")


def unfinished_tasks(root: Path) -> list[tuple[str, list[str]]]:
    """`in_progress` 单元里、最后一行（最终代码审查）之前还没 `done` 的任务：[(单元目录名, [任务号])]。

    只看 `in_progress`：接力线、并行组里排在后面的单元是 `approved`，任务还没开始，不算。
    """
    work_root = root / "docs/work"
    found: list[tuple[str, list[str]]] = []
    if not work_root.is_dir():
        return found
    for plan in sorted(work_root.glob("*/plan.md")):
        if plan.parent.name == "_template":
            continue
        text = plan.read_text(encoding="utf-8", errors="replace")
        if not IN_PROGRESS_PLAN_PATTERN.search(text):
            continue
        rows = TASK_STATUS_PATTERN.findall(text)
        pending = [task for task, status in rows[:-1] if status != "done"]
        if pending:
            found.append((plan.parent.name, pending))
    return found


def load_records(directory: Path) -> dict:
    path = directory / "gate.json"
    if not path.is_file():
        return {"order": [], "runs": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"order": [], "runs": {}}
    if not isinstance(data, dict) or not isinstance(data.get("runs"), dict) or not isinstance(data.get("order"), list):
        return {"order": [], "runs": {}}
    return data


def gate_records(data: dict, name: str) -> list[tuple[str, dict]]:
    """按本门完成顺序从新到旧。老记录没有序号，同秒无法分辨先后时优先保留失败。"""
    rows = [(fp, runs[name]) for fp, runs in data["runs"].items()
            if isinstance(runs, dict) and isinstance(runs.get(name), dict)]
    return sorted(rows, key=lambda row: (row[1].get("seq", 0), row[1].get("at", ""),
                                         row[1].get("status") != "passed"), reverse=True)


@contextmanager
def record_lock(directory: Path):
    """只串行化读改写，耗时的门命令仍可并行。进程退出时系统释放锁。"""
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "gate.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def save_records(directory: Path, data: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    pending = directory / "gate.json.tmp"
    pending.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    pending.replace(directory / "gate.json")


def record_run(directory: Path, fingerprint: str, name: str, run: dict) -> None:
    """跑完一个门就从磁盘重读再写入这一条：后台全量门跑着的时候另起的 `gate.py` 写的记录不会被盖掉。"""
    with record_lock(directory):
        data = load_records(directory)
        data["seq"] = data.get("seq", 0) + 1
        data["runs"].setdefault(fingerprint, {})[name] = {**run, "seq": data["seq"]}
        for old, _ in gate_records(data, name)[MAX_FINGERPRINTS:]:
            del data["runs"][old][name]
            if not data["runs"][old]:
                del data["runs"][old]
        # 保留旧版缓存索引，不能拿整个指纹的活跃时间推断某个门的运行顺序。
        data["order"] = [fp for fp in data["order"] if fp in data["runs"] and fp != fingerprint] + [fingerprint]
        save_records(directory, data)


def tail_of(log: Path) -> list[str]:
    raw = log.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode(locale.getpreferredencoding(False), errors="replace")
    return text.splitlines()[-TAIL_LINES:]


def display(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def gate_state(record: dict | None, command: str) -> str:
    """一条记录对归档门算什么：passed / failed / stale（命令改过）/ missing。"""
    if not record:
        return "missing"
    if record.get("command") != command:
        return "stale"
    return "passed" if record.get("status") == "passed" else "failed"


def passes(record: dict | None, command: str, name: str, known_red: dict[str, str]) -> bool:
    state = gate_state(record, command)
    return state == "passed" or (state == "failed" and name in known_red)


def earlier_record(root: Path, data: dict, current: str, name: str, command: str) -> dict | None:
    """当前代码上没有记录时，这个门最近一次（按记录顺序）命令没改、HEAD 是当前 HEAD 祖先的记录；没有返回 None。"""
    for fingerprint, record in gate_records(data, name):
        if fingerprint == current or record.get("command") != command or not record.get("head"):
            continue
        if git(root, "merge-base", "--is-ancestor", record["head"], "HEAD") is not None:
            return record
    return None


def changed_since(root: Path, head: str) -> list[str]:
    """从 `head` 到现在改过的代码文件（含未提交、未跟踪的）。"""
    listed = (git(root, "diff", "--name-only", head, "HEAD") or "").splitlines()
    paths = [path for path in listed if path and is_code_path(path)]
    return sorted(set(paths + dirty_code_paths(root)))


def archive_gate_report(root: Path) -> tuple[list[str], list[str]]:
    """归档门用：(拦归档的问题, 只提示的说明)。没登记门就不查，都返回空。"""
    try:
        gates, known_red, inputs = read_gates(root)
    except ConfigError as exc:
        return [str(exc)], []
    if not gates:
        return [], []
    fingerprint = code_fingerprint(root, inputs)
    directory = record_dir(root)
    if fingerprint is None or directory is None:
        return ["读不到 git 仓库里的代码文件，无法核对机器门记录"], []
    data = load_records(directory)
    runs = data["runs"].get(fingerprint[0], {})
    problems: list[str] = []
    notes: list[str] = []
    reasons = {
        "missing": "在当前代码上没跑过",
        "stale": "的命令改过，要重跑",
        "failed": "没通过",
    }
    for name, command in gates:
        record = runs.get(name)
        if passes(record, command, name, known_red):
            continue
        state = gate_state(record, command)
        if state == "missing":
            earlier = earlier_record(root, data, fingerprint[0], name, command)
            if earlier and passes(earlier, command, name, known_red):
                if name in inputs and (name not in fingerprint[2] or earlier.get("input") != fingerprint[2][name]):
                    problems.append(f"机器门 {name} 输入已变或缺少可比记录，请跑 python scripts/gate.py {name}")
                    continue
                changed = changed_since(root, earlier["head"])
                shown = "、".join(changed[:10]) + ("等" if len(changed) > 10 else "")
                notes.append(
                    f"机器门 {name} 沿用 {earlier.get('at', '')}（HEAD {earlier['head']}）的记录"
                    + ("（已知红门）" if earlier.get("status") == "failed" else "")
                    + ("，已声明输入未变。" if name in inputs else "，需判断影响。")
                    + f"之后改过的代码文件 {len(changed)} 个" + (f"：{shown}" if changed else "")
                    + ("；那次跑的时候代码有未提交改动" if earlier.get("dirty") else "")
                )
                continue
            if earlier:
                problems.append(f"机器门 {name} 最近一次（HEAD {earlier['head']}）没通过，当前代码上也没跑过")
                continue
        problems.append(f"机器门 {name} {reasons[state]}")
    if problems:
        problems.append("只补跑受影响或缺证据的门。红门要修，或由用户登记 gate-known-red")
    return problems, notes


def archive_gate_problems(root: Path) -> list[str]:
    return archive_gate_report(root)[0]


def run_gates(root: Path, names: list[str]) -> int:
    gates, known_red, inputs = read_gates(root)
    if not gates:
        print(f"没有登记机器门：在 {WORKFLOW_CONF} 加「gate <名字> <命令>」行（命令由用户或单元的 AC 定）")
        return 1
    registered = {name for name, _ in gates}
    unknown = [name for name in names if name not in registered]
    if unknown:
        print(f"没有这个门：{' '.join(unknown)}；登记的有：{' '.join(name for name, _ in gates)}")
        return 2
    fingerprint = code_fingerprint(root, inputs)
    directory = record_dir(root)
    if fingerprint is None or directory is None:
        print("机器门要在 git 仓库里跑")
        return 2
    dirty = dirty_code_paths(root)
    selected = [(name, command) for name, command in gates if not names or name in names]
    if not names:
        for unit, tasks in unfinished_tasks(root):
            print(
                f"提示：{unit} 还有未完成的任务 {'、'.join(tasks)}。按影响合并验证，"
                "交付前确保全量结果有效。本次照样跑。"
            )
    directory.mkdir(parents=True, exist_ok=True)

    blocking = 0
    for name, command in selected:
        log = directory / f"{name}.log"
        started = time.monotonic()
        with log.open("wb") as stream:
            result = subprocess.run(
                command, shell=True, cwd=root, stdout=stream, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, check=False
            )
        seconds = round(time.monotonic() - started, 1)
        passed = result.returncode == 0
        run = {
            "status": "passed" if passed else "failed",
            "exit": result.returncode,
            "command": command,
            "seconds": seconds,
            "head": fingerprint[1],
            "dirty": bool(dirty),
            "at": _dt.datetime.now().isoformat(timespec="seconds"),
        }
        if name in fingerprint[2]:
            run["input"] = fingerprint[2][name]
        record_run(directory, fingerprint[0], name, run)
        append_history(root, {"gate": name, "full": not names, "fingerprint": fingerprint[0], **run})
        if passed:
            print(f"[gate] {name}  passed  {seconds}s  `{command}`")
            continue
        note = f"（已知红门：{known_red[name]}）" if name in known_red else ""
        print(f"[gate] {name}  failed（退出码 {result.returncode}）{note}  {seconds}s  `{command}`")
        print(f"  日志 {display(log, root)}，末尾 {TAIL_LINES} 行：")
        for line in tail_of(log):
            print(f"  | {line}")
        if name not in known_red:
            blocking += 1

    ran = f"{len(gates)} 个全跑了" if len(selected) == len(gates) else f"跑了 {len(selected)}/{len(gates)} 个"
    print(f"机器门：{ran}，{blocking} 个未过；HEAD {fingerprint[1]}，代码指纹 {fingerprint[0]}")
    if dirty:
        print(f"代码有 {len(dirty)} 处未提交（如 {dirty[0]}）：结果按当前内容记，原样提交后照样算；再改时按影响重验。")
    return 1 if blocking else 0


def print_status(root: Path) -> int:
    gates, known_red, inputs = read_gates(root)
    if not gates:
        print("没有登记机器门")
        return 0
    fingerprint = code_fingerprint(root, inputs)
    directory = record_dir(root)
    if fingerprint is None or directory is None:
        print("读不到 git 仓库里的代码文件")
        return 2
    runs = load_records(directory)["runs"].get(fingerprint[0], {})
    for name, command in gates:
        state = gate_state(runs.get(name), command)
        note = f"（已知红门：{known_red[name]}）" if name in known_red else ""
        when = f"  {runs[name].get('at', '')}" if name in runs else ""
        print(f"[gate] {name}  {state}{note}{when}  `{command}`")
    problems, notes = archive_gate_report(root)
    for note in notes:
        print(f"[提示] {note}")
    for problem in problems:
        print(f"[待处理] {problem}")
    print("归档门：" + ("可以过" if not problems else f"还过不了（{len(problems) - 1} 个门）"))
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="机器门")
    parser.add_argument("names", nargs="*", help="只跑这几个门；不写跑全部")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1], help="仓库根目录")
    parser.add_argument("--status", action="store_true", help="只看当前代码上的记录，不跑")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        if args.status:
            return print_status(args.root.resolve())
        return run_gates(args.root.resolve(), args.names)
    except ConfigError as exc:
        print(exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
