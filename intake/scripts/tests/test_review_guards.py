"""四阶段回退、决定依据和实际出包内容的回归检查。"""
import io
from contextlib import redirect_stdout

from .. import intake
from .test_intake import TEMPLATE, IntakeTestCase, edit


class ReviewGuardTests(IntakeTestCase):
    def test_pack_refuses_an_unreviewed_file_before_creating_target(self) -> None:
        extra = self.root / "out" / "scripts" / "extra.py"
        extra.parent.mkdir(exist_ok=True)
        extra.write_text("# 不属于项目规划\n", encoding="utf-8")
        self.assertTrue(self.codes(gate=True))
        with redirect_stdout(io.StringIO()):
            result = intake.pack(intake.Project(self.root), TEMPLATE, "2026-12-22", authorized=True)
        self.assertEqual(result, 1)
        self.assertFalse(self.target.exists())

    def test_changed_env_value_invalidates_the_technical_baseline(self) -> None:
        self.assertEqual(intake.changes(intake.Project(self.root), through=3), [])
        edit(self.root / "out/server/.env.example", "PORT=", "PORT=8083")
        self.assertTrue(intake.changes(intake.Project(self.root), through=3))
        self.assertTrue(self.codes(gate=True))

    def test_no_delegation_blocks_each_kind_of_ai_decision(self) -> None:
        # 分开检查三种来源，避免其中一种报错掩盖另外两种漏检。
        for source in ("无", "决定", "规则", "验收标准"):
            with self.subTest(source=source):
                project = intake.Project(self.root)
                project.header["AI 定范围"] = "无"
                if source != "决定":
                    project.decisions["D-006"]["标签"] = "用户要求"
                if source != "验收标准":
                    spec = project.specs["LIB-001-scaffold"]
                    spec["acs"] = [(number, "用户要求", text) for number, _, text in spec["acs"]]
                if source == "规则":
                    project.rules["R-LOAN-02"].update(decisions=[], ai=True)
                # 普通检查不比较确认快照，仅依据当前真实授权作出判断。
                errors = [str(i) for i in intake.run_checks(project) if i.level == "错误"]
                self.assertEqual(bool(errors), source != "无", errors)

    def test_permission_rule_requires_a_permission_decision(self) -> None:
        with redirect_stdout(io.StringIO()):
            self.assertEqual(intake.reopen(intake.Project(self.root), 2), 0)
        edit(self.context / "rules-loan.md", "| 权限 | D-003 |", "| 权限 | D-005 |")
        project = intake.Project(self.root)
        self.assertTrue(any(i.level == "错误" for i in intake.run_checks(project, confirming=True)))

    def test_withdrawn_decision_cannot_support_model_or_configuration(self) -> None:
        edit(self.root / "ledger.md", "| 一般 | AI 定 | 已定 |", "| 一般 | AI 定 | 已撤回 |")
        with self.subTest(change="仅撤回决定"):
            self.assertTrue(intake.changes(intake.Project(self.root), through=3))
        edit(self.context / "deploy.md", "| `PORT` | server |", "| `PORT` | D-006 |")
        errors = [i.where for i in intake.run_checks(intake.Project(self.root)) if i.level == "错误"]
        for filename in ("model.md", "deploy.md"):
            with self.subTest(filename=filename):
                self.assertTrue(any(filename in path for path in errors), errors)

    def test_reopened_product_can_be_approved_before_downstream_revisions(self) -> None:
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(intake.reopen(intake.Project(self.root), 2), 0)
            edit(self.context / "rules-loan.md", "已归还", "已还书")
            edit(self.root / "units.md", "| 读者预约与取消、图书上架 |", "| 读者预约与取消 |")
            self.assertEqual(intake.confirm(intake.Project(self.root), "2026-12-22 10:30"), 0, output.getvalue())
            project = intake.Project(self.root)
            self.assertEqual(project.stage, 3)
            self.assertEqual(intake.confirm(project, "2026-12-22 10:40"), 1)
            edit(self.context / "model.md", "| RETURNED | 已归还 |", "| RETURNED | 已还书 |")
            self.assertEqual(intake.confirm(intake.Project(self.root), "2026-12-22 10:50"), 0, output.getvalue())
            project = intake.Project(self.root)
            self.assertEqual(project.stage, 4)
            self.assertEqual(intake.confirm(project, "2026-12-22 11:00"), 1)
