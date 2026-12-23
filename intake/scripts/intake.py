#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""立项工具脚本。

阶段产物由会话编写，脚本负责引用检查、离线评审、确认基线和授权出包。
文件合同见 formats/README.md。命令行参数见 python scripts/intake.py --help。

退出码 0 表示没有错误，1 表示有错误（提示不算）。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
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
PENDING_TAGS = {"候选", "推荐默认"}
MAX_CANDIDATES = 3
DECISION_STATUSES = {"已定", "待你定", "已撤回"}
LEDGER_STATUSES = {"进行中", "已封存"}
STAGES = ("1 产品简报", "2 产品方案", "3 技术方案", "4 workflow 适配与启动")
NEXT_STEPS = (
    "先交付目标用户、核心价值和首版范围。用一句话写用户能感受到的变化，信息不足先标假设，只有影响方向判断时才追问。",
    "先核对简报中的假设、核心承诺与最大风险，按任务并行策划。交付三个体验场景，候选与方向性默认合计至多三项。复核流程与规则，渲染后另派独立评审者只看页面。",
    "根据已确认的产品行为提出技术方案、应用划分和主目录",
    "适配 workflow，安排首批单元与验收，展示出包计划和目标路径",
    "启动方案已确认，等待用户对目标目录明确授权出包",
)
REQUIRED_SECTIONS = (
    ("brief.md", ("目标用户与问题", "核心价值", "首版范围")),
    ("out/docs/context/product.md", ("定位", "商业与数据边界", "验收条件")),
    ("out/docs/context/technical.md", ("应用与模块", "技术选型", "主目录", "契约与运行", "验证与风险")),
)
# 红线：AI 不能自己定，必须由用户定（内核第 3 节）。「一般」以外都是红线。
CATEGORIES = {"一般", "钱", "权限", "状态", "不可逆", "承诺", "数据", "外部授权"}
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
        self.has_recommendations_section = False
        self.has_recommendation_levels = False
        self.recommended_ids: set[str] = set()
        self.pending: list[tuple[str, str]] = []
        self.findings: list[dict[str, str]] = []
        self.positioning = ""
        self.product_sections: list[tuple[str, str]] = []
        self.scenes: list[tuple[str, str]] = []
        self.interactions = ""
        self.bets = ""
        self.bet_rows: list[dict[str, str]] = []
        self.acceptance = ""
        self.examples: list[tuple[str, str, str]] = []
        self.roles: list[str] = []
        self.role_rows: list[dict[str, str]] = []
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
        self.output_files: list[Path] = []
        self.env_entries: list[dict[str, str]] = []
        self.config_rows: list[dict[str, str]] = []
        self.test_isolation = ""
        self.capabilities: list[dict[str, str]] = []
        self.units: list[dict[str, str]] = []
        self.checkpoints: list[dict[str, str]] = []
        self.specs: dict[str, dict] = {}
        self.pack: dict[str, str] = {}
        self.through = 0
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
        self._load_confirmed()
        # 退回上游时，下游旧稿留在磁盘，直到对应阶段再解析和复核。
        if self.stage < 2:
            return
        self._list_output(self.out)
        if any(i.code == "output-link" for i in self.issues):
            return
        self._load_product()
        self._load_flows()
        self._load_defaults()
        self._load_units()
        for path in sorted(self.context.glob("rules-*.md")):
            self._load_rules(path)
        for path in sorted(self.context.glob("pages-*.md")):
            text = strip_comments(read(path))
            title = (sections(text, 1) or [(path.stem, "")])[0][0]
            self.pages.append({"file": self.rel(path), "title": title, "rows": first_rows(text)})
        if self.stage >= 3:
            self._load_model()
            self._load_deploy()
            self._load_env()
        if self.stage == 4:
            for path in sorted(self.context.glob("scenarios-*.md")):
                self._load_scenarios(path)
            for path in sorted(self.context.glob("api-*.md")):
                self._load_api(path)
            self._load_specs()
            self._load_pack()

    def _list_output(self, path: Path) -> None:
        """只接受规划文档和示例配置，禁止用 out/ 覆盖工作流脚本。"""
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            self.err("output-link", self.rel(path), "出包内容不能包含链接或目录联接")
            return
        if path.is_dir():
            for child in sorted(path.iterdir()):
                self._list_output(child)
            return
        if not path.is_file():
            return
        rel = path.relative_to(self.out)
        if path.name.startswith(".env") and path.name != ".env.example":
            self.err("config", self.rel(path), "只允许 .env.example，不读取或复制其他环境文件")
        elif any(part.startswith(".") for part in rel.parts[:-1]):
            self.err("output", self.rel(path), "不能向隐藏目录出包")
        elif (path.name == ".env.example" or
              re.fullmatch(r"docs/(?:context|adr)/[^/]+\.md", rel.as_posix()) or
              re.fullmatch(r"docs/work/[^/]+/(?:spec|plan)\.md", rel.as_posix())):
            self.output_files.append(path)
        else:
            self.err("output", self.rel(path), "只允许规划文档、工作单元的 spec/plan 和配置模板")

    @property
    def stage(self) -> int:
        name = self.header.get("阶段")
        return STAGES.index(name) + 1 if name in STAGES else 0

    def waiting(self, *, recommended: bool = False) -> dict[str, dict[str, str]]:
        return {key: row for key, row in self.decisions.items() if row.get("状态") == "待你定"
                and (key in self.recommended_ids) == recommended}

    @property
    def layered_review(self) -> bool:
        return self.has_recommendation_levels or any(title == "体验主线" for title, _ in self.product_sections)

    def recommendation_groups(self):
        """只把明确分层的一般操作归入整组。旧稿和分类有误的行一律单列。"""
        individual, batch = {}, {}
        for key, row in self.waiting(recommended=True).items():
            operational = row.get("层级") == "操作性" and row.get("类别") == "一般"
            (batch if operational else individual)[key] = row
        return individual, batch

    def _load_confirmed(self) -> None:
        path = self.root / "confirmed.json"
        if not path.is_file():
            return
        try:
            data = json.loads(read(path))
        except json.JSONDecodeError:
            self.err("confirmed", "confirmed.json", "确认基线损坏，请核对原始记录")
            return
        if (not isinstance(data, dict) or not isinstance(data.get("at"), str)
                or not data["at"].strip() or type(data.get("through")) is not int
                or not 0 <= data["through"] <= 4
                or not isinstance(data.get("items"), dict)
                or not all(isinstance(v, dict) and isinstance(v.get("text"), str) and isinstance(v.get("kind"), str)
                           and v.get("stage") in ("1", "2", "3", "4")
                           for v in data["items"].values())):
            self.err("confirmed", "confirmed.json", "确认快照格式无效，请恢复原快照后复核")
            return
        self.through = data["through"]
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
        """按决定的归属阶段记录，后续补充技术字段、工作单元不改变产品基线。"""
        items = {}

        def save(stage, key, kind, text):
            items[key] = {"stage": str(stage), "kind": kind, "text": text}

        def conclusion(key, row):
            text = row.get("决定", "")
            if key in self.recommended_ids:
                if "层级" in row:
                    text += " ｜ 层级：" + row["层级"]
                text += " ｜ 依据与影响：" + row.get("依据与影响", "")
            return text

        for key, value in self.authorizations().items():
            save(1 if key == "AI 定范围" else 4, key, "授权", value)
        brief = self.root / "brief.md"
        if brief.is_file():
            save(1, "brief.md", "产品简报", strip_comments(read(brief)).strip())
        for key in red_decisions(self):
            row = self.decisions[key]
            save(2, key, "红线", f"[{row.get('类别', '')} · {row.get('标签', '')}] {conclusion(key, row)}")
        used = {key for rule in self.rules.values() for key in rule["decisions"]}
        if self.has_recommendations_section:
            used.update(DECISION_ID.findall(self.positioning))
            used.update(self.recommended_ids)
        for key, row in self.decisions.items():
            if row.get("类别") == "一般" and row.get("状态") == "已定":
                save(2 if key in used else 3, "决定-" + key, "决定", f"[{row.get('标签', '')}] {conclusion(key, row)}")
        for row in self.journey:
            save(2, f"旅程-{row.get('步', '')}", "全局旅程",
                 " ｜ ".join(row.get(k, "") for k in ("角色", "做什么", "模块", "下一步")))
        for flow in self.flows:
            save(2, "模块-" + flow["code"], "业务模块", flow["name"])
            for row in flow["rows"]:
                text = " ｜ ".join(row.get(k, "") for k in ("类型", "角色", "做什么", "下一步", "红线"))
                if "路径" in row:
                    text += " ｜ 路径：" + row["路径"]
                if capabilities := split_list(row.get("能力", "")):
                    text += " ｜ 能力：" + "、".join(capabilities)
                save(2, f"{flow['code']}-{row.get('步', '')}", f"{flow['code']} 流程", text)
        for entry in self.env_entries:
            save(3, f"配置-{entry['module']}-{entry['key']}", "配置",
                 f"{entry['section'] or '-'} ｜ 凭据：{entry['secret'] or '-'} ｜ 缺失：{entry['missing'] or '-'} ｜ {entry['note']}")
        for row in self.capabilities:
            save(2, f"能力-{row.get('能力', '')}", "能力",
                 ("初版" if row.get("初版") == "是" else "初版之后") + " ｜ " + row.get("规则", ""))
        for path in self.output_files:
            if path.name == ".env.example":
                if self.stage >= 3:
                    save(3, self.rel(path), "配置模板", hashlib.sha256(read(path).encode()).hexdigest())
                continue
            if path == self.context / "flows.md":
                continue  # 以上按步骤比较，避免把一处变化列两次。
            text = strip_comments(read(path)).strip()
            key = self.rel(path)
            if path.parent == self.context and path.name.startswith("rules-"):
                enum = re.compile(r"^- 枚举[：:].*$", re.MULTILINE)
                save(2, key, "业务规则", enum.sub("", text))
                save(3, key + "#枚举", "枚举映射", "\n".join(enum.findall(text)))
            elif path.parent == self.context and (path.name in {"product.md", "defaults.md"} or path.name.startswith("pages-")):
                save(2, key, "产品方案", text)
            elif path.parent == self.out / "docs/adr" or path.name in {"technical.md", "model.md", "deploy.md"}:
                save(3, key, "技术方案", text)
            else:
                save(4, key, "启动计划", text)
        for key, value in self.pack.items():
            if key not in {"PROJECT_BOUNDARIES", "STANDING_AUTHORIZATION"}:
                save(4, PLACEHOLDER_SECTIONS.get(key, key), "出包", value)
        for row in self.units:
            save(4, "单元-" + row.get("顺序", ""), "工作单元", " ｜ ".join(row.values()))
        for i, row in enumerate(self.checkpoints, 1):
            save(4, f"人工查看点-{i}", "启动计划", " ｜ ".join(row.values()))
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
        if self.stage < 2:
            return
        for title, body in sections(text, 2):
            recommended = title.startswith("推荐默认")
            if not recommended and not title.startswith("决定"):
                continue
            groups = tables(body)
            if recommended:
                if self.has_recommendations_section or len(groups) > 1 or (body.strip() and not groups):
                    self.err("ledger-row", "ledger.md", "推荐默认须集中写在一个小节的一张表中")
                self.has_recommendations_section = True
                self.has_recommendation_levels = bool(groups and "层级" in groups[0][0])
            for row in (groups[0][1] if groups else []):
                decision_id = unquote(row.get("ID", ""))
                if not DECISION_ID.fullmatch(decision_id):
                    self.err("ledger-row", "ledger.md", f"决定的 ID 应为 D-NNN：{decision_id or '空'}")
                    continue
                if decision_id in self.decisions:
                    self.err("ledger-row", "ledger.md", f"{decision_id} 重复")
                self.decisions[decision_id] = row
                if recommended:
                    self.recommended_ids.add(decision_id)
        self.pending = [(title, body.strip()) for title, body in sections(section(text, 2, "待你定"), 3)]
        self.findings = first_rows(section(text, 2, "评审发现"))

    def _load_product(self) -> None:
        path = self.context / "product.md"
        if not path.is_file():
            return
        text = strip_comments(read(path))
        self.positioning = section(text, 2, "定位")
        self.product_sections = sections(text, 2)
        blocks = dict(self.product_sections)
        self.scenes = sections(blocks.get("体验主线", ""), 3)
        self.interactions = blocks.get("AI 互动", "").strip()
        self.bets = blocks.get("待验证的赌注", "").strip()
        self.bet_rows = first_rows(self.bets)
        self.acceptance = section(text, 2, "验收条件")
        for title, body in sections(self.acceptance, 3):
            parts = re.split(r"^#### +验证方法[ \t]*$", body, maxsplit=1, flags=re.M)
            self.examples.append((title, parts[0].strip(), parts[1].strip() if len(parts) > 1 else ""))
        self.role_rows = first_rows(section(text, 2, "角色"))
        self.roles = [row.get("角色", "") for row in self.role_rows if row.get("角色")]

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
            name = name.strip()
            basic = name.endswith(" [基础]")
            self.flows.append({"code": code, "name": name.removesuffix(" [基础]").strip() or code,
                               "basic": basic, "rows": first_rows(body), "where": where})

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
                if any(row.get(field, "") in EMPTY_CELLS for field in ("情况", "默认做法")):
                    self.err("defaults", self.rel(path), f"{key} 须写明情况与默认做法")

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
        for path in self.output_files:
            if path.name != ".env.example":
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
                    if line[match.end():].strip():
                        self.err("config", self.rel(path), f"{key} 的值须留空，只在目标项目填写实际值")
                    keys.append((key, any(ENV_ATTR.match(comment) for comment in comments)))
                    attr = next((m for m in (ENV_ATTR_PARTS.match(c) for c in comments) if m), None)
                    self.env_entries.append({
                        "file": self.rel(path), "name": path.name, "module": module, "section": current, "key": key,
                        "secret": attr.group(1) if attr else "", "missing": attr.group(2) if attr else "",
                        "note": attr.group(3) if attr else "", "comments": "\n".join(comments),
                    })
                elif line.strip():
                    self.err("config", self.rel(path), "配置模板只允许空值键、注释和空行")
                comments = []
            self.env_files[self.rel(path)] = keys

    def _load_units(self) -> None:
        path = self.root / "units.md"
        if not path.is_file():
            return
        text = strip_comments(read(path))
        self.capabilities = first_rows(section(text, 2, "能力"))
        if self.stage < 4:
            return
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


def run_checks(project: Project, *, gate: bool = False, confirming: bool = False) -> list[Issue]:
    issues = list(project.issues)

    def err(code: str, where: str, message: str) -> None:
        issues.append(Issue("错误", code, where, message))

    def hint(code: str, where: str, message: str) -> None:
        issues.append(Issue("提示", code, where, message))

    _check_ledger(project, err, hint, gate or confirming)
    if project.stage >= 2:
        if project.layered_review:
            _check_experience(project, err)
        _check_flows(project, err, hint)
        _check_rules(project, err, hint, preview=project.stage == 2 and not (gate or confirming))
        _check_pages(project, err)
        _check_units(project, err, hint)
    if project.stage >= 3:
        _check_model(project, err, hint)
        _check_deploy_env(project, err, hint)
    if project.stage == 4:
        _check_scenarios(project, err, hint)
        _check_api(project, err)
    if gate or confirming:
        _check_approval(project, err, packing=gate)
    if gate or (confirming and project.stage == 4):
        _check_gate(project, err)
    return issues


def _known_roles(project: Project) -> set[str]:
    return set(project.roles) | BUILTIN_ROLES


def _check_questions(project: Project, err) -> None:
    """同一候选可以影响多个步骤，但只有一份用户看得懂的解释。"""
    waiting = project.waiting()
    linked = {key for flow in project.flows for row in flow["rows"]
              for key in DECISION_ID.findall(row.get("红线", ""))}
    # 只改变产品方向的一般候选落在定位，不能为了挂黄标冒充红线。
    positioned = set(DECISION_ID.findall(project.positioning))
    seen = set()
    for title, body in project.pending:
        key, _, question = title.partition(" ")
        if key not in waiting or not question.strip() or key in seen:
            err("question", "ledger.md", f"「{title}」须以唯一待定编号和问题标题开头")
            continue
        seen.add(key)
        for field in ("情境", "选项 A", "选项 B", "建议", "影响"):
            if (bullet(body, field) or "").strip() in EMPTY_CELLS:
                err("question", "ledger.md", f"{key} 缺少「{field}」")
        if bullet(body, "选项 A") and bullet(body, "选项 A") == bullet(body, "选项 B"):
            err("question", "ledger.md", f"{key} 两个选项相同，请合并或按后果分层")
    for key in sorted(waiting.keys() - seen):
        err("question", "ledger.md", f"{key} 缺少配套的「待你定」情境与选项")
    for key, row in waiting.items():
        if row.get("类别") == "一般":
            if key not in positioned:
                err("question", "out/docs/context/product.md", f"方向候选 {key} 须在「定位」说明变化")
        elif key not in linked:
            err("question", "out/docs/context/flows.md", f"{key} 未关联任何业务步骤，无法定位待决定的环节")


def _check_experience(project: Project, err) -> None:
    """检查可复核的结构。是否遗漏操作、真实可感、证据是否够用仍由独立评审判断。"""
    where = "out/docs/context/product.md"
    if not project.has_recommendation_levels:
        err("recommendation-level", "ledger.md", "新稿须保留「推荐默认」分层表，空表也保留")
    titles = [name for name, _ in project.scenes]
    if len(titles) != 3 or len(set(titles)) != 3:
        err("experience", where, "「体验主线」须写 3 个不同的三级场景标题")
    lead = re.split(r"\n\s*\n", project.positioning.strip(), 1)[0]
    if not lead or lead.startswith("- 承诺收窄"):
        err("experience", where, "「定位」首段缺少整体推荐")
    if len(lead) + sum(len(t) + len(b.strip()) for t, b in project.scenes) > 400:
        err("experience", where, "定位首段和三个场景（含标题）合计不超过 400 字，请把细节移到验收或附件")
    narrowed = bullet(project.positioning, "承诺收窄") or ""
    if narrowed != "无":
        ids = split_list(narrowed)
        if not ids or list(project.waiting())[:len(ids)] != ids:
            err("promise", where, "「定位」写「- 承诺收窄：无」或按顺序列出排在最前面的收窄候选编号")

    for name, body, fields in (
        ("AI 互动", project.interactions, ("操作", "AI 实际工作", "用户能感知什么", "规则与兜底")),
        ("待验证的赌注", project.bets, ("赌注", "最小证据", "如何判断", "证据局限")),
    ):
        rows = first_rows(body)
        if not rows and re.fullmatch(r"无，.+", body):
            continue
        if not rows or any(row.get(key, "") in {"", "-", "—"} for row in rows for key in fields):
            err("experience", where, f"「{name}」逐行填全{'、'.join(fields)}，不适用写「无，原因」")

    examples = [name for name, _, _ in project.examples]
    for name, body in project.scenes:
        if body.strip() in EMPTY_CELLS or examples.count(name) != 1:
            err("experience", where, f"「{name}」需要用户视角的正文和唯一同名验收组")
    hardest = False
    for name, result, method in project.examples:
        if result in EMPTY_CELLS or result.startswith(("- 质量底线", "- 修改退路")) or method in EMPTY_CELLS:
            err("acceptance", where, f"「{name}」先写体验描述，再用「#### 验证方法」单列可执行方法")
        quality, recovery = (bullet(result, key) or "" for key in ("质量底线", "修改退路"))
        if quality or recovery:
            if quality in EMPTY_CELLS or recovery in EMPTY_CELLS:
                err("acceptance", where, f"「{name}」须同时写清质量底线和修改退路")
            elif name in titles:
                hardest = True
    if not hardest:
        err("acceptance", where, "最难的核心任务须在主线对应验收组写「- 质量底线」和「- 修改退路」")


def _check_ledger(project: Project, err, hint, gate: bool) -> None:
    if not project.header:
        return
    if project.header.get("状态") not in LEDGER_STATUSES:
        err("ledger", "ledger.md", f"状态应为 {'、'.join(sorted(LEDGER_STATUSES))}")
    for field in ("下一步", "出包"):
        if not project.header.get(field):
            err("ledger", "ledger.md", f"缺少「{field}」")
    if not project.stage:
        err("ledger", "ledger.md", f"阶段应为 {'、'.join(STAGES)}")
    elif project.stage != min(project.through + 1, 4):
        err("stage-order", "ledger.md", "当前阶段与确认记录不一致，请从上一份已确认成果接续，不能手动跳阶段")
    for decision_id, row in project.decisions.items():
        tag = row.get("标签")
        if tag not in TAGS | PENDING_TAGS:
            err("ledger-row", "ledger.md", f"{decision_id} 的标签应为 {'、'.join(sorted(TAGS | PENDING_TAGS))}")
        status = row.get("状态")
        if status not in DECISION_STATUSES:
            err("ledger-row", "ledger.md", f"{decision_id} 的状态应为 {'、'.join(sorted(DECISION_STATUSES))}")
        category = row.get("类别", "").strip()
        if category not in CATEGORIES:
            err("ledger-row", "ledger.md", f"{decision_id} 的类别应为 {'、'.join(sorted(CATEGORIES))}")
        elif category != "一般" and row.get("标签") == "AI 定" and status != "已撤回":
            err("red-line", "ledger.md", f"{decision_id} 是红线（{category}），不能标 AI 定：问用户")
        recommended = decision_id in project.recommended_ids
        if status == "待你定" and tag != ("推荐默认" if recommended else "候选"):
            err("ledger-row", "ledger.md", f"{decision_id} 待定时在「决定」标候选，在「推荐默认」标推荐默认")
        if status == "已定" and (tag in PENDING_TAGS or (recommended and tag == "AI 定")):
            err("ledger-row", "ledger.md", f"{decision_id} 已定须有明确的用户依据，不能自动批准候选或推荐默认")
        if recommended and status != "已撤回" and row.get("依据与影响", "") in EMPTY_CELLS:
            err("ledger-row", "ledger.md", f"{decision_id} 推荐默认须写明「依据与影响」")
        if recommended and status != "已撤回" and project.layered_review:
            if row.get("层级") not in {"方向性", "操作性"}:
                err("recommendation-level", "ledger.md", f"{decision_id} 须标明「方向性」或「操作性」")
            elif row["层级"] == "操作性" and category != "一般":
                err("recommendation-level", "ledger.md", f"{decision_id} 涉及红线，须单列为方向性默认或候选")
        if status == "已定" and row.get("标签") == "AI 定" and project.header.get("AI 定范围") == "无":
            err("delegation", "ledger.md", f"{decision_id} 标为 AI 定，但用户保留了决定权")
        if status != "已撤回" and row.get("决定", "") in EMPTY_CELLS:
            err("ledger-row", "ledger.md", f"{decision_id} 缺少决定内容")
    _check_questions(project, err)
    candidates = len(project.waiting())
    individual, batch = project.recommendation_groups()
    recommendations = len(individual) + len(batch)
    if project.stage == 2 and individual and not project.layered_review:
        hint("recommendation-level", "ledger.md", "旧稿推荐默认未分层，须逐项核对，不能整组同意")
    if project.stage == 2 and candidates + len(individual) > MAX_CANDIDATES:
        # 旧稿可以完整预览，不能为达标截断或把尚未分层的决定算成操作性。
        (err if project.layered_review else hint)(
            "candidate-limit", "ledger.md", f"{candidates} 项候选与 {len(individual)} 项单列默认合计超过 {MAX_CANDIDATES} 项。"
            "合并同源取舍，仍超额请核对首版范围，不能捆绑授权或降为操作性默认")
    if candidates or recommendations or project.pending:
        message = f"还有 {candidates} 项候选、{recommendations} 项推荐默认待明确同意"
        if recommendations:
            message += f"（单列 {len(individual)} 项，可整组同意的操作性默认 {len(batch)} 项）"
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


def _reachable_steps(first, edges, allowed):
    seen, queue = set(), [first]
    while queue:
        step = queue.pop()
        if step in allowed and step not in seen:
            seen.add(step)
            queue.extend(edges[step])
    return seen


def _check_flows(project: Project, err, hint) -> None:
    where = "out/docs/context/flows.md"
    roles = _known_roles(project)
    codes = {flow["code"] for flow in project.flows}
    capabilities = {row.get("能力", "") for row in project.capabilities}
    steps = _unique_rows(project.journey, "步", "全局旅程", "flow", where, err)
    for row in project.journey:
        label_ = f"全局旅程第 {row.get('步', '?')} 步"
        role = role_base(row.get("角色", ""))
        if role not in roles:
            err("role-undefined", where, f"{label_} 需要已登记的角色：{role or '空'}")
        if row.get("做什么", "") in EMPTY_CELLS:
            err("flow", where, f"{label_} 缺少动作说明")
        module = row.get("模块", "").strip()
        if module not in EMPTY_CELLS and module not in codes:
            err("flow", where, f"{label_} 的模块 {module} 没有对应的模块流程")
        targets = _flow_targets(row.get("下一步", ""))
        if len(targets) > 1 and any(not branch for branch, _ in targets):
            err("flow", where, f"{label_} 有多个去向，请写出分支条件（如 `继续→4、返回→2`）")
        for _, target in targets:
            if target not in steps:
                err("flow", where, f"{label_} 的下一步 {target} 不存在")
    for code in codes - {row.get("模块", "").strip() for row in project.journey}:
        if project.journey:
            err("flow", where, f"模块流程 {code} 在总体功能流程图中没有入口，请在全局旅程中标明对应模块")
    linked: set[str] = set()
    primary: set[str] = set()
    used_capabilities: set[str] = set()
    unlayered, safeguards = [], []
    for flow in project.flows:
        rows = _unique_rows(flow["rows"], "步", flow["code"], "flow", where, err)
        layered = any("路径" in row for row in rows.values())
        if rows and not layered:
            unlayered.append(flow["code"])
        main = {step for step, row in rows.items() if row.get("路径") == "主路径"}
        edges: dict[str, list[str]] = {}
        for step, row in rows.items():
            label_ = f"{flow['code']} 第 {step} 步"
            if layered and row.get("路径") not in {"主路径", "分支"}:
                err("flow-path", where, f"{label_} 的路径应为主路径或分支，系统保障请写到 defaults.md")
            kind = row.get("类型", "").strip()
            if kind not in STEP_TYPES:
                err("flow", where, f"{label_} 的类型应为 {'、'.join(sorted(STEP_TYPES))}")
            role = role_base(row.get("角色", ""))
            if role not in roles:
                err("role-undefined", where, f"{label_} 需要已登记的角色：{role or '空'}")
            if row.get("做什么", "") in EMPTY_CELLS:
                err("flow", where, f"{label_} 缺少可观察的动作或结果")
            if role == "系统" and re.search(r"幂等|结果未知|迟到结果|复核.{0,6}(?:权限|授权|版本)|授权.{0,4}版本",
                                           row.get("做什么", "")):
                safeguards.append(label_)
            targets = _flow_targets(row.get("下一步", ""))
            if kind == "结束" and targets:
                err("flow", where, f"{label_} 是结束，不应有下一步")
            if kind in {"动作", "判断"} and not targets:
                err("flow", where, f"{label_} 没有下一步；流程到这里就停的话，类型写「结束」")
            if kind == "判断" and (len(targets) < 2 or any(not label for label, _ in targets)):
                err("flow", where, f"{label_} 是判断，至少两个分支（写法 `是→3、否→5`）")
            if step in main and targets and not any(target in main or target in codes for _, target in targets):
                err("flow-path", where, f"{label_} 只能进入分支，请保留主路径的去向或结果")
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
            for ref in split_list(row.get("红线", "")):
                ref = unquote(ref)
                decision_id = ref.removeprefix("!")
                if not DECISION_ID.fullmatch(decision_id):
                    err("flow", where, f"{label_} 的红线应写 D-NNN 或 !D-NNN：{ref}")
                    continue
                if ref.startswith("!"):
                    if decision_id in primary:
                        err("flow", where, f"{label_} 重复指定 {decision_id} 的黄标位置，其他步骤只写编号")
                    primary.add(decision_id)
                linked.add(decision_id)
                decision = project.decisions.get(decision_id)
                if decision is None:
                    err("flow", where, f"{label_} 的红线 {decision_id} 不存在")
                elif decision.get("状态") == "已撤回":
                    err("flow", where, f"{label_} 引用的 {decision_id} 已撤回")
                elif decision.get("类别", "").strip() in {"一般", ""}:
                    err("flow", where, f"{label_} 挂的 {decision_id} 类别是「一般」，不是红线")
                elif ref.startswith("!") and decision_id in project.recommended_ids:
                    err("flow", where, f"{label_} 的 {decision_id} 是推荐默认，只写普通编号，不设黄标")
                elif ref.startswith("!") and decision.get("状态") != "待你定":
                    hint("flow", where, f"{label_} 的 {decision_id} 已决定，可以去掉 ! 并保留编号")
        if rows:
            first = next(iter(rows))
            if layered and (first not in main or _reachable_steps(first, edges, main) != main):
                err("flow-path", where, f"{flow['code']} 首步须为主路径，主路径各步应无需经过分支就能到达")
            seen = _reachable_steps(first, edges, rows)
            for step in rows:
                if step not in seen:
                    hint("flow", where, f"{flow['code']} 第 {step} 步从第一步走不到")
    if project.stage == 2 and unlayered:
        hint("flow-path", where, f"{'、'.join(unlayered)} 没有「路径」列，兼容旧稿显示完整流程。新稿请区分主路径和分支")
    if project.stage == 2 and safeguards:
        hint("flow-safeguard", where, f"{'、'.join(safeguards)} 可能是系统保障，请移至 defaults.md，保留用户可见结果")
    if project.flows:
        for decision_id in red_decisions(project):
            if decision_id not in linked:
                hint("red-unlinked", "ledger.md", f"红线 {decision_id} 没挂到任何流程节点上（flows.md「红线」列）")
        for row in project.capabilities:
            if row.get("初版") == "是" and row.get("能力") not in used_capabilities:
                hint("flow", "units.md", f"初版能力「{row.get('能力')}」没出现在任何流程节点上")


def _check_rules(project: Project, err, hint, *, preview: bool) -> None:
    for rule_id, rule in project.rules.items():
        where = rule["where"]
        category = rule["category"]
        if category not in CATEGORIES:
            err("rule-category", where, f"{rule_id} 的类别应为 {'、'.join(sorted(CATEGORIES))}")
        if not (rule["decisions"] or rule["defaults"] or rule["ai"]):
            err("rule-decision", where, f"{rule_id} 的「决定」应写决定号、通用默认号（G-NN）或 `AI 定`")
        if rule["ai"] and project.header.get("AI 定范围") == "无":
            err("delegation", where, f"{rule_id} 标为 AI 定，但用户保留了决定权")
        for default_id in rule["defaults"]:
            if default_id not in project.defaults:
                err("rule-decision", where, f"{rule_id} 指向不存在的通用默认 {default_id}")
        backed = False
        for decision_id in rule["decisions"]:
            decision = project.decisions.get(decision_id)
            if decision is None:
                err("rule-decision", where, f"{rule_id} 指向不存在的 {decision_id}")
            elif preview and decision.get("状态") == "待你定" and decision.get("标签") in PENDING_TAGS:
                # 同一项选择可能同时影响数据、权限等。仅草案可以共用候选，确认时逐类查依据。
                source = decision.get("类别")
                note = "确认前仍是草案"
                if category != "一般" and category != source:
                    note = f"在该项影响中说明「{category}」后果，确认时须有同类别依据"
                hint("rule-candidate", where, f"{rule_id} 基于{decision['标签']} {decision_id}，{note}")
                backed |= source in CATEGORIES - {"一般"} and (decision["标签"] == "候选" or source == category)
            elif decision.get("状态") != "已定":
                err("rule-decision", where, f"{rule_id} 指向的 {decision_id} 状态是「{decision.get('状态')}」")
            elif decision.get("标签") in {"用户要求", "建议采纳"} and decision.get("类别") == category:
                backed = True
        if category in CATEGORIES - {"一般"} and (not backed or rule["ai"]):
            err("red-line", where, f"{rule_id} 是红线（{category}），不能标 AI 定，需要同类别的用户要求或用户采纳的建议")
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
        elif item in project.decisions and project.decisions[item].get("状态") != "已定":
            err("model-source", where, f"{label} 的出处 {item} 不是有效决定")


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
    declared = set()
    for row in project.deploy_modules:
        template = unquote(row.get("配置模板", ""))
        if template in EMPTY_CELLS:
            continue
        if f"out/{template}" not in project.env_files or template in declared:
            err("deploy", where, f"模块「{row.get('模块', '')}」的配置模板不存在或重复：out/{template}")
        declared.add(template)
    for path in project.env_files:
        if path.removeprefix("out/") not in declared:
            err("deploy", path, "未在部署模块表中声明的配置模板")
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
            if ref.startswith("D-") and project.decisions.get(ref, {}).get("状态") != "已定":
                err("config", where, f"配置键 {key} 的出处 {ref} 不是有效决定")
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
    if project.stage < 4:
        return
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
            if tag == "AI 定" and project.header.get("AI 定范围") == "无":
                err("delegation", spec["where"], f"{number} 标为 AI 定，但用户保留了决定权")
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


def _check_approval(project: Project, err, *, packing: bool) -> None:
    stage = 4 if packing else project.stage
    if project.header.get("状态") == "已封存":
        err("gate", "ledger.md", "已封存的项目不可再确认或出包")
    if project.header.get("AI 定范围", "") in {"", "-", "—", "未确认"}:
        err("gate", "ledger.md", "请在简报附注中写明「AI 定范围」，没有授权就写「无」")
    if packing and (project.stage != 4 or project.through != 4):
        err("gate", "confirmed.json", "必须逐阶段认可简报、产品、技术和启动计划，才能出包")
    through = 4 if packing else stage - 1
    if through > 0 and (delta := changes(project, through=through)):
        summary = "、".join(f"{action} {key}" for action, _, key, _ in delta[:6])
        first = min(int(item["stage"]) for items in (project.confirmed, project.snapshot())
                    for _, _, key, _ in delta if (item := items.get(key)))
        err("confirmation-stale", "confirmed.json",
            f"已确认成果有 {len(delta)} 处变化（{summary}）。用 reopen 回到第 {first} 阶段，只复核受影响内容")

    for name, titles in REQUIRED_SECTIONS[:stage]:
        path = project.root / name
        text = strip_comments(read(path)) if path.is_file() else ""
        blocks = dict(sections(text, 2))
        for title in titles:
            body = blocks.get(title, "").strip()
            if not body or body in {"-", "待填写", "待补充"} or re.fullmatch(r"<[^>]*>", body):
                err("stage-content", name, f"请完成「{title}」")
    if stage >= 2:
        if not any(role not in EMPTY_CELLS | BUILTIN_ROLES for role in project.roles):
            err("stage-content", "out/docs/context/product.md", "需要实际的使用角色")
        if not project.journey or not project.flows or any(not flow["rows"] for flow in project.flows):
            err("stage-content", "out/docs/context/flows.md", "需要全局旅程和各模块的实际步骤")
        if not any(row.get("初版") == "是" for row in project.capabilities):
            err("stage-content", "units.md", "还没有首版能力")
        for row in project.capabilities:
            if row.get("初版") == "是" and not RULE_ID.search(row.get("规则", "")):
                err("stage-content", "units.md", f"首版能力「{row.get('能力')}」没有对应的产品规则")
        if not project.rules or any(not r["text"] for r in project.rules.values()):
            err("stage-content", "out/docs/context/rules-*.md", "需要可核对的业务规则")
    if stage >= 3:
        if not project.deploy_modules or any(row.get("模块", "") in EMPTY_CELLS for row in project.deploy_modules):
            err("stage-content", "out/docs/context/deploy.md", "技术方案需要列出实际应用模块")
        if project.entities and not project.model_entities:
            err("stage-content", "out/docs/context/model.md", "业务实体缺少共享模型")
        if project.env_entries and not project.test_isolation:
            err("gate", "out/docs/context/deploy.md", "有配置键时必须说明测试隔离")


def _check_gate(project: Project, err) -> None:
    for name, present in (
        ("out/docs/context/scenarios-*.md", bool(project.scenarios)),
        ("units.md", bool(project.units)),
    ):
        if not present:
            err("gate", name, "出包前必须有内容")
    if project.env_entries and not project.config_rows:
        err("gate", "out/docs/context/deploy.md", "「配置键」表出包前必须有内容")
    if not project.specs:
        err("gate", "out/docs/work", "至少要有一个细化好的单元")
    for directory, spec in project.specs.items():
        unit_id = spec["id"] or directory
        for name, label in (("spec.md", "> 状态"), ("plan.md", "- 工作单元状态")):
            path = project.out / "docs" / "work" / directory / name
            if path.is_file() and not re.search(rf"^{label}：`draft`\s*$", read(path), re.M):
                err("gate", project.rel(path), "首批工作单元出包时必须为 draft，开工另行授权")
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


def changes(project: Project, *, through: int | None = None) -> list[tuple[str, str, str, str]]:
    """上次 confirm 以来给人看的那层变了什么：(变化, 类, 编号, 现在的内容)。没确认过返回空。"""
    if not project.confirmed_at:
        return []
    # 尚未评审过的整个阶段不是「改动」。回退后保留基线供比较，不沿用批准。
    if through is None:
        last = max((int(v["stage"]) for v in project.confirmed.values()), default=0)
        through = min(last, project.stage)
    now = {key: value for key, value in project.snapshot().items() if int(value["stage"]) <= through}
    previous = {key: value for key, value in project.confirmed.items() if int(value["stage"]) <= through}
    found = []
    for key, item in now.items():
        old = previous.get(key)
        if old is None:
            found.append(("新增", item["kind"], key, item["text"]))
        elif old != item:
            found.append(("改动", item["kind"], key, item["text"]))
    for key, item in previous.items():
        if key not in now:
            found.append(("删除", item.get("kind", ""), key, item.get("text", "")))
    return found


def render_html(project: Project, issues: list[Issue], now: str) -> str:
    if __package__:
        from .intake_view import render_html as render
    else:
        from intake_view import render_html as render
    return render(project, issues, now, changes(project))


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
            "已有行为只链接正式规格，不恢复被取代的决定。只补仍缺的目标规则、实体状态和动作（含查看），按适用的通用默认处理。"
            "一般细节只在已授权范围内标 AI 定。涉及钱、权限、状态、不可逆、承诺、数据或外部授权时，沿用已定边界，分模块展示还需决定的情境与取舍。",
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
        "初版完成后，在工作流仓库根目录或 `intake/` 打开会话，发送以下内容。",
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


def pack(project: Project, template: Path, today: str, *, authorized: bool = False) -> int:
    if not authorized:
        print("未执行出包。用户明确授权向确认的目标出包后才可加 --authorize。")
        return 1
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
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        print(f"出包中止：目标路径已有内容：{target}")
        return 1
    if not (template / "AGENTS.md").is_file():
        print(f"出包中止：找不到模板：{template}")
        return 1

    for path in project.output_files:
        if (template / path.relative_to(project.out)).exists():
            print(f"出包中止：不能覆盖模板文件 {project.rel(path)}")
            return 1
    shutil.copytree(template, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    for path in project.output_files:
        destination = target / path.relative_to(project.out)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)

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
        print(f"出包未完成：已写入 {target}，模板校验失败，台账未封存。保留目录，修正后重新确认空目标。")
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
    print(f"已出包到 {target}，文档校验通过，台账已封存。应用尚未开工或验证启动。")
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


def _set_progress(project: Project, through: int, now: str, items: dict) -> None:
    """只维护当前有效进度和每项最后一次认可的内容，不保存历史版本。"""
    root = project.root
    path = root / "ledger.md"
    text = read(path)
    stage = STAGES[min(through, 3)]
    text = re.sub(r"^- 阶段[：:].*$", f"- 阶段：`{stage}`", text, count=1, flags=re.M)
    text = re.sub(r"^- 下一步[：:].*$", f"- 下一步：{NEXT_STEPS[through]}", text, count=1, flags=re.M)
    data = {"at": now, "through": through, "items": items}
    (root / "confirmed.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n",
                                         encoding="utf-8", newline="\n")
    path.write_text(text, encoding="utf-8", newline="\n")
    write_views(Project(root))
    print(f"当前阶段：{stage}。下一步：{NEXT_STEPS[through]}")


def confirm(project: Project, now: str) -> int:
    """本次认可只覆盖当前阶段的成果，不提前认可后续草案或实际写入。"""
    errors = [issue for issue in run_checks(project, confirming=True) if issue.level == "错误"]
    if errors:
        for issue in errors:
            print(issue)
        print(f"未推进：还有 {len(errors)} 个检查错误，先修好再请用户确认")
        return 1
    stage = project.stage
    items = {k: v for k, v in project.confirmed.items() if int(v["stage"]) > stage}
    items.update({k: v for k, v in project.snapshot().items() if int(v["stage"]) <= stage})
    _set_progress(project, stage, now, items)
    return 0


def reopen(project: Project, stage: int) -> int:
    if (project.header.get("状态") != "进行中" or not 1 <= stage <= project.through
            or not project.stage or any(i.code == "confirmed" for i in project.issues)):
        print("只能重开进行中项目已经确认的阶段，不能跳过确认或修改封存项目。")
        return 1
    _set_progress(project, stage - 1, project.confirmed_at, project.confirmed)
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
    for name in ("new", "check", "render", "confirm", "reopen", "pack"):
        sub = commands.add_parser(name)
        sub.add_argument("project", help="项目名（projects/ 下的文件夹名）")
        if name == "check":
            sub.add_argument("--gate", action="store_true", help="加上出包前的门")
        elif name == "reopen":
            sub.add_argument("stage", type=int, choices=range(1, 5), help="重开已确认的阶段，保留材料")
        elif name == "pack":
            sub.add_argument("--authorize", action="store_true", help="仅在用户明确授权向当前目标出包后使用")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    if args.command == "new":
        return new_project(args.projects_dir, args.project)
    if not args.project or args.project.startswith(("_", ".")) or re.search(r'[\\/:*?"<>|\s]', args.project):
        print("无效的项目名")
        return 1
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
    if args.command == "reopen":
        return reopen(project, args.stage)
    return pack(project, args.template_dir, _dt.date.today().isoformat(), authorized=args.authorize)


if __name__ == "__main__":
    raise SystemExit(main())
