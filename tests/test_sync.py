import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
SYNC_SCRIPT = REPO / "cli/sync.py"
GIT = ["git", "-c", "user.email=t@t", "-c", "user.name=test", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]
PLACEHOLDERS = {
    "<PROJECT_NAME>": "示例项目",
    "<PROJECT_SUMMARY>": "一个示例。\n\n两个模块。",
    "<WORK_ID_PREFIX>": "EX",
    "<DOC_VALIDATION_COMMAND>": "python scripts/validate_docs.py",
    "<PROJECT_VERIFICATION>": "改后端跑 api",
    "<PROJECT_BOUNDARIES>": "无",
    "<STANDING_AUTHORIZATION>": "线内本地提交（2026-11-12）",
    "<CODE_QUALITY>": "无",
}


def load_sync():
    spec = importlib.util.spec_from_file_location("workflow_sync", SYNC_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run([*GIT, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=False)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


class SyncTests(unittest.TestCase):
    """用真实模板建一个临时模板仓库和一个套了模板的项目，再改模板、同步。"""

    @classmethod
    def setUpClass(cls) -> None:
        if shutil.which("git") is None:
            raise unittest.SkipTest("需要 git")
        cls.sync = load_sync()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.repo = base / "workflow"
        self.project = base / "project"
        shutil.copytree(REPO / "template", self.repo / "template", ignore=shutil.ignore_patterns("__pycache__"))
        git(self.repo, "init", "-q")
        self.v1 = self.commit_template("v1")
        shutil.copytree(self.repo / "template", self.project)
        for path in self.project.rglob("*.md"):
            text = path.read_text(encoding="utf-8")
            for placeholder, value in PLACEHOLDERS.items():
                text = text.replace(placeholder, value)
            path.write_text(text, encoding="utf-8", newline="\n")
        (self.project / "scripts/template-version").write_text(self.v1 + "\n", encoding="utf-8")
        git(self.project, "init", "-q")
        self.commit_project("套模板")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def commit_template(self, message: str) -> str:
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", message)
        return git(self.repo, "rev-parse", "HEAD")

    def commit_project(self, message: str) -> None:
        git(self.project, "add", "-A")
        git(self.project, "commit", "-q", "--no-verify", "-m", message)

    def edit(self, root: Path, path: str, old: str, new: str) -> None:
        file = root / path
        text = file.read_text(encoding="utf-8")
        self.assertIn(old, text, path)
        file.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")

    def run_sync(self, **kwargs) -> tuple[int, str]:
        code, lines = self.sync.sync(self.project, self.repo, **kwargs)
        return code, "\n".join(lines)

    def release_v2(self) -> str:
        self.edit(self.repo, "template/docs/howto/archive.md", "# 单元收尾与归档", "# 单元收尾与归档（v2）")
        self.edit(self.repo, "template/AGENTS.md", "## 2. 权威顺序", "## 2. 权威顺序（v2）")
        (self.repo / "template/docs/howto/new-step.md").write_text("# 新步骤\n", encoding="utf-8", newline="\n")
        (self.repo / "template/scripts/hooks/post-thing").write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")
        (self.repo / "template/docs/backlog.md").write_text("# 模板改了 backlog\n", encoding="utf-8", newline="\n")
        return self.commit_template("v2")

    def test_fresh_project_has_nothing_to_sync(self) -> None:
        code, output = self.run_sync()
        self.assertEqual(code, 0, output)
        self.assertIn("没有差异", output)

    def test_cli_finds_template_repo_from_another_directory(self) -> None:
        script = self.repo / "cli/sync.py"
        script.parent.mkdir()
        shutil.copyfile(SYNC_SCRIPT, script)
        result = subprocess.run([sys.executable, "-B", str(script), "."], cwd=self.project,
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("没有差异", result.stdout)

    def test_preview_writes_nothing(self) -> None:
        self.release_v2()
        code, output = self.run_sync()
        self.assertEqual(code, 0, output)
        self.assertIn("更新  docs/howto/archive.md", output)
        self.assertIn("更新  AGENTS.md", output)
        self.assertIn("新增  docs/howto/new-step.md", output)
        self.assertIn("预览，没有写入", output)
        self.assertEqual(git(self.project, "status", "--short"), "")

    def test_apply_updates_template_owned_files_only(self) -> None:
        v2 = self.release_v2()
        code, output = self.run_sync(apply=True)
        self.assertEqual(code, 0, output)
        self.assertIn("（v2）", (self.project / "docs/howto/archive.md").read_text(encoding="utf-8"))
        self.assertTrue((self.project / "docs/howto/new-step.md").is_file())
        self.assertIn("git add --chmod=+x scripts/hooks/post-thing", output)
        self.assertNotIn("模板改了", (self.project / "docs/backlog.md").read_text(encoding="utf-8"))
        self.assertEqual((self.project / "scripts/template-version").read_text(encoding="utf-8").strip(), v2)
        kernel = (self.project / "AGENTS.md").read_text(encoding="utf-8")
        self.assertTrue(kernel.startswith("# 示例项目 开发工作协议\n"))
        self.assertIn("## 2. 权威顺序（v2）", kernel)
        self.assertIn("- 单元前缀：`EX`", kernel)
        self.assertIn("- 常设授权：线内本地提交（2026-11-12）", kernel)
        self.commit_project("同步模板")
        self.assertIn("没有差异", self.run_sync()[1])

    def test_project_kernel_above_section_14_equals_template(self) -> None:
        template = self.sync.split_kernel((self.repo / "template/AGENTS.md").read_text(encoding="utf-8"))
        project = self.sync.split_kernel((self.project / "AGENTS.md").read_text(encoding="utf-8"))
        self.assertEqual(project[1], template[1], "第 14 节以上不应含占位符")
        self.assertNotEqual(project[2], template[2])

    def test_promote_upgrade_protects_baselines_and_archived_units(self) -> None:
        # 模拟未带对账模块的旧模板，以及已填写过产品规划的项目。
        modules = ("scripts/vd_promote.py", "scripts/tests/test_promote.py")
        saved = {}
        for path in modules:
            source = self.repo / "template" / path
            saved[path] = source.read_bytes()
            source.unlink()
            (self.project / path).unlink()
        base = self.commit_template("旧版")
        (self.project / "scripts/template-version").write_text(base + "\n", encoding="utf-8")
        files = {
            "scripts/workflow.conf": ("kernel-max-chars 6500\ngate api python -m unittest\ngate-input api server/*\n"
                                      "env-group api/config.example api/*.yml\n"),
            "api/config.example": "# 凭据：否；缺失：用默认值；端口\nPORT=3000\n",
            "api/app.yml": "port: ${PORT:3000}\n",
            "docs/legacy.md": "# 历史项目说明\n",
            "docs/context/roadmap.md": "# 未来规划\n批量操作仍需交付。\n",
            "docs/specs/order.md": "# 订单\n## 取消\n单笔取消。\n",
            "docs/work/EX-001-old/spec.md": "# 旧格式\n> 状态：`approved`\n",
            "docs/work/EX-001-old/plan.md": (
                "- 工作单元状态：`verified`\n- 归档状态：`archived`\n\n## 回修\n\n"
                "| 日期 | 用户原话 | 状态 | 改动或去向 | 提交 |\n| --- | --- | --- | --- | --- |\n"
                "| 2026-11-20 | 显示页码 | `延后` | 用户 2026-11-20 同意 | 无 |\n"
            ),
        }
        for name, content in files.items():
            file = self.project / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(content, encoding="utf-8")
        self.commit_project("历史单元")
        for path, content in saved.items():
            (self.repo / "template" / path).write_bytes(content)
        self.commit_template("增加对账能力")
        code, output = self.run_sync(apply=True)
        self.assertEqual(code, 0, output)
        for name in modules:
            self.assertTrue((self.project / name).is_file())
        for name, content in files.items():
            self.assertEqual((self.project / name).read_text(encoding="utf-8"), content)
        git(self.project, "config", "core.hooksPath", "scripts/hooks")
        result = subprocess.run([sys.executable, "-B", "scripts/validate_docs.py"], cwd=self.project,
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # 在安装后的项目里运行，验证样例不依赖宿主配置、工作单元编号或 Git 历史。
        result = subprocess.run(
            [sys.executable, "-B", "-m", "unittest",
             "scripts.tests.test_validate_docs.TemplateConsistencyTests.test_unit_created_from_template_passes",
             "scripts.tests.test_promote.PromoteTests.test_commit_hook_reads_staged_snapshot_even_if_worktree_is_correct"],
            cwd=self.project, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_template_owned_files_have_no_placeholders(self) -> None:
        for path in sorted((REPO / "template").rglob("*")):
            relative = path.relative_to(REPO / "template").as_posix()
            if path.is_file() and self.sync.is_managed(relative):
                text = path.read_text(encoding="utf-8")
                self.assertIsNone(self.sync.LEGACY_PLACEHOLDER.search(text), relative)

    def test_locally_changed_file_is_reported_not_overwritten(self) -> None:
        self.release_v2()
        self.edit(self.project, "docs/howto/archive.md", "\n", "\n\n项目自己加的\n")
        self.commit_project("项目改 howto")
        code, output = self.run_sync(apply=True)
        self.assertEqual(code, 1)
        self.assertIn("没动  docs/howto/archive.md：项目里改过", output)
        self.assertIn("项目自己加的", (self.project / "docs/howto/archive.md").read_text(encoding="utf-8"))
        self.commit_project("同步其余")
        code, output = self.run_sync(apply=True, take=["docs/howto/archive.md"])
        self.assertEqual(code, 0, output)
        self.assertNotIn("项目自己加的", (self.project / "docs/howto/archive.md").read_text(encoding="utf-8"))

    def test_locally_changed_kernel_is_reported(self) -> None:
        self.release_v2()
        self.edit(self.project, "AGENTS.md", "\n", "\n\n（项目改）\n")
        self.commit_project("项目改内核")
        code, output = self.run_sync(apply=True)
        self.assertEqual(code, 1)
        self.assertIn("没动  AGENTS.md", output)
        self.assertIn("（项目改）", (self.project / "AGENTS.md").read_text(encoding="utf-8"))

    def test_uncommitted_project_change_blocks_apply(self) -> None:
        self.release_v2()
        self.edit(self.project, "docs/howto/archive.md", "\n", "\n\n没提交\n")
        code, output = self.run_sync(apply=True, take=["docs/howto/archive.md"])
        self.assertEqual(code, 1)
        self.assertIn("有未提交改动", output)
        self.assertEqual((self.project / "scripts/template-version").read_text(encoding="utf-8").strip(), self.v1)

    def test_unknown_baseline_needs_base_argument(self) -> None:
        self.release_v2()
        (self.project / "scripts/template-version").unlink()
        self.commit_project("老项目没有版本文件")
        code, output = self.run_sync()
        self.assertEqual(code, 1)
        self.assertIn("基线未知", output)
        code, output = self.run_sync(base=self.v1)
        self.assertEqual(code, 0, output)
        self.assertIn("更新  docs/howto/archive.md", output)

    def test_legacy_placeholders_in_baseline_are_wildcards(self) -> None:
        relay = "template/docs/howto/relay.md"
        self.edit(self.repo, relay, "<前缀>-005", "<WORK_ID_PREFIX>-005")
        old = self.commit_template("旧版：howto 里还有占位符")
        self.edit(self.project, "docs/howto/relay.md", "<前缀>-005", "EX-005")
        (self.project / "scripts/template-version").write_text(old + "\n", encoding="utf-8")
        self.commit_project("老项目：占位符换成了前缀")
        self.edit(self.repo, relay, "<WORK_ID_PREFIX>-005", "<前缀>-005")
        self.commit_template("新版：去掉占位符")
        code, output = self.run_sync(apply=True)
        self.assertEqual(code, 0, output)
        self.assertIn("更新  docs/howto/relay.md", output)
        self.assertIn("<前缀>-005", (self.project / "docs/howto/relay.md").read_text(encoding="utf-8"))

    def test_uncommitted_template_change_is_not_synced(self) -> None:
        self.edit(self.repo, "template/docs/howto/archive.md", "# 单元收尾与归档", "# 没提交的改动")
        code, output = self.run_sync()
        self.assertIn("模板有未提交改动", output)
        self.assertNotIn("更新  docs/howto/archive.md", output)


if __name__ == "__main__":
    unittest.main()
