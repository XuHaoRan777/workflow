import importlib.util
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SCRIPT_PATH = Path(__file__).parents[1] / "intake.py"
FIXTURE = Path(__file__).parent / "fixtures" / "demo"
TEMPLATE = Path(__file__).parents[3] / "template"


def load_intake():
    spec = importlib.util.spec_from_file_location("intake", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["intake"] = module  # dataclass 解析字符串注解时要按模块名找到它
    spec.loader.exec_module(module)
    return module


intake = load_intake()


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{path.name} 里没有：{old}"
    path.write_text(text.replace(old, new), encoding="utf-8")


class IntakeTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.root = self.tmp / "projects" / "demo"
        shutil.copytree(FIXTURE, self.root)
        self.context = self.root / "out" / "docs" / "context"
        self.target = self.tmp / "target"
        edit(self.root / "pack.md", "F:/tmp/intake-demo-target", self.target.as_posix())

    def codes(self, *, gate: bool = False, level: str = "错误") -> list[str]:
        issues = intake.run_checks(intake.Project(self.root), gate=gate)
        return [issue.code for issue in issues if issue.level == level]


class CheckTests(IntakeTestCase):
    def test_demo_passes_gate(self) -> None:
        issues = intake.run_checks(intake.Project(self.root), gate=True)
        self.assertEqual([str(issue) for issue in issues if issue.level == "错误"], [])

    def test_undeclared_state(self) -> None:
        edit(self.context / "rules-loan.md", "| 取书 | 待取书 |", "| 取书 | 已预约 |")
        self.assertIn("state-undefined", self.codes())

    def test_state_without_exit(self) -> None:
        edit(self.context / "rules-loan.md", "| 归还 | 借阅中 | 管理员 | 已归还 | R-LOAN-04、R-LOAN-02 |\n", "")
        self.assertIn("state-dead", self.codes())

    def test_unreachable_state(self) -> None:
        edit(self.context / "rules-loan.md", "| 取书 | 待取书 | 管理员 | 借阅中 | R-LOAN-04 |\n", "")
        self.assertIn("state-dead", self.codes())

    def test_unknown_role(self) -> None:
        edit(self.context / "rules-loan.md", "| 上架 | - | 管理员 |", "| 上架 | - | 馆长 |")
        self.assertIn("role-undefined", self.codes())

    def test_rule_points_to_withdrawn_decision(self) -> None:
        edit(self.root / "ledger.md", "| 用户要求 | 已定 |\n| D-002", "| 用户要求 | 已撤回 |\n| D-002")
        self.assertIn("rule-decision", self.codes())

    def test_scenario_points_to_missing_rule(self) -> None:
        edit(self.context / "scenarios-loan.md", "- 规则：R-LOAN-06", "- 规则：R-LOAN-99")
        self.assertIn("scenario", self.codes())

    def test_rule_without_scenario_is_hint(self) -> None:
        edit(self.context / "scenarios-loan.md", "- 规则：R-LOAN-07", "- 规则：R-LOAN-04")
        self.assertIn("rule-no-scenario", self.codes(level="提示"))
        self.assertNotIn("rule-no-scenario", self.codes())

    def test_state_enum_mismatch(self) -> None:
        edit(self.context / "model.md", "| CANCELLED | 已取消 |", "| CANCELLED | 已作废 |")
        self.assertIn("state-enum", self.codes())

    def test_field_without_source(self) -> None:
        edit(self.context / "model.md", "| 书名 | R-LOAN-06 |", "| 书名 | - |")
        self.assertIn("model-source", self.codes())

    def test_undefined_enum_type(self) -> None:
        edit(self.context / "model.md", "enum:LoanStatus", "enum:LoanState")
        self.assertIn("model-type", self.codes())

    def test_api_error_code_not_in_model(self) -> None:
        edit(self.context / "api-loan.md", "| BOOK_UNAVAILABLE | 图书", "| OUT_OF_STOCK | 图书")
        self.assertIn("api", self.codes())

    def test_env_key_without_attribute(self) -> None:
        edit(self.root / "out" / "server" / ".env.example", "# 凭据：是；缺失：启动失败；PostgreSQL 连接串\n", "")
        self.assertIn("env-attr", self.codes())

    def test_deploy_key_not_in_env_template(self) -> None:
        edit(self.context / "deploy.md", "`SMS_API_KEY`", "`SMS_SECRET`")
        self.assertIn("deploy", self.codes())

    def test_page_with_unknown_role(self) -> None:
        edit(self.context / "pages-loan.md", "| 读者、管理员 |", "| 读者、访客 |")
        self.assertIn("role-undefined", self.codes())

    def test_initial_capability_without_unit(self) -> None:
        edit(self.root / "units.md", "| 读者预约与取消、图书上架 |", "| 读者预约与取消 |")
        self.assertIn("units", self.codes())

    def test_prerequisite_cycle(self) -> None:
        edit(self.root / "units.md", "| 1 | 一条命令起全部模块，健康检查通过 | - | - |", "| 1 | 一条命令起全部模块，健康检查通过 | - | 2 |")
        self.assertIn("units", self.codes())

    def test_ac_may_not_cite_human_scenario(self) -> None:
        edit(self.root / "out/docs/work/LIB-002-reserve/spec.md", "S-LOAN-09 通过", "S-LOAN-10 通过")
        self.assertIn("spec", self.codes())

    def test_pending_decision_is_hint_until_gate(self) -> None:
        edit(self.root / "ledger.md", "放到初版之后 | 用户要求 | 已定 |", "放到初版之后 | 用户要求 | 待你定 |")
        self.assertIn("ledger-pending", self.codes(level="提示"))
        self.assertIn("ledger-pending", self.codes(gate=True))

    def test_open_finding_blocks_gate(self) -> None:
        edit(self.root / "ledger.md", "问用户 D-005 | 关 |", "问用户 D-005 | 开 |")
        self.assertIn("finding-open", self.codes(gate=True))

    def test_dryrun_question_blocks_gate(self) -> None:
        edit(self.root / "reviews" / "dryrun-LIB-002.md", "必须问人的问题：0", "必须问人的问题：2")
        self.assertIn("gate", self.codes(gate=True))

    def test_missing_dryrun_blocks_gate(self) -> None:
        (self.root / "reviews" / "dryrun-LIB-001.md").unlink()
        self.assertIn("gate", self.codes(gate=True))


class RenderTests(IntakeTestCase):
    def test_views_are_generated_from_project_files(self) -> None:
        project = intake.Project(self.root)
        intake.write_views(project)
        page = (self.root / "view.html").read_text(encoding="utf-8")
        self.assertIn("stateDiagram-v2", page)
        self.assertIn("erDiagram", page)
        self.assertIn("S-LOAN-10", page)
        self.assertIn("人工验", page)
        self.assertIn("/admin/books/new", page)
        matrix = (self.root / "matrix.md").read_text(encoding="utf-8")
        self.assertIn("| 读者 | 取消(本人) | — | — | — |", matrix)
        self.assertIn("| 管理员 | 取书 | 归还 | — | — |", matrix)


class PackTests(IntakeTestCase):
    def run_pack(self) -> tuple[int, str]:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = intake.pack(intake.Project(self.root), TEMPLATE, "2026-11-12")
        return code, buffer.getvalue()

    def test_pack_produces_project_that_passes_template_validator(self) -> None:
        code, output = self.run_pack()
        self.assertEqual(code, 0, output)
        kernel = (self.target / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("借书小站 开发工作协议", kernel)
        for name in ("PROJECT_NAME", "PROJECT_SUMMARY", "WORK_ID_PREFIX", "DOC_VALIDATION_COMMAND", "CODE_QUALITY"):
            self.assertNotIn(f"<{name}>", kernel)
        backlog = (self.target / "docs" / "backlog.md").read_text(encoding="utf-8")
        self.assertIn("| `LIB-002` | [读者预约与取消](work/LIB-002-reserve/spec.md) | `draft` | `LIB-001` | 批准后开工 |", backlog)
        self.assertIn("| 3 | 管理员能办理取书和归还，超时自动取消 | `LIB-002` | 功能 |", backlog)
        self.assertIn("| 取书短信通知 | `无` | 初版之后；规则 R-LOAN-07 |", backlog)
        self.assertIn("| 初版完成前 | S-LOAN-10 取书后收到短信：要真实短信通道和真手机（不阻塞归档） |", backlog)
        self.assertIn("| L1 跑完 | 导航结构和页面布局骨架，后面的单元会照着做（不阻塞归档） | - |", backlog)
        self.assertTrue((self.target / "docs" / "context" / "rules-loan.md").is_file())
        self.assertTrue((self.target / "server" / ".env.example").is_file())
        self.assertIn("cross-unit-ac-since 2026-11-12", (self.target / "scripts" / "workflow.conf").read_text(encoding="utf-8"))
        hooks = subprocess.run(
            ["git", "config", "core.hooksPath"], cwd=self.target, capture_output=True, text=True, check=False
        )
        self.assertEqual(hooks.stdout.strip(), "scripts/hooks")
        ledger = (self.root / "ledger.md").read_text(encoding="utf-8")
        self.assertIn("- 状态：`已封存`", ledger)
        self.assertIn(f"目标 {self.target.as_posix()}", ledger)
        self.assertIn("线内本地提交（2026-11-12 用户确认）。立项时用户确认的「AI 定」范围：字段长度与格式", kernel)
        self.assertIn("视同已批准", kernel)
        kickoff = (self.root / "kickoff.md").read_text(encoding="utf-8")
        self.assertIn("我批准 LIB-001、LIB-002 的 spec.md", kickoff)
        self.assertIn("然后执行 LIB-001，自动接力到 LIB-002", kickoff)
        self.assertIn("顺序 3、4 还没有 spec", kickoff)
        self.assertIn("顺序 4（取书后读者收到短信，初版之后）", kickoff)
        self.assertIn("回顾 demo", kickoff)

    def test_kickoff_for_single_unit_has_no_relay_and_no_detailing(self) -> None:
        units = self.root / "units.md"
        edit(units, "| 2 | 读者能预约和取消图书，管理员能上架 | 读者预约与取消、图书上架 | 1 | 功能 | L1 | LIB-002-reserve |\n", "")
        edit(units, "| 3 | 管理员能办理取书和归还，超时自动取消 | 管理员办理取书归还、超时自动取消 | 2 | 功能 | L1 | - |\n", "")
        edit(units, "| 4 | 取书后读者收到短信 | 取书短信通知 | 3 | 功能 | - | - |\n", "")
        text = intake.kickoff_text(intake.Project(self.root), "2026-11-12")
        self.assertIn("然后执行 LIB-001，做到归档。", text)
        self.assertNotIn("relay.md", text)
        self.assertNotIn("细化后面的单元", text)
        self.assertIn("## 2. 回顾", text)

    def test_unconfirmed_ai_scope_blocks_gate(self) -> None:
        edit(
            self.root / "ledger.md",
            "- AI 定范围：字段长度与格式、分页与排序默认值、提示文案、错误码命名、通用字段（2026-11-12 用户确认）",
            "- AI 定范围：未确认",
        )
        self.assertIn("gate", self.codes(gate=True))

    def test_sealed_project_is_not_packed_again(self) -> None:
        self.assertEqual(self.run_pack()[0], 0)
        shutil.rmtree(self.target, ignore_errors=True)
        code, output = self.run_pack()
        self.assertEqual(code, 1)
        self.assertIn("已封存", output)

    def test_pack_refuses_target_with_content(self) -> None:
        self.target.mkdir()
        (self.target / "README.md").write_text("已有内容\n", encoding="utf-8")
        code, output = self.run_pack()
        self.assertEqual(code, 1)
        self.assertIn("已有内容", output)
        self.assertIn("- 状态：`进行中`", (self.root / "ledger.md").read_text(encoding="utf-8"))


class NewProjectTests(unittest.TestCase):
    def test_new_copies_template_and_fills_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            projects = Path(tmp) / "projects"
            shutil.copytree(SCRIPT_PATH.parents[1] / "projects" / "_template", projects / "_template")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(intake.new_project(projects, "样例"), 0)
                self.assertEqual(intake.new_project(projects, "样例"), 1)
                self.assertEqual(intake.new_project(projects, "_x"), 1)
            self.assertIn("# 样例 立项台账", (projects / "样例" / "ledger.md").read_text(encoding="utf-8"))
            issues = intake.run_checks(intake.Project(projects / "样例"))
            self.assertEqual([str(issue) for issue in issues if issue.level == "错误"], [])


if __name__ == "__main__":
    unittest.main()
