"""从立项事实生成可离线阅读的评审页。页面只能整理反馈，不能修改决定。"""
from __future__ import annotations

from collections import deque
from html import escape
from pathlib import Path
import re


def _table(columns, rows):
    head = "".join(f"<th>{escape(c)}</th>" for c in columns)
    body = "".join("<tr>" + "".join(f"<td>{escape(v)}</td>" for v in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>' if body else ""


def _rows(rows):
    if not rows:
        return ""
    cols = list(rows[0])
    return _table(cols, ([row.get(k, "") for k in cols] for row in rows))


def _document(path):
    """只读取固定的方案文件。保留标题、表格和目录，不加载文档里的 HTML、脚本或外链。"""
    if not path.is_file():
        return ""
    text = re.sub(r"<!--.*?-->", "", path.read_text(encoding="utf-8"), flags=re.S)
    blocks, table, code = [], [], False
    for raw in text.splitlines() + [""]:
        line = raw.strip()
        if not code and line.startswith("|"):
            row = [s.strip() for s in line.strip("|").split("|")]
            if not all(re.fullmatch(r":?-{3,}:?", s) for s in row):
                table.append(row)
            continue
        if table:
            blocks.append(_table(table[0], table[1:]))
            table.clear()
        if line.startswith("```"):
            blocks.append("</pre>" if code else "<pre>")
            code = not code
        elif code:
            blocks.append(escape(raw) + "\n")
        elif line and not line.startswith("# "):
            title = re.match(r"^#{2,} +(.+)", line)
            tag = "h3" if title else "p"
            value = escape(title[1] if title else line.removeprefix("> "))
            value = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", value)
            value = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", value)
            blocks.append(f"<{tag}>{value}</{tag}>")
    return "".join(blocks) + ("</pre>" if code else "")


def _edges(row):
    for part in re.split(r"[、,，]", row.get("下一步", "")):
        label, _, target = part.rpartition("→")
        if target.strip() not in {"", "-", "—", "无"}:
            yield label.strip(), target.strip()


def _waiting(row, questions):
    return dict.fromkeys(key for key in re.findall(r"\bD-\d{3}\b", row.get("红线", "")) if key in questions)


def _graph(flow, names, questions):
    """按最短可达步数排层。跨层、回跳和跨模块边保留明确的目标链接。"""
    code = flow["code"]
    rows = {row.get("步", ""): row for row in flow["rows"]}
    levels, seen = [], set()
    for start in rows:
        if start in seen:
            continue
        queue = deque([(start, len(levels))])
        while queue:
            step, depth = queue.popleft()
            if step in seen:
                continue
            seen.add(step)
            if len(levels) == depth:
                levels.append([])
            levels[depth].append(step)
            queue.extend((target, depth + 1) for _, target in _edges(rows[step]) if target in rows)
    ids = {step: f"step-{code}-{i}" for i, step in enumerate(rows, 1)}
    parts = ['<div class="flow-graph">']
    for level in levels:
        parts.append('<div class="rank">')
        for step in level:
            row = rows[step]
            waiting = _waiting(row, questions)
            kind = {"判断": "test", "结束": "end"}.get(row.get("类型"), "action")
            parts.append(f'<div id="{ids[step]}" class="node {kind}{" waiting" if waiting else ""}">')
            parts.append(f'<small>{escape(step)} · {escape(row.get("角色", ""))}</small>')
            parts.append(f'<b>{escape(row.get("做什么", ""))}</b>')
            for key in waiting:
                title = escape(questions[key][0])
                parts.append(f'<a class="marker" href="#ask-{key}" aria-label="待决定 · {title}">'
                             f'<span>!</span>{title}</a>')
            for branch, target in _edges(row):
                if target in ids:
                    href, dest = ids[target], "第 " + target + " 步"
                elif target in names:
                    href, dest = "flow-" + target, names[target]
                else:
                    continue
                parts.append(f'<a class="edge" href="#{href}">{escape(branch)} → {escape(dest)}</a>')
            parts.append("</div>")
        parts.append("</div>")
    return "".join(parts) + "</div>"


def _question(key, title, body, locations):
    parts = [f'<article class="ask" id="ask-{key}"><h3>{escape(title)}</h3>']
    if locations:
        links = [f'<a href="#step-{code}-{index}">{escape(name)} · 第 {escape(step)} 步</a>'
                 for code, name, step, index in locations]
        parts.append('<div class="links">' + " / ".join(links) + "</div>")
    options = []
    for line in body.splitlines():
        text = re.sub(r"^[-*]\s*", "", line.strip())
        if not text:
            continue
        if re.match(r"选项\s*[A-Z0-9]+\s*[：:]", text):
            options.append(f'<label><input type="radio" class="choice" name="{key}" '
                           f'value="{escape(re.split("[：:]", text, 1)[0])}">'
                           f'<span>{escape(text)}</span></label>')
        else:
            parts.append(f"<p>{escape(text)}</p>")
    if options:
        parts.append('<div class="options">' + "".join(options) + "</div>"
                     '<button type="button" class="clear">撤回选择</button>')
    return "".join(parts) + "</article>"


def _modules(project):
    # 同一决定的台账行和说明合并，只在旅程首次涉及的模块提问。
    questions = {key: (row.get("决定", ""), "") for key, row in project.decisions.items()
                 if row.get("状态") == "待你定"}
    for title, body in project.pending:
        match = re.match(r"^(D-\d{3})\b\s*(.*)", title)
        if match and match[1] in questions:
            questions[match[1]] = (match[2] or questions[match[1]][0], body)
    mapping = {f["code"]: f for f in project.flows}
    order = dict.fromkeys(row.get("模块") for row in project.journey)
    names = {key: mapping[key]["name"] for key in dict.fromkeys([*order, *mapping]) if key in mapping}
    locations = {key: [] for key in questions}
    first_step = ""
    for code, name in names.items():
        for index, row in enumerate(mapping[code]["rows"], 1):
            for key in _waiting(row, questions):
                locations[key].append((code, name, row.get("步", ""), index))
                if not first_step:
                    first_step = f"step-{code}-{index}"
    result = []
    if names:
        result.append('<section id="journey"><h2>全局旅程</h2><div class="journey">')
        for i, (code, name) in enumerate(names.items(), 1):
            result.append(f'<a href="#flow-{code}">{i}　{escape(name)}</a>')
        result.append("</div>" + _details("查看旅程中的角色和动作", _rows(project.journey)) + "</section>")
    if questions:
        href = first_step or "ask-" + next(iter(questions))
        result.append(f'<p class="help">有 {len(questions)} 处需要你决定。点击黄色感叹号看具体情况，'
                      f'同一件事只问一次。 <a href="#{href}">查看待定环节</a></p>')
    for code, name in names.items():
        owns = [key for key, refs in locations.items() if refs and refs[0][0] == code]
        related = any(any(ref[0] == code for ref in refs) for refs in locations.values())
        status = f"{len(owns)} 处待决定" if owns else ("沿用前面模块的选择" if related else "无需确认")
        result.append(f'<section class="module" id="flow-{code}"><div class="heading">'
                      f'<h2>{escape(name)}</h2><small>{status}</small></div>')
        result.append(_graph(mapping[code], names, questions))
        result.extend(_question(k, *questions[k], locations[k]) for k in owns)
        result.append('<details><summary>对这个环节提意见</summary>'
                      '<textarea aria-label="环节反馈" class="feedback" rows="2" placeholder="哪里不合适？"></textarea>'
                      '</details></section>')
    loose = [_question(k, *questions[k], []) for k in questions if not locations[k]]
    if loose:
        result.append('<section class="module"><h2>尚未关联流程的决定</h2>' + "".join(loose) + '</section>')
    return "".join(result)


def _details(title, body):
    return f'<details><summary>{escape(title)}</summary>{body}</details>' if body else ""


def render_html(project, issues, now, diff):
    name = project.pack.get("项目名") or project.root.name
    stage = project.header.get("阶段", "")
    current = project.stage
    errors = [f"<li>{escape(str(issue))}</li>" for issue in issues if issue.level == "错误"]
    content = [f'<header><small>{escape(stage)}　·　{escape(now)}</small><h1>{escape(name)}</h1>'
               '<a href="#opinion">整理意见 ↓</a></header>']
    if errors:
        content.append(_details(f"有 {len(errors)} 处检查错误，由 AI 处理", "<ul>" + "".join(errors) + "</ul>"))
    if project.confirmed_at:
        delta = _table(["变化", "内容", "上次确认", "本次"], (
            (action, kind + " · " + key, project.confirmed.get(key, {}).get("text", "—"),
             text if action != "删除" else "—") for action, kind, key, text in diff
        ))
        content.append(f'<div id="diff"><small>上次确认：{escape(project.confirmed_at)}</small>'
                       + _details(f"查看 {len(diff)} 处变化", delta) + "</div>")
    brief = _document(project.root / "brief.md")
    auth = _table(["范围", "约定"], project.authorizations().items())
    if current == 1:
        scope = escape(project.header.get("AI 定范围", ""))
        content.append(f'<section><h2>产品简报</h2>{brief}'
                       f'<p class="help">附注 · AI 定范围　{scope}</p></section>')
    else:
        if current == 4:
            target = escape(project.pack.get("目标路径", ""))
            verification = escape(project.pack.get("PROJECT_VERIFICATION", ""))
            plan = _document(project.root / "pack.md")
            status = ("已出包，立项已封存。应用能否运行以首个工作单元的验证为准。"
                      if project.header.get("状态") == "已封存" else
                      "确认计划后仍需单独授权出包。出包不等于应用已运行。")
            content.append(f'<section id="units"><h2>启动计划</h2><p>目标位置　{target}</p>{auth}'
                           f'<h3>工作单元与接力</h3>{_rows(project.units)}'
                           f'<h3>验证与人工查看点</h3><p>{verification}</p>{_rows(project.checkpoints)}'
                           f'<p>{status}</p>' + _details("查看完整出包清单", plan) + '</section>')
        if current >= 3:
            technical = _document(project.context / "technical.md")
            config = _table(["模块", "配置键", "凭据", "缺失时", "说明"], (
                (e["module"], e["key"], e["secret"], e["missing"], e["note"]) for e in project.env_entries
            ))
            if config:
                config = '<h3 id="config">运行配置</h3>' + config
            if current == 3:
                content.append(f'<section id="technical"><h2>技术方案</h2>{technical}{config}</section>')
            else:
                content.append(_details("技术方案与配置", technical + config))
        flows = _modules(project)
        content.append(flows if current == 2 else _details("回看产品流程", flows))
        product = _document(project.context / "product.md")
        decisions = _table(["类别", "已确认的决定"], (
            (row.get("类别", ""), row.get("决定", "")) for row in project.decisions.values()
            if row.get("状态") == "已定" and row.get("类别") != "一般"
        ))
        permissions = _table(["对象", "动作", "可执行者", "允许状态", "结果状态"], (
            (entity.name, a.name, "、".join(a.roles), "、".join(a.states), a.result)
            for entity in project.entities for a in entity.actions
        ))
        rules = _table(["类别", "业务规则"], (
            (rule["category"], rule["text"]) for rule in project.rules.values()
        ))
        pages = "".join(f'<h3>{escape(page["title"])}</h3>' + _rows(page["rows"]) for page in project.pages)
        content.extend([_details("产品方案与验收条件", product), _details("能力和初版范围", _rows(project.capabilities)),
                        _details("已确认的产品决定", decisions), _details("业务规则", rules),
                        _details("状态与权限", permissions), _details("页面与操作", pages),
                        _details("简报与授权范围", brief + auth)])
    content.append("""
<section id="opinion"><h2>整理意见</h2>
<p>选择和反馈仅保留在当前页面。把文字发回对话后再讨论，不会自动批准、写入项目或执行操作。</p>
<textarea rows="2" id="note" aria-label="整体反馈" placeholder="对整体方案的意见（选填）"></textarea>
<button type="button" id="collect">生成评审意见</button>
<div id="output" hidden><textarea id="result" rows="6" aria-label="评审意见" readonly></textarea>
<button type="button" id="copy">复制意见</button> <span id="message" role="status"></span></div></section>""")
    css = Path(__file__).with_suffix(".css").read_text(encoding="utf-8")
    script = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(name)} · 立项评审</title><style>{css}</style></head>'
            f'<body><main>{"".join(content)}</main><script>{script}</script></body></html>\n')
