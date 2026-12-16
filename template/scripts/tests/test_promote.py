"""在独立 Git 项目里覆盖收尾前、暂存区和提交后。"""
import contextlib
import io
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path

from .test_validate_docs import create_valid_root, create_work_unit, load_validator, register_backlog, write_file

UNIT = "docs/work/EX-001-example"
FACT = "docs/specs/orders.md"
RULES = "docs/context/rules.md"
CASES = "docs/context/acceptance.md"
LOG = "docs/testlog.md"
ROUTE = "`specs/orders.md#取消` ← `context/rules.md#R-ORD-03`、`context/acceptance.md#S-ORD-07`"
LINK = "[取消](../specs/orders.md#取消)"
LIVE = f"| R-ORD-03 | 现行见{LINK}。待实现：批量取消 |\n"
OLD = "# 订单\n\n## 取消\n\n原条件。\n\n## 修订记录\n"
NEW = OLD.replace("原条件", "允许撤销待处理订单")
LOG_HEADER = "| 日期 | 场景 | 改动 | 验证 | specs | 审查 |\n| --- | --- | --- | --- | --- | --- |\n"


class PromoteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = load_validator()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        create_valid_root(self.root)
        self.git("init", "-q")
        self.git("config", "core.autocrlf", "false")
        self.write(FACT, OLD)
        self.write(RULES, "| R-ORD-03 | 原条件及批量取消 |\n")
        self.write(CASES, "## S-ORD-07 取消\n\n- 预期：状态变更。\n")
        self.write(LOG, LOG_HEADER)
        self.commit("初始")

    def git(self, *args, ok=True):
        result = subprocess.run(
            ["git", "-c", "user.name=test", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
            cwd=self.root, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def write(self, path, text):
        write_file(self.root, path, text)

    def append(self, path, text):
        self.write(path, (self.root / path).read_text(encoding="utf-8") + text)

    def commit(self, title):
        self.git("add", "-A")
        self.git("commit", "-qm", title)

    def codes(self, gate=False):
        return [issue.code for issue in self.v.validate_repository(self.root, archive_gate=gate, today=date(2026, 11, 20))]

    def start(self, mapping="- Promote " + ROUTE):
        create_work_unit(self.root)
        self.append(UNIT + "/spec.md", f"\n## 涉及的当前事实\n\n{mapping}\n")
        register_backlog(self.root, [("EX-001", "EX-001-example", "in_progress")])
        self.append(RULES, "| R-ORD-04 | 与取消无关 |\n")
        self.commit("批准 EX-001")

    def archive(self, decisions="", status="verified"):
        self.write(UNIT + "/plan.md", f"- 工作单元状态：`{status}`\n- 归档状态：`archived`\n\n## 决策与偏差\n{decisions}\n")
        register_backlog(self.root, [])

    def sync(self):
        self.write(FACT, NEW)
        self.write(RULES, LIVE)
        self.append(CASES, f"- 依据：{LINK}\n")

    def fix(self, target=ROUTE):
        self.append(LOG, f"| 2026-11-20 | s | c | v | 待同步 {target} | 无 |\n")
        self.commit("调整\n\nMode: fix")

    def test_wrong_row_wrong_section_and_examples_do_not_count(self):
        self.start()
        self.archive()
        self.write(FACT, NEW)
        self.append(RULES, f"| R-ORD-05 | {LINK} |\n")
        self.append(CASES, f"<!-- {LINK} -->\n`{LINK}`\n```\n{LINK}\n```\n## S-ORD-08\n{LINK}\n")
        self.assertEqual(self.codes().count("promote-link"), 2)
        self.write(RULES, LIVE)
        self.assertEqual(self.codes(), ["promote-link"])
        self.append(FACT, "## 其他\n\n另一个结果。\n")
        self.write(CASES, f"## S-ORD-07 取消\n{LINK.replace('#取消', '#其他')}\n")
        self.assertEqual(self.codes(), ["promote-link"])

    def test_partial_delivery_reuses_current_links_without_touching_baseline(self):
        self.start()
        self.write(RULES, LIVE)
        self.append(CASES, f"- 依据：{LINK}\n")
        self.commit("已有有效引用")
        self.archive()
        self.write(FACT, NEW)
        self.assertEqual(self.codes(), [])
        self.commit("EX-001 归档")
        self.assertEqual(self.codes(True), [])
        # 新一轮重构可以移动标题和现行引用，不回写原来的归档快照。
        for path in (FACT, RULES, CASES):
            self.write(path, (self.root / path).read_text(encoding="utf-8").replace("取消", "撤销"))
        self.commit("重命名")
        self.assertEqual(self.codes(True), [])

    def test_scope_and_target_are_required_at_close_not_before_creation(self):
        self.start("- Promote `specs/new.md#交付`")
        self.assertEqual(self.codes(), [])
        self.archive()
        self.assertIn("promote-target", self.codes())
        self.write("docs/specs/new.md", "## 交付\n<!-- 未写 -->\n## 修订记录\n记录\n")
        self.assertIn("promote-target", self.codes())
        self.write("docs/specs/new.md", "## 交付\n结果\n")
        self.assertEqual(self.codes(), [])
        self.write(UNIT + "/spec.md", "> 状态：`approved`\n## 涉及的当前事实\n- 无\n")
        self.assertIn("promote-scope", self.codes())

    def test_missing_ambiguous_and_malformed_source(self):
        self.start()
        self.assertEqual(self.codes(), [])
        self.write(RULES, "| R-ORD-04 | R-ORD-03 |\n")
        self.assertIn("promote-source", self.codes())
        self.write(RULES, LIVE + LIVE)
        self.assertIn("promote-source", self.codes())
        self.append(UNIT + "/plan.md", "\n## 决策与偏差\n- Promote `specs/../else.md#标题`\n")
        self.assertIn("promote-format", self.codes())

    def test_document_title_and_revision_record_are_not_delivery_sections(self):
        self.start("- Promote `specs/orders.md#订单`\n- Promote `specs/orders.md#修订记录`")
        self.archive()
        self.append(FACT, "- 新增记录\n")
        self.assertEqual(self.codes().count("promote-target"), 2)

    def test_only_touching_revision_history_fails_and_carried_over_fact_still_needs_sources(self):
        self.start()
        self.archive()
        self.append(FACT, "- 修改无关记录\n")
        self.assertIn("promote-unchanged", self.codes())
        self.archive("- 沿用 `specs/orders.md#取消` `0000000`：无效提交")
        self.assertIn("promote-unchanged", self.codes())
        base = self.git("rev-parse", "--short", "HEAD").stdout.strip()
        self.archive(f"- 沿用 `specs/orders.md#取消` `{base}`：前一单元已交付同一约束，集成测试覆盖重放")
        self.assertEqual(self.codes().count("promote-link"), 2)
        self.write(RULES, LIVE)
        self.append(CASES, LINK)
        self.assertEqual(self.codes(), [])

    def test_cross_module_rework_added_in_plan(self):
        self.start()
        self.sync()
        self.archive("- Promote `specs/stock.md#释放` ← `context/rules.md#R-ORD-03`")
        self.assertIn("promote-target", self.codes())
        self.write("docs/specs/stock.md", "## 释放\n释放库存。\n")
        self.assertIn("promote-link", self.codes())
        self.write(RULES, LIVE.replace("现行见", "[库存](../specs/stock.md#释放)，现行见"))
        self.assertEqual(self.codes(), [])

    def test_shared_target_promoted_once_during_sequential_archives(self):
        self.start()
        create_work_unit(self.root, "EX-002-next")
        self.append("docs/work/EX-002-next/spec.md", f"\n## 涉及的当前事实\n- Promote {ROUTE}\n")
        self.commit("批准 EX-002")
        self.sync()
        self.archive()
        register_backlog(self.root, [("EX-002", "EX-002-next", "in_progress")])
        self.assertEqual(self.codes(), [])
        self.commit("EX-001 归档")
        base = self.git("rev-parse", "--short", "HEAD").stdout.strip()
        self.write("docs/work/EX-002-next/plan.md",
                   "- 工作单元状态：`verified`\n- 归档状态：`archived`\n\n## 决策与偏差\n"
                   f"- 沿用 `specs/orders.md#取消` `{base}`：前一个单元一并同步了最终取消条件\n")
        register_backlog(self.root, [])
        self.assertEqual(self.codes(), [])
        self.commit("EX-002 归档")
        self.assertEqual(self.codes(True), [])

    def test_descoped_only_checks_retained_delivery(self):
        self.start()
        self.archive(status="descoped")
        self.assertEqual(self.codes(), [])
        self.archive("- Promote `specs/stock.md#释放`", "descoped")
        self.assertIn("promote-target", self.codes())

    def test_existing_project_upgrades_in_flight_without_editing_approved_scope(self):
        self.start("- 旧版自由文本")
        self.assertEqual(self.codes(), [])
        self.archive()
        self.assertIn("promote-scope", self.codes())
        self.archive("- Promote " + ROUTE)
        self.sync()
        self.assertEqual(self.codes(), [])

    def test_post_commit_gate_replays_skipped_checks(self):
        self.start()
        self.archive()
        self.commit("EX-001 漏同步")
        self.assertIn("promote-link", self.codes(True))
        self.assertIn("promote-unchanged", self.codes(True))

    def test_gate_distinguishes_pre_upgrade_archive_from_new_missing_scope(self):
        self.start("- 旧版自由文本")
        self.archive()
        self.commit("旧版归档")
        self.assertEqual(self.codes(True), [])
        self.write("scripts/vd_promote.py", "# 已升级\n")
        create_work_unit(self.root, "EX-002-next")
        self.commit("升级工作流，新增单元")
        create_work_unit(self.root, "EX-002-next", work_status="verified", archive_status="archived")
        self.commit("绕过钩子漏填目标")
        self.assertIn("promote-scope", self.codes(True))

    def test_rework_adds_a_new_acceptance_scenario_that_needs_mapping(self):
        self.start()
        self.append(UNIT + "/spec.md", "\n## 验收标准\n- AC-01（`用户要求`）：跨日取消仍退还（S-ORD-08）。\n")
        self.sync()
        self.append(CASES, f"\n## S-ORD-08 跨日\n{LINK}\n")
        self.archive()
        self.assertEqual(self.codes(), ["promote-source"])
        self.archive("- Promote `specs/orders.md#取消` ← `context/acceptance.md#S-ORD-08`")
        self.assertEqual(self.codes(), [])

    def test_inline_code_in_scenario_lists_is_checked(self):
        self.start()
        self.append(UNIT + "/spec.md", "\n## 验收标准\n- AC-01（`用户要求`）：仍退还（`S-ORD-07`、`S-ORD-08`）。\n")
        self.sync()
        self.archive()
        self.assertEqual(self.codes(), ["promote-source"])
        self.append(CASES, f"\n## S-ORD-08 跨日\n{LINK}\n")
        self.archive("- Promote `specs/orders.md#取消` ← `context/acceptance.md#S-ORD-08`")
        self.assertEqual(self.codes(), [])

    def test_fix_clearing_cannot_drop_sources_or_other_modules(self):
        self.fix(ROUTE + "；`specs/stock.md#释放`")
        self.write(LOG, LOG_HEADER)
        self.assertIn("promote-link", self.codes())
        self.sync()
        self.assertEqual(self.codes(), ["promote-target"])
        self.write("docs/specs/stock.md", "## 释放\n退还\n")
        self.assertEqual(self.codes(), [])
        self.commit("收一下")
        self.assertEqual(self.codes(True), [])

    def test_fix_old_form_and_no_baseline_work(self):
        self.fix("orders.md「取消」")
        self.write(LOG, LOG_HEADER)
        self.assertIn("promote-unchanged", self.codes())
        self.write(FACT, NEW)
        self.assertEqual(self.codes(), [])

    def test_fix_can_enrich_pending_source_before_clear_but_cannot_drop_it(self):
        target = "`specs/orders.md#取消`"
        self.fix(target)
        original = self.git("show", "HEAD:" + LOG).stdout
        self.write(LOG, original.replace(target, ROUTE))
        self.assertEqual(self.codes(), [])
        self.commit("补全待同步来源")
        self.write(LOG, original)
        self.assertIn("promote-scope", self.codes())
        self.write(LOG, LOG_HEADER)
        self.assertEqual(self.codes().count("promote-link"), 2)

    def test_fix_cancellation_needs_matching_historical_content(self):
        old = self.git("rev-parse", "--short", "HEAD").stdout.strip()
        self.write(FACT, NEW)
        self.fix("`specs/orders.md#取消`")
        current = self.git("rev-parse", "--short", "HEAD").stdout.strip()
        self.append(LOG, f"\n- 沿用 `specs/orders.md#取消` `{old}`：撤回修正\n")
        self.commit("抵消操作，引用了错误版本")
        self.write(LOG, LOG_HEADER)
        self.assertIn("promote-unchanged", self.codes())
        self.write(LOG, self.git("show", "HEAD:" + LOG).stdout.replace(old, current))
        self.commit("修正依据")
        self.write(LOG, LOG_HEADER)
        self.assertEqual(self.codes(), [])

    def test_fix_corrects_a_typo_without_losing_the_pending_obligation(self):
        self.fix(ROUTE.replace("#取消", "#撤销"))
        corrected = self.git("show", "HEAD:" + LOG).stdout.replace("#撤销", "#取消")
        self.write(LOG, corrected.replace("| s |", "| 另一笔 |"))
        self.assertIn("promote-target", self.codes())
        self.write(LOG, corrected.split(" ← ")[0] + " | 无 |\n")
        self.assertIn("promote-target", self.codes())
        self.write(LOG, corrected)
        self.assertEqual(self.codes(), [])
        self.commit("更正原行的小节定位")
        self.write(LOG, LOG_HEADER)
        self.assertIn("promote-unchanged", self.codes())
        self.sync()
        self.assertEqual(self.codes(), [])

    def test_commit_hook_reads_staged_snapshot_even_if_worktree_is_correct(self):
        self.start()
        # 用真实钩子和校验器，保留 create_valid_root 的配置，不引入宿主项目的环境契约。
        scripts = Path(__file__).parents[1]
        target = self.root / "scripts"
        for source in (scripts / "validate_docs.py", scripts / "gate.py", *scripts.glob("vd_*.py")):
            shutil.copy2(source, target)
        (target / "hooks").mkdir()
        hook = target / "hooks/commit-msg"
        shutil.copy2(scripts / "hooks/commit-msg", hook)
        hook.chmod(0o755)
        self.git("config", "core.hooksPath", "scripts/hooks")
        self.archive()
        self.git("add", "-A")
        self.sync()
        self.assertEqual(self.codes(), [])
        result = self.git("commit", "-qm", "EX-001 只暂存归档", ok=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("promote-unchanged", result.stdout + result.stderr)
        self.commit("EX-001 归档")
        self.assertEqual(self.codes(True), [])
        self.fix("`specs/orders.md#取消`")
        self.write(LOG, LOG_HEADER)
        self.git("add", LOG)
        self.assertNotEqual(self.git("commit", "-qm", "收一下", ok=False).returncode, 0)

    def test_impact_includes_approval_history_and_other_active_consumers(self):
        self.start()
        self.append(UNIT + "/spec.md", "\n- AC-03 见 EX-004\n")
        self.write("docs/context/noise.md", "AC-03、EX-004，其他局部标识\n")
        self.append(CASES, "另见 R-ORD-03\n")
        create_work_unit(self.root, "EX-002-next")
        self.append("docs/work/EX-002-next/spec.md", "- 依赖 S-ORD-07\n")
        self.write("docs/context/shared.md", LINK)
        self.append(LOG, "| 2026-11-20 | s | c | v | 待同步 `specs/orders.md#取消` | 无 |\n")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(self.v.report_impact(self.root, "EX-001"), 0)
        for evidence in ("相关提交 " + RULES, "docs/context/shared.md:1", "EX-002-next/spec.md", "S-ORD-07"):
            self.assertIn(evidence, output.getvalue())
        self.assertNotIn("noise.md", output.getvalue())
        self.assertIn("关联 docs/testlog.md:3", output.getvalue())

    def test_fix_impact_respects_last_closeout_title_and_prior_commit_links(self):
        self.write("docs/context/outdated.md", "旧批次\n")
        self.commit("修改\n\nMode: fix")
        self.append(LOG, "\n")
        self.commit("收一下")
        self.append(RULES, "新批次关联文件\n")
        self.commit("调整\n\nMode: fix\n稍后收一下")
        self.fix()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(self.v.report_impact(self.root, "fix"), 0)
        self.assertIn("相关提交 " + RULES, output.getvalue())
        self.assertNotIn("outdated.md", output.getvalue())

    def test_new_dangling_anchor_and_renamed_target_but_not_legacy_or_history(self):
        self.write(RULES, f"{LINK}\n[旧](../specs/orders.md#缺失)\n")
        self.commit("存量")
        self.assertEqual(self.codes(), [])
        self.append(RULES, "[错](../specs/orders.md#别处)\n")
        self.assertEqual(self.codes(), ["spec-anchor"])
        self.write(RULES, LINK)
        self.write(FACT, NEW.replace("取消", "撤回"))
        self.assertEqual(self.codes(), ["spec-anchor"])

    def test_simple_anchor_and_escaped_chinese(self):
        self.write(FACT, "## 数据契约（归档时再生成）\n\n### `user_id`\n\n字段\n")
        self.write(RULES, "[数据](../specs/orders.md#%E6%95%B0%E6%8D%AE契约归档时再生成) [字段](../specs/orders.md#user_id)")
        self.assertEqual(self.codes(), [])
