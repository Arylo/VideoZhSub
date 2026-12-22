import io
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

SKILL_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_DIR / "scripts"))
sys.path.insert(0, str(SKILL_DIR.parent / "milestone" / "scripts"))
import milestone as milestone_cli  # noqa: E402
import ticket as ticket_cli  # noqa: E402


BODY = """## 背景

原始背景。

## 目标

原始目标。

## 预期范围

### 包含

包含事项。

### 不包含

不包含事项。

## 验收标准

可演示结果。

## 关联

- 前置工单：无
- 关联工单：无
- 参考资料：无
"""

PLAN_BODY = """## 目标与依据

依据。

## 详细方案

方案。

## 实施步骤

步骤。

## 详细验收标准

验收。

## 风险与恢复方式

回退。

## 待确认事项

无。
"""

TICK = chr(96)


class TicketCLITest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="vzs-ticket-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "docs/tickets").mkdir(parents=True)
        (self.root / "docs/tickets/AGENTS.md").write_text("# tickets\n", encoding="utf-8")
        ticket_cli.sync_ticket_list(self.root)
        (self.root / "docs/milestones").mkdir(parents=True)
        (self.root / "docs/milestones/AGENTS.md").write_text("# milestones\n", encoding="utf-8")
        self._git("init", "-q")
        self._git("config", "user.email", "ticket-tests@example.com")
        self._git("config", "user.name", "Ticket Tests")
        self._git("add", ".")
        self._git("commit", "-q", "-m", "test: initial")
        milestone_cli.new_milestone(self.root, "v0.2.0", "manual", "manual")
        milestone_cli.add_milestone_plan(
            self.root, "v0.2.0", "初始版本计划", PLAN_BODY, "manual", "manual"
        )
        self._git("add", ".")
        self._git("commit", "-q", "-m", "test: milestone")

    def _git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.root), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    def _ticket_text(self):
        return (self.root / "docs/tickets/VZS-1/TICKET.md").read_text(encoding="utf-8")

    def _milestone_text(self):
        return (self.root / "docs/milestones/v0.2.0/MILESTONE.md").read_text(encoding="utf-8")

    def _ticket_list_text(self):
        return (self.root / "docs/tickets/README.md").read_text(encoding="utf-8")

    def assertClean(self):
        self.assertEqual(ticket_cli.check_tree(self.root), [])
        self.assertEqual(milestone_cli.check_milestones(self.root), [])

    def test_new_ticket_assigns_number_and_metadata(self):
        path = ticket_cli.new_ticket(
            self.root,
            "首个工单",
            BODY,
            "manual", "manual",
            target_version="v0.2.0",
            comment="创建依据",
        )
        self.assertEqual(path, self.root / "docs/tickets/VZS-1/TICKET.md")
        text = path.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# VZS-1 首个工单\n"))
        self.assertIn("- 状态：ToDo", text)
        self.assertIn("- 目标版本：[v0.2.0](../../milestones/v0.2.0/MILESTONE.md)", text)
        self.assertIn("- 当前计划：无", text)
        self.assertIn("### manual@manual ", text)
        self.assertIn("创建依据", text)
        self.assertNotIn("工作区：", text)
        self.assertRegex(
            text, r"### manual@manual \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}\n"
        )
        tree = self._git("rev-parse", "HEAD^{tree}").strip()
        self.assertRegex(text, rf"基于 .+@[0-9a-f]{{6}}（tree {tree[:6]}）")
        self.assertNotIn(f"（tree {tree}）", text)
        self.assertFalse((path.parent / "plan").exists())
        milestone = self._milestone_text()
        self.assertIn("- [VZS-1](../../tickets/VZS-1/TICKET.md)：首个工单", milestone)

        second = ticket_cli.new_ticket(self.root, "第二个", BODY, "manual", "manual")
        self.assertEqual(second.parent.name, "VZS-2")
        second_text = second.read_text(encoding="utf-8")
        self.assertIn("- 目标版本：未排期", second_text)
        self.assertIn("创建工单。", second_text)
        self.assertClean()

    def test_git_context_records_six_char_commit_and_tree_sha(self):
        ctx = ticket_cli.git_context(self.root)
        commit = self._git("rev-parse", "HEAD").strip()
        tree = self._git("rev-parse", "HEAD^{tree}").strip()
        self.assertEqual(ctx["commit"], commit)
        self.assertEqual(ctx["tree"], tree[:6])
        self.assertEqual(ctx["baseline"], f"{ctx['branch']}@{commit[:6]}（tree {tree[:6]}）")

    def test_new_rejects_leftover_placeholder_without_creating_directory(self):
        with self.assertRaisesRegex(ticket_cli.TicketError, "模板占位符"):
            ticket_cli.new_ticket(
                self.root,
                "坏工单",
                BODY.replace("原始背景", "<背景>"),
                "manual",
                "manual",
            )
        self.assertFalse((self.root / "docs/tickets/VZS-1").exists())

    def test_new_rejects_reordered_sections(self):
        reordered = (
            BODY.replace("## 背景", "## __TMP__")
            .replace("## 目标", "## 背景")
            .replace("## __TMP__", "## 目标")
        )
        with self.assertRaisesRegex(ticket_cli.TicketError, "章节顺序"):
            ticket_cli.new_ticket(self.root, "乱序", reordered, "manual", "manual")
        self.assertFalse((self.root / "docs/tickets/VZS-1").exists())

    def test_plan_versions_update_current_and_replacement(self):
        ticket_cli.new_ticket(self.root, "计划测试", BODY, "manual", "manual")
        plan_one = ticket_cli.add_plan(self.root, "VZS-1", "第一版方案", PLAN_BODY, "manual", "manual")
        self.assertEqual(plan_one.name, "PLAN-1.md")
        one_text = plan_one.read_text(encoding="utf-8")
        self.assertTrue(one_text.startswith("# PLAN-1 第一版方案\n"))
        self.assertIn("- 替代计划：无", one_text)
        self.assertIn("- 制定时间：", one_text)
        self.assertIn("- Git 基线：", one_text)
        self.assertRegex(one_text, r"- Git 基线：.+@[0-9a-f]{6}（tree [0-9a-f]{6}）")
        self.assertIn("- 工作区：", one_text)
        text = self._ticket_text()
        self.assertIn("- 当前计划：[PLAN-1](plan/PLAN-1.md)", text)
        self.assertIn("新增当前计划：[PLAN-1](plan/PLAN-1.md)。", text)

        plan_two = ticket_cli.add_plan(self.root, "VZS-1", "第二版方案", PLAN_BODY, "manual", "manual")
        self.assertEqual(plan_two.name, "PLAN-2.md")
        self.assertTrue(plan_one.exists())
        self.assertTrue(plan_two.exists())
        two_text = plan_two.read_text(encoding="utf-8")
        self.assertIn("- 替代计划：[PLAN-1](PLAN-1.md)", two_text)
        text = self._ticket_text()
        self.assertEqual(text.count("- 当前计划："), 1)
        self.assertIn("- 当前计划：[PLAN-2](plan/PLAN-2.md)", text)
        self.assertIn("新增当前计划：[PLAN-2](plan/PLAN-2.md)，替代 [PLAN-1](plan/PLAN-1.md)。", text)
        self.assertClean()

    def test_status_machine_and_rollback(self):
        ticket_cli.new_ticket(self.root, "状态测试", BODY, "manual", "manual")
        path = self.root / "docs/tickets/VZS-1/TICKET.md"
        before = path.read_text(encoding="utf-8")
        with self.assertRaisesRegex(ticket_cli.TicketError, "必须有当前计划"):
            ticket_cli.change_status(self.root, "VZS-1", "Ready to Dev", "开始开发", "manual", "manual")
        self.assertEqual(path.read_text(encoding="utf-8"), before)

        ticket_cli.add_plan(self.root, "VZS-1", "第一版方案", PLAN_BODY, "manual", "manual")
        ticket_cli.change_status(self.root, "VZS-1", "Ready to Dev", "计划已确认", "manual", "manual")
        with self.assertRaisesRegex(ticket_cli.TicketError, "不能原地"):
            ticket_cli.change_status(self.root, "VZS-1", "Ready to Dev", "重复", "manual", "manual")
        with self.assertRaisesRegex(ticket_cli.TicketError, "跳到"):
            ticket_cli.change_status(self.root, "VZS-1", "Ready to Release", "跳级", "manual", "manual")
        ticket_cli.change_status(self.root, "VZS-1", "In-progress", "开始实现", "manual", "manual")
        ticket_cli.change_status(self.root, "VZS-1", "Ready to Dev", "退回重审计划", "manual", "manual")
        ticket_cli.change_status(self.root, "VZS-1", "In-progress", "计划已修正", "manual", "manual")
        ticket_cli.change_status(self.root, "VZS-1", "Ready to Release", "验证完成", "manual", "manual")
        ticket_cli.change_status(self.root, "VZS-1", "Done", "已发布", "manual", "manual")

        text = path.read_text(encoding="utf-8")
        self.assertIn("- 状态：Done", text)
        self.assertIn(f"状态流转：{TICK}{'ToDo'}{TICK} → {TICK}{'Ready to Dev'}{TICK}", text)
        self.assertIn("退回重审计划", text)
        self.assertClean()

    def test_version_and_revision_keep_history(self):
        ticket_cli.new_ticket(self.root, "修订测试", BODY, "manual", "manual")
        with self.assertRaisesRegex(ticket_cli.TicketError, "里程碑不存在"):
            ticket_cli.change_version(self.root, "VZS-1", "v9.9.9", "不存在", "manual", "manual")
        ticket_cli.change_version(self.root, "VZS-1", "v0.2.0", "纳入版本", "manual", "manual")
        text = self._ticket_text()
        self.assertIn("- 目标版本：[v0.2.0](../../milestones/v0.2.0/MILESTONE.md)", text)
        self.assertIn(f"目标版本：{TICK}未排期{TICK} → {TICK}v0.2.0{TICK}。", text)
        self.assertIn("- [VZS-1](../../tickets/VZS-1/TICKET.md)：修订测试", self._milestone_text())
        with self.assertRaisesRegex(ticket_cli.TicketError, "没有变化"):
            ticket_cli.change_version(self.root, "VZS-1", "v0.2.0", "重复", "manual", "manual")

        revised = BODY.replace("原始背景", "修订后的背景").replace("原始目标", "修订后的目标")
        ticket_cli.revise_ticket(self.root, "VZS-1", revised, "补充新事实", "manual", "manual")
        text = self._ticket_text()
        self.assertIn("修订后的背景", text)
        self.assertIn("修订后的目标", text)
        self.assertNotIn("原始背景", text)
        self.assertIn("创建工单。", text)
        self.assertIn("更新工单正文。", text)
        self.assertIn("补充新事实", text)
        self.assertEqual(text.count("## Comments"), 1)
        self.assertClean()

    def test_new_ticket_removes_directory_if_milestone_refresh_fails(self):
        with mock.patch.object(
            ticket_cli,
            "_refresh_milestone_tickets",
            side_effect=ticket_cli.TicketError("刷新失败"),
        ):
            with self.assertRaisesRegex(ticket_cli.TicketError, "刷新失败"):
                ticket_cli.new_ticket(
                    self.root, "回滚测试", BODY, "manual", "manual", target_version="v0.2.0"
                )
        self.assertFalse((self.root / "docs/tickets/VZS-1").exists())
        self.assertClean()

    def test_check_reports_placeholder_and_number_gap(self):
        first = ticket_cli.new_ticket(self.root, "一号", BODY, "manual", "manual")
        ticket_cli.new_ticket(self.root, "二号", BODY, "manual", "manual")
        first.write_text(
            first.read_text(encoding="utf-8").replace("原始背景", "原始背景 <背景>"),
            encoding="utf-8",
        )
        errors = ticket_cli.check_tree(self.root)
        self.assertTrue(any("模板占位符" in error for error in errors), errors)
        shutil.rmtree(first.parent)
        errors = ticket_cli.check_tree(self.root)
        self.assertTrue(any("连续递增" in error for error in errors), errors)

    def test_check_accepts_ticket_numbers_past_ten(self):
        for number in range(1, 11):
            ticket_cli.new_ticket(self.root, f"工单{number}", BODY, "manual", "manual")
        self.assertEqual(ticket_cli.check_tree(self.root), [])

    def test_ticket_list_tracks_ticket_changes(self):
        ticket_cli.new_ticket(self.root, "首个工单", BODY, "manual", "manual")
        self.assertEqual(
            self._ticket_list_text(),
            "# 工单列表\n\n"
            "## 未发布里程碑\n\n"
            "### v0.2.0\n\n"
            "无。\n\n"
            "## 未分类\n\n"
            "| 工单 | 状态 | 目标版本 | 当前计划 | 标题 |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| [VZS-1](VZS-1/TICKET.md) | ToDo | 未排期 | 无 | 首个工单 |\n\n"
            "## 已发布里程碑\n\n"
            "无。\n",
        )
        self.assertEqual(ticket_cli.list_tickets(self.root), self._ticket_list_text())

        ticket_cli.new_ticket(self.root, "第二个", BODY, "manual", "manual")
        self.assertIn(
            "| [VZS-2](VZS-2/TICKET.md) | ToDo | 未排期 | 无 | 第二个 |",
            self._ticket_list_text(),
        )

        ticket_cli.add_plan(self.root, "VZS-1", "第一版方案", PLAN_BODY, "manual", "manual")
        self.assertIn(
            "| [VZS-1](VZS-1/TICKET.md) | ToDo | 未排期 | [PLAN-1](VZS-1/plan/PLAN-1.md) | 首个工单 |",
            self._ticket_list_text(),
        )

        ticket_cli.change_status(self.root, "VZS-1", "Ready to Dev", "计划已确认", "manual", "manual")
        self.assertIn(
            "| [VZS-1](VZS-1/TICKET.md) | Ready to Dev | 未排期 | [PLAN-1](VZS-1/plan/PLAN-1.md) | 首个工单 |",
            self._ticket_list_text(),
        )

        ticket_cli.change_version(self.root, "VZS-1", "v0.2.0", "纳入版本", "manual", "manual")
        text = self._ticket_list_text()
        self.assertIn(
            "## 未发布里程碑\n\n### v0.2.0\n\n| 工单 | 状态 | 目标版本 | 当前计划 | 标题 |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| [VZS-1](VZS-1/TICKET.md) | Ready to Dev | v0.2.0 | "
            "[PLAN-1](VZS-1/plan/PLAN-1.md) | 首个工单 |\n",
            text,
        )
        self.assertLess(text.index("### v0.2.0"), text.index("## 未分类"))
        self.assertLess(text.index("| [VZS-2]"), text.index("## 已发布里程碑"))

        revised = BODY.replace("原始背景", "修订后的背景")
        ticket_cli.revise_ticket(self.root, "VZS-1", revised, "补充新事实", "manual", "manual")
        self.assertIn(
            "| [VZS-1](VZS-1/TICKET.md) | Ready to Dev | v0.2.0 | [PLAN-1](VZS-1/plan/PLAN-1.md) | 首个工单 |",
            self._ticket_list_text(),
        )
        self.assertEqual(ticket_cli.list_tickets(self.root), self._ticket_list_text())
        self.assertClean()

    def test_ticket_list_groups_by_release_state(self):
        ticket_cli.new_ticket(
            self.root, "未发布版本", BODY, "manual", "manual", target_version="v0.2.0"
        )
        ticket_cli.new_ticket(self.root, "未分类", BODY, "manual", "manual")
        text = self._ticket_list_text()
        self.assertLess(text.index("## 未发布里程碑"), text.index("## 未分类"))
        self.assertLess(text.index("## 未分类"), text.index("## 已发布里程碑"))
        self.assertIn(
            "## 未发布里程碑\n\n### v0.2.0\n\n| 工单 | 状态 | 目标版本 | 当前计划 | 标题 |\n",
            text,
        )
        self.assertIn("| [VZS-1](VZS-1/TICKET.md) | ToDo | v0.2.0 | 无 | 未发布版本 |", text)
        self.assertIn("| [VZS-2](VZS-2/TICKET.md) | ToDo | 未排期 | 无 | 未分类 |", text)
        self.assertLess(text.index("| [VZS-1]"), text.index("## 未分类"))
        self.assertTrue(text.endswith("## 已发布里程碑\n\n无。\n"))

        milestone_path = self.root / "docs/milestones/v0.2.0/MILESTONE.md"
        milestone_path.write_text(
            milestone_path.read_text(encoding="utf-8").replace(
                "- 状态：ToDo", "- 状态：Released"
            ),
            encoding="utf-8",
        )
        ticket_cli.sync_ticket_list(self.root)
        text = self._ticket_list_text()
        self.assertIn("## 未发布里程碑\n\n无。\n", text)
        self.assertIn("## 已发布里程碑\n\n### v0.2.0\n\n| 工单 |", text)
        self.assertLess(text.index("| [VZS-2]"), text.index("### v0.2.0"))
        self.assertLess(text.index("## 未分类"), text.index("## 已发布里程碑"))
        self.assertEqual(ticket_cli.check_tree(self.root), [])

    def test_check_reports_stale_or_missing_ticket_list_and_sync_rebuilds(self):
        ticket_cli.new_ticket(self.root, "一号", BODY, "manual", "manual")
        ticket_cli.new_ticket(self.root, "二号", BODY, "manual", "manual")
        list_path = self.root / "docs/tickets/README.md"
        expected = list_path.read_text(encoding="utf-8")

        list_path.write_text(expected.replace("二号", "被手改"), encoding="utf-8")
        errors = ticket_cli.check_tree(self.root)
        self.assertTrue(any("工单列表与工单不一致" in error for error in errors), errors)
        self.assertEqual(ticket_cli.sync_ticket_list(self.root), list_path)
        self.assertEqual(list_path.read_text(encoding="utf-8"), expected)
        self.assertEqual(ticket_cli.check_tree(self.root), [])

        list_path.unlink()
        errors = ticket_cli.check_tree(self.root)
        self.assertTrue(
            any("docs/tickets/README.md: 文件不存在" in error for error in errors), errors
        )
        ticket_cli.sync_ticket_list(self.root)
        self.assertEqual(ticket_cli.check_tree(self.root), [])

        stray = self.root / "docs/tickets/LIST.md"
        stray.write_text("# 工单列表\n", encoding="utf-8")
        errors = ticket_cli.check_tree(self.root)
        self.assertTrue(
            any("只允许 AGENTS.md、README.md 与 VZS-N/ 目录" in error for error in errors),
            errors,
        )
        stray.unlink()

    def test_new_ticket_rolls_back_list_and_milestone_when_list_refresh_fails(self):
        list_before = self._ticket_list_text()
        milestone_before = self._milestone_text()
        with mock.patch.object(
            ticket_cli,
            "_refresh_ticket_list",
            side_effect=ticket_cli.TicketError("列表刷新失败"),
        ):
            with self.assertRaisesRegex(ticket_cli.TicketError, "列表刷新失败"):
                ticket_cli.new_ticket(
                    self.root, "回滚测试", BODY, "manual", "manual", target_version="v0.2.0"
                )
        self.assertFalse((self.root / "docs/tickets/VZS-1").exists())
        self.assertEqual(self._ticket_list_text(), list_before)
        self.assertEqual(self._milestone_text(), milestone_before)
        self.assertClean()

    def test_status_transition_rolls_back_when_list_refresh_fails(self):
        ticket_cli.new_ticket(self.root, "回滚状态", BODY, "manual", "manual")
        ticket_cli.add_plan(self.root, "VZS-1", "计划", PLAN_BODY, "manual", "manual")
        path = self.root / "docs/tickets/VZS-1/TICKET.md"
        ticket_before = path.read_text(encoding="utf-8")
        list_before = self._ticket_list_text()
        with mock.patch.object(
            ticket_cli,
            "_refresh_ticket_list",
            side_effect=ticket_cli.TicketError("列表刷新失败"),
        ):
            with self.assertRaisesRegex(ticket_cli.TicketError, "列表刷新失败"):
                ticket_cli.change_status(self.root, "VZS-1", "Ready to Dev", "开始", "manual", "manual")
        self.assertEqual(path.read_text(encoding="utf-8"), ticket_before)
        self.assertEqual(self._ticket_list_text(), list_before)
        self.assertClean()

    def test_version_change_rolls_back_when_list_refresh_fails(self):
        ticket_cli.new_ticket(self.root, "版本回滚", BODY, "manual", "manual")
        ticket_before = self._ticket_text()
        milestone_before = self._milestone_text()
        list_before = self._ticket_list_text()
        with mock.patch.object(
            ticket_cli,
            "_refresh_ticket_list",
            side_effect=ticket_cli.TicketError("列表刷新失败"),
        ):
            with self.assertRaisesRegex(ticket_cli.TicketError, "列表刷新失败"):
                ticket_cli.change_version(self.root, "VZS-1", "v0.2.0", "纳入版本", "manual", "manual")
        self.assertEqual(self._ticket_text(), ticket_before)
        self.assertEqual(self._milestone_text(), milestone_before)
        self.assertEqual(self._ticket_list_text(), list_before)
        self.assertClean()

    def test_check_reports_current_plan_mismatch(self):
        ticket_cli.new_ticket(self.root, "计划一致性", BODY, "manual", "manual")
        ticket_cli.add_plan(self.root, "VZS-1", "第一版方案", PLAN_BODY, "manual", "manual")
        path = self.root / "docs/tickets/VZS-1/TICKET.md"
        text = path.read_text(encoding="utf-8")
        text = text.replace("- 当前计划：[PLAN-1](plan/PLAN-1.md)", "- 当前计划：无")
        path.write_text(text, encoding="utf-8")
        errors = ticket_cli.check_tree(self.root)
        self.assertTrue(any("已有计划" in error for error in errors), errors)

    def test_cli_main_dispatches_commands(self):
        body_file = self.root / "body.md"
        body_file.write_text(BODY, encoding="utf-8")
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.object(ticket_cli, "ROOT", self.root):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(
                    ticket_cli.main([
                        "new",
                        "--title",
                        "CLI 工单",
                        "--body-file",
                        str(body_file),
                        "--source",
                        "manual",
                        "--agent",
                        "manual",
                    ]),
                    0,
                )
            self.assertIn("docs/tickets/VZS-1/TICKET.md", stdout.getvalue())
            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(ticket_cli.main(["check"]), 0)
            self.assertIn("ticket: OK", stdout.getvalue())
            stdout = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
                self.assertEqual(ticket_cli.main(["list"]), 0)
            self.assertIn("VZS-1", stdout.getvalue())
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                self.assertEqual(
                    ticket_cli.main([
                        "status",
                        "VZS-1",
                        "--to",
                        "In-progress",
                        "--content",
                        "跳过计划",
                        "--source",
                        "manual",
                        "--agent",
                        "manual",
                    ]),
                    1,
                )
            self.assertIn("ticket:", stderr.getvalue())

    def test_cli_help(self):
        result = subprocess.run(
            [sys.executable, str(SKILL_DIR / "scripts/ticket.py"), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("check", result.stdout)
        self.assertIn("list", result.stdout)
        self.assertIn("sync", result.stdout)
        self.assertNotIn("milestone", result.stdout)

    def _run_cli(self, argv):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.object(ticket_cli, "ROOT", self.root):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = ticket_cli.main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def _comment_headers(self, text):
        return [
            line
            for line in text.splitlines()
            if re.match(r"^### .*\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", line)
        ]

    def test_all_writes_record_source_and_agent(self):
        header_re = re.compile(
            r"^### [^\s@]+@[^\s@]+ \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$"
        )
        ticket_cli.new_ticket(self.root, "评论头", BODY, "deepseek-flash", "DSH")
        ticket_cli.add_plan(
            self.root, "VZS-1", "方案", PLAN_BODY, "deepseek-flash", "planner"
        )
        ticket_cli.append_comment(
            self.root, "VZS-1", "评审意见\n\n### 小标题", "deepseek-flash", "reviewer"
        )
        ticket_cli.change_status(
            self.root, "VZS-1", "Ready to Dev", "确认计划", "deepseek-flash", "DSH"
        )
        ticket_cli.change_version(
            self.root, "VZS-1", "v0.2.0", "纳入版本", "deepseek-flash", "DSH"
        )
        revised = BODY.replace("原始背景", "修订后的背景")
        ticket_cli.revise_ticket(
            self.root, "VZS-1", revised, "补充事实", "deepseek-flash", "DSH"
        )
        text = self._ticket_text()
        headers = self._comment_headers(text)
        self.assertEqual(len(headers), 6, headers)
        for header in headers:
            self.assertRegex(header, header_re)
            self.assertEqual(header.count("@"), 1, header)
        self.assertTrue(
            any(header.startswith("### deepseek-flash@DSH ") for header in headers),
            headers,
        )
        self.assertTrue(
            any(header.startswith("### deepseek-flash@planner ") for header in headers),
            headers,
        )
        self.assertTrue(
            any(header.startswith("### deepseek-flash@reviewer ") for header in headers),
            headers,
        )
        self.assertIn("### 小标题", text)
        self.assertClean()

    def test_cli_requires_agent_for_all_write_commands(self):
        ticket_cli.new_ticket(self.root, "已有工单", BODY, "manual", "manual")
        body_file = self.root / "body.md"
        body_file.write_text(BODY, encoding="utf-8")
        plan_file = self.root / "plan.md"
        plan_file.write_text(PLAN_BODY, encoding="utf-8")
        ticket_before = self._ticket_text()
        milestone_before = self._milestone_text()
        list_before = self._ticket_list_text()
        cases = [
            ["new", "--title", "缺 Agent", "--body-file", str(body_file)],
            ["plan", "VZS-1", "--title", "缺 Agent", "--body-file", str(plan_file)],
            ["comment", "VZS-1", "--text", "缺 Agent"],
            ["status", "VZS-1", "--to", "In-progress", "--content", "缺 Agent"],
            ["version", "VZS-1", "v0.2.0", "--content", "缺 Agent"],
            ["revise", "VZS-1", "--body-file", str(body_file), "--content", "缺 Agent"],
        ]
        for argv in cases:
            with self.subTest(command=argv[0]):
                stderr = io.StringIO()
                with mock.patch.object(ticket_cli, "ROOT", self.root):
                    with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
                        with self.assertRaises(SystemExit) as caught:
                            ticket_cli.main([*argv, "--source", "manual"])
                self.assertEqual(caught.exception.code, 2)
                self.assertIn("--agent", stderr.getvalue())
                self.assertFalse((self.root / "docs/tickets/VZS-2").exists())
                self.assertEqual(self._ticket_text(), ticket_before)
                self.assertEqual(self._milestone_text(), milestone_before)
                self.assertEqual(self._ticket_list_text(), list_before)

    def test_invalid_agent_and_source_are_rejected_without_writing(self):
        ticket_cli.new_ticket(self.root, "已有工单", BODY, "manual", "manual")
        before = self._ticket_text()
        for bad_source, bad_agent in (
            ("manual", "bad agent"),
            ("manual", "DSH@x"),
            ("manual", ""),
        ):
            with self.subTest(source=bad_source, agent=bad_agent):
                with self.assertRaises(ticket_cli.TicketError) as caught:
                    ticket_cli.new_ticket(self.root, "非法", BODY, bad_source, bad_agent)
                self.assertFalse((self.root / "docs/tickets/VZS-2").exists())
                self.assertEqual(self._ticket_text(), before)
                self.assertTrue(
                    "必须是非空标识符" in str(caught.exception), str(caught.exception)
                )
        with self.assertRaisesRegex(
            ticket_cli.TicketError, "来源必须是非空标识符（实际模型名或 manual）且不含 @"
        ):
            ticket_cli.new_ticket(self.root, "非法", BODY, "bad model", "DSH")
        self.assertFalse((self.root / "docs/tickets/VZS-2").exists())
        for bad in ("", "   ", "DSH agent", "DSH\tagent", "DSH\nagent", "DSH@x"):
            with self.subTest(bad_agent=bad):
                code, _, stderr = self._run_cli([
                    "comment", "VZS-1", "--text", "非法",
                    "--source", "manual", "--agent", bad,
                ])
                self.assertEqual(code, 1)
                self.assertIn("Agent 必须是非空标识符且不含 @", stderr)
                self.assertEqual(self._ticket_text(), before)
        for bad in ("bad model", "bad\tmodel", "bad@model"):
            with self.subTest(bad_source=bad):
                code, _, stderr = self._run_cli([
                    "comment", "VZS-1", "--text", "非法",
                    "--source", bad, "--agent", "DSH",
                ])
                self.assertEqual(code, 1)
                self.assertIn("来源必须是非空标识符", stderr)
                self.assertEqual(self._ticket_text(), before)
        self.assertClean()

    def test_legacy_comment_headers_stay_valid_and_unchanged(self):
        ticket_cli.new_ticket(self.root, "历史评论", BODY, "deepseek-flash", "DSH")
        path = self.root / "docs/tickets/VZS-1/TICKET.md"
        original = path.read_text(encoding="utf-8")
        current = re.search(r"(?m)^### deepseek-flash@DSH .+$", original)
        self.assertIsNotNone(current)
        legacy_header = "### deepseek-flash 2026-12-21T14:04:27+08:00"
        path.write_text(
            original.replace(current.group(0), legacy_header), encoding="utf-8"
        )
        self.assertEqual(ticket_cli.check_tree(self.root), [])
        ticket_cli.append_comment(
            self.root, "VZS-1", "追评", "deepseek-flash", "reviewer"
        )
        text = path.read_text(encoding="utf-8")
        self.assertIn(legacy_header, text)
        headers = self._comment_headers(text)
        self.assertTrue(
            any(
                header.startswith("### deepseek-flash@reviewer ")
                for header in headers
            ),
            headers,
        )
        self.assertClean()

    def test_check_rejects_malformed_header_but_accepts_plain_subheading(self):
        ticket_cli.new_ticket(self.root, "校验", BODY, "manual", "manual")
        path = self.root / "docs/tickets/VZS-1/TICKET.md"
        original = path.read_text(encoding="utf-8")
        path.write_text(
            original.replace("### manual@manual ", "### manual@@manual ", 1),
            encoding="utf-8",
        )
        errors = ticket_cli.check_tree(self.root)
        self.assertTrue(
            any("Comments 缺少标准评论头" in error for error in errors), errors
        )
        path.write_text(original, encoding="utf-8")
        ticket_cli.append_comment(
            self.root, "VZS-1", "说明\n\n### 普通小标题", "manual", "manual"
        )
        self.assertIn("### 普通小标题", path.read_text(encoding="utf-8"))
        self.assertClean()


if __name__ == "__main__":
    unittest.main()
