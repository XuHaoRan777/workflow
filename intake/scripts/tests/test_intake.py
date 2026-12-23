import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from .. import intake

SCRIPT_PATH = Path(__file__).parents[1] / "intake.py"
FIXTURE = Path(__file__).parent / "fixtures" / "demo"
TEMPLATE = Path(__file__).parents[3] / "template"


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{path.name} 里没有：{old}"
    path.write_text(text.replace(old, new), encoding="utf-8")


class AgentConfigTests(unittest.TestCase):
    def test_root_agents_reference_roles_from_both_launch_directories(self) -> None:
        root = intake.INTAKE_ROOT.parent
        agents = root / ".claude" / "agents"
        roles = list((intake.INTAKE_ROOT / "roles").glob("*.md"))
        self.assertTrue(roles)
        self.assertEqual({p.name for p in agents.glob("intake-*.md")}, {f"intake-{p.name}" for p in roles})
        for role in roles:
            with self.subTest(role=role.name):
                agent = agents / f"intake-{role.name}"
                config = agent.read_text(encoding="utf-8")
                self.assertIn(f"name: {agent.stem}", config.splitlines())
                for cwd in (root, intake.INTAKE_ROOT):
                    self.assertIn(f"`{role.relative_to(cwd).as_posix()}`", config)


class IntakeTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.root = self.tmp / "projects" / "demo"
        shutil.copytree(FIXTURE, self.root)
        self.context = self.root / "out" / "docs" / "context"
        self.target = self.tmp / "target"
        for name in ("pack.md", "confirmed.json"):
            edit(self.root / name, "F:/tmp/intake-demo-target", self.target.as_posix())

    def codes(self, *, gate: bool = False, level: str = "错误") -> list[str]:
        issues = intake.run_checks(intake.Project(self.root), gate=gate)
        return [issue.code for issue in issues if issue.level == level]


class CheckTests(IntakeTestCase):
    def test_demo_passes_gate(self) -> None:
        issues = intake.run_checks(intake.Project(self.root), gate=True)
        self.assertEqual([str(issue) for issue in issues if issue.level == "错误"], [])

    def test_ambiguous_confirmation_keys_block_confirmation_and_pack(self) -> None:
        for collection, field, code in (("journey", "步", "flow"), ("flow", "步", "flow"),
                                        ("capabilities", "能力", "units"), ("env_entries", "key", "config"),
                                        ("config_rows", "键", "config")):
            for duplicate in (True, False):
                with self.subTest(collection=collection, duplicate=duplicate):
                    project = intake.Project(self.root)
                    rows = project.flows[0]["rows"] if collection == "flow" else getattr(project, collection)
                    extra = rows[0].copy()
                    if not duplicate:
                        extra[field] = ""
                    rows.insert(0, extra)
                    for gate in (False, True):
                        errors = [i.code for i in intake.run_checks(project, gate=gate) if i.level == "错误"]
                        self.assertIn(code, errors)

    def test_flow_cannot_hang_a_withdrawn_decision(self) -> None:
        project = intake.Project(self.root)
        project.decisions["D-100"] = {**project.decisions["D-001"], "状态": "已撤回"}
        project.flows[0]["rows"][0]["红线"] = "D-100"
        self.assertTrue(any(i.code == "flow" and "已撤回" in i.message for i in intake.run_checks(project)))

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
        edit(self.root / "out/docs/work/LIB-002-reserve/spec.md", "（S-LOAN-09）", "（S-LOAN-10）")
        self.assertIn("spec", self.codes())

    def test_pack_gate_requires_scenario_result_and_scope(self) -> None:
        path = self.root / "out/docs/work/LIB-002-reserve/spec.md"
        edit(path, "管理员上架的图书及库存可在列表查看（S-LOAN-09）", "S-LOAN-09 通过")
        edit(path, "、`context/scenarios-loan.md#S-LOAN-09`", "")
        codes = self.codes(gate=True)
        self.assertIn("scenario-result", codes)
        self.assertIn("promote-source", codes)
        edit(path, "S-LOAN-09 通过", "`S-LOAN-09`")
        self.assertIn("scenario-result", self.codes(gate=True))

    def test_pack_gate_catches_missing_promote_declaration(self) -> None:
        edit(self.root / "out/docs/work/LIB-001-scaffold/spec.md", "- Promote ", "- ")
        self.assertIn("promote-scope", self.codes(gate=True))

    def test_pending_decision_is_hint_until_gate(self) -> None:
        edit(self.root / "ledger.md", "放到初版之后 | 一般 | 用户要求 | 已定 |", "放到初版之后 | 一般 | 用户要求 | 待你定 |")
        self.assertIn("ledger-pending", self.codes(level="提示"))
        self.assertIn("ledger-pending", self.codes(gate=True))

    def test_open_finding_blocks_gate(self) -> None:
        edit(self.root / "ledger.md", "问用户 D-005 | 关 |", "问用户 D-005 | 开 |")
        self.assertIn("finding-open", self.codes(gate=True))

    def test_dryrun_question_blocks_gate(self) -> None:
        edit(self.root / "reviews" / "dryrun-LIB-002.md", "必须问人的问题：0", "必须问人的问题：2")
        self.assertIn("gate", self.codes(gate=True))

    def test_low_risk_unit_needs_no_dryrun_receipt(self) -> None:
        (self.root / "reviews" / "dryrun-LIB-001.md").unlink()
        self.assertEqual([], self.codes(gate=True))
        edit(self.root / "ledger.md", "问用户 D-005 | 关 |", "问用户 D-005 | 开 |")
        self.assertIn("finding-open", self.codes(gate=True))

    def test_existing_dryrun_must_have_an_unambiguous_count(self) -> None:
        report = self.root / "reviews" / "dryrun-LIB-001.md"
        for malformed in ("", "旧记录：必须问人的问题：0", "- 必须问人的问题：0 待核实",
                          "- 必须问人的问题：0\n- 必须问人的问题：1"):
            with self.subTest(malformed=malformed):
                report.write_text(malformed, encoding="utf-8")
                self.assertIn("gate", self.codes(gate=True))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class ConfigTests(IntakeTestCase):
    def env(self, old: str, new: str) -> None:
        edit(self.root / "out" / "server" / ".env.example", old, new)

    def test_demo_config_is_clean(self) -> None:
        self.assertNotIn("config", self.codes(gate=True))

    def test_key_missing_from_table(self) -> None:
        edit(self.context / "deploy.md", "| server | 短信 | `SMS_API_KEY` | 短信服务 |\n", "")
        self.assertIn("config", self.codes())

    def test_table_key_not_in_env(self) -> None:
        edit(self.context / "deploy.md", "`SMS_API_KEY` | 短信服务", "`SMS_TOKEN` | 短信服务")
        self.assertIn("config", self.codes())

    def test_section_must_match(self) -> None:
        edit(self.context / "deploy.md", "| server | 短信 |", "| server | 通知 |")
        self.assertIn("config", self.codes())

    def test_key_outside_section(self) -> None:
        self.env("# ===================== 服务 =====================\n", "")
        self.assertIn("config", self.codes())

    def test_decision_id_in_env_comment(self) -> None:
        self.env("服务监听端口，默认 3000", "服务监听端口，默认 3000（D-005）")
        self.assertIn("config", self.codes())

    def test_second_env_file(self) -> None:
        (self.root / "out" / "server" / ".env.test.example").write_text(
            "# ===================== 数据库 =====================\n# 凭据：是；缺失：启动失败；测试库\nDATABASE_URL=\n", encoding="utf-8")
        self.assertIn("config", self.codes())

    def test_business_data_key_hint(self) -> None:
        self.env("SMS_API_KEY=\n", "SMS_API_KEY=\n# 凭据：是；缺失：功能关闭；演示账号\nDEMO_ACCOUNTS=\n")
        edit(self.context / "deploy.md", "| server | 短信 | `SMS_API_KEY` | 短信服务 |\n",
             "| server | 短信 | `SMS_API_KEY` | 短信服务 |\n| server | 短信 | `DEMO_ACCOUNTS` | D-005 |\n")
        self.assertIn("config", self.codes(level="提示"))
        self.assertNotIn("config", self.codes())

    def test_default_must_be_named(self) -> None:
        self.env("服务监听端口，默认 3000", "服务监听端口")
        self.assertIn("config", self.codes())

    def test_extra_env_file_in_plan(self) -> None:
        plan = next((self.root / "out" / "docs" / "work").glob("*/plan.md"))
        plan.write_text(read_text(plan) + "\n- 测试用 `server/.env.test`。\n", encoding="utf-8")
        self.assertIn("config", self.codes())

    def test_env_example_name_in_plan_is_fine(self) -> None:
        plan = next((self.root / "out" / "docs" / "work").glob("*/plan.md"))
        plan.write_text(read_text(plan) + "\n- 键见 `server/.env.example`。\n", encoding="utf-8")
        self.assertNotIn("config", self.codes())

    def test_gate_needs_test_isolation(self) -> None:
        edit(self.context / "deploy.md", "集成测试用 `DATABASE_URL` 的库名加 `_test`，由测试脚本自己推出来，不加键、不加文件。\n", "")
        self.assertIn("gate", self.codes(gate=True))

    def test_config_in_view_and_snapshot(self) -> None:
        project = intake.Project(self.root)
        self.assertIn("配置-server-DATABASE_URL", project.snapshot())
        page = intake.render_html(project, [], "2026-11-12 10:00")
        self.assertIn('id="config"', page)


class FlowAndRedLineTests(IntakeTestCase):
    def test_recommendation_cannot_bypass_approval_or_be_a_yellow_choice(self):
        ledger = self.root / "ledger.md"
        edit(ledger, "## 评审发现", """## 推荐默认

| ID | 日期 | 决定 | 类别 | 标签 | 状态 | 依据与影响 |
| --- | --- | --- | --- | --- | --- | --- |
| D-011 | 2026-12-23 | 试用免费 | 钱 | 推荐默认 | 待你定 | 盈利方式未定 |

## 评审发现""")
        for tag, status, code in (("AI 定", "已定", "red-line"), ("推荐默认", "已定", "ledger-row"),
                                  ("建议采纳", "待你定", "ledger-row"), ("候选", "待你定", "ledger-row")):
            with self.subTest(tag=tag, status=status):
                project = intake.Project(self.root)
                project.decisions["D-011"].update(标签=tag, 状态=status)
                self.assertIn(code, [i.code for i in intake.run_checks(project) if i.level == "错误"])
        project = intake.Project(self.root)
        project.header["阶段"] = "2 产品方案"
        project.flows[0]["rows"][0]["红线"] = "!D-011"
        project.rules["R-LOAN-04"]["decisions"] = ["D-011"]
        project.pending = [("D-011 收费吗？", "")]
        project.decisions["D-011"]["依据与影响"] = "-"
        errors = {i.code for i in intake.run_checks(project) if i.level == "错误"}
        self.assertTrue({"flow", "red-line", "question", "ledger-row"} <= errors, errors)
        edit(ledger, "D-011", "D-001")
        self.assertTrue(any("D-001 重复" in issue.message for issue in intake.Project(self.root).issues))

    def test_flow_layers_preserve_the_original_links_and_snapshot(self):
        project = intake.Project(self.root)
        self.assertEqual(intake.changes(project), [])
        rows = project.flows[0]["rows"]
        for row in rows:
            row["路径"] = "分支" if row["步"] in {"7", "8", "9"} else "主路径"
        self.assertFalse([i for i in intake.run_checks(project) if i.level == "错误"])
        self.assertIn("LOAN-7", {key for _, _, key, _ in intake.changes(project)})
        for step, path in ((1, "分支"), (3, "分支"), (7, "保障"), (9, ""), (10, "分支")):
            with self.subTest(step=step, path=path):
                original = rows[step - 1]["路径"]
                rows[step - 1]["路径"] = path
                self.assertTrue(any(i.level == "错误" and i.code == "flow-path" for i in intake.run_checks(project)))
                rows[step - 1]["路径"] = original
        project.header["阶段"] = "2 产品方案"
        rows[6]["做什么"] = "结果未知先核对，保证幂等"
        self.assertTrue(any(i.code == "flow-safeguard" and "第 7 步" in i.message
                            for i in intake.run_checks(project)))
        rows[6]["下一步"] = "404"
        self.assertTrue(any(i.code == "flow" and "404" in i.message for i in intake.run_checks(project)))
        edit(self.context / "defaults.md", "列表默认", "-")
        self.assertIn("defaults", self.codes())

    def test_red_rule_may_not_mix_an_authorized_decision_with_ai_approval(self):
        edit(self.context / "rules-loan.md", "| 权限 | D-003 |", "| 权限 | D-003、AI 定 |")
        self.assertIn("red-line", self.codes())

    def test_red_decision_may_not_be_ai(self) -> None:
        edit(self.root / "ledger.md", "| 权限 | 用户要求 | 已定 |\n| D-004", "| 权限 | AI 定 | 已定 |\n| D-004")
        self.assertIn("red-line", self.codes())

    def test_red_rule_needs_user_decision(self) -> None:
        edit(self.context / "rules-loan.md", "| 权限 | D-003 |", "| 权限 | G-01 |")
        self.assertIn("red-line", self.codes())

    def test_general_rule_may_cite_default_or_ai(self) -> None:
        edit(self.context / "rules-loan.md", "| 一般 | D-009 |", "| 一般 | G-06、AI 定 |")
        self.assertEqual(self.codes(), [])

    def test_unknown_default(self) -> None:
        edit(self.context / "rules-loan.md", "| 一般 | D-009 |", "| 一般 | G-99 |")
        self.assertIn("rule-decision", self.codes())

    def test_rule_needs_category(self) -> None:
        edit(self.context / "rules-loan.md", "| 一般 | D-009 |", "| 随便 | D-009 |")
        self.assertIn("rule-category", self.codes())

    def test_general_rule_mentioning_money_is_hint(self) -> None:
        edit(self.context / "rules-loan.md", "取书成功后给读者发一条短信", "取书成功后扣点 1 点")
        self.assertIn("red-line", self.codes(level="提示"))

    def test_decision_without_category(self) -> None:
        edit(self.root / "ledger.md", "| 承诺 | 用户要求 | 已定 |\n| D-002", "| - | 用户要求 | 已定 |\n| D-002")
        self.assertIn("ledger-row", self.codes())

    def test_flow_step_target_must_exist(self) -> None:
        edit(self.context / "flows.md", "| 办理取书 | 6 |", "| 办理取书 | 66 |")
        self.assertIn("flow", self.codes())

    def test_decision_step_needs_two_branches(self) -> None:
        edit(self.context / "flows.md", "| 是→4、否→9 |", "| 4 |")
        self.assertIn("flow", self.codes())

    def test_end_step_has_no_next(self) -> None:
        edit(self.context / "flows.md", "| 结束 | 读者 | 借阅结束 | - |", "| 结束 | 读者 | 借阅结束 | 1 |")
        self.assertIn("flow", self.codes())

    def test_flow_red_must_be_red_decision(self) -> None:
        edit(self.context / "flows.md", "| 读者预约与取消 | - |", "| 读者预约与取消 | D-005 |")
        self.assertIn("flow", self.codes())

    def test_each_decision_can_designate_only_one_primary_step(self) -> None:
        path = self.context / "flows.md"
        edit(path, "| 图书上架 | D-008 |", "| 图书上架 | D-008、D-001 |")
        edit(path, "| 超时自动取消 | D-001 |", "| 超时自动取消 | !D-001 |")
        self.assertNotIn("flow", self.codes())
        edit(path, "D-008、D-001", "D-008、!D-001")
        issues = intake.run_checks(intake.Project(self.root))
        self.assertTrue(any(i.code == "flow" and i.level == "错误" and
                            "重复指定 D-001" in i.message for i in issues))
        edit(path, "D-008、!D-001", "D-008、!!D-001")
        self.assertIn("flow", self.codes())

    def test_red_not_on_flow_is_hint(self) -> None:
        edit(self.context / "flows.md", "| 超时自动取消 | D-001 |", "| 超时自动取消 | - |")
        self.assertIn("red-unlinked", self.codes(level="提示"))

    def test_journey_module_must_have_flow(self) -> None:
        edit(self.context / "flows.md", "| 上架图书 | LOAN | 2 |", "| 上架图书 | PAY | 2 |")
        self.assertIn("flow", self.codes())

    def test_overview_needs_module_entries_and_named_branches(self) -> None:
        path = self.context / "flows.md"
        edit(path, "| LOAN | 2 |", "| LOAN | 1、2 |")
        self.assertIn("flow", self.codes())
        edit(path, "1、2", "继续上架→1、借阅→2")
        self.assertNotIn("flow", self.codes())
        edit(path, "| LOAN |", "| - |")
        self.assertIn("flow", self.codes())

    def test_unconfirmed_blocks_gate(self) -> None:
        (self.root / "confirmed.json").unlink()
        self.assertIn("gate", self.codes(gate=True))
        self.assertNotIn("gate", self.codes())


class RenderTests(IntakeTestCase):
    def test_view_is_for_people(self) -> None:
        intake.write_views(intake.Project(self.root))
        page = (self.root / "view.html").read_text(encoding="utf-8")
        self.assertLess(page.index('id="journey"'), page.index('id="flow-LOAN"'))
        self.assertIn('href="#flow-LOAN"', page)
        self.assertIn('class="flow-graph', page)
        self.assertIn("办理归还", page)
        self.assertNotIn('href="#ask-D-', page)
        self.assertNotIn("mermaid.min.js", page)
        self.assertNotIn("所有实体带 id 和 created_at", page)
        matrix = (self.root / "matrix.md").read_text(encoding="utf-8")
        self.assertIn("| 读者 | 取消(本人) | — | — | — |", matrix)
        self.assertIn("| 管理员 | 取书 | 归还 | — | — |", matrix)

    def test_changes_since_confirm(self) -> None:
        project = intake.Project(self.root)
        self.assertEqual(intake.changes(project), [])
        edit(self.context / "flows.md", "| 办理归还 | 10 |", "| 办理归还，检查有无破损 | 10 |")
        edit(self.root / "ledger.md", "| 只有管理员能办理取书和归还 | 权限 |", "| 只有管理员能办理取书和归还 | 一般 |")
        found = {(kind, key) for kind, _, key, _ in intake.changes(intake.Project(self.root))}
        self.assertIn(("改动", "LOAN-6"), found)
        self.assertIn(("删除", "D-003"), found)

    def test_confirm_writes_snapshot(self) -> None:
        with redirect_stdout(io.StringIO()):
            self.assertEqual(intake.reopen(intake.Project(self.root), 4), 0)
            self.assertEqual(intake.confirm(intake.Project(self.root), "2026-12-09 10:00"), 0)
        project = intake.Project(self.root)
        self.assertEqual(project.confirmed_at, "2026-12-09 10:00")
        self.assertIn("D-003", project.confirmed)
        self.assertIn("上次确认：2026-12-09 10:00", (self.root / "view.html").read_text(encoding="utf-8"))

    def test_confirm_refuses_with_errors(self) -> None:
        edit(self.context / "flows.md", "| 办理取书 | 6 |", "| 办理取书 | 66 |")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(intake.confirm(intake.Project(self.root), "2026-12-09 10:00"), 1)


class PackTests(IntakeTestCase):
    def run_pack(self) -> tuple[int, str]:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = intake.pack(intake.Project(self.root), TEMPLATE, "2026-11-12", authorized=True)
        return code, buffer.getvalue()

    def test_pack_rejects_changed_commitment_until_confirmed(self) -> None:
        edit(self.root / "ledger.md", "预约后 48 小时内未取书", "预约后 24 小时内未取书")
        self.assertEqual(self.codes(), [])  # 仍能预览变化和重新确认
        self.assertIn("confirmation-stale", self.codes(gate=True))
        intake.write_views(intake.Project(self.root))
        diff = (self.root / "view.html").read_text(encoding="utf-8").split('id="diff"')[1]
        self.assertIn("48 小时", diff)
        self.assertIn("24 小时", diff)
        code, output = self.run_pack()
        self.assertEqual(code, 1, output)
        self.assertIn("D-001", output)
        self.assertFalse(self.target.exists())
        self.assertFalse((self.root / "kickoff.md").exists())
        self.assertNotIn("已封存", (self.root / "ledger.md").read_text(encoding="utf-8"))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(intake.confirm(intake.Project(self.root), "2026-12-16 10:00"), 1)
            self.assertEqual(intake.reopen(intake.Project(self.root), 2), 0)
            for path in self.context.glob("*.md"):
                text = intake.read(path)
                if "48 小时" in text:
                    path.write_text(text.replace("48 小时", "24 小时"), encoding="utf-8")
            for _ in (2, 3, 4):
                self.assertEqual(intake.confirm(intake.Project(self.root), "2026-12-16 10:00"), 0)
        self.assertEqual(self.run_pack()[0], 0)

    def test_gate_checks_changed_flow_and_delegation_but_not_unrelated_edits(self) -> None:
        path = self.context / "flows.md"
        edit(path, "| 办理归还 | 10 |", "| 办理归还，检查有无破损 | 10 |")
        self.assertIn("confirmation-stale", self.codes(gate=True))
        edit(path, "| 办理归还，检查有无破损 | 10 |", "| 办理归还 | 10 |")
        edit(self.root / "ledger.md", "用户明确目标并授权出包后", "获准写入目标目录后")
        self.assertEqual(self.codes(gate=True), [])
        edit(self.root / "ledger.md", "分页与排序默认值", "分页、排序和保存期限")
        self.assertIn("confirmation-stale", self.codes(gate=True))

    def test_authorization_and_flow_capability_are_visible_and_must_be_confirmed(self) -> None:
        for key, title, value in (("STANDING_AUTHORIZATION", "常设授权", "允许主分支推送"),
                                  ("PROJECT_BOUNDARIES", "项目额外边界", "外部调用先审批"),
                                  (None, "LOAN-2", "取书短信通知")):
            with self.subTest(title=title):
                project = intake.Project(self.root)
                if key:
                    project.pack[key] = value
                else:
                    project.flows[0]["rows"][1]["能力"] = value
                self.assertEqual([row[2] for row in intake.changes(project)], [title])
                self.assertIn("confirmation-stale", [i.code for i in intake.run_checks(project, gate=True)])
                intake.write_views(project)
                diff = (self.root / "view.html").read_text(encoding="utf-8").split('id="diff"')[1]
                self.assertIn(value, diff)
                self.assertIn(value, (self.root / "view.html").read_text(encoding="utf-8"))

    def test_snapshot_additions_deletions_and_malformed_records(self) -> None:
        path = self.root / "confirmed.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        del data["items"]["AI 定范围"]
        data["items"]["D-099"] = {"kind": "红线", "text": "已移除的承诺", "stage": "2"}
        path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual({row[0] for row in intake.changes(intake.Project(self.root))}, {"新增", "删除"})
        self.assertIn("confirmation-stale", self.codes(gate=True))
        path.write_text('{"at": "2026-12-16", "items": []}', encoding="utf-8")
        self.assertIn("confirmed", self.codes(gate=True))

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
        self.assertIn("--kickoff LIB-001 LIB-002", kickoff)
        self.assertLess(kickoff.index("--sync-backlog"), kickoff.index("提交批准文档"))
        self.assertLess(kickoff.index("提交批准文档"), kickoff.index("--kickoff"))
        self.assertIn("自动接力", kickoff)
        self.assertIn("顺序 3、4 还没有 spec", kickoff)
        self.assertIn("顺序 4（取书后读者收到短信，初版之后）", kickoff)
        self.assertIn("回顾 demo", kickoff)
        self.assertIn("先按 docs/howto/open-unit.md 查", kickoff)
        self.assertIn("核心可观察结果", kickoff)
        self.assertIn("Promote 目标", kickoff)
        self.assertNotIn("S-XXX-NN 通过", kickoff)

    def test_packed_drafts_can_be_approved_and_started_by_the_real_validator(self) -> None:
        code, output = self.run_pack()
        self.assertEqual(code, 0, output)

        def run(*args):
            result = subprocess.run(args, cwd=self.target, capture_output=True, text=True,
                                    encoding="utf-8", errors="replace")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return result.stdout

        def commit(message):
            run("git", "add", "-A")
            run("git", "-c", "user.name=test", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                "commit", "-q", "-m", message)

        commit("项目初始化")
        for unit in ("LIB-001-scaffold", "LIB-002-reserve"):
            directory = self.target / "docs/work" / unit
            edit(directory / "spec.md", "> 状态：`draft`", "> 状态：`approved`")
            edit(directory / "spec.md", "- 批准依据：", "- 批准依据：我批准两份规格")
            edit(directory / "spec.md", "- 批准时间：", "- 批准时间：`2026-12-16`\n- 接力探针：`2026-12-16` 通过")
            edit(directory / "plan.md", "工作单元状态：`draft`", "工作单元状态：`approved`")
        validate = [sys.executable, "-B", "scripts/validate_docs.py"]
        run(*validate, "--sync-backlog")
        commit("LIB-001 LIB-002 批准首批单元")
        self.assertIn("自动接力到 LIB-002", run(*validate, "--kickoff", "LIB-001", "LIB-002"))

    def test_kickoff_for_single_unit_has_no_relay_and_no_detailing(self) -> None:
        units = self.root / "units.md"
        edit(units, "| 2 | 读者能预约和取消图书，管理员能上架 | 读者预约与取消、图书上架 | 1 | 功能 | L1 | LIB-002-reserve |\n", "")
        edit(units, "| 3 | 管理员能办理取书和归还，超时自动取消 | 管理员办理取书归还、超时自动取消 | 2 | 功能 | L1 | - |\n", "")
        edit(units, "| 4 | 取书后读者收到短信 | 取书短信通知 | 3 | 功能 | - | - |\n", "")
        text = intake.kickoff_text(intake.Project(self.root), "2026-11-12")
        self.assertIn("--kickoff LIB-001", text)
        self.assertNotIn("relay.md", text)
        self.assertNotIn("细化后面的单元", text)
        self.assertIn("## 2. 回顾", text)

    def test_duplicate_unit_id_cannot_reach_kickoff(self) -> None:
        project = intake.Project(self.root)
        project.units[2]["目录"] = "LIB-002-reserve"
        self.assertTrue(any(i.code == "units" and "重复" in i.message for i in intake.run_checks(project, gate=True)))

    def test_kickoff_respects_actual_modes_and_parallel_boundary(self) -> None:
        project = intake.Project(self.root)
        project.specs["LIB-002-reserve"]["modes"] = ["A"]
        text = intake.kickoff_text(project, "2026-12-16").split("## 2.")[0]
        self.assertNotIn("都是方式 B", text)
        self.assertNotIn("--kickoff LIB-001 LIB-002", text)  # B + A 不够自动接力门槛
        self.assertIn("--kickoff LIB-001", text)
        self.assertIn("--kickoff LIB-002", text)
        self.assertIn("人工验收", text)
        project.specs["LIB-001-scaffold"]["modes"] = ["A"]
        self.assertFalse([i for i in intake.run_checks(project, gate=True) if i.level == "错误"])
        text = intake.kickoff_text(project, "2026-12-16").split("## 2.")[0]
        self.assertIn("同场验收", text)
        self.assertIn("--kickoff LIB-001 LIB-002", text)
        self.assertNotIn("交接后等待人工验收", text)
        self.assertIn("第二个交接后", text)
        project.specs["LIB-002-reserve"]["modes"] = ["B"]
        self.assertFalse([i for i in intake.run_checks(project, gate=True) if i.level == "错误"])
        text = intake.kickoff_text(project, "2026-12-16").split("## 2.")[0]
        self.assertNotIn("--kickoff LIB-001 LIB-002", text)
        self.assertIn("前一个归档后用 --kickoff LIB-002", text)
        project.units[1]["线"] = "L2"
        text = intake.kickoff_text(project, "2026-12-16").split("## 2.")[0]
        self.assertIn("parallel.md", text)
        self.assertNotIn("--kickoff", text)
        self.assertNotIn("我批准", text)
        self.assertNotIn("approved", text)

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
