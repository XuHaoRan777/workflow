#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""复盘：从本机执行器的会话日志算每个单元花了多久，不靠 Agent 手写时间。

读 Claude Code（`~/.claude/projects/<路径转写>*/`）和 Codex（`~/.codex/sessions/`，按 `session_meta.cwd`）
的会话日志，按第一条带单元号的用户消息把会话归到单元（开工提示词是"执行 <单元号>"），输出：
会话数、起止、活跃时长（相邻两条记录间隔不超过 --idle 分钟的才计入）、压缩次数、`scripts/gate.py`
调用次数（其中不带门名的全量次数）；项目装了新版 `gate.py` 的，再从 `.git/workflow/history.jsonl`
加上会话时间段内各门的实际用时和重复通过次数。同工作树、同门、同命令、同代码连续通过只算候选，
环境和样本可能变过，并行会话的时间段也可能重叠。只在本机读文件、只打印汇总，不打印对话内容。

压缩标记各执行器不一样：Codex 记为顶层 `compacted`；Claude Code 认 `system` 里带 compact 的子类型和
`isCompactSummary`，换版本可能认不到，那一列只作参考。

用法：
    python cli/retro.py <项目路径> [--since YYYY-MM-DD] [--idle 10]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

GATE_CALL = re.compile(r"(?:python3?|py)(?:\.exe)?\s+(?:-\S+\s+)*\S*scripts[/\\]+gate\.py([^;&|\n\"']*)")
SHELL_TOOLS = {"Bash", "PowerShell"}
PREFIX_LINE = re.compile(r"单元前缀：`([A-Z][A-Z0-9]{1,5})`")
SKIP_USER_TEXT = ("<environment_context>", "<user_instructions>", "# AGENTS.md", "<system-reminder>")


def parse_time(value: str) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone()
    except (AttributeError, ValueError):
        return None


def records(path: Path):
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            try:
                yield json.loads(line)
            except ValueError:
                continue


def texts(content) -> list[str]:
    if isinstance(content, str):
        return [content]
    parts = content if isinstance(content, list) else []
    return [part.get("text", "") for part in parts if isinstance(part, dict) and part.get("type") in {"text", "input_text"}]


def read_session(path: Path, kind: str, seen: set[str] | None = None) -> dict:
    """{times, user_texts, compactions, gate_calls: [是否全量]}。

    Claude Code 续接、分叉会话时会把旧消息抄进新文件：按消息 uuid 去重（`seen` 跨文件共享），子 Agent 记录（isSidechain）跳过。
    """
    info = {"times": [], "user": [], "compactions": 0, "gates": [], "kind": kind}
    seen = seen if seen is not None else set()
    for item in records(path):
        if kind == "claude":
            uuid = item.get("uuid")
            if item.get("isSidechain") or (uuid and uuid in seen):
                continue
            if uuid:
                seen.add(uuid)
        stamp = parse_time(item.get("timestamp", ""))
        if stamp:
            info["times"].append(stamp)
        payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
        message = item.get("message") if isinstance(item.get("message"), dict) else {}
        if kind == "codex":
            if item.get("type") == "compacted":
                info["compactions"] += 1
            if item.get("type") == "response_item" and payload.get("type") == "message" and payload.get("role") == "user":
                info["user"] += texts(payload.get("content"))
            raw = payload.get("input") or payload.get("arguments") or ""
            raw = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
            # 补丁里写进 plan 证据行的命令只是文字，不是运行
            blob = "" if item.get("type") != "response_item" or "Begin Patch" in raw else raw
        else:
            if (item.get("type") == "system" and "compact" in str(item.get("subtype"))) or item.get("isCompactSummary"):
                info["compactions"] += 1
            if item.get("type") == "user" and not item.get("isMeta"):
                info["user"] += texts(message.get("content"))
            parts = message.get("content") if isinstance(message.get("content"), list) else []
            calls = [
                (part.get("input") or {}).get("command", "")
                for part in parts
                if isinstance(part, dict) and part.get("type") == "tool_use" and part.get("name") in SHELL_TOOLS
            ]
            blob = json.dumps(calls, ensure_ascii=False) if calls else ""
        for match in GATE_CALL.finditer(blob.replace("\\\\", "/")):
            args = [arg for arg in match.group(1).split() if not arg.startswith("-")]
            if "--status" not in match.group(1):
                info["gates"].append(not args)
    info["times"].sort()
    return info


def claude_sessions(project: Path) -> list[Path]:
    base = Path.home() / ".claude/projects"
    key = re.sub(r"[^A-Za-z0-9]", "-", str(project))
    return sorted(path for folder in base.glob("*") if folder.name.lower().startswith(key.lower()) for path in folder.glob("*.jsonl"))


def codex_sessions(project: Path) -> list[Path]:
    """`sessions/` 和归档后的 `archived_sessions/` 都读；子 Agent 线程（有 parent_thread_id）和主线程时间重叠，跳过。"""
    found = []
    target = str(project).lower().rstrip("\\/")
    for base in (Path.home() / ".codex/sessions", Path.home() / ".codex/archived_sessions"):
        for path in sorted(base.rglob("*.jsonl")) if base.is_dir() else []:
            meta = next(records(path), {}).get("payload") or {}
            cwd = str(meta.get("cwd", "")).lower().rstrip("\\/")
            if meta.get("parent_thread_id"):
                continue
            if cwd == target or cwd.startswith(target + "\\") or cwd.startswith(target + "/"):
                found.append(path)
    return found


def unit_of(user_texts: list[str], pattern: re.Pattern) -> str:
    """先认开工提示词"执行 <单元号>"，再退到用户短消息里出现最多的单元号；注入的说明文档、子 Agent 报告太长，不算。"""
    candidates = [text for text in user_texts if len(text) < 3000 and not text.lstrip().startswith(SKIP_USER_TEXT)]
    kickoff = re.compile(r"执行\s*(" + pattern.pattern + ")")
    for text in candidates:
        match = kickoff.search(text)
        if match:
            return match.group(1)
    counts: dict[str, int] = defaultdict(int)
    for text in candidates:
        for found in pattern.findall(text):
            counts[found] += 1
    return max(counts, key=counts.get) if counts else "（无单元号：编排或其他）"


def active_minutes(times: list[dt.datetime], idle: float) -> float:
    gaps = [(later - earlier).total_seconds() / 60 for earlier, later in zip(times, times[1:])]
    return sum(gap for gap in gaps if gap <= idle)


def gate_stats(project: Path, windows: list[tuple[dt.datetime, dt.datetime]]) -> tuple[float, int, float] | None:
    """按实际会话窗口合计各门用时、重复通过次数和重复部分用时。"""
    path = project / ".git/workflow/history.jsonl"
    if not path.is_file():
        return None
    total = repeated = 0.0
    count = 0
    last = {}
    for entry in records(path):
        if not isinstance(entry, dict):
            continue
        at = parse_time(entry.get("at", ""))
        key = (entry.get("worktree"), entry.get("gate"))
        signature = (entry.get("command"), entry.get("fingerprint"))
        seconds = entry.get("seconds")
        identified = all(isinstance(value, str) and value for value in key)
        if not at or not any(start <= at <= end for start, end in windows) or not isinstance(seconds, (int, float)):
            if identified:
                last.pop(key, None)
            continue
        total += seconds
        if not identified:  # 旧版不带工作树，保留耗时，不推断是否重复。
            continue
        if entry.get("status") != "passed" or not all(signature):
            last.pop(key, None)
            continue
        if last.get(key) == signature:
            count += 1
            repeated += seconds
        last[key] = signature
    return total, count, repeated


def main() -> int:
    parser = argparse.ArgumentParser(description="按单元汇总会话耗时")
    parser.add_argument("project", type=Path)
    parser.add_argument("--since", type=dt.date.fromisoformat, default=None)
    parser.add_argument("--idle", type=float, default=10.0, help="超过这么多分钟没有记录算离开，不计入活跃时长")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    project = args.project.resolve()
    kernel = project / "AGENTS.md"
    prefix = PREFIX_LINE.search(kernel.read_text(encoding="utf-8")) if kernel.is_file() else None
    pattern = re.compile(rf"\b{prefix.group(1) if prefix else '[A-Z][A-Z0-9]{1,5}'}-\d{{3}}\b")

    units: dict[str, list[dict]] = defaultdict(list)
    seen: set[str] = set()
    for kind, paths in (("claude", claude_sessions(project)), ("codex", codex_sessions(project))):
        for path in sorted(paths, key=lambda item: item.stat().st_mtime):
            info = read_session(path, kind, seen)
            if len(info["times"]) < 2 or (args.since and info["times"][-1].date() < args.since):
                continue
            units[unit_of(info["user"], pattern)].append(info)
    if not units:
        print(f"没找到 {project} 的会话日志")
        return 1
    print("| 单元 | 会话（执行器） | 起止 | 活跃时长 | 压缩 | gate.py 调用（全量） | 门实际用时 | 重复通过（用时） |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for unit in sorted(units):
        sessions = units[unit]
        start = min(info["times"][0] for info in sessions)
        end = max(info["times"][-1] for info in sessions)
        kinds = "、".join(f"{kind} {sum(info['kind'] == kind for info in sessions)}" for kind in ("claude", "codex") if any(info["kind"] == kind for info in sessions))
        minutes = sum(active_minutes(info["times"], args.idle) for info in sessions)
        calls = [full for info in sessions for full in info["gates"]]
        stats = gate_stats(project, [(info["times"][0], info["times"][-1]) for info in sessions])
        gate_time = f"{stats[0] / 60:.1f} 分钟" if stats else "无记录"
        repeated = f"{stats[1]} 次（{stats[2]:.1f} 秒）" if stats else "无记录"
        print(
            f"| {unit} | {len(sessions)}（{kinds}） | {start:%m-%d %H:%M}～{end:%m-%d %H:%M} | {minutes / 60:.1f} 小时 "
            f"| {sum(info['compactions'] for info in sessions)} | {len(calls)}（{sum(calls)}） "
            f"| {gate_time} | {repeated} |"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
