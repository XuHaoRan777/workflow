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

    def layered_product(self):
        self.product()
        template = intake.read(self.projects / "_template/ledger.md")
        group = template[template.index("## 推荐默认"):template.index("## 评审发现")]
        edit(self.ledger, "## 评审发现", group + "## 评审发现")
        product = self.context / "product.md"
        edit(product, "## 角色", """- 承诺收窄：无

## 体验主线
### 找书
我选中一本书，看到只剩一本。
### 预约
我点预约，取书凭据出现在借阅单里。
### 取书
我出示凭据，拿到书，借阅单变成借阅中。
## AI 互动
无，馆藏和预约状态均由登记结果决定。
## 待验证的赌注
| 赌注 | 最小证据 | 如何判断 | 证据局限 |
| --- | --- | --- | --- |
| 读者看得懂保留时间 | 一份模拟预约单 | 说错截止日就改写 | 不能证明到店率 |
## 角色""")
        edit(product, "## 验收条件", """## 验收条件
### 找书
可借数量可见。
#### 验证方法
上架一本，列表显示一本。
### 预约
最后一本被约走，我能回到原列表。
- 质量底线：失败时不能显示我的取书凭据。
- 修改退路：保留搜索条件，直接换书。
#### 验证方法
两人争最后一本，只有一人成功。
### 取书
管理员确认交书，我看见状态变为借阅中。
#### 验证方法
用有效预约单办理一次取书，再试一次不重复记账。""")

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
        self.assertTrue(project.has_recommendations_section)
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

- 承诺收窄：无
## 体验主线
### 找到今天
我打开页面，按星期找到今天。
### 出门
我看到今天闭馆，省下一趟路。
### 改天再来
我看见周六下午开门，改到那时去。
## AI 互动
无，静态展示。
## 待验证的赌注
无，公开时间可直接对表核实。
## 角色
| 角色 | 是谁 | 能看到谁的数据 |
| --- | --- | --- |
| 访客 | 任何人 | 公开信息 |
## 商业与数据边界
免费，无广告，无账号，不收集个人资料。
## 验收条件
### 找到今天
打开页面能看到周一到周日各天的开放说明。
#### 验证方法
逐行对照公布的周表，七天无遗漏。
### 出门
闭馆日有明确文字提示。
- 质量底线：不能把空白当成闭馆。
- 修改退路：选错日期可直接查看相邻日期。
#### 验证方法
对照周一闭馆的样例，读到闭馆。
### 改天再来
能找到周末的开放时段。
#### 验证方法
周六样例是下午两点开馆，页面显示 14 点。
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
| 步 | 类型 | 角色 | 做什么 | 下一步 | 能力 | 红线 | 路径 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 动作 | 访客 | 打开页面 | 2 | 查时间 | - | 主路径 |
| 2 | 结束 | 访客 | 看到一周开放时间 | - | - | - | 主路径 |
""")
        write("out/docs/context/rules-time.md", """
## 规则
| ID | 规则 | 类别 | 决定 |
| --- | --- | --- | --- |
| R-TIME-01 | 按星期一到星期日的顺序展示 | 一般 | AI 定 |
""")
        self.cli("render")
        page = intake.read(self.root / "view.html")
        self.assertIn("暂无待决定事项", page)
        self.assertIn("主路径 2 步", page)
        self.assertNotIn('class="branches"', page)
        self.assertIn("整份方案仍需你在会话中明确确认", page)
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

    def test_unclassified_legacy_defaults_are_never_a_batch(self):
        self.product()
        ledger = intake.read(self.ledger)
        for key in ("D-001", "D-009"):
            line = next(line for line in ledger.splitlines() if line.startswith(f"| {key} |"))
            ledger = ledger.replace(line + "\n", "")
        group = """## 推荐默认

| ID | 日期 | 决定 | 类别 | 标签 | 状态 | 依据与影响 |
| --- | --- | --- | --- | --- | --- | --- |
| D-001 | 2026-12-23 | 保留 48 小时 | 承诺 | 推荐默认 | 待你定 | 方便周末取书，库存晚释放 |
| D-009 | 2026-12-23 | 取书通知以后再做 | 一般 | 推荐默认 | 待你定 | 试用期不发短信 |

"""
        self.ledger.write_text(ledger.replace("## 评审发现", group + "## 评审发现"), encoding="utf-8")
        self.assertIn("0 项候选、2 项推荐默认", self.cli("render"))
        page = intake.read(self.root / "view.html")
        for text in ("单列推荐默认 · 2 项", "须逐项明确同意", "沉默不等于批准", "库存晚释放", 'href="#recommend-D-001"'):
            self.assertIn(text, page)
        self.assertNotIn("一次明确同意本组", page)
        for text in ('class="marker"', 'id="ask-', "暂无待决定事项", "选项 A"):
            self.assertNotIn(text, page)
        self.assertIn("ledger-pending", self.cli("confirm", ok=False))
        self.assertProgress(2, 1)
        self.assertIn("ledger-pending", self.cli("check", "--gate", ok=False))
        pending = intake.read(self.ledger)
        self.ledger.write_text(pending.replace("推荐默认 | 待你定", "建议采纳 | 已定", 1), encoding="utf-8")
        self.assertIn("1 项推荐默认", self.cli("confirm", ok=False))
        edit(self.ledger, "推荐默认 | 待你定", "建议采纳 | 已定")
        self.cli("confirm")
        approved = self.assertProgress(3, 2)
        self.assertFalse(approved.waiting(recommended=True))
        self.assertIn("库存晚释放", approved.confirmed["D-001"]["text"])
        edit(self.ledger, "试用期不发短信", "试用期发短信")
        self.assertIn("confirmation-stale", self.cli("confirm", ok=False))

    def test_candidate_limit_counts_only_real_choices_and_keeps_legacy_pages_readable(self):
        self.layered_product()
        items = [f"D-{i:03}" for i in range(20, 26)]
        edit(self.context / "product.md", "## 定位", "## 定位\n\n方向取舍见 " + "、".join(items))
        ledger = intake.read(self.ledger)
        def write_choices(count, *, legacy=False):
            rows, questions = [], []
            for key in items[:count]:
                rows.append(f"| {key} | 2026-12-23 | 优先借书 | 一般 | 候选 | 待你定 |")
                questions.append(f"### {key} 先服务谁？\n\n- 情境：首版人力有限\n- 选项 A：借书人\n"
                                 "- 选项 B：管理员\n- 建议：选 A\n- 影响：还书先手记\n")
            content = "\n".join(rows) + "\n\n## 待你定\n\n" + "\n".join(questions)
            if not legacy:
                content += ("\n## 推荐默认\n\n| ID | 日期 | 决定 | 类别 | 标签 | 状态 | 层级 | 依据与影响 |\n"
                            "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
                            "| D-099 | 2026-12-23 | 试用不收费 | 钱 | 推荐默认 | 待你定 | 方向性 | 盈利方式未定 |\n"
                            "| D-098 | 2026-12-23 | 并排预览 | 一般 | 推荐默认 | 待你定 | 操作性 | 可切回单幅 |\n")
            self.ledger.write_text(ledger.split("## 待你定")[0].rstrip() + "\n" + content, encoding="utf-8")
        write_choices(2)
        self.assertIn("2 项候选、2 项推荐默认", self.cli("check"))
        write_choices(3)
        self.assertIn("candidate-limit", self.cli("check", ok=False))
        write_choices(4)
        edit(self.ledger, "方向性 | 盈利方式未定", "操作性 | 盈利方式未定")
        output = self.cli("check", ok=False)
        self.assertIn("candidate-limit", output)
        self.assertIn("recommendation-level", output)
        self.copy("out/docs/context/product.md")
        edit(self.context / "product.md", "## 定位", "## 定位\n\n方向取舍见 " + "、".join(items))
        write_choices(6, legacy=True)
        self.assertIn("提示:candidate-limit", self.cli("render"))
        page = intake.read(self.root / "view.html")
        self.assertEqual(page.count('id="ask-D-'), 6)
        self.assertIn("未区分主路径和分支", page)
        self.assertNotIn('class="marker"', page)
        self.assertIn("ledger-pending", self.cli("confirm", ok=False))
        edit(self.ledger, "选项 B：管理员", "选项 B：借书人")
        edit(self.context / "product.md", "、D-025", "")
        errors = self.cli("check", ok=False)
        self.assertIn("两个选项相同", errors)
        self.assertIn("方向候选 D-025", errors)

    def test_layered_review_requires_linked_scenes_methods_and_minimum_evidence(self):
        self.layered_product()
        product = self.context / "product.md"
        valid = intake.read(product)
        self.cli("check")
        for old, new, code in (
            ("### 预约", "### 没有验收", "experience"),
            ("### 预约", "### 找书", "experience"),
            ("我选中一本书", "书" * 401, "experience"),
            ("- 质量底线", "- 说明", "acceptance"),
            ("- 修改退路", "- 回退", "acceptance"),
            ("#### 验证方法", "具体步骤", "acceptance"),
            ("可借数量可见。", "", "acceptance"),
            ("一份模拟预约单", "-", "experience"),
            ("不能证明到店率", "", "experience"),
            ("无，馆藏和预约状态均由登记结果决定。", "只用 AI 选分支", "experience"),
            ("- 承诺收窄：无", "- 承诺收窄：D-001", "promise"),
        ):
            with self.subTest(change=old, replacement=new[:10]):
                product.write_text(valid.replace(old, new, 1), encoding="utf-8")
                self.assertIn(code, self.cli("check", ok=False))
        product.write_text(valid, encoding="utf-8")
        self.cli("confirm")
        self.assertProgress(3, 2)

    def test_only_operations_can_be_grouped_and_level_is_part_of_snapshot(self):
        self.layered_product()
        rows = ("| D-090 | 2026-12-23 | 只服务成年读者 | 权限 | 推荐默认 | 待你定 | 方向性 | 少年读者暂不能参与 |\n"
                "| D-091 | 2026-12-23 | 并排预览 | 一般 | 推荐默认 | 待你定 | 操作性 | 可切回单幅 |\n")
        edit(self.ledger, "\n\n## 评审发现", "\n" + rows + "\n## 评审发现")
        self.cli("render")
        page = intake.read(self.root / "view.html")
        individual, group = page.split('<details id="operations">')
        self.assertIn('id="recommend-D-090"', individual)
        self.assertNotIn("一次明确同意本组", individual)
        self.assertIn('id="recommend-D-091"', group)
        self.assertIn("一次明确同意本组", group)
        self.assertNotIn("本轮没有可整组同意的操作性默认", page)
        edit(self.ledger, "推荐默认 | 待你定 | 操作性", "建议采纳 | 已定 | 操作性")
        self.assertIn("ledger-pending", self.cli("confirm", ok=False))
        edit(self.ledger, "方向性 | 少年", "未指定 | 少年")
        self.assertIn("recommendation-level", self.cli("check", ok=False))
        edit(self.ledger, "推荐默认 | 待你定 | 未指定", "建议采纳 | 已定 | 方向性")
        self.cli("confirm")
        edit(self.ledger, "操作性 | 可切回", "方向性 | 可切回")
        self.assertIn("confirmation-stale", self.cli("confirm", ok=False))

    def test_ai_work_needs_visible_output_and_narrowing_must_lead(self):
        self.layered_product()
        path = self.context / "product.md"
        edit(path, "无，馆藏和预约状态均由登记结果决定。", """| 操作 | AI 实际工作 | 用户能感知什么 | 规则与兜底 |
| --- | --- | --- | --- |
| 问书 | 根据本轮偏好生成介绍 | 读到偏好理由 | 无结果仍可查书 |""")
        project = intake.Project(self.root)
        for key in ("D-050", "D-051"):
            project.decisions[key] = dict(决定="仅查库存", 类别="一般", 标签="候选", 状态="待你定")
        project.positioning = "取舍见 D-050、D-051。\n\n- 承诺收窄：D-051"
        self.assertIn("promise", {i.code for i in intake.run_checks(project)})
        project.positioning = project.positioning.replace("收窄：D-051", "收窄：D-050")
        self.assertNotIn("promise", {i.code for i in intake.run_checks(project)})
        self.cli("check")
        edit(path, "读到偏好理由", "-")
        self.assertIn("用户能感知什么", self.cli("check", ok=False))
        edit(self.ledger, "| 层级 |", "| 其他 |")
        self.assertIn("recommendation-level", self.cli("check", ok=False))

    def test_one_candidate_can_cover_linked_effects_but_cannot_grant_new_authority(self):
        self.product()
        # 预约到期这个决定同时影响时限承诺与自动取消的状态变化。
        approved = intake.read(self.ledger)
        proposal = approved.replace("承诺 | 用户要求 | 已定", "承诺 | 候选 | 待你定", 1)
        question = """### D-001 预约应保留多久？

- 情境：延长保留期能方便取书，但会延迟库存释放。
- 选项 A：保留 24 小时后自动取消。
- 选项 B：保留 48 小时后自动取消。
- 建议：选 B，方便周末取书。
- 影响：保留时限同时决定何时从待取书改为已取消。
"""
        self.ledger.write_text(proposal.replace("## 评审发现", question + "\n## 评审发现"), encoding="utf-8")
        rules = self.context / "rules-loan.md"
        edit(rules, "\n\n## 实体", "\n| R-LOAN-08 | 预约到期时从待取书改为已取消 | 状态 | D-001 |\n\n## 实体")
        edit(self.context / "flows.md", "| 超时自动取消 | D-001 |", "| 超时自动取消 | !D-001 |")
        self.assertIn("说明「状态」后果", self.cli("check"))
        self.cli("render")
        self.assertEqual(intake.read(self.root / "view.html").count('class="marker"'), 1)
        self.assertIn("ledger-pending", self.cli("confirm", ok=False))
        self.ledger.write_text(approved, encoding="utf-8")
        self.assertIn("red-line", self.cli("confirm", ok=False))
        self.assertProgress(2, 1)
        edit(self.ledger, "\n\n## 待你定", "\n| D-011 | 2026-12-22 | 采纳 D-001 的到期自动取消 | 状态 | 建议采纳 | 已定 |\n\n## 待你定")
        edit(rules, "| 状态 | D-001 |", "| 状态 | D-011 |")
        edit(self.context / "flows.md", "!D-001", "D-001、D-011")
        self.cli("confirm")
        self.assertProgress(3, 2)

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
