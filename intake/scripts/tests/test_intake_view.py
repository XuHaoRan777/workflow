"""离线立项评审页。测试只在临时样例中更改方案。"""
import os
from pathlib import Path

from ..intake_view import render_html
from .test_intake import IntakeTestCase, edit, intake


class IntakeViewTests(IntakeTestCase):
    def setUp(self):
        super().setUp()
        self.project = intake.Project(self.root)
        self.project.header["阶段"] = "2 产品方案"

    def page(self):
        return render_html(self.project, [], "2026-12-22 10:00", [])

    def pending(self):
        self.project.decisions["D-001"]["状态"] = "待你定"
        self.project.pending = [("D-001 要为读者保留多久？", """- 情境：甲预约了最后一本，乙在等。
- 选项 A：只保留一天，乙更早拿到书。
- 选项 B：保留两天，甲的时间更宽裕。
- 建议：小区周末人多，优先周转。
- 影响：同时改变到期提示和库存释放时间。""")]

    def shared_decision(self):
        self.pending()
        # 文件顺序与旅程相反，两个模块都受同一选择影响。
        self.project.flows.append({"code": "HOLD", "name": "到期提醒", "rows": [
            {"步": "1", "类型": "结束", "角色": "系统", "做什么": "提醒取书",
             "下一步": "-", "能力": "-", "红线": "D-001"},
        ]})
        self.project.journey[0]["模块"] = "HOLD"

    def test_one_central_candidate_and_one_marker_in_journey_order(self):
        self.shared_decision()
        page = self.page()
        first = page.index('id="flow-HOLD"')
        second = page.index('id="flow-LOAN"')
        question = page.index('id="ask-D-001"')
        self.assertLess(first, second)
        self.assertLess(second, page.index('id="choices"'))
        self.assertLess(page.index('id="choices"'), question)
        self.assertEqual(page.count('id="ask-D-001"'), 1)
        self.assertEqual(page.count('class="marker"'), 1)
        self.assertIn('class="marker" href="#ask-D-001"', page[first:second])
        self.assertIn('class="related" href="#ask-D-001"', page[second:])
        self.assertIn("另有 1 个关联步骤", page[question:])
        self.assertIn("<h3>要为读者保留多久？</h3>", page[question:])
        summary = page[question:page.index("</summary>", question)]
        for fragment in ("候选", "承诺", "红线须明确同意", "预约后 48 小时", "库存释放时间"):
            self.assertIn(fragment, summary)
        self.assertEqual(page.count("库存释放时间"), 1)
        self.assertNotIn("选项 A", summary)
        for fragment in ("甲预约了最后一本", "选项 A", "只保留一天", "选项 B", "保留两天", "优先周转", "库存释放时间"):
            self.assertIn(fragment, page[question:])

    def test_safeguards_do_not_look_like_a_batch_approval(self):
        self.pending()
        page = self.page()
        self.assertIn("本轮没有可整组同意的操作性默认", page.split('id="choices"', 1)[1])
        guards = page.split('id="safeguards"', 1)[1].split("</details>", 1)[0]
        self.assertIn('只有<a href="#choices">待决定事项</a>中列出的操作性默认可整组同意', guards)
        self.assertNotIn('id="operations"', page)

    def test_overview_uses_product_text_and_two_group_examples_before_any_graph(self):
        path = self.context / "product.md"
        edit(path, "## 验收条件", """## 验收条件

以下为验收数据。

### 预约

**挑选图书。** 预约一本书，库存减少。

无库存时禁止预约。

### 取书

出示预约信息，管理员交书。

### 归还

还书时恢复库存。""")
        self.project = intake.Project(self.root)
        self.project.header["阶段"] = "2 产品方案"
        page = self.page()
        preview = page[page.index('id="plan"'):page.index('id="acceptance"')]
        for fragment in ("社区图书角", "无需逐题作答", "浏览不算批准", "整份方案需另行确认",
                         "预约一本书，库存减少", "管理员交书", 'href="#example-2"'):
            self.assertIn(fragment, preview)
        for fragment in ("无库存时禁止预约", "还书时恢复库存", "以下为验收数据"):
            self.assertNotIn(fragment, preview)
            self.assertIn(fragment, page[page.index('id="acceptance"'):page.index('id="modules"')])
        self.assertLess(page.index('id="examples"'), page.index('id="journey"'))
        self.assertIn('id="example-2"', page)

    def test_flat_examples_and_incomplete_drafts_do_not_invent_content(self):
        self.pending()
        self.project.decisions["D-001"]["类别"] = "一般"
        self.project.journey.clear()
        self.project.flows.clear()
        page = self.page()
        self.assertIn("两人同时预约仅剩的一本书", page[:page.index('id="acceptance"')])
        self.assertNotIn('href="#journey"', page)
        self.assertNotIn('href="#step-', page)
        self.assertIn('id="ask-D-001"', page)
        self.assertNotIn("红线须明确同意", page[page.index('id="ask-D-001"'):])
        self.project.positioning = self.project.acceptance = ""
        page = self.page()
        self.assertIn("产品定位待补充", page)
        self.assertIn("验收条件待补充", page)
        self.assertNotIn('href="#example-', page)
        self.project.acceptance = "| 操作 | 结果 |\n| --- | --- |\n| 交书 | 可借数量减少 |"
        page = self.page()
        self.assertIn("可借数量减少", page[page.index('id="examples"'):page.index('id="modules"')])

    def test_product_recap_does_not_replace_later_stage_pages(self):
        self.shared_decision()
        self.project.flows[-1]["basic"] = True
        for stage, heading in (("3 技术方案", "技术方案"), ("4 workflow 适配与启动", "启动计划")):
            self.project.header["阶段"] = stage
            page = self.page()
            self.assertLess(page.index(f"<h2>{heading}"), page.index("回看产品流程"))
            self.assertNotIn('<nav ', page)
            self.assertNotIn('id="choices"', page)
            self.assertIn('<details class="support" open>', page)
            self.assertIn('id="ask-D-001"', page)

    def test_overview_draws_alternatives_and_return_paths_before_module_graphs(self):
        self.shared_decision()
        self.project.journey[0]["下一步"] = "办理→2、取消→3"
        self.project.journey[1]["下一步"] = "返回→1"
        self.project.journey.append({"步": "3", "角色": "读者", "做什么": "退出", "模块": "-", "下一步": "-"})
        page = self.page()
        graph = page[page.index('id="journey"'):page.index('id="flow-HOLD"')]
        self.assertIn("总体功能流程图", graph)
        self.assertEqual(graph.count('class="rank"'), 2)
        self.assertIn('class="module-link" href="#flow-HOLD"', graph)
        self.assertIn('href="#journey-step-2">办理 → 第 2 步', graph)
        self.assertIn('href="#journey-step-3">取消 → 第 3 步', graph)
        self.assertIn('href="#journey-step-1">返回 → 第 1 步', graph)
        self.assertNotIn('class="marker"', graph)

    def test_explicit_decision_keeps_support_compact_and_overrides_earlier_reference(self):
        path = self.context / "flows.md"
        edit(path, "## LOAN 借阅", "## LOAN 借阅 [基础]")
        edit(path, "| 超时自动取消 | D-001 |", "| 超时自动取消 | !D-001 |")
        self.project = intake.Project(self.root)
        self.project.header["阶段"] = "2 产品方案"
        self.shared_decision()
        self.assertEqual(self.project.flows[0]["name"], "借阅")
        self.assertTrue(self.project.flows[0]["basic"])
        page = self.page()
        second = page.index('id="flow-LOAN"')
        self.assertIn('class="related" href="#ask-D-001"', page[:second])
        self.assertIn('href="#step-LOAN-7">借阅 · 第 7 步', page[second:])
        self.assertIn('<details id="flow-LOAN" class="diagram"><summary>', page)
        self.assertIn("基础 · 借阅", page[second:])
        self.assertIn("1 项待决定", page[second:])
        self.assertEqual(page.count('class="marker"'), 1)
        self.assertIn('class="marker" href="#ask-D-001"', page[second:])
        self.assertIn('id="ask-D-001"', page[second:])
        self.project.decisions["D-001"]["状态"] = "已定"
        page = self.page()
        self.assertNotIn("1 项待决定", page)
        self.assertNotIn('href="#ask-D-001"', page)

    def test_repeated_reference_on_same_step_is_not_another_location(self):
        self.shared_decision()
        for cell in ("D-001、!D-001", "!D-001、D-001"):
            with self.subTest(cell=cell):
                self.project.flows[0]["rows"][6]["红线"] = cell
                page = self.page()
                self.assertIn('class="marker"', page[page.index('id="flow-LOAN"'):])
                self.assertEqual(page.count('class="related"'), 1)
                self.assertIn("另有 1 个关联步骤", page)

    def test_feedback_stays_in_the_conversation_at_every_stage(self):
        self.shared_decision()
        for stage in intake.STAGES:
            with self.subTest(stage=stage):
                self.project.header["阶段"] = stage
                page = self.page()
                self.assertIn("直接在 AI 会话中反馈", page)
                self.assertNotRegex(page, r"(?i)<(?:form|input|button|textarea|select|label)\b|contenteditable")
                for fragment in ("#opinion", "整理意见", "生成评审意见", "复制意见", "撤回选择",
                                 "对这个环节提意见", "navigator.clipboard", "showDraft"):
                    self.assertNotIn(fragment, page)

    def browser(self):
        try:
            from playwright.sync_api import Error, sync_playwright
        except ImportError:
            self.skipTest("交互测试需要 Playwright")
        # Chromium 在 Windows 上可能把启动日志放进工作目录。
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.tmp)
        engine = sync_playwright().start()
        self.addCleanup(engine.stop)
        try:
            browser = engine.chromium.launch()
        except Error as exc:
            if "Executable doesn't exist" in str(exc):
                self.skipTest("未安装 Playwright Chromium")
            raise
        self.addCleanup(browser.close)
        return browser

    def test_cross_module_navigation_and_numbering_in_offline_browser(self):
        self.shared_decision()
        self.project.flows[0]["basic"] = True
        view = self.tmp / "view.html"
        view.write_text(self.page(), encoding="utf-8")
        browser = self.browser()
        for width in (360, 1366):
            page = browser.new_page(offline=True, viewport={"width": width, "height": 768})
            page.set_default_timeout(3000)
            errors = []
            page.on("pageerror", lambda error: errors.append(error))
            page.goto(view.as_uri())
            self.assertEqual(page.locator("input, button, textarea, select, form, [contenteditable]").count(), 0)
            self.assertEqual(page.locator(".marker code").all_text_contents(), ["D-001"])
            self.assertEqual(page.locator(".related code").all_text_contents(), ["D-001"])
            self.assertEqual(page.locator(".diagram[open], .ask[open]").count(), 0)
            self.assertFalse(page.locator(".node").first.is_visible())
            self.assertTrue(page.locator(".impact").is_visible())
            page.locator('nav a[href="#journey"]').click()
            page.wait_for_selector("#journey svg path[d]", state="attached")
            page.locator("#journey .edge").click()
            self.assertTrue(page.url.endswith("#journey-step-2"))
            self.assertFalse(page.locator("#step-LOAN-1").is_visible())
            page.locator('#journey a[href="#flow-LOAN"]').click()
            self.assertTrue(page.url.endswith("#flow-LOAN"))
            self.assertTrue(page.locator("#step-LOAN-1").is_visible())
            page.locator("#step-LOAN-1 .edge").first.click()
            self.assertTrue(page.url.endswith("#step-LOAN-2"))
            graph = page.locator("#flow-LOAN .flow-graph")
            expected_edges = graph.evaluate("""g => [...g.querySelectorAll('.edge')].filter(edge =>
                edge.closest('.rank').nextElementSibling === document.getElementById(edge.hash.slice(1)).parentElement
            ).length""")
            self.assertGreater(expected_edges, 0)
            self.assertEqual(graph.locator("svg path").get_attribute("d").count("M"), expected_edges)
            page.locator("#flow-LOAN .related").click()
            self.assertTrue(page.url.endswith("#ask-D-001"))
            self.assertEqual(page.locator(".ask summary code").all_inner_texts(), ["D-001"])
            self.assertIn("选项 A：只保留一天", page.locator(".ask").inner_text())
            page.locator(".return-step").click()
            self.assertTrue(page.url.endswith("#step-LOAN-7"))
            page.locator("#flow-LOAN .related").click()
            page.locator('#ask-D-001 a[href="#step-HOLD-1"]').click()
            self.assertTrue(page.url.endswith("#step-HOLD-1"))
            page.locator("#flow-HOLD .marker").click()
            self.assertTrue(page.url.endswith("#ask-D-001"))
            self.assertEqual(page.locator(".return-step").count(), 0)
            page.locator("#flow-LOAN > summary").click()
            page.locator("#ask-D-001 details summary").click()
            page.locator('#ask-D-001 a[href="#step-LOAN-7"]').click()
            self.assertTrue(page.url.endswith("#step-LOAN-7"))
            self.assertTrue(page.locator("#step-LOAN-7").is_visible())
            page.locator("#flow-LOAN .back").click()
            self.assertTrue(page.url.endswith("#journey"))
            page.locator("#journey details summary").click()
            self.assertTrue(page.locator("#journey table").is_visible())
            page.locator('nav a[href="#modules"]').click()
            self.assertEqual(page.locator(".diagram[open]").count(), 0)
            page.locator('nav a[href="#plan"]').click()
            self.assertEqual(page.evaluate("window.scrollY"), 0)
            self.assertLess(page.locator("#plan .lead").bounding_box()["y"], 300)
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
            self.assertEqual(errors, [])
            self.assertEqual(self.project.decisions["D-001"]["状态"], "待你定")
            page.close()

    def test_examples_and_direct_fragment_open_hidden_ancestors_without_overflow(self):
        self.pending()
        self.project.acceptance = "### 读者预约\n\n填书名就能预约。\n\n### 管理员取书\n\n库存变动可查。"
        view = self.tmp / "view.html"
        view.write_text(self.page(), encoding="utf-8")
        browser = self.browser()
        for width in (320, 390, 1366):
            page = browser.new_page(offline=True, viewport={"width": width, "height": 768})
            page.set_default_timeout(3000)
            page.goto(view.as_uri())
            self.assertLess(page.locator("#plan .lead").bounding_box()["y"], 360)
            self.assertLess(page.locator(".examples article").first.bounding_box()["y"], 768)
            self.assertFalse(page.locator("#example-2").is_visible())
            page.locator('a[href="#example-2"]').click()
            for target in ("example-2", "step-LOAN-7", "ask-D-001", "product"):
                if target != "example-2":
                    page.goto(view.as_uri() + "#" + target)
                    page.reload()
                position = page.locator("#" + target).bounding_box()
                nav = page.locator("nav").bounding_box()
                self.assertGreaterEqual(position["y"], nav["y"] + nav["height"] - 1)
                self.assertLess(position["y"], 768)
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
            page.close()

    def test_main_path_branch_and_safeguard_navigation_in_offline_browser(self):
        self.pending()
        rows = self.project.flows[0]["rows"]
        for row in rows:
            row["路径"] = "分支" if row["步"] in {"7", "8", "9"} else "主路径"
        self.project.recommended_ids.add("D-003")
        self.project.decisions["D-003"].update(标签="推荐默认", 状态="待你定", 依据与影响="由值班人员办理 <取书>")
        view = self.tmp / "view.html"
        view.write_text(self.page(), encoding="utf-8")
        browser = self.browser()
        for width in (320, 390, 1440):
            page = browser.new_page(offline=True, viewport={"width": width, "height": 800})
            page.set_default_timeout(3000)
            errors = []
            page.on("pageerror", lambda error: errors.append(error))
            page.goto(view.as_uri())
            def landed(target, section):
                self.assertTrue(page.url.endswith("#" + target))
                page.wait_for_selector(f'nav a[aria-current][href="#{section}"]')
                top = page.locator("#" + target).bounding_box()["y"]
                nav = page.locator("nav").bounding_box()
                self.assertGreaterEqual(top, nav["y"] + nav["height"] - 1)
                self.assertLess(top, 800)
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)

            self.assertEqual(page.locator(".node:visible").count(), 7)
            self.assertEqual(page.locator("#flow-LOAN .node").count(), 10)
            self.assertFalse(page.locator("#step-LOAN-7").is_visible())
            self.assertFalse(page.locator("#safeguards table").is_visible())
            self.assertEqual(page.locator(".marker code").all_text_contents(), ["D-001"])
            self.assertEqual(page.locator("#recommendations article").count(), 1)
            self.assertIn("由值班人员办理 <取书>", page.locator("#recommendations").inner_text())
            self.assertEqual(page.locator("取书").count(), 0)
            other = page.locator('nav a[href="#basis"]')
            other.hover()
            color = "a => getComputedStyle(a).backgroundColor"
            self.assertNotEqual(other.evaluate(color), page.locator("nav [aria-current]").evaluate(color))
            page.locator(".first-choice").click()
            landed("ask-D-001", "choices")
            page.locator('#ask-D-001 a[href="#step-LOAN-7"]').click()
            landed("step-LOAN-7", "modules")
            self.assertEqual(page.evaluate("document.activeElement.id"), "step-LOAN-7")
            self.assertEqual(page.locator(".branches[open]").count(), 1)
            page.locator("#step-LOAN-7 .marker").click()
            landed("ask-D-001", "choices")
            page.locator('nav a[href="#modules"]').click()
            self.assertEqual(page.locator("#modules details[open]").count(), 0)
            page.locator("#flow-LOAN > summary").click()
            page.locator('#step-LOAN-4 a[href="#step-LOAN-7"]').click()
            landed("step-LOAN-7", "modules")
            page.reload()
            landed("step-LOAN-7", "modules")
            page.locator('#step-LOAN-5 a[href="#recommend-D-003"]').click()
            landed("recommend-D-003", "choices")
            page.locator('#recommend-D-003 a[href="#step-LOAN-5"]').click()
            landed("step-LOAN-5", "modules")
            page.locator('a[href="#safeguards"]').click()
            landed("safeguards", "modules")
            self.assertTrue(page.locator("#safeguards table").is_visible())
            page.locator("#safeguards .back").click()
            self.assertFalse(page.locator("#safeguards table").is_visible())
            other.click()
            page.locator("#decisions summary").click()
            page.wait_for_selector('nav [aria-current][href="#basis"]')
            if width < 650:
                # 窄屏正文独占一行，不在编号、类别、来源右边挤成一列。
                text = page.locator("#decisions td").nth(3).bounding_box()
                table = page.locator("#decisions table").bounding_box()
                self.assertGreater(text["width"], table["width"] * .95)
            self.assertEqual(errors, [])
            page.close()

    def test_three_scenes_before_decisions_and_folded_evidence_in_browser(self):
        edit(self.context / "product.md", "## 验收条件", """## 体验主线
### 先查
我看到只剩一本。
### 再约
我拿到了预约单。
### 取书
我拿到了书。
## AI 互动
| 操作 | AI 实际工作 | 用户能感知什么 | 规则与兜底 |
| --- | --- | --- | --- |
| 查书 | 按问题改写简介 | 读到 <简介> | 不改库存 |
## 待验证的赌注
| 赌注 | 最小证据 | 如何判断 | 证据局限 |
| --- | --- | --- | --- |
| 简介有用 | 对照两次查询 | 找错书就调整 | 不能推算借阅率 |
## 验收条件
### 取书
状态变成借阅中。
#### 验证方法
模拟管理员确认交书。
### 再约
预约后可见取书凭据。
#### 验证方法
核对剩余量为零。
### 先查
书名与库存可见。
#### 验证方法""")
        self.project = intake.Project(self.root)
        self.project.header["阶段"] = "2 产品方案"
        self.pending()
        view = self.tmp / "view.html"
        view.write_text(self.page(), encoding="utf-8")
        browser = self.browser()
        for width in (360, 1366):
            page = browser.new_page(offline=True, viewport={"width": width, "height": 800})
            page.set_default_timeout(3000)
            errors = []
            page.on("pageerror", lambda error: errors.append(error))
            page.goto(view.as_uri())
            self.assertEqual(page.locator(".scenes article:visible").count(), 3)
            self.assertTrue(page.locator("#choices").bounding_box()["y"] < page.locator("#modules").bounding_box()["y"])
            self.assertEqual(page.locator("details[open]").count(), 0)
            self.assertIn("对照两次查询", page.locator("#examples").inner_text())
            page.locator(".scenes a").last.click()
            self.assertTrue(page.url.endswith("#example-1"))
            self.assertTrue(page.get_by_text("状态变成借阅中。").is_visible())
            method = page.get_by_text("模拟管理员确认交书。")
            self.assertFalse(method.is_visible())
            page.locator("#acceptance details summary").first.click()
            self.assertTrue(method.is_visible())
            self.assertFalse(page.get_by_text("核对剩余量为零。").is_visible())
            page.locator('a[href="#interactions"]').click()
            self.assertIn("读到 <简介>", page.locator("#interactions").inner_text())
            page.locator('a[href="#bets"]').click()
            self.assertTrue(page.get_by_text("不能推算借阅率").is_visible())
            if width < 650:
                for table in ("#interactions", "#bets"):
                    col = page.locator(table + " td").nth(1)
                    self.assertGreater(col.bounding_box()["width"], width * .75)
                    self.assertEqual(col.evaluate("el => getComputedStyle(el,'::before').content"),
                                     '"' + col.get_attribute("data-field") + '"')
            page.locator(".first-choice").click()
            page.locator('#ask-D-001 a[href^="#step-"]').first.click()
            self.assertTrue(page.locator("#step-LOAN-7").is_visible())
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
            self.assertEqual(errors, [])
            page.close()

    def test_resolved_and_withdrawn_decisions_are_not_questions(self):
        self.project.decisions["D-004"]["状态"] = "已撤回"
        page = self.page()
        self.assertIn('id="flow-LOAN"', page)
        self.assertNotRegex(page, r'(href="#|id=")ask-D-\d+')
        self.assertNotRegex(page, r'<(?:script|link)\b[^>]*(?:src|href)="https?://')

    def test_text_and_option_content_cannot_insert_html(self):
        self.pending()
        text = '备注</script><img src=x onerror="alert(1)">'
        self.project.positioning = text
        self.project.acceptance = "### " + text + "\n\n" + text
        self.project.decisions["D-001"]["决定"] = text
        self.project.flows[0]["rows"][0]["做什么"] = text
        title, body = self.project.pending[0]
        self.project.pending[0] = (title, body.replace("只保留一天", text))
        page = self.page()
        self.assertNotIn("<img src=x", page)
        self.assertIn("&lt;img", page)

    def test_changes_show_previous_and_current_commitment(self):
        self.project.confirmed_at = "2026-12-21 09:00"
        self.project.confirmed["D-001"] = {"kind": "红线", "text": "原来保留两天"}
        diff = [("改动", "红线", "D-001", "现改为一天")]
        page = render_html(self.project, [], "2026-12-22 10:00", diff)
        self.assertIn("原来保留两天", page)
        self.assertIn("现改为一天", page)

    def test_stage_specific_review_material(self):
        (self.root / "brief.md").write_text("# 产品简报\n\n方便居民线下借书。", encoding="utf-8")
        (self.context / "technical.md").write_text("# 技术方案\n\n## 主目录\n\nreader-app/", encoding="utf-8")
        for stage, expected in (
            ("1 产品简报", ("方便居民线下借书", "字段长度与格式")),
            ("3 技术方案", ("reader-app/",)),
            ("4 workflow 适配与启动", (self.target.as_posix(), "线内本地提交")),
        ):
            with self.subTest(stage=stage):
                self.project = intake.Project(self.root)
                self.project.header["阶段"] = stage
                self.project.header["AI 定范围"] = "字段长度与格式"
                self.project.pack["STANDING_AUTHORIZATION"] = "线内本地提交"
                page = self.page()
                for value in expected:
                    self.assertIn(value, page)
                if self.project.stage >= 3:
                    self.assertIn('id="config"', page)
