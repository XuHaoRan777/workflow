"""离线立项评审页。测试只在临时样例中更改方案。"""
import os
from pathlib import Path

from ..intake_view import render_html
from .test_intake import IntakeTestCase, intake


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

    def test_one_question_per_decision_after_its_first_flow_in_journey_order(self):
        self.shared_decision()
        page = self.page()
        first = page.index('id="flow-HOLD"')
        second = page.index('id="flow-LOAN"')
        question = page.index('id="ask-D-001"')
        self.assertLess(page.index('class="flow-graph', first), question)
        self.assertLess(question, second)
        self.assertEqual(page.count('id="ask-D-001"'), 1)
        for block in (page[first:question], page[second:]):
            self.assertRegex(block, r'<a\b[^>]*href="#ask-D-001"[^>]*>(?:(?!</a>)[\s\S])*!.*>D-001<')
        self.assertIn("<h3><code>D-001</code> 要为读者保留多久？</h3>", page[question:second])
        for fragment in ("甲预约了最后一本", "选项 A", "只保留一天", "选项 B", "保留两天", "优先周转", "库存释放时间"):
            self.assertIn(fragment, page[question:second])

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

    def test_cross_module_navigation_and_numbering_in_offline_browser(self):
        try:
            from playwright.sync_api import Error, sync_playwright
        except ImportError:
            self.skipTest("交互测试需要 Playwright")
        self.shared_decision()
        view = self.tmp / "view.html"
        view.write_text(self.page(), encoding="utf-8")
        # Chromium 在 Windows 上可能把启动日志放进工作目录。
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.tmp)
        with sync_playwright() as engine:
            try:
                browser = engine.chromium.launch()
            except Error as exc:
                if "Executable doesn't exist" in str(exc):
                    self.skipTest("未安装 Playwright Chromium")
                raise
            page = browser.new_page(offline=True, viewport={"width": 360, "height": 850})
            page.set_default_timeout(3000)
            errors = []
            page.on("pageerror", lambda error: errors.append(error))
            page.goto(view.as_uri())
            self.assertEqual(page.locator("input, button, textarea, select, form, [contenteditable]").count(), 0)
            self.assertEqual(page.locator(".marker code").all_inner_texts(), ["D-001", "D-001"])
            page.locator('#journey a[href="#flow-LOAN"]').click()
            self.assertTrue(page.url.endswith("#flow-LOAN"))
            page.locator("#step-LOAN-1 .edge").first.click()
            self.assertTrue(page.url.endswith("#step-LOAN-2"))
            self.assertTrue(page.locator("#flow-LOAN svg path").get_attribute("d"))
            page.locator("#flow-LOAN .marker").click()
            self.assertTrue(page.url.endswith("#ask-D-001"))
            self.assertEqual(page.locator(".ask h3 code").all_inner_texts(), ["D-001"])
            self.assertIn("选项 A：只保留一天", page.locator(".ask").inner_text())
            page.locator('#ask-D-001 a[href="#step-HOLD-1"]').click()
            self.assertTrue(page.url.endswith("#step-HOLD-1"))
            page.locator("#flow-HOLD .marker").click()
            self.assertTrue(page.url.endswith("#ask-D-001"))
            page.locator('#ask-D-001 a[href="#step-LOAN-7"]').click()
            self.assertTrue(page.url.endswith("#step-LOAN-7"))
            page.locator("#journey summary").click()
            self.assertTrue(page.locator("#journey table").is_visible())
            self.assertEqual(errors, [])
            self.assertEqual(self.project.decisions["D-001"]["状态"], "待你定")
            browser.close()

    def test_resolved_and_withdrawn_decisions_are_not_questions(self):
        self.project.decisions["D-004"]["状态"] = "已撤回"
        page = self.page()
        self.assertIn('id="flow-LOAN"', page)
        self.assertNotRegex(page, r'(href="#|id=")ask-D-\d+')
        self.assertNotRegex(page, r'<(?:script|link)\b[^>]*(?:src|href)="https?://')

    def test_text_and_option_content_cannot_insert_html(self):
        self.pending()
        text = '备注</script><img src=x onerror="alert(1)">'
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
