#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""立项工具脚本。

只做机械的事，不做业务判断：

- new    从 `projects/_template/` 建一个项目文件夹。
- check  引用完整性、状态机、模型与单元的一致性；`--gate` 加上出包前的门。
- render 从项目文件生成 `view.html`（图、矩阵、文档预览）和 `matrix.md`（给评审读）。
- pack   拷贝 `../template/`、叠加 `out/`、替换占位符、填 Backlog，跑模板校验器，通过后写开工提示词 `kickoff.md` 并封存台账。

文件格式见 `formats/README.md`。

用法：
    python scripts/intake.py new <项目名>
    python scripts/intake.py check <项目名> [--gate]
    python scripts/intake.py render <项目名>
    python scripts/intake.py pack <项目名>

退出码 0 表示没有错误，1 表示有错误（提示不算）。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import html
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

INTAKE_ROOT = Path(__file__).resolve().parents[1]

DECISION_ID = re.compile(r"\bD-\d{3}\b")
RULE_ID = re.compile(r"\bR-[A-Z][A-Z0-9]{1,5}-\d{2}\b")
SCENARIO_ID = re.compile(r"\bS-[A-Z][A-Z0-9]{1,5}-\d{2}\b")
UNIT_DIR = re.compile(r"^([A-Z][A-Z0-9]{1,5}-\d{3})-[a-z0-9]+(?:-[a-z0-9]+)*$")
PREFIX = re.compile(r"^[A-Z][A-Z0-9]{1,5}$")
# 与模板校验器 validate_docs.py 的 env-attr 规则一致
ENV_KEY = re.compile(r"^\s*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=")
ENV_ATTR = re.compile(r"^\s*#\s*凭据：(?:是|否)；缺失：(?:启动失败|用默认值|功能关闭)")
TYPE_REF = re.compile(r"\b(enum|ref):([A-Za-z_][A-Za-z0-9_]*)")

TAGS = {"用户要求", "建议采纳", "AI 定"}
DECISION_STATUSES = {"已定", "待你定", "已撤回"}
LEDGER_STATUSES = {"进行中", "已封存"}
STAGES = {"1 规则", "2 共享模型", "3 单元与线", "4 出包"}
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
        self.flow: list[dict[str, str]] = []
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
        self.capabilities: list[dict[str, str]] = []
        self.units: list[dict[str, str]] = []
        self.checkpoints: list[dict[str, str]] = []
        self.specs: dict[str, dict] = {}
        self.pack: dict[str, str] = {}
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
        self.flow = first_rows(section(text, 2, "主流程"))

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
            self.rules[rule_id] = {
                "text": row.get("规则", ""),
                "decisions": DECISION_ID.findall(row.get("决定", "")),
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

    def _load_env(self) -> None:
        if not self.out.is_dir():
            return
        for path in sorted(self.out.rglob("*")):
            if not (path.is_file() and path.name.startswith(".env") and path.name.endswith(".example")):
                continue
            keys: list[tuple[str, bool]] = []
            comments: list[str] = []
            for line in read(path).splitlines():
                if line.lstrip().startswith("#"):
                    comments.append(line)
                    continue
                match = ENV_KEY.match(line)
                if match:
                    keys.append((match.group(1), any(ENV_ATTR.match(comment) for comment in comments)))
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
                info["modes"] = re.findall(r"`([AB]) (?:人工验收|Agent 验收)`", section(text, 2, "验收方式"))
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
    _check_rules(project, err, hint)
    _check_scenarios(project, err, hint)
    _check_model(project, err, hint)
    _check_api(project, err)
    _check_pages(project, err)
    _check_deploy_env(project, err)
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
        pending += status == "待你定"
    if pending or project.pending:
        message = f"还有待你定的决定：表里 {pending} 条，「待你定」小节 {len(project.pending)} 条"
        (err if gate else hint)("ledger-pending", "ledger.md", message)
    opened = [row.get("ID", "?") for row in project.findings if row.get("状态", "").strip() != "关"]
    if opened:
        (err if gate else hint)("finding-open", "ledger.md", f"评审发现未关闭：{'、'.join(opened)}")


def _check_rules(project: Project, err, hint) -> None:
    roles = _known_roles(project)
    for row in project.flow:
        role = role_base(row.get("角色", ""))
        if role and role not in roles:
            err("role-undefined", "out/docs/context/product.md", f"主流程用到未登记的角色：{role}")
    for rule_id, rule in project.rules.items():
        if not rule["decisions"]:
            err("rule-decision", rule["where"], f"{rule_id} 没有指向台账里的决定")
        for decision_id in rule["decisions"]:
            decision = project.decisions.get(decision_id)
            if decision is None:
                err("rule-decision", rule["where"], f"{rule_id} 指向不存在的 {decision_id}")
            elif decision.get("状态") != "已定":
                err("rule-decision", rule["where"], f"{rule_id} 指向的 {decision_id} 状态是「{decision.get('状态')}」")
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


def _check_deploy_env(project: Project, err) -> None:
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


def _check_units(project: Project, err, hint) -> None:
    where = "units.md"
    capabilities = {row.get("能力", "") for row in project.capabilities}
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
    for name, present in (
        ("out/docs/context/product.md", bool(project.roles)),
        ("out/docs/context/rules-*.md", bool(project.rules)),
        ("out/docs/context/scenarios-*.md", bool(project.scenarios)),
        ("out/docs/context/model.md", bool(project.model_entities)),
        ("out/docs/context/deploy.md", bool(project.deploy_modules)),
        ("units.md", bool(project.units)),
    ):
        if not present:
            err("gate", name, "出包前必须有内容")
    if not project.specs:
        err("gate", "out/docs/work", "至少要有一个细化好的单元")
    for directory, spec in project.specs.items():
        unit_id = spec["id"] or directory
        record = project.root / "reviews" / f"dryrun-{unit_id}.md"
        if not record.is_file():
            err("gate", spec["where"], f"缺实现者预演记录 reviews/dryrun-{unit_id}.md")
            continue
        count = re.search(r"必须问人的问题[：:]\s*(\d+)", read(record))
        if not count:
            err("gate", project.rel(record), "第一行应为 `- 必须问人的问题：N`")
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
    return f'<pre class="mermaid">{esc(code)}</pre>'


def label(text: str) -> str:
    return text.replace('"', "'").replace(":", "：").replace("\n", " ")


def flow_diagram(project: Project) -> str:
    if not project.flow:
        return ""
    lines = ["flowchart TD"]
    steps = {row.get("步", ""): row for row in project.flow}
    for step, row in steps.items():
        lines.append(f'    n{step}["{label(step + " " + row.get("角色", "") + "：" + row.get("动作", ""))}"]')
    for step, row in steps.items():
        for target in split_list(row.get("下一步", "")):
            if target in steps:
                lines.append(f"    n{step} --> n{target}")
    return mermaid("\n".join(lines))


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
.note{display:none;color:var(--warn);font-size:13px}body.no-mermaid .note{display:block}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px 16px;margin:10px 0}
.card.ask{border-left:4px solid var(--warn)}.card h3{margin-top:0}
.badge{display:inline-block;font-size:12px;padding:1px 8px;border-radius:10px;border:1px solid var(--line);color:var(--muted);margin-left:6px}
.badge.human{color:var(--warn);border-color:var(--warn)}.badge.bad{color:var(--bad);border-color:var(--bad)}.badge.ok{color:var(--accent);border-color:var(--accent)}
details{background:var(--card);border:1px solid var(--line);border-radius:8px;margin:8px 0;padding:0 14px}
summary{cursor:pointer;padding:9px 0;font-weight:600}details[open]{padding-bottom:12px}
blockquote{margin:8px 0;padding:4px 12px;border-left:3px solid var(--line);color:var(--muted)}
ul{margin:6px 0;padding-left:22px}.lnk{color:var(--accent)}.issue-错误{color:var(--bad)}.issue-提示{color:var(--warn)}
"""


def render_html(project: Project, issues: list[Issue], now: str) -> str:
    name = project.pack.get("项目名") or project.root.name
    if name.startswith("<"):
        name = project.root.name
    pending_rows = [(key, row) for key, row in project.decisions.items() if row.get("状态") == "待你定"]
    human = [key for key, item in project.scenarios.items() if item["verify"] != "Agent"]
    errors = [issue for issue in issues if issue.level == "错误"]
    parts: list[str] = []
    add = parts.append

    add(f"<h1>{esc(name)}</h1>")
    add(
        f'<div class="meta">立项状态：{esc(project.header.get("状态", "?"))} · 阶段：{esc(project.header.get("阶段", "?"))}'
        f' · 生成于 {esc(now)} · 本页由脚本生成，只读</div>'
    )
    stats = [
        (len(project.decisions), "条决定"),
        (len(pending_rows) + len(project.pending), "条待你定"),
        (len(project.rules), "条规则"),
        (len(project.scenarios), f"个场景（{len(human)} 个要人工验）"),
        (len(project.units), "个单元"),
        (len(errors), "个检查错误"),
    ]
    add('<div class="stats">' + "".join(f'<div class="stat"><b>{n}</b>{esc(t)}</div>' for n, t in stats) + "</div>")

    if project.pending or pending_rows:
        add('<h2 id="ask">待你定</h2>')
        for title, body in project.pending:
            add(f'<div class="card ask"><h3>{inline_md(title)}</h3>{md_to_html(body)}</div>')
        listed = " ".join(title for title, _ in project.pending)
        for key, row in pending_rows:
            if key not in listed:
                add(f'<div class="card ask"><h3>{esc(key)} {inline_md(row.get("决定", ""))}</h3></div>')

    if issues:
        add('<h2 id="check">检查结果</h2><ul>')
        for issue in issues:
            add(f'<li class="issue-{issue.level}">[{issue.level}] {esc(issue.where)}：{esc(issue.message)}</li>')
        add("</ul>")

    if project.roles or project.flow:
        add('<h2 id="flow">角色与主流程</h2>')
        if project.role_rows:
            header = list(project.role_rows[0].keys())
            add(html_table(header, [[inline_md(row.get(key, "")) for key in header] for row in project.role_rows]))
        add(flow_diagram(project))
        add('<div class="note">图表库没加载到（要联网），上面显示的是图的源码。</div>')

    if project.modules:
        add('<h2 id="rules">规则、状态与权限</h2>')
    for module in project.modules:
        add(f"<h3>{esc(module['title'])} <span class=\"badge\">{esc(module['file'])}</span></h3>")
        rows = [[f"<code>{esc(key)}</code>", inline_md(project.rules[key]["text"]), esc("、".join(project.rules[key]["decisions"]))] for key in module["rules"]]
        add(html_table(["ID", "规则", "决定"], rows))
        for entity in module["entities"]:
            add(f"<h4>{esc(entity.name)}</h4>")
            if entity.states:
                add(state_diagram(entity))
            for item in creation_actions(entity):
                add(f'<div class="meta">创建：{esc(item)}</div>')
            columns, matrix = matrix_rows(project, entity)
            body = [
                [f"<strong>{esc(role)}</strong>"] + [esc("、".join(cell)) if cell else "—" for cell in cells]
                for role, cells in matrix
            ]
            table = html_table(["角色 \\ 状态"] + columns, body, "matrix")
            add(table.replace("<td>—</td>", '<td class="deny">—</td>'))
            add('<div class="meta">空格子（—）就是不允许。看一眼有没有"本该能做却是空的"。</div>')

    if project.scenarios:
        add('<h2 id="scenarios">场景</h2>')
    for listing in project.scenario_files:
        add(f"<h3>{esc(listing['title'])}</h3>")
        for key in listing["ids"]:
            item = project.scenarios[key]
            badge = '<span class="badge ok">Agent 验</span>' if item["verify"] == "Agent" else '<span class="badge human">人工验</span>'
            add(f"<details><summary><code>{esc(key)}</code> {esc(item['title'])}{badge}</summary>{md_to_html(item['body'])}</details>")

    if project.pages:
        add('<h2 id="pages">页面</h2>')
    for listing in project.pages:
        add(f"<h3>{esc(listing['title'])}</h3>")
        if listing["rows"]:
            header = list(listing["rows"][0].keys())
            add(html_table(header, [[inline_md(row.get(col, "")) for col in header] for row in listing["rows"]]))

    if project.model_entities:
        add('<h2 id="model">共享模型</h2>')
        add(er_diagram(project))
        for key, entity in project.model_entities.items():
            add(f"<h4><code>{esc(key)}</code> {esc(entity['label'])}</h4>")
            if entity["fields"]:
                header = list(entity["fields"][0].keys())
                add(html_table(header, [[inline_md(row.get(col, "")) for col in header] for row in entity["fields"]]))
        for key, values in project.enums.items():
            add(f"<h4>枚举 <code>{esc(key)}</code></h4>")
            if values:
                header = list(values[0].keys())
                add(html_table(header, [[inline_md(row.get(col, "")) for col in header] for row in values]))

    if project.units or project.capabilities:
        add('<h2 id="units">能力、单元与线</h2>')
        add(unit_diagram(project))
        for title, rows in (("能力", project.capabilities), ("单元", project.units), ("人工查看点", project.checkpoints)):
            if rows:
                header = list(rows[0].keys())
                add(f"<h4>{title}</h4>")
                add(html_table(header, [[inline_md(row.get(col, "")) for col in header] for row in rows]))

    documents = sorted(path for path in project.out.rglob("*") if path.is_file()) if project.out.is_dir() else []
    if documents:
        add('<h2 id="docs">产出文档预览</h2>')
        for path in documents:
            try:
                text = read(path)
            except UnicodeDecodeError:
                continue
            body = md_to_html(text) if path.suffix == ".md" else f"<pre>{esc(text)}</pre>"
            add(f"<details><summary>{esc(path.relative_to(project.out).as_posix())}</summary>{body}</details>")

    if project.decisions:
        add('<h2 id="ledger">决定台账</h2>')
        header = list(next(iter(project.decisions.values())).keys())
        add(html_table(header, [[inline_md(row.get(col, "")) for col in header] for row in project.decisions.values()]))

    anchors = [("ask", "待你定"), ("check", "检查"), ("flow", "主流程"), ("rules", "规则与权限"), ("scenarios", "场景"), ("pages", "页面"), ("model", "共享模型"), ("units", "单元与线"), ("docs", "文档"), ("ledger", "台账")]
    body = "\n".join(part for part in parts if part)
    nav = "".join(f'<a href="#{key}">{text}</a>' for key, text in anchors if f'id="{key}"' in body)
    sources = ",".join(f'"{url}"' for url in MERMAID_SOURCES)
    script = (
        "const sources=[" + sources + "];"
        "function load(i){if(i>=sources.length){document.body.classList.add('no-mermaid');return;}"
        "const s=document.createElement('script');s.src=sources[i];"
        "s.onload=()=>{const dark=matchMedia('(prefers-color-scheme:dark)').matches;"
        "mermaid.initialize({startOnLoad:false,theme:dark?'dark':'neutral',securityLevel:'strict'});"
        "mermaid.run({querySelector:'pre.mermaid'});};"
        "s.onerror=()=>load(i+1);document.head.appendChild(s);}load(0);"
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

    if len(lines) > 1:
        layout = "；".join(f"{line} {'、'.join(members)}" for line, members in lines.items())
        run = (
            f"这批单元分 {len(lines)} 条线：{layout}。几条线同时做按 docs/howto/parallel.md；"
            "先告诉我开组前还缺什么（协议单元、集成单元、测试槽位），不要直接开工。"
        )
    elif len(ids) > 1:
        run = (
            f"这 {len(ids)} 个单元前后依赖、都是方式 B，按 docs/howto/relay.md 当一条接力线："
            "做「批准时的环境确认」，把探针结果写进每个 spec 的批准记录。"
            f"然后执行 {ids[0]}，自动接力到 {ids[-1]}，线尾到 verified 后依次归档。"
        )
    else:
        run = f"然后执行 {listed}，做到归档。"

    out = [
        f"# {name} 开工提示词",
        "",
        f"出包时生成（{today}），目标目录 `{target}`。在目标目录打开会话后，把代码块里的内容整段发送。"
        "提示词只写项目内核不知道的事；规则以项目的 `AGENTS.md` 为准，不在这里重复。",
        "",
        "## 1. 开工",
        "",
        f"发送它就等于批准 {listed} 的 spec，并授权本地提交。",
        "",
        "```text",
        f"这个项目由立项工具出包（{today}）。业务规则、场景、页面、模型、接口和部署契约在 docs/context/，"
        "是立项时定的目标；单元归档后以 docs/specs/ 和代码为准。Backlog 已填好，"
        "首批单元的 spec.md、plan.md 已写好，状态是 draft。",
        "",
        "1. 做初始提交。我授权这次提交和之后的线内本地提交，不推送。",
        f"2. 我批准 {listed} 的 spec.md，立项时已看过：把 spec 和 plan 的状态改成 approved，"
        "批准记录写今天的日期，批准依据写“立项出包后用户批准”。",
        f"3. {run}",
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
            "1. 每个单元在 docs/work/ 建目录，按 docs/work/_template/ 写 spec.md 和 plan.md，编号取现有最大号加一。我确认创建这些单元。",
            "2. 依据只有 docs/context/ 的规则、场景、页面，和已经写进 docs/specs/ 的当前事实；两边不一致时以 specs 和代码为准。"
            "不新增规则。规则没说清、要我定产品语义的，停下列给我，每条带选项和你的倾向。",
            "3. 验收标准指向标了 Agent 的场景（写“S-XXX-NN 通过”）；权限和越权的失败路径逐条写；验收方式一律 B Agent 验收；样式不进验收标准。"
            "用到的接口补进 docs/context/api-<模块>.md；要新增表字段、枚举值或错误码的，写进对应的验收标准。",
            "4. 写完后，每个单元派一个没看过本对话的子 Agent 预演：只读这个单元的 spec.md、plan.md 和 docs/context/、docs/specs/，"
            "列出“开工后必须问人的问题”。不是 0 就改到 0，要我定的来问我。",
            "5. 全部为 0 后，把单元登记到 Backlog；够条件的按 docs/howto/relay.md 排成接力线。"
            "然后按 docs/howto/open-unit.md 第 3～5 步：摆给我审，我批准后记批准，给我开工提示词。",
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
    for name in ("new", "check", "render", "pack"):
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
    return pack(project, args.template_dir, _dt.date.today().isoformat())


if __name__ == "__main__":
    raise SystemExit(main())
