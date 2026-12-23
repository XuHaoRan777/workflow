"""生成可离线浏览的只读评审页。用户在 AI 会话里反馈，无需按编号作答。"""
from __future__ import annotations

from collections import deque
from html import escape
from pathlib import Path
import re


def _table(columns, rows, *, field_labels=False):
    head = "".join(f"<th>{escape(c)}</th>" for c in columns)

    def cell(index, value):
        label = f' data-field="{escape(columns[index])}"' if field_labels and index < len(columns) else ""
        return f"<td{label}>{escape(value)}</td>"

    body = "".join("<tr>" + "".join(cell(i, v) for i, v in enumerate(row)) + "</tr>" for row in rows)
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
    return _markdown(text)


def _markdown(text, *, field_labels=False):
    blocks, table, code = [], [], False
    for raw in text.splitlines() + [""]:
        line = raw.strip()
        if not code and line.startswith("|"):
            row = [s.strip() for s in line.strip("|").split("|")]
            if not all(re.fullmatch(r":?-{3,}:?", s) for s in row):
                table.append(row)
            continue
        if table:
            blocks.append(_table(table[0], table[1:], field_labels=field_labels))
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


def _lead(text):
    """只摘现成段落，不拼接互不相干的分支，也不推断推荐或验收结果。"""
    for block in re.split(r"\n\s*\n", text.strip()):
        if block and not block.startswith(("#", "|", "```")):
            # 无小标题的旧稿也常用连续的项目符号或编号列表。
            first = re.split(r"\n(?=\s*(?:[-*]|\d+[.)、])\s+|[#|])", block, 1)[0]
            return _markdown(re.sub(r"^[-*]\s+", "", first))
    return ""


def _proposal(project, questions, individual, batch):
    count = len(questions)
    layered = project.layered_review
    links = [("plan", "推荐方案"), ("examples", "体验主线" if layered else "示例与验收")]
    choice_link = ("choices", "待决定" if individual or batch else f"待决定 {count}")
    if layered:
        links.append(choice_link)
    links.append(("modules", "功能流程"))
    if project.journey or project.flows:
        links.append(("journey", "总图"))
    if not layered:
        links.append(choice_link)
    links.append(("basis", "依据"))
    nav = "".join(f'<a href="#{key}">{name}</a>' for key, name in links)
    lead = _lead(project.positioning) or _markdown(project.positioning) or "<p>产品定位待补充。</p>"
    status, first = [], ""
    if questions:
        status.append(f'<a href="#choices">{count} 项候选待决定</a>')
        key = next(iter(questions))
        first = f'<a class="first-choice" href="#ask-{key}">先看取舍　{escape(questions[key][0])} →</a>'
    if individual:
        status.append(f'<a href="#recommendations">{len(individual)} 项默认须单独决定</a>')
        if not first:
            key = next(iter(individual))
            first = f'<a class="first-choice" href="#recommend-{key}">先看取舍　{escape(individual[key].get("决定", ""))} →</a>'
    if batch:
        status.append(f'<a href="#operations">{len(batch)} 项操作性默认待同意</a>')
    notice = "，".join(status) + "。涉及红线须明确同意。" if status else "当前没有待决定事项。"
    return (f'<nav aria-label="产品方案导航">{nav}</nav>'
            '<section id="plan"><div class="heading"><h2>推荐方案</h2>'
            '<a href="#product">完整产品说明 →</a></div>'
            f'<div class="lead">{lead}</div>{first}'
            '<p class="feedback">有异议请直接在 AI 会话中反馈，无需逐题作答。'
            f'{notice}浏览不算批准，整份方案需另行确认。</p></section>')


def _experience(project):
    """主线按标题直达同一份验收。展开体验仍不展开验证方法。"""
    anchors = {title: f"example-{i}" for i, (title, _, _) in enumerate(project.examples, 1)}
    parts = ['<section id="examples"><div class="heading"><h2>体验主线</h2>'
             '<small>点场景看预期结果</small></div><div class="examples scenes">']
    for title, body in project.scenes:
        link = f'<a href="#{anchors[title]}">{escape(title)} →</a>' if title in anchors else escape(title)
        parts.append(f'<article><h3>{link}</h3>{_markdown(body)}</article>')
    parts.append('</div>')
    if project.bet_rows:
        first = project.bet_rows[0]
        parts.append(f'<p class="bet"><a href="#bets">待验证的赌注 →</a> {escape(first.get("赌注", ""))}'
                     f'　<b>最小证据</b>　{escape(first.get("最小证据", ""))}</p>')
    if project.interactions and not project.interactions.startswith("无，"):
        parts.append('<a href="#interactions">逐项看 AI 做了什么 →</a>')
    parts.append('<details id="acceptance"><summary>查看全部验收条件</summary>')
    for i, (title, result, method) in enumerate(project.examples, 1):
        parts.append(f'<h3 id="example-{i}">{escape(title)}</h3>{_markdown(result)}'
                     + _details("验证方法", _markdown(method)))
    parts.append('<a class="back" href="#examples">返回体验主线 ↑</a></details></section>')
    return "".join(parts)


def _product_appendix(project):
    parts = []
    for title, body in project.product_sections:
        if title in {"体验主线", "验收条件"}:
            target = "examples" if title == "体验主线" else "acceptance"
            parts.append(f'<p><a href="#{target}">{title} ↑</a></p>')
        elif title == "定位":
            parts.append("<h3>定位</h3>" + _markdown(body))
        else:
            anchor = {"AI 互动": "interactions", "待验证的赌注": "bets"}.get(title)
            attr = f' id="{anchor}"' if anchor else ""
            content = _markdown(body, field_labels=bool(anchor))
            parts.append(f'<details{attr}><summary>{escape(title)}</summary>{content}</details>')
    return "".join(parts)


def _examples(text):
    # 每组首段应自带输入、动作和可观察结果。全量条件紧随其后，保留未分组的旧稿。
    groups = re.split(r"^### +(.+?)\s*$", text, flags=re.M)
    full = [_markdown(groups[0])]
    excerpts = []
    for index in range(1, len(groups), 2):
        title, body = groups[index:index + 2]
        anchor = f"example-{index // 2 + 1}"
        full.append(f'<h3 id="{anchor}">{escape(title)}</h3>' + _markdown(body))
        if len(excerpts) < 2 and (lead := _lead(body)):
            excerpts.append(f'<article><h3><a href="#{anchor}">{escape(title)} →</a></h3>{lead}</article>')
    if not excerpts and (lead := _lead(groups[0])):
        excerpts.append(f"<article>{lead}</article>")
    if not text.strip():
        return '<section id="examples"><h2>示例与验收</h2><p>验收条件待补充。</p></section>'
    if not excerpts:
        return '<section id="examples"><h2>示例与验收</h2>' + "".join(full) + "</section>"
    preview = f'<div class="examples">{"".join(excerpts)}</div>'
    return ('<section id="examples"><div class="heading"><h2>示例与验收</h2>'
            '<small>推荐方案的预期结果</small></div>' + preview +
            '<details id="acceptance"><summary>查看全部验收条件</summary>' + "".join(full) +
            '</details></section>')


def _edges(row):
    for part in re.split(r"[、,，]", row.get("下一步", "")):
        label, _, target = part.rpartition("→")
        if target.strip() not in {"", "-", "—", "无"}:
            yield label.strip(), target.strip()


def _levels(rows):
    """按最短可达步数排层；有多个入口时，保留每个入口。"""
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
    return levels


def _graph(steps, modules, *, code=None, markers=None, path=None):
    """总图和模块图共用分支与回跳。总图节点可直接打开对应的功能。"""
    rows = {row.get("步", ""): row for row in steps}
    prefix = f"step-{code}" if code else "journey-step"
    ids = {step: f"{prefix}-{i}" for i, step in enumerate(rows, 1)}
    # 先按整表确定锚点。跨图连线仍可按原步号跳转，折叠不能导致重编号。
    if path:
        rows = {step: row for step, row in rows.items() if row.get("路径") == path}
    parts = ['<div class="flow-graph">']
    for level in _levels(rows):
        parts.append('<div class="rank">')
        for step in level:
            row = rows[step]
            edges = list(_edges(row))
            kind = {"判断": "test", "结束": "end"}.get(row.get("类型"), "action")
            if not code:
                kind = "end" if not edges else ("test" if len(edges) > 1 else "action")
            refs = markers.get(ids[step], []) if markers else []
            waiting = any(ref_kind == "marker" for _, _, ref_kind in refs)
            parts.append(f'<div id="{ids[step]}" class="node {kind}{" waiting" if waiting else ""}">')
            branch_label = " · 分支" if path == "分支" else ""
            parts.append(f'<small>{escape(step)} · {escape(row.get("角色", ""))}{branch_label}</small>')
            module = row.get("模块", "")
            if not code and module in modules:
                name = escape(modules[module]["name"])
                label = "基础 · " if modules[module].get("basic") else ""
                parts.append(f'<a class="module-link" href="#flow-{module}">{label}{name}</a>')
            parts.append(f'<b>{escape(row.get("做什么", ""))}</b>')
            for key, title, ref_kind in refs:
                label = escape(title)
                if ref_kind == "marker":
                    parts.append(f'<a class="marker" href="#ask-{key}" aria-label="待决定 {key} · {label}">'
                                 f'<span aria-hidden="true">!</span><code>{key}</code>{label}</a>')
                elif ref_kind == "recommendation":
                    parts.append(f'<a class="related" href="#recommend-{key}">{label} <code>{key}</code></a>')
                else:
                    parts.append(f'<a class="related" href="#ask-{key}" aria-label="关联 {key} · {label}">'
                                 f'关联 <code>{key}</code></a>')
            for branch, target in edges:
                if target in ids:
                    href, dest = ids[target], "第 " + target + " 步"
                elif code and target in modules:
                    href, dest = "flow-" + target, modules[target]["name"]
                else:
                    continue
                parts.append(f'<a class="edge" href="#{href}">{escape(branch)} → {escape(dest)}</a>')
            parts.append("</div>")
        parts.append("</div>")
    return "".join(parts) + "</div>"


def _question(key, title, body, locations, candidate=None):
    # 第二阶段按台账集中列出候选和影响。展开或从图中跳入才比较不同做法。
    parts = []
    impact = None
    if candidate is not None:
        proposal = candidate.get("决定", "")
        summary = "推荐　" + proposal if proposal and proposal != title else title
        category = escape(candidate.get("类别", ""))
        note = " · 红线须明确同意" if category and category != "一般" else ""
        impact = re.search(r"^-\s*影响[：:][ \t]*(.+)$", body, re.M)
        parts.append(f'<details class="ask" id="ask-{key}"><summary>'
                     f'<span class="tag"><code>{key}</code> · 候选 · {category}{note}</span> '
                     f'<strong>{escape(summary)}</strong>')
        if impact:
            parts.append(f'<span class="impact">影响　{escape(impact[1])}</span>')
        parts.append(f'</summary><h3>{escape(title)}</h3>')
    else:
        parts.append(f'<article class="ask" id="ask-{key}"><h3><code>{key}</code> {escape(title)}</h3>')
    if locations:
        parts.append(_step_links(locations))
    elif candidate and category == "一般":
        parts.append('<a href="#product">查看完整定位 ↓</a>')
    for line in body.splitlines():
        if impact and line == impact[0]:
            continue
        text = re.sub(r"^[-*]\s*", "", line.strip())
        if not text:
            continue
        line_html = re.sub(r"^((?:选项\s*[A-Z0-9]+|建议)[：:])", r"<strong>\1</strong>", escape(text))
        parts.append(f"<p>{line_html}</p>")
    return "".join(parts) + ("</details>" if candidate is not None else "</article>")


def _step_links(locations):
    links = [f'<a href="#step-{code}-{index}">{escape(name)} · 第 {escape(step)} 步</a>'
             for code, name, step, index in locations]
    if not links:
        return ""
    result = f'<div class="links">{links[0]}</div>'
    if len(links) > 1:
        result += _details(f"另有 {len(links) - 1} 个关联步骤", '<div class="links">' +
                           " / ".join(links[1:]) + "</div>")
    return result


def _recommendation_label(row):
    if row.get("层级") == "方向性":
        return "方向性默认"
    if row.get("层级") == "操作性" and row.get("类别") == "一般":
        return "操作性默认"
    return "待核对层级"


def _choices(project, questions, locations, individual, batch, rec_locations):
    parts = [f'<section id="choices"><h2>待决定事项 · {len(questions) + len(individual)} 项单独决定</h2>']
    if (questions or individual) and not batch:
        parts.append('<p class="help">本轮没有可整组同意的操作性默认。</p>')
    if questions:
        parts.append('<p>以下是尚未批准的候选做法和影响。展开可比较选项、建议理由并回到流程。</p>'
                     '<p class="help">请在会话里提出异议或明确同意的范围。未表态的红线仍待决定，'
                     '同意某一项不等于确认整份方案，也不授权实际执行。</p>')
        for key, (title, body) in questions.items():
            parts.append(_question(key, title, body, locations[key], project.decisions[key]))
    elif not individual and not batch:
        parts.append('<p>暂无待决定事项。整份方案仍需你在会话中明确确认。</p>')
    if individual or batch:
        def entry(key, row):
            label = _recommendation_label(row)
            return (f'<article id="recommend-{key}"><small><code>{key}</code> · {label} · {escape(row.get("类别", ""))}</small>'
                    f'<h3>{escape(row.get("决定", ""))}</h3>'
                    f'<p>{escape(row.get("依据与影响", ""))}</p>{_step_links(rec_locations[key])}</article>')

        parts.append('<div id="recommendations">')
        if individual:
            parts.append(f'<h3>单列推荐默认 · {len(individual)} 项</h3>'
                         '<p>方向性或未分层的做法须逐项明确同意，不接受整组批准。沉默不等于批准。</p>')
            parts.extend(entry(key, row) for key, row in individual.items())
        if batch:
            parts.append(f'<details id="operations"><summary>操作性默认 · {len(batch)} 项</summary>'
                         '<p>仅以下操作性默认可在 AI 会话中一次明确同意本组，也可指出例外。'
                         '沉默不等于批准。仅限已展示的操作，不含方向性默认、候选、整份方案或实际执行授权。</p>')
            parts.extend(entry(key, row) for key, row in batch.items())
            parts.append('</details>')
        parts.append("</div>")
    return "".join(parts) + "</section>"


def _locations(modules, questions):
    """显式 ! 指定唯一的取舍点。未指定时按旅程顺序选首个引用。"""
    locations = {key: [] for key in questions}
    for code, flow in modules.items():
        for index, row in enumerate(flow["rows"], 1):
            # 同一步的普通引用和主标记指向同一位置，主标记优先。
            refs = {}
            for flag, key in re.findall(r"(!?)\b(D-\d{3})\b", row.get("红线", "")):
                refs[key] = bool(flag) or refs.get(key, False)
            for key, primary in refs.items():
                if key not in locations:
                    continue
                loc = (code, flow["name"], row.get("步", ""), index)
                if primary:
                    locations[key].insert(0, loc)
                else:
                    locations[key].append(loc)
    return locations


def _overview(journey, modules, *, compact):
    if not modules and not journey:
        return ""
    parts = ['<details id="journey" class="diagram"><summary>总体功能流程图</summary>'
             if compact else '<section id="journey"><h2>总体功能流程图</h2>']
    if journey:
        parts.append('<p class="help">点击功能名称进入模块，点击分支跳到对应步骤。</p>')
        parts.append(_graph(journey, modules))
    # 草案中尚未挂入总图的模块也要能找到。
    linked = {row.get("模块") for row in journey}
    extra = [f'<a href="#flow-{code}">{escape(flow["name"])}</a>'
             for code, flow in modules.items() if code not in linked]
    if extra:
        parts.append('<div class="links">尚未接入总图的功能　' + " / ".join(extra) + "</div>")
    parts.append(_details("查看总图中的角色和动作", _rows(journey)))
    return "".join(parts) + ('<a class="back" href="#modules">返回功能目录 ↑</a></details>'
                             if compact else "</section>")


def _diagram(flow, modules, journey, locations, markers, *, first=False):
    """目录本身就是折叠入口。基础与核心共用跳转和返回，候选不强制铺开整张图。"""
    code = flow["code"]
    actions = dict.fromkeys(row.get("做什么") for row in journey if row.get("模块") == code)
    description = "、".join(escape(action) for action in actions if action)
    count = sum(1 for refs in locations.values() if refs and refs[0][0] == code)
    status = f" · {count} 项待决定" if count else ""
    name = ("基础 · " if flow.get("basic") else "") + escape(flow["name"])
    rows = flow["rows"]
    layered = bool(rows) and all(row.get("路径") in {"主路径", "分支"} for row in rows)
    branches = sum(row.get("路径") == "分支" for row in rows)
    size = f"主路径 {len(rows) - branches} 步" if layered else f"{len(rows)} 个节点"
    if layered and branches:
        size += f" · 分支 {branches} 步"
    opened = " open" if first and layered and not flow.get("basic") else ""
    guide = "这张图未区分主路径和分支。请按箭头跳到下一步，相邻的节点不一定要依次经过。"
    if layered:
        guide = "点击分支箭头会自动展开对应步骤。" if branches else "点击箭头跳到下一步。"
    parts = [f'<details id="flow-{code}" class="diagram"{opened}><summary>'
             f'<span class="module-title">{name}</span>'
             f'<small>{size}{status}</small>'
             f'<span class="action-text">{description}</span></summary>',
             f'<p class="help">{guide}</p>']
    parts.append(_graph(rows, modules, code=code, markers=markers, path="主路径" if layered else None))
    if layered and branches:
        parts.append(f'<details class="branches"><summary>用户可见分支 · {branches} 步</summary>'
                     + _graph(rows, modules, code=code, markers=markers, path="分支") + '</details>')
    parts.append('<div class="heading"><a href="#modules">返回功能目录 ↑</a>'
                 '<a class="back" href="#journey">返回总图 ↑</a></div></details>')
    return "".join(parts)


def _product_review(project):
    questions = {key: (row.get("决定", ""), "") for key, row in project.waiting().items()}
    for title, body in project.pending:
        match = re.match(r"^(D-\d{3})\b\s*(.*)", title)
        if match and match[1] in questions:
            questions[match[1]] = (match[2] or questions[match[1]][0], body)
    by_code = {flow["code"]: flow for flow in project.flows}
    order = dict.fromkeys(row.get("模块") for row in project.journey)
    modules = {code: by_code[code] for code in dict.fromkeys([*order, *by_code]) if code in by_code}
    locations = _locations(modules, questions)
    markers = {}
    for key, refs in locations.items():
        for pos, (code, _, _, index) in enumerate(refs):
            kind = "marker" if pos == 0 else "related"
            markers.setdefault(f"step-{code}-{index}", []).append((key, questions[key][0], kind))

    overview = _overview(project.journey, modules, compact=project.stage == 2)
    ordered = sorted(modules.items(), key=lambda item: bool(item[1].get("basic")))
    if project.stage == 2:
        individual, batch = project.recommendation_groups()
        recommendations = {**individual, **batch}
        rec_locations = _locations(modules, recommendations)
        for key, refs in rec_locations.items():
            for code, _, _, index in refs:
                label = _recommendation_label(recommendations[key])
                markers.setdefault(f"step-{code}-{index}", []).append((key, label, "recommendation"))
        guards = _rows(list(project.defaults.values()))
        guard_link = '<a href="#safeguards">查看系统保障 ↓</a>' if guards else ""
        marker_help = "黄色感叹号只标需要取舍的环节。" if any(locations.values()) else ""
        choices = _choices(project, questions, locations, individual, batch, rec_locations)
        layered = project.layered_review
        result = [_proposal(project, questions, individual, batch),
                  _experience(project) if layered else _examples(project.acceptance),
                  choices if layered else "",
                  '<section id="modules"><h2>功能流程</h2>'
                  f'<p class="help">选择功能查看路径。{marker_help} {guard_link}</p>', overview]
        for i, (_, flow) in enumerate(ordered):
            result.append(_diagram(flow, modules, project.journey, locations, markers, first=not layered and i == 0))
        if guards:
            result.append('<details id="safeguards"><summary>系统保障与通用默认</summary>'
                          '<p class="help">这里列的是共用规则。只有<a href="#choices">待决定事项</a>中'
                          '列出的操作性默认可整组同意。</p>' + guards +
                          '<a class="back" href="#modules">返回功能目录 ↑</a></details>')
        result.extend(["</section>", "" if layered else choices])
        return "".join(result)

    return _recap(overview, ordered, modules, questions, locations, markers)


def _recap(overview, ordered, modules, questions, locations, markers):
    """技术与启动阶段的「回看产品流程」仍保留原有的图下说明。"""
    result = [overview]
    first_step = ""
    # 先呈现核心任务，基础功能按需展开。待决事项必须可见。
    for code, flow in ordered:
        owns = [key for key, refs in locations.items() if refs and refs[0][0] == code]
        owns.sort(key=lambda key: locations[key][0][3])
        if owns and not first_step:
            first_step = f"step-{code}-{locations[owns[0]][0][3]}"
        related = any(ref[0] == code for refs in locations.values() for ref in refs)
        status = f"{len(owns)} 项待决定" if owns else ("有关联事项" if related else "无需确认")
        heading = f'<h2>{escape(flow["name"])}</h2><small>{status}</small>'
        result.append(f'<section class="module" id="flow-{code}">')
        if flow.get("basic"):
            result.append(f'<details class="support"{" open" if owns else ""}>'
                          f'<summary>基础功能 · {escape(flow["name"])}　<small>{status}</small></summary>')
        else:
            result.append(f'<div class="heading">{heading}</div>')
        result.append(_graph(flow["rows"], modules, code=code, markers=markers))
        result.extend(_question(key, *questions[key], locations[key]) for key in owns)
        result.append('<a class="back" href="#journey">返回总图 ↑</a>')
        if flow.get("basic"):
            result.append("</details>")
        result.append("</section>")

    if questions:
        href = first_step or "ask-" + next(iter(questions))
        result.insert(1, f'<p class="help">有 {len(questions)} 项待决定。点击黄色感叹号查看取舍，'
                         f'同一编号只需决定一次。 <a href="#{href}">查看待定环节</a></p>')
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
    if current == 2:
        content = [f'<header><h1>{escape(name)}</h1><span>{escape(stage)} · 待评审</span>'
                   f'<small>只读　·　生成于 {escape(now)}</small></header>']
    else:
        content = [f'<header><small>{escape(stage)}　·　{escape(now)}</small><h1>{escape(name)}</h1>'
                   '<span class="help">请直接在 AI 会话中反馈</span></header>']
    if errors:
        content.append(_details(f"有 {len(errors)} 处检查错误，由 AI 处理", "<ul>" + "".join(errors) + "</ul>"))
    if project.confirmed_at:
        delta = _table(["变化", "内容", "上次确认", "本次"], (
            (action, kind + " · " + key, project.confirmed.get(key, {}).get("text", "—"),
             text if action != "删除" else "—") for action, kind, key, text in diff
        ))
        label = "简报已确认" if current == 2 and project.through == 1 else "上次确认"
        content.append(f'<div id="diff"><small>{label}：{escape(project.confirmed_at)}</small>'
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
        review = _product_review(project)
        content.append(review if current == 2 else _details("回看产品流程", review))
        product = (_product_appendix(project) if current == 2 and project.layered_review
                   else _document(project.context / "product.md"))
        permissions = _table(["对象", "动作", "可执行者", "允许状态", "结果状态"], (
            (entity.name, a.name, "、".join(a.roles), "、".join(a.states), a.result)
            for entity in project.entities for a in entity.actions
        ))
        rules = _table(["类别", "业务规则"], (
            (rule["category"], rule["text"]) for rule in project.rules.values()
        ))
        pages = "".join(f'<h3>{escape(page["title"])}</h3>' + _rows(page["rows"]) for page in project.pages)
        if current == 2:
            decisions = _table(["编号", "类别", "依据", "已定内容"], (
                (key, row.get("类别", ""), row.get("标签", ""), row.get("决定", ""))
                for key, row in project.decisions.items() if row.get("状态") == "已定"
            ))
            content.append('<section id="basis"><h2>方案依据</h2>'
                           '<details id="product"><summary>完整产品说明与验收条件</summary>'
                           + (product or "<p>产品说明待补充。</p>") + '</details>')
        else:
            decisions = _table(["类别", "已确认的决定"], (
                (row.get("类别", ""), row.get("决定", "")) for row in project.decisions.values()
                if row.get("状态") == "已定" and row.get("类别") != "一般"
            ))
            content.append(_details("产品方案与验收条件", product))
        decided = (f'<details id="decisions"><summary>已定内容与来源</summary>{decisions}</details>'
                   if current == 2 and decisions else _details("已确认的产品决定", decisions))
        content.extend([_details("能力和初版范围", _rows(project.capabilities)),
                        decided, _details("业务规则", rules),
                        _details("状态与权限", permissions), _details("页面与操作", pages),
                        _details("简报与授权范围", brief + auth)])
        if current == 2:
            content.append('</section>')
    css = Path(__file__).with_suffix(".css").read_text(encoding="utf-8")
    script = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
    view = ' class="review"' if current == 2 else ""
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(name)} · 立项评审</title><style>{css}</style></head>'
            f'<body><main{view}>{"".join(content)}</main><script>{script}</script></body></html>\n')
