"""直接运行 visual-check.md 的样例。浏览器用本地页面，命令测试无需安装 Oil。"""
import json
import re
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None


SOURCE = (Path(__file__).resolve().parents[1] / "tool/visual-check.md").read_text(encoding="utf-8")


def snippet(heading, index=0, language="js"):
    section = SOURCE.split("## " + heading + "\n", 1)[1].split("\n## ", 1)[0]
    return re.findall(r"```" + language + r"\n(.*?)\n```", section, re.DOTALL)[index]


class OilExampleTests(unittest.TestCase):
    def test_preview_size_and_image_only_stitch(self):
        manifest = json.loads(snippet("五 Oil 专项", language="json"))
        html, images, url = map(shlex.split, snippet("五 Oil 专项", language="text").splitlines())
        self.assertEqual(manifest["nativeViewport"], "1440x900")
        for args in (html, url):
            self.assertEqual(args[args.index("--size") + 1], manifest["nativeViewport"])
        self.assertIn("--thumb", html)
        self.assertNotIn("--thumb", images)
        self.assertEqual(images.count("--stitch"), 2)
        self.assertNotIn("--size", images)

    def test_motion_requires_fresh_evidence_for_the_requested_action(self):
        namespace = {}
        exec(snippet("五 Oil 专项", language="python"), namespace)
        url = "http://localhost:3000/items"
        action = "click:#open"
        with tempfile.TemporaryDirectory() as tmp, patch("subprocess.run") as run:
            def check(name):
                return namespace["check_motion"]("motion_check.mjs", url, "390x844", action, Path(tmp) / name)

            # 目录联接下脚本可能返回 0，却根本没有运行。
            with self.assertRaises(FileNotFoundError):
                check("empty")
            self.assertIn("--preserve-symlinks-main", run.call_args.args[0])
            self.assertTrue(run.call_args.kwargs["check"])

            def write_result(args, **kwargs):
                out = Path(args[args.index("--out") + 1])
                sheet = out / "action.png"
                if out.name != "missing":
                    sheet.write_bytes(b"fixture")
                report = {"url": url, "viewport": "390x844", "actions": [{"action": action, "sheet": str(sheet)}]}
                if out.name == "wrong-action":
                    report["actions"][0]["action"] = "click:#other"
                if out.name == "wrong-viewport":
                    report["viewport"] = "1440x900"
                if out.name == "wrong-page":
                    report["url"] = url + "/other"
                (out / "report.json").write_text(json.dumps(report), encoding="utf-8")

            run.side_effect = write_result
            for case in ("missing", "wrong-action", "wrong-viewport", "wrong-page"):
                with self.subTest(case=case), self.assertRaises(ValueError):
                    check(case)
            self.assertEqual(check("verified")["url"], url)
            with self.assertRaises(FileExistsError):
                check("verified")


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

    def test_breakpoint_and_both_neighbours_catch_single_pixel_overflow(self):
        widths = self.page.evaluate(
            "() => {" + snippet("四 实现页断言", 1) + "return visualWidths(1440, [768, 768]);}"
        )
        self.assertCountEqual(widths, [1440, 767, 768, 769])
        expected = [{**self.expected, "viewport": f"{w}×900"} for w in widths]
        for bad in (767, 768, 769):
            with self.subTest(width=bad):
                self.page.set_content(f"<style>@media (width:{bad}px) {{ main {{width:950px}} }}</style>"
                                      "<main><button>详情</button></main>")
                reports = []
                for width in widths:
                    self.page.set_viewport_size({"width": width, "height": 900})
                    reports.append(self.report())
                with self.assertRaisesRegex(Error, f"{bad}×900.*hScroll"):
                    self.judge(reports, expected)

    def test_transparent_ancestor_and_inactive_controls(self):
        self.page.set_content('<div style="opacity:0"><button>详情</button></div>')
        with self.assertRaisesRegex(Error, "未检测到文字"):
            self.judge([self.report()])
        for attr in ('style="opacity:0"', 'inert'):
            with self.subTest(attr=attr):
                self.page.set_content(f"""
                    <h1>列表</h1><section {attr}>
                      <div style="width:80px;overflow:hidden">
                        <button style="margin-left:200px">未展开</button>
                      </div>
                    </section>""")
                self.assertEqual(self.judge([self.report()]), [])

    def test_critical_action_requires_visible_target_and_actual_result(self):
        check = snippet("四 实现页断言", 2)
        for css in ("opacity:0", "position:absolute;left:-120px"):
            with self.subTest(css=css):
                self.page.set_content(f'<h1>列表</h1><div style="{css}"><button>详情</button></div>')
                with self.assertRaisesRegex(Error, "操作不可见"):
                    self.page.locator("button").evaluate(check)
        self.page.set_content("""
            <button onclick="document.querySelector('dialog').showModal()">详情</button>
            <dialog>详情内容</dialog><div style="position:fixed;inset:0;background:white"></div>""")
        button = self.page.locator("button")
        dialog = self.page.locator("dialog")
        with self.assertRaises(Error):
            button.click(timeout=300)
        self.page.locator("div").evaluate("el => el.remove()")
        button.evaluate(check)
        button.click(trial=True)
        self.assertFalse(dialog.is_visible())
        button.click()
        self.assertTrue(dialog.is_visible())

    def test_touch_threshold_is_opt_in_but_enforced_when_enabled(self):
        self.page.set_content('<button style="width:40px;height:30px">详情</button>')
        self.assertEqual(self.judge([self.report()]), [])
        scan = self.scan.replace("minTouch: 0,", "minTouch: 44,")
        with self.assertRaisesRegex(Error, "smallTouch ×1"):
            self.judge([{**self.page.evaluate(scan), "state": "列表"}])
        self.page.set_content('<button style="width:44px;height:44px">详情</button>')
        self.assertEqual(self.judge([{**self.page.evaluate(scan), "state": "列表"}], strict=["smallTouch"]), [])

    def test_missing_web_font_is_not_verified_by_a_system_fallback(self):
        self.page.set_content('<h1 style="font-family:MissingFixtureFont,sans-serif">标题</h1>')
        scan = self.scan.replace("headingFont: null,", "headingFont: /MissingFixtureFont/,")
        with self.assertRaisesRegex(Error, "fontNotLoaded"):
            self.judge([{**self.page.evaluate(scan), "state": "列表"}], strict=["fontNotLoaded"])

    def test_loaded_font_matches_quoted_family_regardless_of_case(self):
        self.page.set_content("""
            <style>
              @font-face {font-family: "Fixture Web"; src: local("Arial"), local("Helvetica"),
                          local("Liberation Sans"), local("DejaVu Sans"), local("Noto Sans")}
              h1 {font-family: "fixture web", sans-serif}
            </style><h1>Title</h1>""")
        self.page.evaluate("document.fonts.ready.then(() => true)")
        scan = self.scan.replace("headingFont: null,", "headingFont: /^Fixture Web$/i,")
        self.assertEqual(self.judge([{**self.page.evaluate(scan), "state": "列表"}], strict=["fontNotLoaded"]), [])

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
