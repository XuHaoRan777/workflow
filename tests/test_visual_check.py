"""在本地 Chromium 里直接运行提示词中的脚本，页面和数据均在内存里。"""
import re
import unittest
from pathlib import Path

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None


SOURCE = (Path(__file__).resolve().parents[1] / "tool/visual-check.md").read_text(encoding="utf-8")


def snippet(heading):
    section = SOURCE.split("## " + heading + "\n", 1)[1].split("\n## ", 1)[0]
    return re.search(r"```js\n(.*?)\n```", section, re.DOTALL).group(1)


@unittest.skipUnless(sync_playwright, "视觉回归需安装 Python Playwright 和 Chromium")
class VisualCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scan = snippet("三 实现页")
        cls.check = "([expected, reports, strict]) => (" + snippet("四 实现页断言") + ")(expected, reports, strict)"
        engine = sync_playwright().start()
        cls.addClassCleanup(engine.stop)
        if not Path(engine.chromium.executable_path).is_file():
            raise unittest.SkipTest("未安装 Playwright Chromium")
        cls.browser = engine.chromium.launch(headless=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = self.browser.new_page(viewport={"width": 769, "height": 900})
        self.addCleanup(self.page.close)
        self.page.route("**/*", lambda route: route.fulfill(content_type="text/html", body="<button>详情</button>"))
        self.page.goto("https://fixture.invalid/items")
        self.expected = {"url": "/items", "state": "列表", "viewport": "769×900"}

    def report(self):
        return {**self.page.evaluate(self.scan), "state": "列表"}

    def judge(self, reports, expected=None, strict=()):
        return self.page.evaluate(self.check, [[self.expected] if expected is None else expected, reports, list(strict)])

    def test_checked_viewports_and_states_cannot_go_missing(self):
        report = self.report()
        self.assertEqual(self.judge([report]), [])
        second = {**self.expected, "viewport": "768×900"}
        with self.assertRaisesRegex(Error, "缺测"):
            self.judge([report], [self.expected, second])
        self.page.set_viewport_size({"width": 768, "height": 900})
        self.assertEqual(self.judge([report, self.report()], [self.expected, second]), [])
        for bad in ([], [report, report], [{**report, "state": "空"}], [{**report, "url": "/login"}],
                    [{**report, "hiddenInScroll": None}], [{**report, "texts": 0}]):
            with self.subTest(bad=bad), self.assertRaises(Error):
                self.judge(bad)
        with self.assertRaisesRegex(Error, "清单为空"):
            self.judge([], [])

    def test_nested_table_hides_actions_even_without_page_scroll(self):
        self.page.set_content("""
            <h1>列表</h1>
            <div style="overflow:auto;width:700px">
              <div style="overflow:auto;width:1000px">
                <div style="width:1100px"><button style="margin-left:870px">详情</button></div>
              </div>
            </div>""")
        report = self.report()
        self.assertIsNone(report["hScroll"])
        self.assertEqual(report["hiddenInScrollCount"], 1)
        with self.assertRaisesRegex(Error, "hiddenInScroll"):
            self.judge([report])

    def test_page_overflow_and_opt_in_checks(self):
        with self.assertRaisesRegex(Error, "未启用 smallTouch"):
            self.judge([self.report()], strict=["smallTouch"])
        touch_scan = self.scan.replace("minTouch: 0,", "minTouch: 44,")
        report = {**self.page.evaluate(touch_scan), "state": "列表"}
        with self.assertRaisesRegex(Error, "smallTouch ×1"):
            self.judge([report], strict=["smallTouch"])
        self.page.set_content('<div style="width:1100px">列表</div>')
        with self.assertRaisesRegex(Error, "hScroll"):
            self.judge([self.report()])
        self.page.set_content('<div style="width:10px;white-space:nowrap;overflow:hidden">列表内容</div>')
        report = self.report()
        self.assertIn("cutText", self.judge([report])[0])
        with self.assertRaisesRegex(Error, "cutText"):
            self.judge([report], strict=["cutText"])
