"""从空目录开始，分阶段放入材料，每步都通过实际命令行重新读取台账。"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from .. import intake
from .test_intake import FIXTURE, SCRIPT_PATH, edit


class FourStageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.projects = Path(temp.name) / "projects"
        self.root = self.projects / "借书小站"
        self.target = self.projects.parent / "app"
        self.ledger = self.root / "ledger.md"
        self.context = self.root / "out/docs/context"
        shutil.copytree(intake.INTAKE_ROOT / "projects/_template", self.projects / "_template")
        self.cli("new")
        self.assertProgress(1, 0)

    def cli(self, command, *args, ok=True):
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(SCRIPT_PATH), "--projects-dir",
             str(self.projects), command, self.root.name, *args],
            cwd=self.projects.parent, capture_output=True, encoding="utf-8", check=False,
        )
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.returncode, 0 if ok else 1, result.stdout)
        return result.stdout

    def assertProgress(self, stage, through):
        project = intake.Project(self.root)
        self.assertEqual((project.stage, project.through), (stage, through))
        return project

    def copy(self, *files):
        for file in files:
            dst = self.root / file
            dst.parent.mkdir(parents=True, exist_ok=True)
            if (FIXTURE / file).is_dir():
                shutil.copytree(FIXTURE / file, dst)
            else:
                shutil.copy2(FIXTURE / file, dst)

    def approve_brief(self):
        self.copy("brief.md")
        self.cli("confirm")
        project = self.assertProgress(2, 1)
        self.assertEqual(set(project.confirmed), {"AI 定范围", "brief.md"})

    def product(self):
        self.approve_brief()
        self.copy(*("out/docs/context/" + name for name in
                    ("product.md", "flows.md", "rules-loan.md", "pages-loan.md", "defaults.md")))
        edit(self.context / "rules-loan.md", "枚举：LoanStatus", "枚举：-")
        units = intake.read(FIXTURE / "units.md").split("## 单元")[0]
        (self.root / "units.md").write_text(units, encoding="utf-8")
        head = intake.read(self.ledger).split("## 决定")[0]
        decisions = intake.read(FIXTURE / "ledger.md").split("## 决定")[1]
        rows = [line for line in decisions.splitlines() if not line.startswith(("| D-006 ", "| D-007 "))]
        self.ledger.write_text(head + "## 决定" + "\n".join(rows) + "\n", encoding="utf-8")

    def test_cold_start_to_authorized_pack_with_one_user_decision(self):
        self.cli("render")
        self.assertIn("产品简报", intake.read(self.root / "view.html"))
        self.assertIn("stage-content", self.cli("confirm", ok=False))
        self.assertFalse((self.root / "confirmed.json").exists())
        self.product()
        approved = intake.read(self.ledger)
        question = """### D-001 预约保留多久？

- 情境：周五晚上约到最后一本，周日早上才能到。
- 选项 A：留 24 小时，周六晚别人就能预约。
- 选项 B：留 48 小时，周日早上仍可取书。
- 建议：选 B，方便工作日无法到场的读者。
- 影响：候补读者可能要多等一天。
"""
        proposal = approved.replace("承诺 | 用户要求 | 已定", "承诺 | 候选 | 待你定", 1)
        self.ledger.write_text(proposal.replace("## 评审发现", question + "\n## 评审发现"), encoding="utf-8")
        self.cli("render")
        page = intake.read(self.root / "view.html")
        self.assertLess(page.index('id="flow-LOAN"'), page.index('id="ask-D-001"'))
        self.assertIn('href="#ask-D-001"', page)
        self.assertIn("ledger-pending", self.cli("confirm", ok=False))
        self.assertProgress(2, 1)
        self.ledger.write_text(approved, encoding="utf-8")
        self.cli("confirm")
        self.assertProgress(3, 2)
        self.assertIn("stage-content", self.cli("confirm", ok=False))

        tech = [line for line in intake.read(FIXTURE / "ledger.md").splitlines()
                if line.startswith(("| D-006 ", "| D-007 "))]
        edit(self.ledger, "\n\n## 待你定", "\n" + "\n".join(tech) + "\n\n## 待你定")
        self.copy("out/docs/context/technical.md", "out/docs/context/deploy.md", "out/docs/context/model.md",
                  "out/docs/adr", "out/server", "out/docs/context/rules-loan.md")
        self.cli("confirm")
        self.assertProgress(4, 3)

        self.copy("units.md", "pack.md", "out/docs/context/api-loan.md", "out/docs/context/scenarios-loan.md")
        edit(self.root / "pack.md", "F:/tmp/intake-demo-target", self.target.as_posix())
        self.assertIn("缺 spec.md", self.cli("confirm", ok=False))
        self.copy("out/docs/work")
        self.cli("confirm")
        self.assertProgress(4, 4)
        self.cli("check", "--gate")
        self.cli("pack", ok=False)
        self.assertFalse(self.target.exists())
        edit(self.root / "pack.md", self.target.as_posix(), self.target.as_posix() + "-other")
        self.assertIn("confirmation-stale", self.cli("pack", "--authorize", ok=False))
        self.assertFalse(self.target.with_name("app-other").exists())
        edit(self.root / "pack.md", self.target.as_posix() + "-other", self.target.as_posix())
        self.cli("pack", "--authorize")
        self.assertTrue((self.target / "docs/context/technical.md").is_file())
        self.assertFalse((self.target / "ledger.md").exists())
        self.assertEqual(self.assertProgress(4, 4).header["状态"], "已封存")
        self.cli("reopen", "2", ok=False)

    def test_manual_skip_and_early_reopen_fail(self):
        self.cli("reopen", "1", ok=False)
        self.approve_brief()
        self.cli("reopen", "3", ok=False)
        edit(self.ledger, intake.STAGES[1], intake.STAGES[2])
        self.assertIn("stage-order", self.cli("check", ok=False))
        self.cli("confirm", ok=False)

    def test_brief_only_reviews_direction_on_create_and_reopen(self):
        template = intake.strip_comments(intake.read(self.root / "brief.md"))
        headings = ["目标用户与问题", "核心价值", "首版范围"]
        self.assertEqual([title for title, _ in intake.sections(template, 2)], headings)
        initial = intake.Project(self.root).header["下一步"]
        self.assertIn("假设", initial)
        self.assertNotIn("选项 A", intake.read(self.ledger))
        self.copy("brief.md")
        self.cli("render")
        page = intake.read(self.root / "view.html")
        self.assertIn("居民借书少跑冤枉路", page)
        self.assertIn("先服务一个社区图书角", page)
        self.assertNotIn('id="journey"', page)
        self.assertNotIn('href="#ask-', page)
        self.cli("confirm")
        project = self.assertProgress(2, 1)
        self.assertFalse(project.decisions)
        self.assertFalse(project.pending)
        self.assertIn("核对简报中的假设", project.header["下一步"])
        self.cli("reopen", "1")
        self.assertEqual(self.assertProgress(1, 0).header["下一步"], initial)

    def test_static_product_needs_no_questions_database_or_runtime_configuration(self):
        def write(name, body):
            (self.root / name).write_text(body.strip() + "\n", encoding="utf-8")

        write("brief.md", """
## 目标用户与问题
访客不清楚图书角何时开门。
## 核心价值
访客出门前就能查清开放时间，少跑冤枉路。
## 首版范围
公开每周开放时间，首版不做登录、预约和在线维护。
""")
        self.cli("confirm")
        write("out/docs/context/product.md", """
## 定位
访客查开放时间。
## 角色
| 角色 | 是谁 | 能看到谁的数据 |
| --- | --- | --- |
| 访客 | 任何人 | 公开信息 |
## 商业与数据边界
免费，无广告，无账号，不收集个人资料。
## 验收条件
打开页面能看到周一到周日各天的开放说明。
""")
        write("units.md", """
## 能力
| 能力 | 初版 | 规则 |
| --- | --- | --- |
| 查时间 | 是 | R-TIME-01 |
""")
        write("out/docs/context/flows.md", """
## 全局旅程
| 步 | 角色 | 做什么 | 模块 | 下一步 |
| --- | --- | --- | --- | --- |
| 1 | 访客 | 看开放时间 | TIME | - |
## TIME 查时间
| 步 | 类型 | 角色 | 做什么 | 下一步 | 能力 | 红线 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 动作 | 访客 | 打开页面 | 2 | 查时间 | - |
| 2 | 结束 | 访客 | 看到一周开放时间 | - | - | - |
""")
        write("out/docs/context/rules-time.md", """
## 规则
| ID | 规则 | 类别 | 决定 |
| --- | --- | --- | --- |
| R-TIME-01 | 按星期一到星期日的顺序展示 | 一般 | AI 定 |
""")
        self.cli("render")
        page = intake.read(self.root / "view.html")
        self.assertIn("无需确认", page)
        self.assertNotIn('href="#ask-', page)
        self.cli("confirm")
        write("out/docs/context/technical.md", """
## 应用与模块
单页静态网站。
## 技术选型
HTML 和 CSS，无构建依赖。
## 主目录
site/ 存放首页和样式。
## 契约与运行
托管静态文件，离线可打开。
## 验证与风险
断网检查手机宽度下的可读性。
""")
        write("out/docs/context/deploy.md", """
## 模块
| 模块 | 类型 | 目录 | 端口 | 健康检查 | 配置模板 |
| --- | --- | --- | --- | --- | --- |
| site | 静态网页 | site/ | - | - | - |
""")
        self.cli("confirm")
        self.assertProgress(4, 3)

    def test_unlinked_duplicate_or_incomplete_question_blocks_review(self):
        self.product()
        edit(self.ledger, "状态 | 建议采纳 | 已定", "状态 | 候选 | 待你定")
        self.assertIn("question", self.cli("render", ok=False))
        edit(self.ledger, "## 评审发现", "### D-004 能取消吗？\n\n" * 2 + "## 评审发现")
        edit(self.context / "flows.md", "| D-004 |", "| - |")
        output = self.cli("check", ok=False)
        for expected in ("唯一待定编号", "缺少「情境」", "未关联任何业务步骤"):
            self.assertIn(expected, output)
        self.cli("confirm", ok=False)
        self.assertProgress(2, 1)

    def test_only_product_changes_trigger_product_reapproval(self):
        self.product()
        self.cli("confirm")
        self.copy("out/docs/context/technical.md", "out/docs/context/deploy.md", "out/docs/context/model.md",
                  "out/server", "out/docs/context/rules-loan.md")
        self.assertFalse(intake.changes(intake.Project(self.root), through=2))
        edit(self.context / "product.md", "不接入收款或广告", "向访客展示广告")
        output = self.cli("confirm", ok=False)
        self.assertIn("reopen 回到第 2 阶段", output)
        self.cli("reopen", "2")
        self.assertProgress(2, 1)
        self.assertIn("向访客展示广告", intake.read(self.root / "view.html"))
