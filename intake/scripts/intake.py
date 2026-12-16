#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""立项工具脚本。

只做机械的事，不做业务判断：

- new     从 `projects/_template/` 建一个项目文件夹。
- check   引用完整性、流程图、红线、状态机、模型与单元的一致性；`--gate` 加上出包前的门。
- render  生成给人看的 `view.html`（流程图、红线、变化）和给评审读的 `matrix.md`。
- confirm 用户说"可以"时记一份快照 `confirmed.json`，之后 view.html 只列快照以来的变化。
- pack    拷贝 `../template/`、叠加 `out/`、替换占位符、填 Backlog，跑模板校验器，通过后写开工提示词 `kickoff.md` 并封存台账。

文件格式见 `formats/README.md`。

用法：
    python scripts/intake.py new <项目名>
    python scripts/intake.py check <项目名> [--gate]
    python scripts/intake.py render <项目名>
    python scripts/intake.py confirm <项目名>
    python scripts/intake.py pack <项目名>

退出码 0 表示没有错误，1 表示有错误（提示不算）。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import html
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

INTAKE_ROOT = Path(__file__).resolve().parents[1]

DECISION_ID = re.compile(r"\bD-\d{3}\b")
DEFAULT_ID = re.compile(r"\bG-\d{2}\b")
RULE_ID = re.compile(r"\bR-[A-Z][A-Z0-9]{1,5}-\d{2}\b")
SCENARIO_ID = re.compile(r"\bS-[A-Z][A-Z0-9]{1,5}-\d{2}\b")
UNIT_DIR = re.compile(r"^([A-Z][A-Z0-9]{1,5}-\d{3})-[a-z0-9]+(?:-[a-z0-9]+)*$")
PREFIX = re.compile(r"^[A-Z][A-Z0-9]{1,5}$")
# 与模板校验器 validate_docs.py 的 env-attr 规则一致
ENV_KEY = re.compile(r"^\s*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=")
ENV_ATTR = re.compile(r"^\s*#\s*凭据：(?:是|否)；缺失：(?:启动失败|用默认值|功能关闭)")
ENV_ATTR_PARTS = re.compile(r"^\s*#\s*凭据：(是|否)；缺失：(启动失败|用默认值|功能关闭)；?\s*(.*)$")
ENV_SECTION = re.compile(r"^\s*#\s*={3,}\s*(.+?)\s*=*\s*$")
ENV_LOOKS_WRONG = re.compile(r"SEED|DEMO|ACCOUNTS|SMOKE|_TEST_|^TEST_|PER_MINUTE|CONCURRENCY|PASSWORD")
EXTRA_ENV = re.compile(r"\.env\.(?!example\b)[a-z][a-z0-9_.-]*")
ID_IN_TEXT = re.compile(r"\b(?:D-\d{3}|R-[A-Z][A-Z0-9]{1,5}-\d{2}|G-\d{2}|S-[A-Z][A-Z0-9]{1,5}-\d{2})\b")
TYPE_REF = re.compile(r"\b(enum|ref):([A-Za-z_][A-Za-z0-9_]*)")

TAGS = {"用户要求", "建议采纳", "AI 定"}
DECISION_STATUSES = {"已定", "待你定", "已撤回"}
LEDGER_STATUSES = {"进行中", "已封存"}
STAGES = {"1 流程与红线", "2 单元与线", "3 规则", "4 共享模型", "5 细化与出包"}
# 红线：AI 不能自己定，必须由用户定（内核第 3 节）。「一般」以外都是红线。
CATEGORIES = {"一般", "钱", "权限", "状态", "不可逆", "承诺"}
# 「一般」规则里出现这些词时提示一下：可能是漏标的红线。只是提示，判断交给评审。
LOOKS_RED = re.compile(r"\d+\s*元|扣点|退还|退款|退点|计费|价格|删除|清零|不可恢复")
STEP_TYPES = {"动作", "判断", "结束"}
BUILTIN_ROLES = {"系统"}
EMPTY_CELLS = {"", "-", "—", "无"}

PLACEHOLDER_SECTIONS = {
    "PROJECT_SUMMARY": "项目摘要",
    "PROJECT_BOUNDARIES": "项目额外边界",
    "STANDING_AUTHORIZATION": "常设授权",
    "PROJECT_VERIFICATION": "机器门",
    "CODE_QUALITY": "代码规范",
}
MERMAID_SOURCES = [
    "https://registry.npmmirror.com/mermaid/10.9.1/files/dist/mermaid.min.js",
    "https://cdn.jsdelivr.net/npm/mermaid@10.9.1/dist/mermaid.min.js",
    "https://unpkg.com/mermaid@10.9.1/dist/mermaid.min.js",
]


# ---------------------------------------------------------------------------
# Markdown 解析
# ---------------------------------------------------------------------------


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def strip_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)


def sections(text: str, level: int) -> list[tuple[str, str]]:
    """返回该级标题的 (标题, 正文)；正文到下一个同级或更高级标题为止。"""
    start = re.compile(rf"^{'#' * level} +(.+?)\s*$", re.MULTILINE)
    stop = re.compile(rf"^#{{1,{level}}} +", re.MULTILINE)
    found: list[tuple[str, str]] = []
    for match in start.finditer(text):
        following = stop.search(text, match.end())
        found.append((match.group(1), text[match.end() : following.start() if following else len(text)]))
    return found


def section(text: str, level: int, prefix: str) -> str:
    for title, body in sections(text, level):
        if title.startswith(prefix):
            return body
    return ""


def split_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def tables(text: str) -> list[tuple[list[str], list[dict[str, str]]]]:
    """按出现顺序返回每张表的 (表头, 数据行)；全空的行跳过。"""
    found: list[tuple[list[str], list[dict[str, str]]]] = []
    header: list[str] | None = None
    rows: list[dict[str, str]] = []
    for line in text.splitlines() + [""]:
        if line.strip().startswith("|"):
            cells = split_row(line)
            if header is None:
                header = cells
            elif all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
                continue
            elif any(cells):
                rows.append(dict(zip(header, cells + [""] * (len(header) - len(cells)))))
        elif header is not None:
            found.append((header, rows))
            header, rows = None, []
    return found


def first_rows(text: str) -> list[dict[str, str]]:
    found = tables(text)
    return found[0][1] if found else []


def bullet(text: str, key: str) -> str | None:
    match = re.search(rf"^- {re.escape(key)}[：:][ \t]*(.*)$", text, re.MULTILINE)
    return match.group(1).strip() if match else None


def split_list(cell: str) -> list[str]:
    return [part.strip() for part in re.split(r"[、,，]", cell) if part.strip() not in EMPTY_CELLS]


def unquote(cell: str) -> str:
    return cell.strip().strip("`").strip()


def role_base(role: str) -> str:
    return re.split(r"[（(]", role)[0].strip()


# ---------------------------------------------------------------------------
# 项目模型
# ---------------------------------------------------------------------------


@dataclass
class Issue:
    level: str  # 错误 | 提示
    code: str
    where: str
    message: str

    def __str__(self) -> str:
        return f"[{self.level}:{self.code}] {self.where}: {self.message}"


@dataclass
class State:
    name: str
    initial: bool = False
    terminal: bool = False


@dataclass
class Action:
    name: str
    states: list[str]
    roles: list[str]
    result: str
    rules: list[str]


@dataclass
class Entity:
    name: str
    module: str
    where: str
    states: list[State] = field(default_factory=list)
    enum: str = ""
    actions: list[Action] = field(default_factory=list)


class Project:
    """一个立项项目文件夹解析后的内容。解析阶段只记格式问题，语义检查在 run_checks。"""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.out = root / "out"
        self.context = self.out / "docs" / "context"
        self.issues: list[Issue] = []
        self.header: dict[str, str] = {}
        self.decisions: dict[str, dict[str, str]] = {}
        self.pending: list[tuple[str, str]] = []
        self.findings: list[dict[str, str]] = []
        self.roles: list[str] = []
        self.role_rows: list[dict[str, str]] = []
        self.has_main_flow = False
        self.journey: list[dict[str, str]] = []
        self.flows: list[dict] = []
        self.defaults: dict[str, dict[str, str]] = {}
        self.modules: list[dict] = []
        self.rules: dict[str, dict] = {}
        self.entities: list[Entity] = []
        self.scenario_files: list[dict] = []
        self.scenarios: dict[str, dict] = {}
        self.model_entities: dict[str, dict] = {}
        self.enums: dict[str, list[dict[str, str]]] = {}
        self.error_codes: dict[str, dict[str, str]] = {}
        self.apis: list[dict] = []
        self.pages: list[dict] = []
        self.deploy_modules: list[dict[str, str]] = []
        self.deploy_deps: list[dict[str, str]] = []
        self.env_files: dict[str, list[tuple[str, bool]]] = {}
        self.env_entries: list[dict[str, str]] = []
        self.config_rows: list[dict[str, str]] = []
        self.test_isolation = ""
        self.capabilities: list[dict[str, str]] = []
        self.units: list[dict[str, str]] = []
        self.checkpoints: list[dict[str, str]] = []
        self.specs: dict[str, dict] = {}
        self.pack: dict[str, str] = {}
        self.confirmed_at = ""
        self.confirmed: dict[str, dict[str, str]] = {}
        self._load()

    # -- 工具 --

    def rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def err(self, code: str, where: str, message: str) -> None:
        self.issues.append(Issue("错误", code, where, message))

    def hint(self, code: str, where: str, message: str) -> None:
        self.issues.append(Issue("提示", code, where, message))

    # -- 解析 --

    def _load(self) -> None:
        self._load_ledger()
        self._load_product()
        self._load_flows()
        self._load_defaults()
        for path in sorted(self.context.glob("rules-*.md")):
            self._load_rules(path)
        for path in sorted(self.context.glob("scenarios-*.md")):
            self._load_scenarios(path)
        self._load_model()
        for path in sorted(self.context.glob("api-*.md")):
            self._load_api(path)
        for path in sorted(self.context.glob("pages-*.md")):
            text = strip_comments(read(path))
            title = (sections(text, 1) or [(path.stem, "")])[0][0]
            self.pages.append({"file": self.rel(path), "title": title, "rows": first_rows(text)})
        self._load_deploy()
        self._load_env()
        self._load_units()
        self._load_specs()
        self._load_pack()
        self._load_confirmed()

    def _load_confirmed(self) -> None:
        path = self.root / "confirmed.json"
        if not path.is_file():
            return
        try:
            data = json.loads(read(path))
        except json.JSONDecodeError:
            self.err("confirmed", "confirmed.json", "不是合法的 JSON；删掉后重新 confirm")
            return
        if (not isinstance(data, dict) or not isinstance(data.get("at"), str)
                or not isinstance(data.get("items"), dict)
                or not all(isinstance(v, dict) and isinstance(v.get("text"), str) and isinstance(v.get("kind"), str)
                           for v in data["items"].values())):
            self.err("confirmed", "confirmed.json", "确认快照格式无效，请恢复原快照后复核")
            return
        self.confirmed_at = data["at"].strip()
        self.confirmed = data["items"]

    def authorizations(self) -> dict[str, str]:
        result = {"AI 定范围": self.header.get("AI 定范围", "")}
        for key in ("PROJECT_BOUNDARIES", "STANDING_AUTHORIZATION"):
            value = self.pack.get(key, "")
            if value and value != "无" and not value.startswith("<"):
                result[PLACEHOLDER_SECTIONS[key]] = value
        return result

    def snapshot(self) -> dict[str, dict[str, str]]:
        """用户确认的范围。展示差异和出包门共用同一份快照。"""
        items = {key: {"kind": "授权", "text": value} for key, value in self.authorizations().items()}
        for key in red_decisions(self):
            row = self.decisions[key]
            items[key] = {"kind": "红线", "text": f"[{row.get('类别', '')}] {row.get('决定', '')}"}
        for row in self.journey:
            items[f"旅程-{row.get('步', '')}"] = {"kind": "全局旅程", "text": " ｜ ".join(row.get(k, "") for k in ("角色", "做什么", "模块", "下一步"))}
        for flow in self.flows:
            for row in flow["rows"]:
                text = " ｜ ".join(row.get(k, "") for k in ("类型", "角色", "做什么", "下一步", "红线"))
                if capabilities := split_list(row.get("能力", "")):
                    text += " ｜ 能力：" + "、".join(capabilities)
                items[f"{flow['code']}-{row.get('步', '')}"] = {
                    "kind": f"{flow['code']} 流程",
                    "text": text,
                }
        for entry in self.env_entries:
            items[f"配置-{entry['module']}-{entry['key']}"] = {
                "kind": "配置",
                "text": f"{entry['section'] or '-'} ｜ 凭据：{entry['secret'] or '-'} ｜ 缺失：{entry['missing'] or '-'} ｜ {entry['note']}",
            }
        for row in self.capabilities:
            items[f"能力-{row.get('能力', '')}"] = {"kind": "能力", "text": "初版" if row.get("初版") == "是" else "初版之后"}
        return items

    def _load_ledger(self) -> None:
        path = self.root / "ledger.md"
        if not path.is_file():
            self.err("ledger", "ledger.md", "缺少台账")
            return
        text = strip_comments(read(path))
        head = text.split("\n## ", 1)[0]
        for key in ("状态", "阶段", "下一步", "AI 定范围", "出包"):
            self.header[key] = unquote(bullet(head, key) or "")
        for row in first_rows(section(text, 2, "决定")):
            decision_id = unquote(row.get("ID", ""))
            if not DECISION_ID.fullmatch(decision_id):
                self.err("ledger-row", "ledger.md", f"决定的 ID 应为 D-NNN：{decision_id or '空'}")
                continue
            if decision_id in self.decisions:
                self.err("ledger-row", "ledger.md", f"{decision_id} 重复")
            self.decisions[decision_id] = row
        self.pending = [(title, body.strip()) for title, body in sections(section(text, 2, "待你定"), 3)]
        self.findings = first_rows(section(text, 2, "评审发现"))

    def _load_product(self) -> None:
        path = self.context / "product.md"
        if not path.is_file():
            return
        text = strip_comments(read(path))
        self.role_rows = first_rows(section(text, 2, "角色"))
        self.roles = [row.get("角色", "") for row in self.role_rows if row.get("角色")]
        self.has_main_flow = any(title.startswith("主流程") for title, _ in sections(text, 2))

    def _load_flows(self) -> None:
        path = self.context / "flows.md"
        if not path.is_file():
            return
        where = self.rel(path)
        for title, body in sections(strip_comments(read(path)), 2):
            if title.startswith("全局旅程"):
                if self.journey:
                    self.err("flow", where, "全局旅程重复")
                self.journey = first_rows(body)
                continue
            code, _, name = title.strip().partition(" ")
            if not PREFIX.fullmatch(code):
                self.err("flow", where, f"模块流程的标题应为「<模块代码> <名称>」，代码 2～6 位大写：{title}")
                continue
            if any(flow["code"] == code for flow in self.flows):
                self.err("flow", where, f"模块 {code} 的流程重复")
                continue
            self.flows.append({"code": code, "name": name.strip() or code, "rows": first_rows(body), "where": where})

    def _load_defaults(self) -> None:
        path = self.context / "defaults.md"
        if not path.is_file():
            return
        for row in first_rows(section(strip_comments(read(path)), 2, "默认")):
            key = unquote(row.get("ID", ""))
            if not DEFAULT_ID.fullmatch(key):
                self.err("defaults", self.rel(path), f"通用默认的 ID 应为 G-NN：{key or '空'}")
            elif key in self.defaults:
                self.err("defaults", self.rel(path), f"{key} 重复")
            else:
                self.defaults[key] = row

    def _load_rules(self, path: Path) -> None:
        where = self.rel(path)
        text = strip_comments(read(path))
        title = (sections(text, 1) or [(path.stem, "")])[0][0]
        module = {"file": where, "name": path.stem[len("rules-") :], "title": title, "rules": [], "entities": []}
        for row in first_rows(section(text, 2, "规则")):
            rule_id = unquote(row.get("ID", ""))
            if not RULE_ID.fullmatch(rule_id):
                self.err("rule-id", where, f"规则 ID 应为 R-<模块>-NN：{rule_id or '空'}")
                continue
            if rule_id in self.rules:
                self.err("rule-id", where, f"{rule_id} 已在 {self.rules[rule_id]['where']} 用过")
                continue
            source = row.get("决定", "")
            self.rules[rule_id] = {
                "text": row.get("规则", ""),
                "category": row.get("类别", "").strip(),
                "decisions": DECISION_ID.findall(source),
                "defaults": DEFAULT_ID.findall(source),
                "ai": "AI 定" in source,
                "where": where,
            }
            module["rules"].append(rule_id)
        for name, body in sections(section(text, 2, "实体"), 3):
            entity = Entity(name=name.strip(), module=module["name"], where=where)
            for item in split_list(bullet(body, "状态") or ""):
                flagged = re.fullmatch(r"(.+?)[（(](初始|终态)[）)]", item)
                if flagged:
                    entity.states.append(
                        State(flagged.group(1).strip(), flagged.group(2) == "初始", flagged.group(2) == "终态")
                    )
                else:
                    entity.states.append(State(item))
            entity.enum = unquote(bullet(body, "枚举") or "")
            if entity.enum in EMPTY_CELLS:
                entity.enum = ""
            for row in first_rows(body):
                if not row.get("动作"):
                    continue
                result = row.get("结果状态", "").strip()
                entity.actions.append(
                    Action(
                        name=row["动作"],
                        states=split_list(row.get("允许的状态", "")),
                        roles=split_list(row.get("允许的角色", "")),
                        result="" if result in EMPTY_CELLS else result,
                        rules=RULE_ID.findall(row.get("规则", "")),
                    )
                )
            self.entities.append(entity)
            module["entities"].append(entity)
        self.modules.append(module)

    def _load_scenarios(self, path: Path) -> None:
        where = self.rel(path)
        text = strip_comments(read(path))
        title = (sections(text, 1) or [(path.stem, "")])[0][0]
        listing = {"file": where, "title": title, "ids": []}
        for heading, body in sections(text, 2):
            match = SCENARIO_ID.match(heading)
            if not match:
                self.err("scenario-id", where, f"场景标题应以 S-<模块>-NN 开头：{heading}")
                continue
            scenario_id = match.group(0)
            if scenario_id in self.scenarios:
                self.err("scenario-id", where, f"{scenario_id} 重复")
                continue
            self.scenarios[scenario_id] = {
                "title": heading[match.end() :].strip(),
                "rules": RULE_ID.findall(bullet(body, "规则") or ""),
                "verify": bullet(body, "验证"),
                "keys": {key: bullet(body, key) is not None for key in ("前置", "步骤", "预期")},
                "body": body.strip(),
                "where": where,
            }
            listing["ids"].append(scenario_id)
        self.scenario_files.append(listing)

    def _load_model(self) -> None:
        path = self.context / "model.md"
        if not path.is_file():
            return
        text = strip_comments(read(path))
        for heading, body in sections(section(text, 2, "实体"), 3):
            name, _, label = heading.strip().partition(" ")
            if name in self.model_entities:
                self.err("model", "out/docs/context/model.md", f"实体 {name} 重复")
            self.model_entities[name] = {"label": label.strip(), "fields": first_rows(body)}
        for heading, body in sections(section(text, 2, "枚举"), 3):
            name = heading.strip().split(" ")[0]
            if name in self.enums:
                self.err("model", "out/docs/context/model.md", f"枚举 {name} 重复")
            self.enums[name] = first_rows(body)
        for row in first_rows(section(text, 2, "错误码")):
            code = unquote(row.get("码", ""))
            if code:
                self.error_codes[code] = row

    def _load_api(self, path: Path) -> None:
        where = self.rel(path)
        text = strip_comments(read(path))
        for heading, body in sections(text, 2):
            api = {
                "name": heading.strip(),
                "where": where,
                "route": bullet(body, "方法与路径") or "",
                "roles": split_list(bullet(body, "角色") or ""),
                "source": bullet(body, "出处") or "",
                "request": [],
                "response": [],
                "errors": [],
            }
            for header, rows in tables(body):
                if header and header[0] == "码":
                    api["errors"] = rows
                elif "必填" in header:
                    api["request"] = rows
                else:
                    api["response"] = rows
            self.apis.append(api)

    def _load_deploy(self) -> None:
        path = self.context / "deploy.md"
        if not path.is_file():
            return
        text = strip_comments(read(path))
        self.deploy_modules = first_rows(section(text, 2, "模块"))
        self.deploy_deps = first_rows(section(text, 2, "外部依赖"))
        self.config_rows = first_rows(section(text, 2, "配置键"))
        self.test_isolation = section(text, 2, "测试隔离").strip()

    def _load_env(self) -> None:
        if not self.out.is_dir():
            return
        for path in sorted(self.out.rglob("*")):
            if not (path.is_file() and path.name.startswith(".env") and path.name.endswith(".example")):
                continue
            keys: list[tuple[str, bool]] = []
            comments: list[str] = []
            current = ""
            relative = path.relative_to(self.out).as_posix()
            module = next((row.get("模块", "") for row in self.deploy_modules if unquote(row.get("配置模板", "")) == relative),
                          path.parent.relative_to(self.out).as_posix())
            for line in read(path).splitlines():
                head = ENV_SECTION.match(line)
                if head:
                    current = head.group(1)
                    comments = []
                    continue
                if line.lstrip().startswith("#"):
                    comments.append(line)
                    continue
                match = ENV_KEY.match(line)
                if match:
                    key = match.group(1)
                    keys.append((key, any(ENV_ATTR.match(comment) for comment in comments)))
                    attr = next((m for m in (ENV_ATTR_PARTS.match(c) for c in comments) if m), None)
                    self.env_entries.append({
                        "file": self.rel(path), "name": path.name, "module": module, "section": current, "key": key,
                        "secret": attr.group(1) if attr else "", "missing": attr.group(2) if attr else "",
                        "note": attr.group(3) if attr else "", "comments": "\n".join(comments),
                    })
                comments = []
            self.env_files[self.rel(path)] = keys

    def _load_units(self) -> None:
        path = self.root / "units.md"
        if not path.is_file():
            return
        text = strip_comments(read(path))
        self.capabilities = first_rows(section(text, 2, "能力"))
        self.units = first_rows(section(text, 2, "单元"))
        self.checkpoints = first_rows(section(text, 2, "人工查看点"))

    def _load_specs(self) -> None:
        work = self.out / "docs" / "work"
        if not work.is_dir():
            return
        for unit in sorted(work.iterdir()):
            if not unit.is_dir():
                continue
            spec_path = unit / "spec.md"
            info = {"where": self.rel(unit), "id": "", "title": unit.name, "modes": [], "acs": [], "has_spec": spec_path.is_file()}
            info["has_plan"] = (unit / "plan.md").is_file()
            if spec_path.is_file():
                text = strip_comments(read(spec_path))
                spec_id = re.search(r"^> ID：`([^`]+)`", text, re.MULTILINE)
                info["id"] = spec_id.group(1) if spec_id else ""
                info["title"] = (sections(text, 1) or [(unit.name, "")])[0][0]
                info["facts"] = section(text, 2, "涉及的当前事实").strip()
                mode_line = section(text, 2, "验收方式").strip().partition("\n")[0]
                info["modes"] = [mode[0] for mode in ("A 人工验收", "B Agent 验收") if mode in mode_line]
                info["acs"] = re.findall(
                    r"^- (AC-\d+)（`([^`]*)`）[：:](.*)$", section(text, 2, "验收标准"), re.MULTILINE
                )
            self.specs[unit.name] = info

    def _load_pack(self) -> None:
        path = self.root / "pack.md"
        if not path.is_file():
            return
        text = strip_comments(read(path))
        head = text.split("\n## ", 1)[0]
        for key in ("项目名", "单元前缀", "目标路径", "校验命令"):
            self.pack[key] = unquote(bullet(head, key) or "")
        for placeholder, title in PLACEHOLDER_SECTIONS.items():
            self.pack[placeholder] = section(text, 2, title).strip()


# ---------------------------------------------------------------------------
# 检查
# ---------------------------------------------------------------------------


def run_checks(project: Project, *, gate: bool = False) -> list[Issue]:
    issues = list(project.issues)

    def err(code: str, where: str, message: str) -> None:
        issues.append(Issue("错误", code, where, message))

    def hint(code: str, where: str, message: str) -> None:
        issues.append(Issue("提示", code, where, message))

    _check_ledger(project, err, hint, gate)
    _check_flows(project, err, hint)
    _check_rules(project, err, hint)
    _check_scenarios(project, err, hint)
    _check_model(project, err, hint)
    _check_api(project, err)
    _check_pages(project, err)
    _check_deploy_env(project, err, hint)
    _check_units(project, err, hint)
    if gate:
        _check_gate(project, err)
    return issues


def _known_roles(project: Project) -> set[str]:
    return set(project.roles) | BUILTIN_ROLES


def _check_ledger(project: Project, err, hint, gate: bool) -> None:
    if not project.header:
        return
    if project.header.get("状态") not in LEDGER_STATUSES:
        err("ledger", "ledger.md", f"状态应为 {'、'.join(sorted(LEDGER_STATUSES))}")
    if project.header.get("阶段") not in STAGES:
        err("ledger", "ledger.md", f"阶段应为 {'、'.join(sorted(STAGES))}")
    pending = 0
    for decision_id, row in project.decisions.items():
        if row.get("标签") not in TAGS:
            err("ledger-row", "ledger.md", f"{decision_id} 的标签应为 {'、'.join(sorted(TAGS))}")
        status = row.get("状态")
        if status not in DECISION_STATUSES:
            err("ledger-row", "ledger.md", f"{decision_id} 的状态应为 {'、'.join(sorted(DECISION_STATUSES))}")
        category = row.get("类别", "").strip()
        if category not in CATEGORIES:
            err("ledger-row", "ledger.md", f"{decision_id} 的类别应为 {'、'.join(sorted(CATEGORIES))}")
        elif category != "一般" and row.get("标签") == "AI 定" and status != "已撤回":
            err("red-line", "ledger.md", f"{decision_id} 是红线（{category}），不能标 AI 定：问用户")
        pending += status == "待你定"
    if pending or project.pending:
        message = f"还有待你定的决定：表里 {pending} 条，「待你定」小节 {len(project.pending)} 条"
        (err if gate else hint)("ledger-pending", "ledger.md", message)
    opened = [row.get("ID", "?") for row in project.findings if row.get("状态", "").strip() != "关"]
    if opened:
        (err if gate else hint)("finding-open", "ledger.md", f"评审发现未关闭：{'、'.join(opened)}")


def red_decisions(project: Project) -> list[str]:
    """红线决定（类别不是「一般」，没撤回），按编号排序。"""
    return [
        key
        for key, row in sorted(project.decisions.items())
        if row.get("类别", "").strip() in CATEGORIES - {"一般"} and row.get("状态") != "已撤回"
    ]


def _flow_targets(cell: str) -> list[tuple[str, str]]:
    """「下一步」格：`3`、`是→3、否→5`、`ENT`（跳到别的模块流程）。返回 (分支名, 目标)。"""
    found = []
    for part in split_list(cell):
        branch, arrow, target = part.rpartition("→")
        found.append((branch.strip() if arrow else "", target.strip()))
    return found


def _unique_rows(rows, field, label, code, where, err):
    """确认快照以标识为键。缺失或重复时禁止把其中一条当成全部。"""
    indexed = {}
    for row in rows:
        key = row.get(field, "")
        if key in EMPTY_CELLS or key in indexed:
            err(code, where, f"{label}的「{field}」为空或重复：{key or '空'}")
        else:
            indexed[key] = row
    return indexed


def _check_flows(project: Project, err, hint) -> None:
    where = "out/docs/context/flows.md"
    if project.has_main_flow:
        hint("flow", "out/docs/context/product.md", "「主流程」已移到 flows.md 的「全局旅程」，删掉 product.md 里的这一节")
    roles = _known_roles(project)
    codes = {flow["code"] for flow in project.flows}
    capabilities = {row.get("能力", "") for row in project.capabilities}
    steps = _unique_rows(project.journey, "步", "全局旅程", "flow", where, err)
    for row in project.journey:
        label_ = f"全局旅程第 {row.get('步', '?')} 步"
        module = row.get("模块", "").strip()
        if module not in EMPTY_CELLS and module not in codes:
            err("flow", where, f"{label_} 的模块 {module} 没有对应的模块流程")
        for _, target in _flow_targets(row.get("下一步", "")):
            if target not in steps:
                err("flow", where, f"{label_} 的下一步 {target} 不存在")
    for code in codes - {row.get("模块", "").strip() for row in project.journey}:
        if project.journey:
            hint("flow", where, f"模块流程 {code} 没有从全局旅程链接进来")
    linked: set[str] = set()
    used_capabilities: set[str] = set()
    for flow in project.flows:
        rows = _unique_rows(flow["rows"], "步", flow["code"], "flow", where, err)
        edges: dict[str, list[str]] = {}
        for step, row in rows.items():
            label_ = f"{flow['code']} 第 {step} 步"
            kind = row.get("类型", "").strip()
            if kind not in STEP_TYPES:
                err("flow", where, f"{label_} 的类型应为 {'、'.join(sorted(STEP_TYPES))}")
            role = role_base(row.get("角色", ""))
            if role not in EMPTY_CELLS and role not in roles:
                err("role-undefined", where, f"{label_} 用到未登记的角色：{role}")
            targets = _flow_targets(row.get("下一步", ""))
            if kind == "结束" and targets:
                err("flow", where, f"{label_} 是结束，不应有下一步")
            if kind in {"动作", "判断"} and not targets:
                err("flow", where, f"{label_} 没有下一步；流程到这里就停的话，类型写「结束」")
            if kind == "判断" and len(targets) < 2:
                err("flow", where, f"{label_} 是判断，至少两个分支（写法 `是→3、否→5`）")
            edges[step] = []
            for _, target in targets:
                if target in rows:
                    edges[step].append(target)
                elif target not in codes:
                    err("flow", where, f"{label_} 的下一步 {target} 既不是本流程的步，也不是别的模块代码")
            for capability in split_list(row.get("能力", "")):
                used_capabilities.add(capability)
                if project.capabilities and capability not in capabilities:
                    err("flow", where, f"{label_} 指向不存在的能力：{capability}")
            if kind == "动作" and not split_list(row.get("能力", "")) and project.capabilities:
                hint("flow", where, f"{label_} 是动作却没挂能力")
            for decision_id in DECISION_ID.findall(row.get("红线", "")):
                linked.add(decision_id)
                decision = project.decisions.get(decision_id)
                if decision is None:
                    err("flow", where, f"{label_} 的红线 {decision_id} 不存在")
                elif decision.get("状态") == "已撤回":
                    err("flow", where, f"{label_} 引用的 {decision_id} 已撤回")
                elif decision.get("类别", "").strip() in {"一般", ""}:
                    err("flow", where, f"{label_} 挂的 {decision_id} 类别是「一般」，不是红线")
        if rows:
            first = next(iter(rows))
            seen, queue = {first}, [first]
            while queue:
                for target in edges.get(queue.pop(), []):
                    if target not in seen:
                        seen.add(target)
                        queue.append(target)
            for step in rows:
                if step not in seen:
                    hint("flow", where, f"{flow['code']} 第 {step} 步从第一步走不到")
    if project.flows:
        for decision_id in red_decisions(project):
            if decision_id not in linked:
                hint("red-unlinked", "ledger.md", f"红线 {decision_id} 没挂到任何流程节点上（flows.md「红线」列）")
        for row in project.capabilities:
            if row.get("初版") == "是" and row.get("能力") not in used_capabilities:
                hint("flow", "units.md", f"初版能力「{row.get('能力')}」没出现在任何流程节点上")


def _check_rules(project: Project, err, hint) -> None:
    for rule_id, rule in project.rules.items():
        where = rule["where"]
        category = rule["category"]
        if category not in CATEGORIES:
            err("rule-category", where, f"{rule_id} 的类别应为 {'、'.join(sorted(CATEGORIES))}")
        if not (rule["decisions"] or rule["defaults"] or rule["ai"]):
            err("rule-decision", where, f"{rule_id} 的「决定」应写决定号、通用默认号（G-NN）或 `AI 定`")
        for default_id in rule["defaults"]:
            if default_id not in project.defaults:
                err("rule-decision", where, f"{rule_id} 指向不存在的通用默认 {default_id}")
        backed = False
        for decision_id in rule["decisions"]:
            decision = project.decisions.get(decision_id)
            if decision is None:
                err("rule-decision", where, f"{rule_id} 指向不存在的 {decision_id}")
            elif decision.get("状态") != "已定":
                err("rule-decision", where, f"{rule_id} 指向的 {decision_id} 状态是「{decision.get('状态')}」")
            elif decision.get("标签") != "AI 定":
                backed = True
        if category in CATEGORIES - {"一般"} and not backed:
            err("red-line", where, f"{rule_id} 是红线（{category}），要指向用户定过的决定（用户要求或建议采纳），不能只靠 AI 定或通用默认")
        if category == "一般" and LOOKS_RED.search(rule["text"]):
            hint("red-line", where, f"{rule_id} 标的是「一般」，但写到了钱或删除：确认不是红线")
    roles = _known_roles(project)
    for entity in project.entities:
        _check_entity(project, entity, roles, err)


def _check_entity(project: Project, entity: Entity, roles: set[str], err) -> None:
    where = f"{entity.where}「{entity.name}」"
    names = {state.name for state in entity.states}
    for action in entity.actions:
        if not action.rules:
            err("action-rule", where, f"动作「{action.name}」没有指向规则")
        for rule_id in action.rules:
            if rule_id not in project.rules:
                err("action-rule", where, f"动作「{action.name}」指向不存在的 {rule_id}")
        if not action.roles:
            err("role-undefined", where, f"动作「{action.name}」没有写允许的角色")
        for role in action.roles:
            if role_base(role) not in roles:
                err("role-undefined", where, f"动作「{action.name}」用到未登记的角色：{role_base(role)}")
        for state in action.states + ([action.result] if action.result else []):
            if state not in names:
                err("state-undefined", where, f"动作「{action.name}」用到未声明的状态：{state}")
    if not entity.states:
        return
    initials = [state.name for state in entity.states if state.initial]
    if len(initials) != 1:
        err("state-initial", where, f"应恰好有一个初始状态，现在 {len(initials)} 个")
        return
    edges: dict[str, set[str]] = {name: set() for name in names}
    reachable = {initials[0]}
    for action in entity.actions:
        if not action.result or action.result not in names:
            continue
        if not action.states:
            reachable.add(action.result)
        for source in action.states:
            if source in names and source != action.result:
                edges[source].add(action.result)
    queue = list(reachable)
    while queue:
        for target in edges[queue.pop()]:
            if target not in reachable:
                reachable.add(target)
                queue.append(target)
    for state in entity.states:
        if state.name not in reachable:
            err("state-dead", where, f"状态「{state.name}」从初始状态到不了")
        if state.terminal and edges[state.name]:
            err("state-dead", where, f"终态「{state.name}」还有离开它的动作")
        if not state.terminal and not edges[state.name]:
            err("state-dead", where, f"状态「{state.name}」不是终态，却没有离开它的动作")


def _check_scenarios(project: Project, err, hint) -> None:
    cited: set[str] = set()
    for scenario_id, scenario in project.scenarios.items():
        where = scenario["where"]
        if not scenario["rules"]:
            err("scenario", where, f"{scenario_id} 没有指向规则")
        for rule_id in scenario["rules"]:
            if rule_id not in project.rules:
                err("scenario", where, f"{scenario_id} 指向不存在的 {rule_id}")
            cited.add(rule_id)
        verify = scenario["verify"] or ""
        if verify != "Agent" and not re.fullmatch(r"人工[：:].+", verify):
            err("scenario", where, f"{scenario_id} 的「验证」应为 `Agent` 或 `人工：<机器为什么验不了>`")
        for key, present in scenario["keys"].items():
            if not present:
                err("scenario", where, f"{scenario_id} 缺「{key}」")
    for rule_id, rule in project.rules.items():
        if project.scenarios and rule_id not in cited:
            hint("rule-no-scenario", rule["where"], f"{rule_id} 没有任何场景覆盖")


def _check_types(project: Project, cell: str, where: str, label: str, err) -> None:
    for kind, name in TYPE_REF.findall(cell):
        if kind == "enum" and name not in project.enums:
            err("model-type", where, f"{label} 用到未定义的枚举 {name}")
        if kind == "ref" and name not in project.model_entities:
            err("model-type", where, f"{label} 引用未定义的实体 {name}")


def _check_source(project: Project, cell: str, where: str, label: str, err) -> None:
    ids = DECISION_ID.findall(cell) + RULE_ID.findall(cell) + SCENARIO_ID.findall(cell)
    if not ids:
        err("model-source", where, f"{label} 没有出处（规则、场景或决定的 ID）；指不出的不该存在")
    for item in ids:
        if item not in project.decisions and item not in project.rules and item not in project.scenarios:
            err("model-source", where, f"{label} 的出处 {item} 不存在")


def _check_model(project: Project, err, hint) -> None:
    where = "out/docs/context/model.md"
    used_enums: set[str] = set()
    for name, entity in project.model_entities.items():
        seen: set[str] = set()
        for row in entity["fields"]:
            field_name = unquote(row.get("字段", ""))
            label = f"{name}.{field_name}"
            if field_name in seen:
                err("model", where, f"{label} 重复")
            seen.add(field_name)
            _check_types(project, row.get("类型", ""), where, label, err)
            _check_source(project, row.get("出处", ""), where, label, err)
            used_enums.update(name for kind, name in TYPE_REF.findall(row.get("类型", "")) if kind == "enum")
    for name, values in project.enums.items():
        for row in values:
            _check_source(project, row.get("出处", ""), where, f"{name}.{unquote(row.get('值', ''))}", err)
    for code, row in project.error_codes.items():
        _check_source(project, row.get("出处", ""), where, f"错误码 {code}", err)
    for entity in project.entities:
        if not entity.enum:
            if entity.states and project.model_entities:
                err("state-enum", f"{entity.where}「{entity.name}」", "有状态的实体要写「枚举」，对上 model.md 里的枚举名")
            continue
        used_enums.add(entity.enum)
        if not project.model_entities and not project.enums:
            continue
        if entity.enum not in project.enums:
            err("state-enum", f"{entity.where}「{entity.name}」", f"枚举 {entity.enum} 在 model.md 里没有")
            continue
        meanings = {row.get("含义", "") for row in project.enums[entity.enum]}
        states = {state.name for state in entity.states}
        if meanings != states:
            diff = "、".join(sorted(meanings ^ states))
            err("state-enum", f"{entity.where}「{entity.name}」", f"状态与枚举 {entity.enum} 的「含义」对不上：{diff}")
    for name in project.enums:
        if name not in used_enums:
            hint("model", where, f"枚举 {name} 没有被任何字段或状态用到")


def _check_api(project: Project, err) -> None:
    roles = _known_roles(project)
    for api in project.apis:
        where = f"{api['where']}「{api['name']}」"
        if not api["route"]:
            err("api", where, "缺「方法与路径」")
        if not api["roles"]:
            err("api", where, "缺「角色」")
        for role in api["roles"]:
            if role_base(role) not in roles:
                err("role-undefined", where, f"用到未登记的角色：{role_base(role)}")
        _check_source(project, api["source"], where, "接口", err)
        for row in api["request"] + api["response"]:
            _check_types(project, row.get("类型", ""), where, f"字段 {unquote(row.get('字段', ''))}", err)
        for row in api["errors"]:
            code = unquote(row.get("码", ""))
            if code and code not in project.error_codes:
                err("api", where, f"错误码 {code} 在 model.md 里没有")


def _check_pages(project: Project, err) -> None:
    roles = _known_roles(project)
    for listing in project.pages:
        for row in listing["rows"]:
            allowed = split_list(row.get("谁能进", ""))
            if not allowed:
                err("page", listing["file"], f"页面「{row.get('页面', '')}」没写谁能进")
            for role in allowed:
                if role_base(role) not in roles:
                    err("role-undefined", listing["file"], f"页面「{row.get('页面', '')}」用到未登记的角色：{role_base(role)}")


def _check_deploy_env(project: Project, err, hint) -> None:
    all_keys: set[str] = set()
    for file, keys in project.env_files.items():
        for key, has_attr in keys:
            all_keys.add(key)
            if not has_attr:
                err("env-attr", file, f"{key} 上方缺属性注释（# 凭据：是|否；缺失：启动失败|用默认值|功能关闭；说明）")
    where = "out/docs/context/deploy.md"
    for row in project.deploy_modules:
        template = unquote(row.get("配置模板", ""))
        if template not in EMPTY_CELLS and not (project.out / template).is_file():
            err("deploy", where, f"模块「{row.get('模块', '')}」的配置模板不存在：out/{template}")
    for row in project.deploy_deps:
        for key in split_list(row.get("配置键", "").replace("`", "")):
            if key not in all_keys:
                err("deploy", where, f"外部依赖「{row.get('依赖', '')}」的配置键 {key} 不在任何 .env.example 里")
    _check_config(project, err, hint)


def _check_config(project: Project, err, hint) -> None:
    """配置键表和 .env.example 一一对应；env 只放连接、密钥、外部地址和外部服务开关。"""
    if not project.env_entries and not project.config_rows:
        return
    where = "out/docs/context/deploy.md"
    dep_names = {row.get("依赖", "") for row in project.deploy_deps} | {row.get("模块", "") for row in project.deploy_modules}
    table: dict[tuple[str, str], dict[str, str]] = {}
    for row in project.config_rows:
        module = unquote(row.get("模块", "")).strip("/")
        key = unquote(row.get("键", ""))
        if module in EMPTY_CELLS or key in EMPTY_CELLS or (module, key) in table:
            err("config", where, f"「配置键」的模块或键为空或重复：{module} {key}")
        table[(module, key)] = row
        source = row.get("出处", "")
        if source in EMPTY_CELLS:
            err("config", where, f"配置键 {key} 没写出处")
        for ref in ID_IN_TEXT.findall(source):
            if ref.startswith("D-") and ref not in project.decisions:
                err("config", where, f"配置键 {key} 的出处 {ref} 不存在")
            if ref.startswith("R-") and ref not in project.rules:
                err("config", where, f"配置键 {key} 的出处 {ref} 不存在")
            if ref.startswith("G-") and ref not in project.defaults:
                err("config", where, f"配置键 {key} 的出处 {ref} 不存在")
        if not ID_IN_TEXT.search(source) and source not in EMPTY_CELLS and source not in dep_names:
            hint("config", where, f"配置键 {key} 的出处「{source}」不是编号、外部依赖名或模块名")
    seen: set[tuple[str, str]] = set()
    for entry in project.env_entries:
        pair = (entry["module"], entry["key"])
        if pair in seen or any(value in EMPTY_CELLS for value in pair):
            err("config", entry["file"], f"配置模块或键为空或重复：{pair[0]} {pair[1]}")
        seen.add(pair)
        if entry["name"] != ".env.example":
            err("config", entry["file"], "每个模块只有一份 .env.example；测试隔离写在 deploy.md「测试隔离」，不另建 env 文件")
        if not entry["section"]:
            err("config", entry["file"], f"{entry['key']} 不在任何段下（段标题写 # ===== 段名 =====）")
        if ID_IN_TEXT.search(entry["comments"]):
            err("config", entry["file"], f"{entry['key']} 的注释里有决定号或规则号；出处只写在 deploy.md「配置键」表")
        if entry["missing"] == "用默认值" and not re.search(r"默认\s*\S", entry["note"]):
            err("config", entry["file"], f"{entry['key']} 缺失时用默认值，说明里要写出「默认 <值>」")
        if len(entry["note"]) > 60:
            hint("config", entry["file"], f"{entry['key']} 的说明超过 60 字，env 注释只写一句")
        if ENV_LOOKS_WRONG.search(entry["key"]):
            hint("config", entry["file"], f"{entry['key']} 像是业务数据、调参或只给测试的键，这些不进 env（formats/README.md「配置」）")
        row = table.get(pair)
        if row is None:
            err("config", where, f"「配置键」表缺 {entry['module']} 的 {entry['key']}")
        elif unquote(row.get("段", "")) != entry["section"]:
            err("config", where, f"{entry['key']} 的段是「{row.get('段', '')}」，.env.example 里是「{entry['section']}」")
    for directory, spec in project.specs.items():
        for name in ("spec.md", "plan.md"):
            path = project.out / "docs" / "work" / directory / name
            if path.is_file():
                for found in sorted(set(EXTRA_ENV.findall(read(path)))):
                    err("config", project.rel(path), f"出现第二份环境文件 {found}；每个模块只有一份 .env，测试隔离照 deploy.md「测试隔离」")
    for pair in table:
        if pair not in seen:
            err("config", where, f"「配置键」表里的 {pair[0]} {pair[1]} 不在 {pair[0]}/.env.example 里")


def _check_units(project: Project, err, hint) -> None:
    where = "units.md"
    capabilities = _unique_rows(project.capabilities, "能力", "能力表", "units", where, err)
    for row in project.capabilities:
        if row.get("初版") not in {"是", "否"}:
            err("units", where, f"能力「{row.get('能力', '')}」的「初版」应为 是 或 否")
        for rule_id in RULE_ID.findall(row.get("规则", "")):
            if rule_id not in project.rules:
                err("units", where, f"能力「{row.get('能力', '')}」指向不存在的 {rule_id}")
    orders: dict[str, dict[str, str]] = {}
    covered: set[str] = set()
    for row in project.units:
        order = row.get("顺序", "")
        if not order.isdigit() or order in orders:
            err("units", where, f"单元的「顺序」应为不重复的整数：{order or '空'}")
            continue
        orders[order] = row
        for capability in split_list(row.get("能力", "")):
            if capability not in capabilities:
                err("units", where, f"单元 {order} 指向不存在的能力：{capability}")
            covered.add(capability)
    for row in project.capabilities:
        if row.get("初版") == "是" and row.get("能力") not in covered and project.units:
            err("units", where, f"初版能力「{row.get('能力')}」没有任何单元承接")
    prerequisites = {order: split_list(row.get("前置", "")) for order, row in orders.items()}
    for order, needed in prerequisites.items():
        for item in needed:
            if item not in orders:
                err("units", where, f"单元 {order} 的前置 {item} 不存在")
    _check_cycles(prerequisites, where, err)

    prefix = project.pack.get("单元前缀", "")
    listed_dirs: set[str] = set()
    listed_ids: set[str] = set()
    lines: dict[str, list[tuple[int, str]]] = {}
    for order, row in orders.items():
        directory = unquote(row.get("目录", ""))
        line = row.get("线", "").strip()
        if directory in EMPTY_CELLS:
            continue
        listed_dirs.add(directory)
        match = UNIT_DIR.fullmatch(directory)
        if not match:
            err("units", where, f"单元 {order} 的目录应为 <前缀>-NNN-slug：{directory}")
            continue
        if match.group(1) in listed_ids:
            err("units", where, f"单元号 {match.group(1)} 重复，开工时无法唯一定位")
        listed_ids.add(match.group(1))
        if prefix and not directory.startswith(prefix + "-"):
            err("units", where, f"单元 {order} 的目录前缀与 pack.md 的「单元前缀」{prefix} 不一致")
        if line in EMPTY_CELLS:
            err("units", where, f"单元 {order} 已细化却没有排进线")
        spec = project.specs.get(directory)
        if spec is None or not spec["has_spec"] or not spec["has_plan"]:
            err("units", where, f"单元 {order} 的目录 out/docs/work/{directory} 缺 spec.md 或 plan.md")
            continue
        if spec["id"] != match.group(1):
            err("spec", spec["where"], f"spec.md 的 ID 应为 {match.group(1)}，实际 {spec['id'] or '空'}")
        if len(spec["modes"]) != 1:
            err("spec", spec["where"], "「验收方式」应只留一个：`A 人工验收` 或 `B Agent 验收`")
        else:
            lines.setdefault(line, []).append((int(order), spec["modes"][0]))
        if not spec["acs"]:
            err("spec", spec["where"], "没有验收标准（格式 `- AC-01（`标签`）：…`）")
        for number, tag, text in spec["acs"]:
            if tag not in TAGS:
                err("spec", spec["where"], f"{number} 的标签应为 {'、'.join(sorted(TAGS))}")
            cited = SCENARIO_ID.findall(text)
            for scenario_id in cited:
                if scenario_id not in project.scenarios:
                    err("spec", spec["where"], f"{number} 指向不存在的 {scenario_id}")
                elif project.scenarios[scenario_id]["verify"] != "Agent":
                    err("spec", spec["where"], f"{number} 指向的 {scenario_id} 标的是人工验证，不进 AC")
            if not cited:
                hint("spec", spec["where"], f"{number} 没有指向场景")
    for directory, spec in project.specs.items():
        if directory not in listed_dirs:
            err("units", spec["where"], "这个目录没有登记在 units.md 的「单元」表里")
    for line, members in lines.items():
        modes = [mode for _, mode in sorted(members)]
        if len(lines) == 1 and len(modes) == 2:
            continue  # 两个 A 同场，A/B 混合逐个开工。并行组仍只允许线尾 A。
        if "A" in modes[:-1] or modes.count("A") > 1:
            err("units", where, f"线 {line}：方式 A 只能在线尾，一条线最多一个")


def _check_cycles(prerequisites: dict[str, list[str]], where: str, err) -> None:
    state: dict[str, int] = {}

    def visit(node: str) -> bool:
        if state.get(node) == 1:
            return True
        if state.get(node) == 2:
            return False
        state[node] = 1
        looped = any(visit(item) for item in prerequisites.get(node, []) if item in prerequisites)
        state[node] = 2
        return looped

    for node in prerequisites:
        if visit(node):
            err("units", where, f"单元的前置成环（涉及单元 {node}）")
            return


def _check_gate(project: Project, err) -> None:
    if project.header.get("状态") == "已封存":
        err("gate", "ledger.md", "已封存的项目不再出包")
    if project.header.get("AI 定范围", "") in {"", "未确认"}:
        err("gate", "ledger.md", "「AI 定范围」还没和用户确认（没有就写 无）")
    if not project.confirmed_at:
        err("gate", "confirmed.json", "用户还没说过可以（confirm 没跑过）")
    elif delta := changes(project):
        summary = "、".join(f"{action} {key}" for action, _, key, _ in delta[:6])
        err("confirmation-stale", "confirmed.json",
            f"确认后有 {len(delta)} 处变化（{summary}）。先 render，只请用户核对变化，同意后再 confirm")
    for name, present in (
        ("out/docs/context/product.md", bool(project.roles)),
        ("out/docs/context/flows.md", bool(project.flows)),
        ("out/docs/context/defaults.md", bool(project.defaults)),
        ("out/docs/context/rules-*.md", bool(project.rules)),
        ("out/docs/context/scenarios-*.md", bool(project.scenarios)),
        ("out/docs/context/model.md", bool(project.model_entities)),
        ("out/docs/context/deploy.md", bool(project.deploy_modules)),
        ("units.md", bool(project.units)),
    ):
        if not present:
            err("gate", name, "出包前必须有内容")
    if project.env_entries and not project.config_rows:
        err("gate", "out/docs/context/deploy.md", "「配置键」表出包前必须有内容")
    if project.env_entries and not project.test_isolation:
        err("gate", "out/docs/context/deploy.md", "「测试隔离」出包前必须写")
    if not project.specs:
        err("gate", "out/docs/work", "至少要有一个细化好的单元")
    for directory, spec in project.specs.items():
        unit_id = spec["id"] or directory
        facts = spec.get("facts", "")
        targets = [line for line in facts.splitlines() if line.startswith("- Promote ")]
        if not targets and facts != "- 无":
            err("promote-scope", spec["where"], "「涉及的当前事实」按单元模板写 Promote 目标，确无目标才写「- 无」")
        sources = set(re.findall(r"`context/[^`#]+\.md#([^`]+)`", "\n".join(targets)))
        for number, _, text in spec["acs"]:
            cited = SCENARIO_ID.findall(text)
            if cited and re.fullmatch(r"[`\s、,，()（）]*(?:通过)?[。.]?", SCENARIO_ID.sub("", text).strip()):
                err("scenario-result", spec["where"], f"{number} 缺核心可观察结果，不能只写场景通过")
            for key in cited:
                if key not in sources:
                    err("promote-source", spec["where"], f"{number} 验收的 {key} 没有关联 Promote 目标")
        record = project.root / "reviews" / f"dryrun-{unit_id}.md"
        if not record.is_file():
            continue
        report = read(record).splitlines()
        count = re.fullmatch(r"-\s*必须问人的问题[：:]\s*(\d+)", report[0].strip()) if report else None
        if not count or any(re.match(r"\s*-\s*必须问人的问题[：:]", line) for line in report[1:]):
            err("gate", project.rel(record), "仅第一行应为 `- 必须问人的问题：N`")
        elif count.group(1) != "0":
            err("gate", project.rel(record), f"还有 {count.group(1)} 个必须问人的问题")
    for key in ("项目名", "单元前缀", "目标路径", "校验命令"):
        value = project.pack.get(key, "")
        if not value or value.startswith("<"):
            err("gate", "pack.md", f"「{key}」没填")
    if project.pack.get("单元前缀") and not PREFIX.fullmatch(project.pack["单元前缀"]):
        err("gate", "pack.md", "「单元前缀」应为 2～6 位大写字母或数字，字母开头")
    target = project.pack.get("目标路径", "")
    if target and not target.startswith("<") and not Path(target).is_absolute():
        err("gate", "pack.md", "「目标路径」要写绝对路径")
    for placeholder, title in PLACEHOLDER_SECTIONS.items():
        value = project.pack.get(placeholder, "")
        if not value or value.startswith("<"):
            err("gate", "pack.md", f"「{title}」没填")
        elif placeholder != "PROJECT_SUMMARY" and ("\n" in value or "|" in value):
            err("gate", "pack.md", f"「{title}」要写成一段，不换行、不含 |（它会嵌进内核的一句话里）")


# ---------------------------------------------------------------------------
# 出图
# ---------------------------------------------------------------------------


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def inline_md(text: str) -> str:
    text = esc(text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    return re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<span class="lnk" title="\2">\1</span>', text)


def html_table(header: list[str], rows: list[list[str]], cls: str = "") -> str:
    head = "".join(f"<th>{inline_md(cell)}</th>" for cell in header)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<table class="{cls}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def md_to_html(text: str) -> str:
    """够预览用的 Markdown 转换：标题、表格、列表、引用、代码块、段落。"""
    lines = strip_comments(text).splitlines()
    out: list[str] = []
    paragraph: list[str] = []
    index = 0

    def flush() -> None:
        if paragraph:
            out.append("<p>" + "<br>".join(inline_md(line) for line in paragraph) + "</p>")
            paragraph.clear()

    while index < len(lines):
        line = lines[index]
        if line.startswith("```"):
            flush()
            block: list[str] = []
            index += 1
            while index < len(lines) and not lines[index].startswith("```"):
                block.append(lines[index])
                index += 1
            out.append("<pre>" + esc("\n".join(block)) + "</pre>")
        elif line.strip().startswith("|"):
            flush()
            block = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                block.append(lines[index])
                index += 1
            index -= 1
            for header, rows in tables("\n".join(block)):
                out.append(html_table(header, [[inline_md(row.get(key, "")) for key in header] for row in rows]))
        elif re.match(r"#{1,6} +", line):
            flush()
            level = len(line) - len(line.lstrip("#"))
            out.append(f"<h{min(level + 2, 6)}>{inline_md(line.lstrip('#').strip())}</h{min(level + 2, 6)}>")
        elif re.match(r"\s*([-*]|\d+\.) +", line):
            flush()
            items: list[str] = []
            while index < len(lines) and re.match(r"\s*([-*]|\d+\.) +", lines[index]):
                items.append(re.sub(r"^\s*([-*]|\d+\.) +", "", lines[index]))
                index += 1
            index -= 1
            out.append("<ul>" + "".join(f"<li>{inline_md(item)}</li>" for item in items) + "</ul>")
        elif line.startswith(">"):
            flush()
            out.append(f"<blockquote>{inline_md(line.lstrip('> ').strip())}</blockquote>")
        elif not line.strip():
            flush()
        else:
            paragraph.append(line)
        index += 1
    flush()
    return "\n".join(out)


def mermaid(code: str) -> str:
    return (
        '<figure class="diagram"><figcaption><button type="button" data-zoom="out">缩小</button>'
        '<button type="button" data-zoom="in">放大</button>'
        '<button type="button" data-zoom="reset">原始大小</button>'
        '<button type="button" data-zoom="full">全屏</button></figcaption>'
        f'<pre class="mermaid">{esc(code)}</pre></figure>'
    )


def label(text: str) -> str:
    return text.replace('"', "'").replace(":", "：").replace("\n", " ")


def node_id(*parts: str) -> str:
    return "n_" + "_".join(re.sub(r"\W", "_", part) for part in parts)


def flow_names(project: Project) -> dict[str, str]:
    return {flow["code"]: flow["name"] for flow in project.flows}


def journey_diagram(project: Project) -> str:
    """全局旅程：一步一个节点，点节点跳到对应的模块流程；角标是那个模块挂了几条红线。"""
    if not project.journey:
        return ""
    names = flow_names(project)
    red_count = {flow["code"]: sum(len(DECISION_ID.findall(row.get("红线", ""))) for row in flow["rows"]) for flow in project.flows}
    lines = ["flowchart LR"]
    steps = {row.get("步", ""): row for row in project.journey}
    for step, row in steps.items():
        module = row.get("模块", "").strip()
        text = f"{step}. {row.get('做什么', '')}"
        if row.get("角色", "").strip() not in EMPTY_CELLS:
            text = f"{row.get('角色', '')}：" + text
        if module in names:
            text += f"<br/>{names[module]}" + (f" ⚑{red_count[module]}" if red_count.get(module) else "")
        lines.append(f'    {node_id(step)}("{label(text)}")')
        if module in names:
            lines.append(f'    click {node_id(step)} "#flow-{module}" "看 {label(names[module])} 的流程"')
            if red_count.get(module):
                lines.append(f"    class {node_id(step)} red")
    for step, row in steps.items():
        for branch, target in _flow_targets(row.get("下一步", "")):
            if target in steps:
                arrow = f" -->|{label(branch)}| " if branch else " --> "
                lines.append(f"    {node_id(step)}{arrow}{node_id(target)}")
    lines.append("    classDef red stroke:#d92d20,stroke-width:2px")
    return mermaid("\n".join(lines))


def role_palette(project: Project) -> dict[str, str]:
    """角色配色：同一个角色在所有图里同色，等于用颜色代替泳道。"""
    colors = ["#2563eb", "#7c3aed", "#0891b2", "#c2410c", "#15803d", "#475569"]
    roles = list(dict.fromkeys(project.roles + sorted(BUILTIN_ROLES)))
    return {role: colors[index % len(colors)] for index, role in enumerate(roles)}


def module_flow_diagram(project: Project, flow: dict) -> str:
    """模块操作流程：一条主流程从上往下；角色用颜色分（图上方有图例），菱形是判断，胶囊是结束，双框是跳到别的模块，红框是挂了红线的步骤。"""
    names = flow_names(project)
    palette = role_palette(project)
    code = flow["code"]
    rows = {row.get("步", ""): row for row in flow["rows"]}
    lines = ["flowchart TD"]
    shapes = {"判断": ('{"', '"}'), "结束": ('(["', '"])')}
    used_roles: list[str] = []
    for step, row in rows.items():
        kind = row.get("类型", "").strip()
        role = role_base(row.get("角色", "")) or "-"
        reds = DECISION_ID.findall(row.get("红线", ""))
        text = row.get("做什么", "") + (f"<br/>⚑ {'、'.join(reds)}" if reds else "")
        left, right = shapes.get(kind, ('["', '"]')) if kind != "动作" else ('["', '"]')
        lines.append(f"    {node_id(code, step)}{left}{label(text)}{right}")
        if role not in used_roles:
            used_roles.append(role)
        lines.append(f"    class {node_id(code, step)} role{used_roles.index(role)}")
        if reds:
            lines.append(f"    class {node_id(code, step)} red")
    exits: set[str] = set()
    for step, row in rows.items():
        for branch, target in _flow_targets(row.get("下一步", "")):
            if target in rows:
                end = node_id(code, target)
            elif target in names:
                end = node_id("to", target)
                if target not in exits:
                    exits.add(target)
                    lines.append(f'    {end}[["→ {label(names[target])}"]]')
                    lines.append(f'    click {end} "#flow-{target}" "看 {label(names[target])} 的流程"')
            else:
                continue
            arrow = f" -->|{label(branch)}| " if branch else " --> "
            lines.append(f"    {node_id(code, step)}{arrow}{end}")
    for index, role in enumerate(used_roles):
        lines.append(f"    classDef role{index} stroke:{palette.get(role, '#475569')},stroke-width:1.5px")
    lines.append("    classDef red stroke:#d92d20,stroke-width:2px")
    return mermaid("\n".join(lines))


def role_legend(project: Project) -> str:
    palette = role_palette(project)
    used = [role_base(row.get("角色", "")) for flow in project.flows for row in flow["rows"]]
    items = "".join(
        f'<span class="legend"><i style="background:{palette.get(role, "#475569")}"></i>{esc(role)}</span>'
        for role in dict.fromkeys(role for role in used if role)
    )
    return f'<div class="legendbox">{items}<span class="legend"><i class="red"></i>有红线</span></div>' if items else ""


def state_diagram(entity: Entity) -> str:
    alias = {state.name: f"s{index}" for index, state in enumerate(entity.states)}
    lines = ["stateDiagram-v2"]
    for state in entity.states:
        lines.append(f'    state "{label(state.name)}" as {alias[state.name]}')
    created = False
    for action in entity.actions:
        if action.result not in alias:
            continue
        text = label(f"{action.name}（{'、'.join(action.roles)}）")
        if not action.states:
            lines.append(f"    [*] --> {alias[action.result]}: {text}")
            created = True
        for source in action.states:
            if source in alias and source != action.result:
                lines.append(f"    {alias[source]} --> {alias[action.result]}: {text}")
    for state in entity.states:
        if state.initial and not created:
            lines.append(f"    [*] --> {alias[state.name]}")
        if state.terminal:
            lines.append(f"    {alias[state.name]} --> [*]")
    return mermaid("\n".join(lines))


def matrix_rows(project: Project, entity: Entity) -> tuple[list[str], list[tuple[str, list[list[str]]]]]:
    """返回 (列名, [(角色, 每列的动作列表)])。没列出的组合就是不允许。"""
    columns = [state.name for state in entity.states] or ["任何时候"]
    used = [role_base(role) for action in entity.actions for role in action.roles]
    roles = [role for role in project.roles + sorted(BUILTIN_ROLES) if role in project.roles or role in used]
    rows: list[tuple[str, list[list[str]]]] = []
    for role in dict.fromkeys(roles):
        cells: list[list[str]] = []
        for column in columns:
            allowed: list[str] = []
            for action in entity.actions:
                if entity.states and column not in action.states:
                    continue
                for item in action.roles:
                    if role_base(item) == role:
                        qualifier = item[len(role) :].strip()
                        allowed.append(action.name + qualifier)
            cells.append(allowed)
        rows.append((role, cells))
    return columns, rows


def creation_actions(entity: Entity) -> list[str]:
    if not entity.states:
        return []
    return [f"{action.name}（{'、'.join(action.roles)}）→ {action.result}" for action in entity.actions if not action.states]


def er_diagram(project: Project) -> str:
    if not project.model_entities:
        return ""
    lines = ["erDiagram"]
    for name, entity in project.model_entities.items():
        lines.append(f"    {name}")
        for row in entity["fields"]:
            for kind, target in TYPE_REF.findall(row.get("类型", "")):
                if kind == "ref" and target in project.model_entities:
                    lines.append(f'    {name} }}o--|| {target} : "{label(unquote(row.get("字段", "")))}"')
    return mermaid("\n".join(lines))


def unit_diagram(project: Project) -> str:
    if not project.units:
        return ""
    groups: dict[str, list[dict[str, str]]] = {}
    for row in project.units:
        line = row.get("线", "").strip()
        groups.setdefault("未排线" if line in EMPTY_CELLS else line, []).append(row)
    lines = ["flowchart LR"]
    for index, (line, rows) in enumerate(groups.items()):
        lines.append(f'    subgraph g{index}["{label(line)}"]')
        for row in rows:
            directory = unquote(row.get("目录", ""))
            suffix = "" if directory in EMPTY_CELLS else " · " + directory.split("-")[0] + "-" + directory.split("-")[1]
            lines.append(f'        u{row.get("顺序", "")}["{label(row.get("顺序", "") + " " + row.get("目标", "") + suffix)}"]')
        lines.append("    end")
    orders = {row.get("顺序", "") for row in project.units}
    for row in project.units:
        for needed in split_list(row.get("前置", "")):
            if needed in orders:
                lines.append(f"    u{needed} --> u{row.get('顺序', '')}")
    return mermaid("\n".join(lines))


def render_matrix_md(project: Project) -> str:
    out = ["# 权限矩阵（生成，不手改）", "", "由 `scripts/intake.py render` 从各模块动作表生成。空格子就是不允许。", ""]
    for entity in project.entities:
        columns, rows = matrix_rows(project, entity)
        out += [f"## {entity.name}（{entity.where}）", ""]
        for item in creation_actions(entity):
            out.append(f"- 创建：{item}")
        out += ["", "| 角色 | " + " | ".join(columns) + " |", "| --- |" + " --- |" * len(columns)]
        for role, cells in rows:
            out.append(f"| {role} | " + " | ".join("、".join(cell) or "—" for cell in cells) + " |")
        out.append("")
    return "\n".join(out)


STYLE = """
:root{--bg:#fbfaf7;--fg:#1f2328;--muted:#6a7078;--line:#dcd8cf;--card:#fff;--accent:#0b6e4f;--warn:#b54708;--bad:#b42318;--deny:#f3f1ec}
@media (prefers-color-scheme:dark){:root{--bg:#16181b;--fg:#e6e3dc;--muted:#9aa0a6;--line:#33373c;--card:#1e2125;--accent:#5cc8a1;--warn:#f0a35e;--bad:#f2857b;--deny:#22262a}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.65 "Segoe UI","Microsoft YaHei",system-ui,sans-serif}
nav{position:sticky;top:0;z-index:5;background:var(--bg);border-bottom:1px solid var(--line);padding:10px 28px;display:flex;gap:18px;flex-wrap:wrap;font-size:14px}
nav a{color:var(--muted);text-decoration:none}nav a:hover{color:var(--accent)}
main{max-width:1120px;margin:0 auto;padding:24px 28px 80px}
h1{font-size:26px;margin:8px 0 4px}h2{font-size:20px;margin:44px 0 12px;padding-top:12px;border-top:1px solid var(--line)}
h2,h3{scroll-margin-top:52px}h3{font-size:16px;margin:26px 0 8px}h4,h5,h6{font-size:14px;margin:18px 0 6px}
.meta{color:var(--muted);font-size:14px}.stats{display:flex;gap:10px;flex-wrap:wrap;margin:16px 0}
.stat{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:8px 14px}.stat b{font-size:18px;margin-right:6px}
table{border-collapse:collapse;width:100%;margin:8px 0 14px;background:var(--card);font-size:14px}
th,td{border:1px solid var(--line);padding:6px 10px;text-align:left;vertical-align:top}th{background:var(--deny);font-weight:600}
td.deny{background:var(--deny);color:var(--muted);text-align:center}
code{font-family:Consolas,monospace;font-size:13px;background:var(--deny);padding:1px 5px;border-radius:4px}
pre{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px;overflow:auto;font:13px/1.5 Consolas,monospace}
pre.mermaid{text-align:center}body.no-mermaid pre.mermaid{text-align:left}
figure.diagram{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px;margin:10px 0;overflow:auto}
figure.diagram figcaption{display:flex;gap:12px;justify-content:flex-end;font-size:13px;color:var(--muted);margin-bottom:8px}
figure.diagram figcaption button{font:inherit;cursor:pointer;background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:6px;padding:2px 10px}
figure.diagram figcaption button:hover{border-color:var(--accent);color:var(--accent)}
figure.diagram svg{max-width:none;height:auto}
figure.diagram pre.mermaid{margin:0}
.note{display:none;color:var(--warn);font-size:13px}body.no-mermaid .note{display:block}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px 16px;margin:10px 0}
.card.ask{border-left:4px solid var(--warn)}.card h3{margin-top:0}
.badge{display:inline-block;font-size:12px;padding:1px 8px;border-radius:10px;border:1px solid var(--line);color:var(--muted);margin-left:6px}
.badge.human{color:var(--warn);border-color:var(--warn)}.badge.bad{color:var(--bad);border-color:var(--bad)}.badge.ok{color:var(--accent);border-color:var(--accent)}
details{background:var(--card);border:1px solid var(--line);border-radius:8px;margin:8px 0;padding:0 14px}
summary{cursor:pointer;padding:9px 0;font-weight:600}details[open]{padding-bottom:12px}
blockquote{margin:8px 0;padding:4px 12px;border-left:3px solid var(--line);color:var(--muted)}
.legendbox{display:flex;gap:16px;flex-wrap:wrap;margin:6px 0 10px}.legend{display:inline-flex;align-items:center;gap:6px;font-size:13px;color:var(--muted)}.legend i{display:inline-block;width:14px;height:3px;border-radius:2px}.legend i.red{background:#d92d20}
ul{margin:6px 0;padding-left:22px}.lnk{color:var(--accent)}.issue-错误{color:var(--bad)}.issue-提示{color:var(--warn)}
"""


def changes(project: Project) -> list[tuple[str, str, str, str]]:
    """上次 confirm 以来给人看的那层变了什么：(变化, 类, 编号, 现在的内容)。没确认过返回空。"""
    if not project.confirmed_at:
        return []
    now = project.snapshot()
    found = []
    for key, item in now.items():
        old = project.confirmed.get(key)
        if old is None:
            found.append(("新增", item["kind"], key, item["text"]))
        elif old != item:
            found.append(("改动", item["kind"], key, item["text"]))
    for key, item in project.confirmed.items():
        if key not in now:
            found.append(("删除", item.get("kind", ""), key, item.get("text", "")))
    return found


def render_html(project: Project, issues: list[Issue], now: str) -> str:
    """给人看的页面：待你定、全局旅程、红线、变化、模块流程；状态图和权限矩阵折叠在最后。规则正文、场景、台账不进页面。"""
    name = project.pack.get("项目名") or project.root.name
    if name.startswith("<"):
        name = project.root.name
    pending_rows = [(key, row) for key, row in project.decisions.items() if row.get("状态") == "待你定"]
    errors = [issue for issue in issues if issue.level == "错误"]
    reds = red_decisions(project)
    node_of: dict[str, list[str]] = {}
    for flow in project.flows:
        for row in flow["rows"]:
            for decision_id in DECISION_ID.findall(row.get("红线", "")):
                link = f'<a href="#flow-{esc(flow["code"])}">{esc(flow["code"])} 第 {esc(row.get("步", ""))} 步</a>'
                node_of.setdefault(decision_id, []).append(link)
    diff = changes(project)
    parts: list[str] = []
    add = parts.append

    add(f"<h1>{esc(name)}</h1>")
    confirmed = f"上次确认：{esc(project.confirmed_at)}" if project.confirmed_at else "还没确认过"
    add(
        f'<div class="meta">阶段：{esc(project.header.get("阶段", "?"))} · {confirmed}'
        f" · 生成于 {esc(now)} · 本页由脚本生成，只读</div>"
    )
    initial = sum(row.get("初版") == "是" for row in project.capabilities)
    stats = [
        (len(pending_rows) + len(project.pending), "条待你定"),
        (len(reds), "条红线"),
        (len(diff), "处变化"),
        (len(project.flows), "个模块流程"),
        (initial, f"项初版能力（共 {len(project.capabilities)} 项）"),
        (len(errors), "个检查错误"),
    ]
    add('<div class="stats">' + "".join(f'<div class="stat"><b>{n}</b>{esc(t)}</div>' for n, t in stats) + "</div>")
    for key, value in project.authorizations().items():
        add(f'<p><strong>{esc(key)}</strong>　{esc(value or "未确认")}</p>')

    if project.pending or pending_rows:
        add('<h2 id="ask">待你定</h2>')
        for title, body in project.pending:
            add(f'<div class="card ask"><h3>{inline_md(title)}</h3>{md_to_html(body)}</div>')
        listed = " ".join(title for title, _ in project.pending)
        for key, row in pending_rows:
            if key not in listed:
                add(f'<div class="card ask"><h3>{esc(key)} {inline_md(row.get("决定", ""))}</h3></div>')

    if errors:
        add(f'<h2 id="check">检查错误</h2><div class="meta">{len(errors)} 个，交给 AI 修；提示不在这里列。</div><ul>')
        for issue in errors[:30]:
            add(f'<li class="issue-错误">{esc(issue.where)}：{esc(issue.message)}</li>')
        add("</ul>")

    if project.journey:
        add('<h2 id="journey">全局旅程</h2>')
        add('<div class="meta">点节点跳到那个模块的流程；红框和 ⚑ 表示那个模块有要你定的红线。</div>')
        add(journey_diagram(project))
        add('<div class="note">图表库没加载到（要联网），上面显示的是图的源码。</div>')

    if reds:
        add('<h2 id="red">红线</h2>')
        add('<div class="meta">钱、权限、状态流转、不可逆操作、对用户承诺的数字。这些 AI 不能替你定；其余规则由 AI 定、评审查。</div>')
        rows = []
        for key in reds:
            row = project.decisions[key]
            where = "、".join(node_of.get(key, [])) or '<span class="issue-提示">没挂到流程上</span>'
            rows.append([f"<code>{esc(key)}</code>", esc(row.get("类别", "")), inline_md(row.get("决定", "")), esc(row.get("标签", "")), where])
        add(html_table(["ID", "类别", "定了什么", "标签", "在哪一步"], rows))

    if project.env_entries:
        add('<h2 id="config">配置</h2>')
        add('<div class="meta">每个模块一份 .env.example，你按它建 .env 填值。这里只放环境之间不同的东西：连接、密钥、外部地址、外部服务开关。'
            '业务数据、能写成常量的调参、只给测试的键都不该在这里；看到了就说。</div>')
        groups: dict[str, list[dict[str, str]]] = {}
        for entry in project.env_entries:
            groups.setdefault(entry["file"], []).append(entry)
        for file, entries in groups.items():
            add(f"<h3>{esc(file)}</h3>")
            body = [[esc(e["section"] or "-"), f"<code>{esc(e['key'])}</code>", esc(e["secret"]), esc(e["missing"]), esc(e["note"])] for e in entries]
            add(html_table(["段", "键", "凭据", "缺失时", "说明"], body))

    if project.confirmed_at:
        add('<h2 id="diff">上次确认后的变化</h2>')
        if diff:
            body = [[esc(action), esc(kind), f"<code>{esc(key)}</code>",
                     inline_md(project.confirmed.get(key, {}).get("text", "—")),
                     inline_md(text) if action != "删除" else "—"] for action, kind, key, text in diff]
            add(html_table(["变化", "类", "编号", "上次确认", "现在"], body))
        else:
            add('<div class="meta">没有变化。</div>')

    if project.flows:
        add('<h2 id="flows">模块流程</h2>')
        add('<div class="meta">颜色是角色；菱形是判断，胶囊是结束，双框是跳到别的模块；红框是挂了红线的步骤。</div>')
        add(role_legend(project))
    for flow in project.flows:
        add(f'<h3 id="flow-{esc(flow["code"])}">{esc(flow["code"])} {esc(flow["name"])}</h3>')
        add(module_flow_diagram(project, flow))

    if project.capabilities:
        add('<h2 id="caps">能力</h2>')
        steps = {}
        for flow in project.flows:
            for row in flow["rows"]:
                for name in split_list(row.get("能力", "")):
                    steps.setdefault(name, []).append(f"{flow['code']}-{row.get('步', '')}")
        add(html_table(["能力", "初版", "关联步骤"], [
            [inline_md(row.get("能力", "")), esc(row.get("初版", "")),
             esc("、".join(steps.get(row.get("能力", ""), [])) or "—")] for row in project.capabilities
        ]))

    if project.units:
        add('<h2 id="units">单元与线</h2>')
        add(unit_diagram(project))

    modules = [module for module in project.modules if any(entity.states or entity.actions for entity in module["entities"])]
    if modules:
        add('<h2 id="inner">内部逻辑（AI 层）</h2>')
        add('<div class="meta">状态图和权限矩阵从规则文件生成，给 AI 和评审用；想核对时再展开。</div>')
    for module in modules:
        block = []
        for entity in module["entities"]:
            if not (entity.states or entity.actions):
                continue
            block.append(f"<h4>{esc(entity.name)}</h4>")
            if entity.states:
                block.append(state_diagram(entity))
            columns, matrix = matrix_rows(project, entity)
            body = [
                [f"<strong>{esc(role)}</strong>"] + [esc("、".join(cell)) if cell else "—" for cell in cells]
                for role, cells in matrix
            ]
            block.append(html_table(["角色 \\ 状态"] + columns, body, "matrix").replace("<td>—</td>", '<td class="deny">—</td>'))
        add(f"<details><summary>{esc(module['title'])}（{len(module['rules'])} 条规则）</summary>{''.join(block)}</details>")

    anchors = [
        ("ask", "待你定"), ("check", "错误"), ("journey", "全局旅程"), ("red", "红线"), ("diff", "变化"),
        ("flows", "模块流程"), ("caps", "能力"), ("units", "单元与线"), ("inner", "内部逻辑"),
    ]
    body = "\n".join(part for part in parts if part)
    nav = "".join(f'<a href="#{key}">{text}</a>' for key, text in anchors if f'id="{key}"' in body)
    sources = ",".join(f'"{url}"' for url in MERMAID_SOURCES)
    script = (
        "const sources=[" + sources + "];"
        "function load(i){if(i>=sources.length){document.body.classList.add('no-mermaid');return;}"
        "const s=document.createElement('script');s.src=sources[i];"
        's.onload=()=>{const dark=matchMedia(\'(prefers-color-scheme:dark)\').matches;'
        'mermaid.initialize({startOnLoad:false,theme:dark?\'dark\':\'neutral\',securityLevel:\'antiscript\'});'
        'mermaid.run({querySelector:\'pre.mermaid\'}).then(()=>window.fitDiagrams&&window.fitDiagrams());};'
        "s.onerror=()=>load(i+1);document.head.appendChild(s);}load(0);"
        "function applyZoom(fig){const svg=fig.querySelector('svg');if(!svg)return;"
        "if(!svg.dataset.w){const vb=svg.viewBox?.baseVal;"
        "svg.dataset.w=vb&&vb.width?vb.width:(parseFloat(svg.getAttribute('width'))||600);"
        "svg.dataset.h=vb&&vb.height?vb.height:(parseFloat(svg.getAttribute('height'))||400);}"
        "const bw=Number(svg.dataset.w),bh=Number(svg.dataset.h),scale=Number(fig.dataset.scale)||1;"
        "svg.removeAttribute('style');svg.removeAttribute('width');svg.removeAttribute('height');"
        "svg.style.display='block';svg.style.maxWidth='none';"
        "svg.style.width=(bw*scale)+'px';svg.style.height=(bh*scale)+'px';}"
        "window.fitDiagrams=()=>{document.querySelectorAll('figure.diagram').forEach((fig)=>{"
        "if(!fig.querySelector('svg'))return;fig.dataset.scale=1;applyZoom(fig);});};"
        "document.addEventListener('click',(ev)=>{const b=ev.target.closest?.('[data-zoom]');if(!b)return;"
        "const fig=b.closest('figure.diagram');if(!fig)return;"
        "const mode=b.dataset.zoom,scale=Number(fig.dataset.scale)||1;"
        "if(mode==='in')fig.dataset.scale=Math.min(6,scale+0.5);"
        "else if(mode==='out')fig.dataset.scale=Math.max(0.2,scale-0.5);"
        "else if(mode==='reset')fig.dataset.scale=1;"
        "else if(mode==='full'){fig.requestFullscreen?.();}"
        "applyZoom(fig);});"
    )
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        f"<title>{esc(name)} · 立项</title><style>{STYLE}</style></head>"
        f"<body><nav>{nav}</nav><main>{body}</main><script>{script}</script></body></html>\n"
    )


# ---------------------------------------------------------------------------
# 出包
# ---------------------------------------------------------------------------


def fill_table(text: str, heading: str, rows: list[str]) -> str:
    """把 `## heading…` 小节里第一张表的数据行换成 rows；找不到表就报错。"""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith("## " + heading)), None)
    if start is None:
        raise ValueError(f"模板 backlog.md 里没有「{heading}」小节")
    index = start + 1
    while index < len(lines) and not lines[index].startswith("## "):
        if lines[index].strip().startswith("|") and index + 1 < len(lines) and re.match(r"\|\s*:?-{3,}", lines[index + 1]):
            end = index + 2
            while end < len(lines) and lines[end].strip().startswith("|"):
                end += 1
            lines[index + 2 : end] = rows
            return "\n".join(lines) + "\n"
        index += 1
    raise ValueError(f"模板 backlog.md 的「{heading}」小节里没有表")


def unit_ref(project: Project, order: str) -> str:
    row = next((row for row in project.units if row.get("顺序") == order), {})
    directory = unquote(row.get("目录", ""))
    match = UNIT_DIR.fullmatch(directory)
    return f"`{match.group(1)}`" if match else f"顺序 {order}"


def backlog_rows(project: Project) -> dict[str, list[str]]:
    capability = []
    for row in project.capabilities:
        scope = "初版" if row.get("初版") == "是" else "初版之后"
        rules = row.get("规则", "").strip()
        capability.append(f"| {row.get('能力', '')} | `无` | {scope}" + (f"；规则 {rules}" if rules not in EMPTY_CELLS else "") + " |")
    current, queued = [], []
    for row in sorted(project.units, key=lambda item: int(item.get("顺序", "0") or 0)):
        needs = "、".join(unit_ref(project, item) for item in split_list(row.get("前置", ""))) or "无"
        directory = unquote(row.get("目录", ""))
        match = UNIT_DIR.fullmatch(directory)
        if match:
            title = project.specs[directory]["title"]
            current.append(f"| `{match.group(1)}` | [{title}](work/{directory}/spec.md) | `draft` | {needs} | 批准后开工 |")
        else:
            queued.append(f"| {row.get('顺序', '')} | {row.get('目标', '')} | {needs} | {row.get('类型', '')} |")
    human = []
    for key, item in project.scenarios.items():
        if item["verify"] != "Agent":
            file = Path(item["where"]).name
            reason = re.sub(r"^人工[：:]", "", item["verify"] or "")
            human.append(f"| 初版完成前 | {key} {item['title']}：{reason}（不阻塞归档） | [{file}](context/{file}) |")
    for row in project.checkpoints:
        if row.get("时点"):
            human.append(f"| {row['时点']} | {row.get('看什么', '')}（不阻塞归档） | - |")
    return {"上线所需能力": capability, "当前工作": current, "待开单元": queued, "待人工验收": human}


def kickoff_text(project: Project, today: str) -> str:
    """开工提示词：只写项目内核不知道的事（哪几个单元、哪条线、还剩哪些没细化），规则不在这里重复。"""
    name = project.pack["项目名"]
    target = Path(project.pack["目标路径"]).as_posix()
    initial = {row.get("能力") for row in project.capabilities if row.get("初版") == "是"}
    lines: dict[str, list[str]] = {}
    later_orders: list[str] = []
    later: list[str] = []
    for row in sorted(project.units, key=lambda item: int(item.get("顺序", "0") or 0)):
        match = UNIT_DIR.fullmatch(unquote(row.get("目录", "")))
        if match:
            lines.setdefault(row.get("线", "").strip(), []).append(match.group(1))
            continue
        capabilities = split_list(row.get("能力", ""))
        suffix = "，初版之后" if capabilities and not any(item in initial for item in capabilities) else ""
        later_orders.append(row.get("顺序", ""))
        later.append(f"顺序 {row.get('顺序', '')}（{row.get('目标', '')}{suffix}）")
    ids = [unit for members in lines.values() for unit in members]
    listed = "、".join(ids)
    modes = {spec["id"]: spec["modes"][0] for spec in project.specs.values() if spec["modes"]}
    steps = ["1. 做初始提交。我授权这次本地提交，不推送。"]
    if len(lines) > 1:
        layout = "；".join(f"{line} {'、'.join(members)}" for line, members in lines.items())
        notice = "发送后仅授权初始提交和并行准备检查，整组批准和开组另行确认。"
        steps.append(
            f"2. 这批单元分 {len(lines)} 条线：{layout}。按 docs/howto/parallel.md 核对协议单元、集成单元、"
            "写入范围、依赖和测试槽位，列出缺口。保留 draft，等整组批准和开组指令。"
        )
    else:
        notice = f"发送它就等于批准 {listed} 的 spec，并授权本地提交。"
        sequence = [modes[unit] for unit in ids]
        separate = len(ids) == 2 and sequence[0] != sequence[1]
        relay = len(ids) > 1 and not separate
        probe = "按 docs/howto/relay.md 做一次环境确认，在各 spec 记接力探针。" if relay else ""
        steps += [
            f"2. 我批准 {listed} 的 spec.md，授权这些单元的本地提交。{probe}"
            "按 docs/howto/open-unit.md 记批准原话和当天日期，spec 和 plan 改为 approved。"
            "文档校验加 --sync-backlog，检查通过后先提交批准文档，提交信息带单元号。",
            f"3. 文档校验加 --kickoff {' '.join(ids) if relay else ids[0]}，通过后按输出在本会话开始执行。"
        ]
        if separate:
            steps.append(f"4. 两个单元逐个开工。前一个归档后用 --kickoff {ids[1]} 生成下一会话的提示词。")
        elif sequence == ["A", "A"]:
            steps.append("4. 按同场验收串行交接，第一个交接后继续第二个，第二个交接后等用户验收。每个单元独立确认和归档。")
        elif relay:
            steps.append("4. 按接力指南自动接力，在每次交接前核对下游。")
        if "A" in sequence and sequence != ["A", "A"]:
            steps.append("方式 A 交接后等待人工验收，用户确认对应单元后才能归档。")

    out = [
        f"# {name} 开工提示词",
        "",
        f"出包时生成（{today}），目标目录 `{target}`。在目标目录打开会话后，把代码块里的内容整段发送。"
        "提示词只写项目内核不知道的事；规则以项目的 `AGENTS.md` 为准，不在这里重复。",
        "",
        "## 1. 开工",
        "",
        notice,
        "",
        "```text",
        f"这个项目由立项工具出包（{today}）。产品流程、通用默认、业务规则、场景、页面、模型、接口和部署契约在 docs/context/，"
        "记录规划和验收约束。按 docs/howto/archive.md 对账，逐项把已交付行为转为正式规格引用，保留未交付部分。Backlog 已填好，"
        "首批单元的 spec.md、plan.md 已写好，状态是 draft。",
        "",
        *steps,
        "```",
    ]
    if later:
        orders = "、".join(later_orders)
        out += [
            "",
            "## 2. 细化后面的单元",
            "",
            f"首批单元全部归档后再用。还没细化的：{'、'.join(later)}。只想细化其中几个时，改第一句里的顺序号。",
            "",
            "```text",
            f"Backlog「待开单元」里的顺序 {orders} 还没有 spec。现在把它们细化成工作单元，只写文档，不写代码，不开工：",
            "",
            "1. 先按 docs/howto/open-unit.md 查这些能力涉及的现行规格、活动变更和待同步修正，再看相关产品流程、规则和剩余规划。"
            "已有行为只链接正式规格，不恢复被取代的决定。只补仍缺的目标规则、实体状态和动作（含查看），通用情况照 docs/context/defaults.md。"
            "一般类的你定，写 AI 定；碰到钱、权限、状态、不可逆、承诺这五类红线，停下列给我，每条带选项和你的倾向。",
            "2. 再单元：每个单元在 docs/work/ 建目录，按 docs/work/_template/ 写 spec.md 和 plan.md，编号取现有最大号加一。我确认创建这些单元。"
            "在「涉及的当前事实」按模板列 Promote 目标及本次承接的规则、场景等来源。",
            "3. 每条验收标准写核心可观察结果，用场景号引用具体数据和步骤，复用仍有效的场景，新增的写进 docs/context/scenarios-<模块>.md。权限和越权的失败路径逐条写。"
            "初版默认 B Agent 验收，沿用已明确的人工验收要求。样式偏好不进验收标准。仅新增或变更的目标契约补进 docs/context/api-<模块>.md。要新增表字段、枚举值或错误码的，写进对应的验收标准。",
            "4. 跨单元依赖有疑问、红线边界或实现路径未验证时，让独立的子 Agent 只预演相关部分。"
            "复用已有证据，只问我未决定的红线问题，其余在授权内解决。",
            "5. 解决未决问题后，把单元登记到 Backlog，够条件的按 docs/howto/relay.md 排成接力线。"
            "然后按 docs/howto/open-unit.md 第 3～6 步：摆给我审，我批准后记批准，给我开工提示词。",
            "```",
        ]
    out += [
        "",
        f"## {'3' if later else '2'}. 回顾",
        "",
        "初版完成后，回到工作流仓库的 `intake/` 打开会话，发送：",
        "",
        "```text",
        f"回顾 {project.root.name}",
        "```",
        "",
    ]
    return "\n".join(out)


def git(args: list[str], cwd: Path) -> str:
    try:
        result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    except OSError:
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def template_version(template: Path) -> str:
    commit = git(["rev-parse", "--short", "HEAD"], template)
    if not commit:
        return "未知（模板不在 git 仓库里）"
    dirty = git(["status", "--short", "--", "."], template)
    return commit + ("（模板有未提交改动）" if dirty else "")


def pack(project: Project, template: Path, today: str) -> int:
    issues = run_checks(project, gate=True)
    errors = [issue for issue in issues if issue.level == "错误"]
    if errors:
        for issue in errors:
            print(issue)
        print(f"出包中止：{len(errors)} 个错误")
        return 1
    target = Path(project.pack["目标路径"])
    workflow_root = INTAKE_ROOT.parent.resolve()
    if target.resolve() == workflow_root or workflow_root in target.resolve().parents:
        print(f"出包中止：目标路径不能在工作流仓库里：{target}")
        return 1
    if target.exists() and any(child.name != ".git" for child in target.iterdir()):
        print(f"出包中止：目标路径已有内容：{target}")
        return 1
    if not (template / "AGENTS.md").is_file():
        print(f"出包中止：找不到模板：{template}")
        return 1

    shutil.copytree(template, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(project.out, target, dirs_exist_ok=True)

    values = {
        "PROJECT_NAME": project.pack["项目名"],
        "WORK_ID_PREFIX": project.pack["单元前缀"],
        "DOC_VALIDATION_COMMAND": project.pack["校验命令"],
        **{key: project.pack[key] for key in PLACEHOLDER_SECTIONS},
    }
    scope = project.header.get("AI 定范围", "")
    if scope and scope != "无":
        base = values["STANDING_AUTHORIZATION"].rstrip("。；; ")
        values["STANDING_AUTHORIZATION"] = (
            ("" if base == "无" else base + "。")
            + f"立项时用户确认的「AI 定」范围：{scope}；spec 里标 `AI 定` 的条目在此范围内，视同已批准。"
        )
    for path in target.rglob("*.md"):
        text = read(path)
        replaced = text
        for key, value in values.items():
            replaced = replaced.replace(f"<{key}>", value)
        if replaced != text:
            path.write_text(replaced, encoding="utf-8", newline="\n")

    backlog = target / "docs" / "backlog.md"
    text = read(backlog)
    for heading, rows in backlog_rows(project).items():
        text = fill_table(text, heading, rows)
    backlog.write_text(text, encoding="utf-8", newline="\n")

    conf = target / "scripts" / "workflow.conf"
    extra = [f"\n# 立项出包 {today}"]
    if len(project.specs) > 3:
        extra.append(f"# 首批 {len(project.specs)} 个单元同时 active（默认上限 3）；这批归档后删掉下一行。")
        extra.append(f"active-units-max {len(project.specs)}")
    extra.append(f"cross-unit-ac-since {today}")
    conf.write_text(read(conf).rstrip("\n") + "\n" + "\n".join(extra) + "\n", encoding="utf-8", newline="\n")

    commit = git(["rev-parse", "HEAD"], template)
    if commit:
        (target / "scripts" / "template-version").write_text(commit + "\n", encoding="utf-8", newline="\n")

    ignore = target / ".gitignore"
    if not ignore.exists():
        ignore.write_text("# 执行器把工作树建在项目内时\n.claude/worktrees/\n", encoding="utf-8", newline="\n")
    if not (target / ".git").exists():
        git(["init", "-q"], target)
    git(["config", "core.hooksPath", "scripts/hooks"], target)

    result = subprocess.run(
        [sys.executable, "scripts/validate_docs.py"], cwd=target, capture_output=True, text=True, encoding="utf-8", check=False
    )
    print(result.stdout.strip())
    if result.returncode != 0:
        print(f"出包未完成：目标目录没过模板校验器，台账未封存。修好 out/ 后删掉 {target} 重新出包。")
        return 1

    (project.root / "kickoff.md").write_text(kickoff_text(project, today), encoding="utf-8", newline="\n")

    ledger = project.root / "ledger.md"
    record = f"{today}，模板 {template_version(template)}，目标 {target.as_posix()}"
    text = read(ledger)
    text = re.sub(r"^- 状态：.*$", "- 状态：`已封存`", text, count=1, flags=re.MULTILINE)
    text = re.sub(r"^- 出包：.*$", lambda _: f"- 出包：{record}", text, count=1, flags=re.MULTILINE)
    text = re.sub(r"^- 下一步：.*$", "- 下一步：无（已封存，只读；回顾见 stages/retro.md）", text, count=1, flags=re.MULTILINE)
    ledger.write_text(text, encoding="utf-8", newline="\n")
    write_views(Project(project.root))
    print(f"已出包到 {target}，台账已封存。")
    print(f"开工提示词在 {project.root / 'kickoff.md'}：在目标目录打开会话后发送其中第 1 段。")
    return 0


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------


def write_views(project: Project) -> list[Issue]:
    issues = run_checks(project)
    now = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    (project.root / "view.html").write_text(render_html(project, issues, now), encoding="utf-8", newline="\n")
    (project.root / "matrix.md").write_text(render_matrix_md(project), encoding="utf-8", newline="\n")
    return issues


def confirm(project: Project, now: str) -> int:
    """用户看过流程图和红线说可以：记快照。之后 view.html 的「变化」一节只列这之后改的。"""
    errors = [issue for issue in run_checks(project) if issue.level == "错误"]
    if errors:
        for issue in errors:
            print(issue)
        print(f"没记快照：还有 {len(errors)} 个检查错误，先修好再请用户确认")
        return 1
    data = {"at": now, "items": project.snapshot()}
    (project.root / "confirmed.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    project.confirmed_at, project.confirmed = now, data["items"]
    write_views(project)
    print(f"已记快照（{now}，{len(data['items'])} 项），view.html 已重新生成")
    return 0


def report(issues: list[Issue]) -> int:
    for issue in issues:
        print(issue)
    errors = sum(issue.level == "错误" for issue in issues)
    print(f"检查完成：{errors} 个错误，{len(issues) - errors} 个提示")
    return 1 if errors else 0


def new_project(projects: Path, name: str) -> int:
    if not name or name.startswith(("_", ".")) or re.search(r"[\\/:*?\"<>|\s]", name):
        print("项目名不能为空、不能以 _ 或 . 开头、不能含路径字符或空白")
        return 1
    target = projects / name
    if target.exists():
        print(f"已存在：{target}")
        return 1
    shutil.copytree(projects / "_template", target)
    for path in target.rglob("*.md"):
        text = read(path)
        if "<项目名>" in text:
            path.write_text(text.replace("<项目名>", name), encoding="utf-8", newline="\n")
    print(f"已创建 {target}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="立项工具脚本")
    parser.add_argument("--projects-dir", type=Path, default=INTAKE_ROOT / "projects", help="项目文件夹所在目录")
    parser.add_argument("--template-dir", type=Path, default=INTAKE_ROOT.parent / "template", help="工作流模板目录")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("new", "check", "render", "confirm", "pack"):
        sub = commands.add_parser(name)
        sub.add_argument("project", help="项目名（projects/ 下的文件夹名）")
        if name == "check":
            sub.add_argument("--gate", action="store_true", help="加上出包前的门")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    if args.command == "new":
        return new_project(args.projects_dir, args.project)
    root = args.projects_dir / args.project
    if not root.is_dir():
        print(f"没有这个项目：{root}")
        return 1
    project = Project(root)
    if args.command == "check":
        return report(run_checks(project, gate=args.gate))
    if args.command == "render":
        if project.header.get("状态") == "已封存":
            print("已封存的项目不重新出图")
            return 1
        issues = write_views(project)
        print(f"已生成 {root / 'view.html'} 和 {root / 'matrix.md'}")
        return report(issues)
    if args.command == "confirm":
        if project.header.get("状态") == "已封存":
            print("已封存的项目不再确认")
            return 1
        return confirm(project, _dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
    return pack(project, args.template_dir, _dt.date.today().isoformat())


if __name__ == "__main__":
    raise SystemExit(main())
