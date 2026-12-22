import io
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

SKILL_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_DIR / "scripts"))
sys.path.insert(0, str(SKILL_DIR.parent / "ticket" / "scripts"))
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

TICK = chr(96)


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


class MilestoneCLITest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="vzs-milestone-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "docs/tickets").mkdir(parents=True)
        (self.root / "docs/tickets/AGENTS.md").write_text("# tickets\n", encoding="utf-8")
        (self.root / "docs/milestones").mkdir(parents=True)
        (self.root / "docs/milestones/AGENTS.md").write_text("# milestones\n", encoding="utf-8")
        self._git("init", "-q")
        self._git("config", "user.email", "milestone-tests@example.com")
        self._git("config", "user.name", "Milestone Tests")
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

    def _milestone_text(self):
        return (self.root / "docs/milestones/v0.2.0/MILESTONE.md").read_text(encoding="utf-8")

    def assertClean(self):
        self.assertEqual(milestone_cli.check_milestones(self.root), [])

    def _ready_ticket(self, title: str) -> str:
        path = ticket_cli.new_ticket(
            self.root, title, BODY, "manual", "manual", target_version="v0.2.0"
        )
        ref = path.parent.name
        ticket_cli.add_plan(self.root, ref, "发布计划", PLAN_BODY, "manual", "manual")
        ticket_cli.change_status(self.root, ref, "Ready to Dev", "方案确认", "manual", "manual")
        ticket_cli.change_status(self.root, ref, "In-progress", "开始开发", "manual", "manual")
        ticket_cli.change_status(self.root, ref, "Ready to Release", "验证完成", "manual", "manual")
        return ref

    def _begin_version(self) -> None:
        milestone_cli.change_milestone_status(
            self.root, "v0.2.0", "In-progress", "开始版本", "manual", "manual"
        )

    def test_milestone_status_machine_and_records(self):
        path = self.root / "docs/milestones/v0.2.0/MILESTONE.md"
        with self.assertRaisesRegex(milestone_cli.TicketError, "不能原地"):
            milestone_cli.change_milestone_status(self.root, "v0.2.0", "ToDo", "重复", "manual", "manual")
        with self.assertRaisesRegex(milestone_cli.TicketError, "跳到"):
            milestone_cli.change_milestone_status(self.root, "v0.2.0", "Released", "跳级", "manual", "manual")
        with self.assertRaisesRegex(milestone_cli.TicketError, "里程碑状态必须是"):
            milestone_cli.change_milestone_status(self.root, "v0.2.0", "Bogus", "未知", "manual", "manual")
        milestone_cli.change_milestone_status(self.root, "v0.2.0", "In-progress", "开始版本", "manual", "manual")
        text = path.read_text(encoding="utf-8")
        self.assertIn("- 状态：In-progress", text)
        self.assertIn("## Comments", text)
        self.assertNotIn("## 变更记录", text)
        self.assertNotIn("工作区：", text)
        self.assertIn(f"状态流转：{TICK}ToDo{TICK} → {TICK}In-progress{TICK}。", text)
        milestone_cli.change_milestone_status(self.root, "v0.2.0", "ToDo", "退回重排", "manual", "manual")
        milestone_cli.change_milestone_status(self.root, "v0.2.0", "In-progress", "重新开始", "manual", "manual")
        milestone_cli.change_milestone_status(self.root, "v0.2.0", "Released", "发布验证通过", "manual", "manual")
        text = path.read_text(encoding="utf-8")
        self.assertIn("- 状态：Released", text)
        self.assertIn(f"状态流转：{TICK}In-progress{TICK} → {TICK}Released{TICK}。", text)
        for record in ("开始版本", "退回重排", "重新开始", "发布验证通过"):
            self.assertIn(record, text)
        self.assertClean()

    def test_milestone_creation_starts_without_plan_and_records_state(self):
        before = self._milestone_text()
        with self.assertRaisesRegex(milestone_cli.TicketError, "里程碑已存在"):
            milestone_cli.new_milestone(self.root, "v0.2.0", "manual", "manual")
        with self.assertRaisesRegex(milestone_cli.TicketError, "版本必须是"):
            milestone_cli.new_milestone(self.root, "bad", "manual", "manual")
        self.assertFalse((self.root / "docs/milestones/v0.3.0").exists())
        path = milestone_cli.new_milestone(self.root, "v0.3.0", "manual", "manual", "建立 v0.3.0")
        text = path.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# v0.3.0 里程碑\n"))
        self.assertIn("- 状态：ToDo", text)
        self.assertIn("- 当前计划：无", text)
        self.assertFalse((self.root / "docs/plan").exists())
        self.assertIn("建立 v0.3.0", text)
        self.assertEqual(self._milestone_text(), before)
        listing = milestone_cli.list_milestones(self.root)
        self.assertIn(
            "| [v0.2.0](v0.2.0/MILESTONE.md) | ToDo | "
            "[PLAN-1](v0.2.0/plan/PLAN-1.md) | 0 |",
            listing,
        )
        self.assertIn("| [v0.3.0](v0.3.0/MILESTONE.md) | ToDo | 无 | 0 |", listing)
        self.assertClean()

    def test_milestone_ticket_list_is_derived_and_repairable(self):
        ticket_cli.new_ticket(self.root, "一号", BODY, "manual", "manual", target_version="v0.2.0")
        ticket_cli.new_ticket(self.root, "二号", BODY, "manual", "manual", target_version="v0.2.0")
        path = self.root / "docs/milestones/v0.2.0/MILESTONE.md"
        text = path.read_text(encoding="utf-8")
        rows = (
            "- [VZS-1](../../tickets/VZS-1/TICKET.md)：一号\n"
            "- [VZS-2](../../tickets/VZS-2/TICKET.md)：二号"
        )
        self.assertIn(rows, text)
        broken = text.replace(rows, "无。")
        self.assertNotEqual(broken, text)
        path.write_text(broken, encoding="utf-8")
        errors = milestone_cli.check_milestones(self.root)
        self.assertTrue(any("清单与目标版本不一致" in error for error in errors), errors)
        milestone_cli.sync_milestones(self.root, "v0.2.0")
        self.assertIn(rows, path.read_text(encoding="utf-8"))
        self.assertClean()
        ticket_cli.change_version(self.root, "VZS-1", "未排期", "移出本版", "manual", "manual")
        text = path.read_text(encoding="utf-8")
        self.assertNotIn("VZS-1", text)
        self.assertIn("- [VZS-2](../../tickets/VZS-2/TICKET.md)：二号", text)
        self.assertClean()

    def test_release_marks_ready_tickets_done_and_leaves_other_tickets_alone(self):
        first = self._ready_ticket("待发布")
        already_done = self._ready_ticket("已完成")
        self._begin_version()
        ticket_cli.change_status(self.root, already_done, "Done", "已完成验证", "manual", "manual")
        done_text = (self.root / "docs/tickets" / already_done / "TICKET.md").read_text(encoding="utf-8")
        spare_path = ticket_cli.new_ticket(self.root, "未排期", BODY, "manual", "manual")
        spare_text = spare_path.read_text(encoding="utf-8")
        milestone_cli.change_milestone_status(
            self.root, "v0.2.0", "Released", "发布验证通过", "manual", "manual"
        )
        first_text = (self.root / "docs/tickets" / first / "TICKET.md").read_text(encoding="utf-8")
        self.assertIn("- 状态：Done", first_text)
        self.assertIn(f"随里程碑 [v0.2.0](../../milestones/v0.2.0/MILESTONE.md) 发布转为 {TICK}Done{TICK}。", first_text)
        self.assertIn("发布依据：发布验证通过", first_text)
        self.assertIn(f"状态流转：{TICK}Ready to Release{TICK} → {TICK}Done{TICK}。", first_text)
        self.assertEqual(
            (self.root / "docs/tickets" / already_done / "TICKET.md").read_text(encoding="utf-8"),
            done_text,
        )
        self.assertEqual(spare_path.read_text(encoding="utf-8"), spare_text)
        self.assertIn(f"发布联动：{first} 转为 {TICK}Done{TICK}。", self._milestone_text())
        self.assertNotIn(f"发布联动：{first}、{already_done}", self._milestone_text())
        self.assertClean()

    def test_release_rejects_unready_ticket_without_any_writes(self):
        ready = self._ready_ticket("待发布")
        developing_path = ticket_cli.new_ticket(
            self.root, "开发中", BODY, "manual", "manual", target_version="v0.2.0"
        )
        developing = developing_path.parent.name
        ticket_cli.add_plan(self.root, developing, "开发计划", PLAN_BODY, "manual", "manual")
        ticket_cli.change_status(self.root, developing, "Ready to Dev", "方案确认", "manual", "manual")
        ticket_cli.change_status(self.root, developing, "In-progress", "开始开发", "manual", "manual")
        self._begin_version()
        paths = [
            self.root / "docs/milestones/v0.2.0/MILESTONE.md",
            self.root / "docs/tickets" / ready / "TICKET.md",
            developing_path,
        ]
        before = {path: path.read_text(encoding="utf-8") for path in paths}
        with self.assertRaisesRegex(
            milestone_cli.TicketError, f"{developing}（In-progress）"
        ):
            milestone_cli.change_milestone_status(
                self.root, "v0.2.0", "Released", "不能发布", "manual", "manual"
            )
        for path, text in before.items():
            self.assertEqual(path.read_text(encoding="utf-8"), text)
        self.assertClean()

    def test_release_refreshes_ticket_list_and_rolls_back_on_list_failure(self):
        ref = self._ready_ticket("待发布")
        self._begin_version()
        list_path = self.root / "docs/tickets/README.md"
        before_list = list_path.read_text(encoding="utf-8")
        self.assertIn("## 未发布里程碑\n\n### v0.2.0\n\n| 工单 |", before_list)
        self.assertIn(
            f"| [{ref}]({ref}/TICKET.md) | Ready to Release | v0.2.0 | "
            f"[PLAN-1]({ref}/plan/PLAN-1.md) | 待发布 |",
            before_list,
        )
        ticket_path = self.root / "docs/tickets" / ref / "TICKET.md"
        before_ticket = ticket_path.read_text(encoding="utf-8")
        with mock.patch.object(
            milestone_cli,
            "_refresh_ticket_list",
            side_effect=milestone_cli.TicketError("列表刷新失败"),
        ):
            with self.assertRaisesRegex(milestone_cli.TicketError, "列表刷新失败"):
                milestone_cli.change_milestone_status(
                    self.root, "v0.2.0", "Released", "发布验证通过", "manual", "manual"
                )
        self.assertEqual(list_path.read_text(encoding="utf-8"), before_list)
        self.assertEqual(ticket_path.read_text(encoding="utf-8"), before_ticket)
        self.assertEqual(ticket_cli.check_tree(self.root), [])
        self.assertClean()

        milestone_cli.change_milestone_status(
            self.root, "v0.2.0", "Released", "发布验证通过", "manual", "manual"
        )
        after_list = list_path.read_text(encoding="utf-8")
        self.assertIn("## 未发布里程碑\n\n无。\n", after_list)
        self.assertIn("## 已发布里程碑\n\n### v0.2.0\n\n| 工单 |", after_list)
        self.assertIn(
            f"| [{ref}]({ref}/TICKET.md) | Done | v0.2.0 | "
            f"[PLAN-1]({ref}/plan/PLAN-1.md) | 待发布 |",
            after_list,
        )
        self.assertEqual(ticket_cli.check_tree(self.root), [])
        self.assertClean()

    def test_milestone_writes_refresh_ticket_list_and_roll_back_on_list_failure(self):
        list_path = self.root / "docs/tickets/README.md"
        self.assertIn(
            "## 未发布里程碑\n\n### v0.2.0\n\n无。",
            list_path.read_text(encoding="utf-8"),
        )
        with mock.patch.object(
            milestone_cli,
            "_refresh_ticket_list",
            side_effect=milestone_cli.TicketError("列表刷新失败"),
        ):
            with self.assertRaisesRegex(milestone_cli.TicketError, "列表刷新失败"):
                milestone_cli.new_milestone(self.root, "v0.3.0", "manual", "manual")
        self.assertFalse((self.root / "docs/milestones/v0.3.0").exists())
        self.assertIn(
            "## 未发布里程碑\n\n### v0.2.0\n\n无。\n",
            list_path.read_text(encoding="utf-8"),
        )
        self.assertEqual(ticket_cli.check_tree(self.root), [])

        with mock.patch.object(
            milestone_cli,
            "_refresh_ticket_list",
            side_effect=milestone_cli.TicketError("列表刷新失败"),
        ):
            with self.assertRaisesRegex(milestone_cli.TicketError, "列表刷新失败"):
                milestone_cli.change_milestone_status(
                    self.root, "v0.2.0", "In-progress", "开始版本", "manual", "manual"
                )
        self.assertNotIn("In-progress", self._milestone_text())
        self.assertIn(
            "## 未发布里程碑\n\n### v0.2.0\n\n无。\n",
            list_path.read_text(encoding="utf-8"),
        )
        self.assertEqual(ticket_cli.check_tree(self.root), [])
        self.assertClean()

        milestone_cli.new_milestone(self.root, "v0.3.0", "manual", "manual")
        self.assertIn(
            "## 未发布里程碑\n\n"
            "### v0.2.0\n\n无。\n\n"
            "### v0.3.0\n\n无。\n",
            list_path.read_text(encoding="utf-8"),
        )
        milestone_cli.change_milestone_status(
            self.root, "v0.2.0", "In-progress", "开始版本", "manual", "manual"
        )
        self.assertIn("In-progress", self._milestone_text())
        self.assertEqual(ticket_cli.check_tree(self.root), [])
        self.assertClean()

    def test_release_restores_every_file_when_validation_fails(self):
        first = self._ready_ticket("待发布甲")
        second = self._ready_ticket("待发布乙")
        self._begin_version()
        paths = [
            self.root / "docs/milestones/v0.2.0/MILESTONE.md",
            self.root / f"docs/tickets/{first}/TICKET.md",
            self.root / f"docs/tickets/{second}/TICKET.md",
        ]
        before = {path: path.read_text(encoding="utf-8") for path in paths}
        original = milestone_cli._validate_milestone
        calls = {"count": 0}
        def fail_after_writes(root, version):
            calls["count"] += 1
            if calls["count"] == 2:
                raise milestone_cli.TicketError("模拟写入后的校验失败")
            original(root, version)
        with mock.patch.object(milestone_cli, "_validate_milestone", side_effect=fail_after_writes):
            with self.assertRaisesRegex(milestone_cli.TicketError, "模拟写入后的校验失败"):
                milestone_cli.change_milestone_status(
                    self.root, "v0.2.0", "Released", "发布验证通过", "manual", "manual"
                )
        self.assertEqual(calls["count"], 2)
        for path, text in before.items():
            self.assertEqual(path.read_text(encoding="utf-8"), text)
        self.assertClean()

    def test_release_restores_every_file_when_milestone_write_fails(self):
        first = self._ready_ticket("待发布甲")
        second = self._ready_ticket("待发布乙")
        self._begin_version()
        milestone_path = self.root / "docs/milestones/v0.2.0/MILESTONE.md"
        paths = [milestone_path, self.root / f"docs/tickets/{first}/TICKET.md", self.root / f"docs/tickets/{second}/TICKET.md"]
        before = {path: path.read_text(encoding="utf-8") for path in paths}
        original = milestone_cli._write_atomic
        failed = {"value": False}
        def fail_once(path, text):
            if path == milestone_path and not failed["value"]:
                failed["value"] = True
                raise OSError("模拟磁盘写入失败")
            return original(path, text)
        with mock.patch.object(milestone_cli, "_write_atomic", side_effect=fail_once):
            with self.assertRaisesRegex(OSError, "模拟磁盘写入失败"):
                milestone_cli.change_milestone_status(
                    self.root, "v0.2.0", "Released", "发布验证通过", "manual", "manual"
                )
        self.assertTrue(failed["value"])
        for path, text in before.items():
            self.assertEqual(path.read_text(encoding="utf-8"), text)
        self.assertClean()

    def test_check_reports_released_milestone_with_non_done_ticket(self):
        ref = self._ready_ticket("尚未发布")
        self._begin_version()
        path = self.root / "docs/milestones/v0.2.0/MILESTONE.md"
        path.write_text(
            path.read_text(encoding="utf-8").replace("- 状态：In-progress", "- 状态：Released", 1),
            encoding="utf-8",
        )
        errors = milestone_cli.check_milestones(self.root)
        self.assertTrue(
            any(f"Released 里程碑的工单必须全部为 Done：{ref}（Ready to Release）" in error for error in errors),
            errors,
        )

    def test_released_milestone_locks_ticket_scope_and_done_status(self):
        ref = self._ready_ticket("已发布")
        self._begin_version()
        milestone_cli.change_milestone_status(
            self.root, "v0.2.0", "Released", "发布验证通过", "manual", "manual"
        )
        ticket_path = self.root / "docs/tickets" / ref / "TICKET.md"
        done_text = ticket_path.read_text(encoding="utf-8")
        with self.assertRaisesRegex(milestone_cli.TicketError, "不能向已发布版本新建工单"):
            ticket_cli.new_ticket(self.root, "迟到工单", BODY, "manual", "manual", target_version="v0.2.0")
        with self.assertRaisesRegex(
            milestone_cli.TicketError, "不能把 Done 工单退回 Ready to Release；请先回退里程碑状态"
        ):
            ticket_cli.change_status(self.root, ref, "Ready to Release", "尝试退回", "manual", "manual")
        spare_path = ticket_cli.new_ticket(self.root, "未排期工单", BODY, "manual", "manual")
        spare_text = spare_path.read_text(encoding="utf-8")
        with self.assertRaisesRegex(milestone_cli.TicketError, "不能把非 Done 工单转入"):
            ticket_cli.change_version(self.root, spare_path.parent.name, "v0.2.0", "尝试转入", "manual", "manual")
        self.assertEqual(spare_path.read_text(encoding="utf-8"), spare_text)
        with self.assertRaisesRegex(milestone_cli.TicketError, "已 Released，不能移出工单；请先回退里程碑状态"):
            ticket_cli.change_version(self.root, ref, "未排期", "尝试移出", "manual", "manual")
        self.assertEqual(ticket_path.read_text(encoding="utf-8"), done_text)
        self.assertClean()

    def test_plan_versions_update_current_and_replacement(self):
        plan_dir = self.root / "docs/milestones/v0.2.0/plan"
        plan_one = plan_dir / "PLAN-1.md"
        original_plan = plan_one.read_text(encoding="utf-8")
        plan_two = milestone_cli.add_milestone_plan(
            self.root, "v0.2.0", "第二版方案", PLAN_BODY, "manual", "manual"
        )
        self.assertEqual(plan_two.name, "PLAN-2.md")
        self.assertEqual(plan_one.read_text(encoding="utf-8"), original_plan)
        self.assertTrue(plan_two.exists())
        two_text = plan_two.read_text(encoding="utf-8")
        self.assertTrue(two_text.startswith("# PLAN-2 第二版方案\n"))
        self.assertIn("- 替代计划：[PLAN-1](PLAN-1.md)", two_text)
        self.assertIn("- 制定时间：", two_text)
        self.assertRegex(two_text, r"- Git 基线：.+@[0-9a-f]{6}（tree [0-9a-f]{6}）")
        self.assertIn("- 工作区：", two_text)
        text = self._milestone_text()
        self.assertEqual(text.count("- 当前计划："), 1)
        self.assertIn("- 当前计划：[PLAN-2](plan/PLAN-2.md)", text)
        self.assertIn(
            "新增当前计划：[PLAN-2](plan/PLAN-2.md)，替代 [PLAN-1](plan/PLAN-1.md)。"
            "变化与依据见新计划。",
            text,
        )
        self.assertClean()

    def test_status_requires_current_plan_and_accepts_new_one(self):
        path = milestone_cli.new_milestone(self.root, "v0.3.0", "manual", "manual")
        before = path.read_text(encoding="utf-8")
        with self.assertRaisesRegex(
            milestone_cli.TicketError, "进入 In-progress 前必须有当前计划"
        ):
            milestone_cli.change_milestone_status(
                self.root, "v0.3.0", "In-progress", "开始版本", "manual", "manual"
            )
        self.assertEqual(path.read_text(encoding="utf-8"), before)
        plan = milestone_cli.add_milestone_plan(
            self.root, "v0.3.0", "首版方案", PLAN_BODY, "manual", "manual"
        )
        self.assertEqual(plan.name, "PLAN-1.md")
        milestone_cli.change_milestone_status(
            self.root, "v0.3.0", "In-progress", "开始版本", "manual", "manual"
        )
        self.assertIn("- 状态：In-progress", path.read_text(encoding="utf-8"))
        self.assertIn("- 当前计划：[PLAN-1](plan/PLAN-1.md)", path.read_text(encoding="utf-8"))
        self.assertClean()

    def test_released_milestone_rejects_new_plan(self):
        milestone_cli.change_milestone_status(
            self.root, "v0.2.0", "In-progress", "开始版本", "manual", "manual"
        )
        milestone_cli.change_milestone_status(
            self.root, "v0.2.0", "Released", "发布验证通过", "manual", "manual"
        )
        before = self._milestone_text()
        with self.assertRaisesRegex(
            milestone_cli.TicketError, "已 Released 的里程碑不能新增计划"
        ):
            milestone_cli.add_milestone_plan(
                self.root, "v0.2.0", "迟到计划", PLAN_BODY, "manual", "manual"
            )
        self.assertFalse((self.root / "docs/milestones/v0.2.0/plan/PLAN-2.md").exists())
        self.assertEqual(self._milestone_text(), before)
        self.assertClean()

    def test_released_legacy_plan_keeps_original_format(self):
        milestone_cli.change_milestone_status(
            self.root, "v0.2.0", "In-progress", "开始版本", "manual", "manual"
        )
        milestone_cli.change_milestone_status(
            self.root, "v0.2.0", "Released", "发布验证通过", "manual", "manual"
        )
        plan_one = self.root / "docs/milestones/v0.2.0/plan/PLAN-1.md"
        plan_one.write_text("# v0.2.0 开发计划\n\n> 历史原文。\n", encoding="utf-8")
        self.assertEqual(milestone_cli.check_milestones(self.root), [])

    def test_milestone_plan_rolls_back_when_milestone_write_fails(self):
        milestone_path = self.root / "docs/milestones/v0.2.0/MILESTONE.md"
        plan_two = self.root / "docs/milestones/v0.2.0/plan/PLAN-2.md"
        before = milestone_path.read_text(encoding="utf-8")
        original_write = milestone_cli._write_atomic

        def fail_on_milestone(path, text):
            if path == milestone_path:
                raise OSError("模拟磁盘写入失败")
            return original_write(path, text)

        with mock.patch.object(milestone_cli, "_write_atomic", side_effect=fail_on_milestone):
            with self.assertRaisesRegex(OSError, "模拟磁盘写入失败"):
                milestone_cli.add_milestone_plan(
                    self.root, "v0.2.0", "第二版方案", PLAN_BODY, "manual", "manual"
                )
        self.assertEqual(milestone_path.read_text(encoding="utf-8"), before)
        self.assertFalse(plan_two.exists())
        self.assertTrue((milestone_path.parent / "plan/PLAN-1.md").is_file())
        self.assertClean()

    def test_milestone_plan_directory_and_format_are_validated(self):
        directory = self.root / "docs/milestones/v0.2.0"
        unexpected = directory / "PLAN.md"
        unexpected.write_text("# 旧式文件\n", encoding="utf-8")
        errors = milestone_cli.check_milestones(self.root)
        self.assertTrue(any("里程碑目录只允许" in error for error in errors), errors)
        unexpected.unlink()

        plan_one = directory / "plan/PLAN-1.md"
        original = plan_one.read_text(encoding="utf-8")
        plan_one.write_text(original.replace("## 详细方案", "## 错误标题"), encoding="utf-8")
        errors = milestone_cli.check_milestones(self.root)
        self.assertTrue(any("不支持的章节：错误标题" in error for error in errors), errors)
        plan_one.write_text(original, encoding="utf-8")

        milestone = directory / "MILESTONE.md"
        milestone_text = milestone.read_text(encoding="utf-8")
        milestone.write_text(
            milestone_text.replace(
                "[PLAN-1](plan/PLAN-1.md)", "[PLAN-2](plan/PLAN-2.md)"
            ),
            encoding="utf-8",
        )
        errors = milestone_cli.check_milestones(self.root)
        self.assertTrue(any("当前计划 PLAN-2 不存在" in error for error in errors), errors)
        milestone.write_text(milestone_text, encoding="utf-8")
        self.assertClean()

    def test_milestone_directory_allows_changelog_file_only(self):
        directory = self.root / "docs/milestones/v0.2.0"
        changelog = directory / "CHANGELOG.md"
        changelog.write_text(
            "# v0.2.0 更新日志（未发布）\n\n### 变更\n\n- 示例变化。\n",
            encoding="utf-8",
        )
        self.assertEqual(milestone_cli.check_milestones(self.root), [])
        changelog.unlink()
        changelog.mkdir()
        errors = milestone_cli.check_milestones(self.root)
        self.assertTrue(any("CHANGELOG.md 必须是文件" in error for error in errors), errors)
        changelog.rmdir()
        self.assertClean()

    def test_cli_main_dispatches_commands(self):
        body_file = self.root / "plan-body.md"
        body_file.write_text(PLAN_BODY, encoding="utf-8")
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.object(milestone_cli, "ROOT", self.root):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(
                    milestone_cli.main([
                        "new", "v0.3.0", "--content", "开始 v0.3.0",
                        "--source", "manual", "--agent", "manual",
                    ]),
                    0,
                )
            self.assertIn("docs/milestones/v0.3.0/MILESTONE.md", stdout.getvalue())
            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(
                    milestone_cli.main([
                        "plan", "v0.3.0", "--title", "首版方案",
                        "--body-file", str(body_file),
                        "--source", "manual", "--agent", "manual",
                    ]),
                    0,
                )
            self.assertIn(
                "docs/milestones/v0.3.0/plan/PLAN-1.md", stdout.getvalue()
            )
            body_file.unlink()
            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(
                    milestone_cli.main([
                        "status", "v0.3.0", "--to", "In-progress",
                        "--content", "开始版本", "--source", "manual", "--agent", "manual",
                    ]),
                    0,
                )
            self.assertIn("docs/milestones/v0.3.0/MILESTONE.md", stdout.getvalue())
            stdout = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
                self.assertEqual(milestone_cli.main(["list"]), 0)
            self.assertIn("v0.2.0", stdout.getvalue())
            self.assertIn("v0.3.0", stdout.getvalue())
            self.assertIn("[PLAN-1](v0.3.0/plan/PLAN-1.md)", stdout.getvalue())
            stdout = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
                self.assertEqual(milestone_cli.main(["check"]), 0)
            self.assertIn("milestone: OK", stdout.getvalue())
            stderr = io.StringIO()
            with redirect_stderr(stderr), redirect_stdout(io.StringIO()):
                self.assertEqual(
                    milestone_cli.main([
                        "new", "v0.2.0", "--source", "manual", "--agent", "manual"
                    ]),
                    1,
                )
            self.assertIn("milestone:", stderr.getvalue())
        self.assertClean()

    def test_cli_help(self):
        result = subprocess.run(
            [sys.executable, str(SKILL_DIR / "scripts/milestone.py"), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        for command in ("new", "status", "plan", "sync", "list", "check"):
            self.assertIn(command, result.stdout)
        self.assertIn("版本里程碑", result.stdout)

    def _comment_headers(self, text):
        return [
            line
            for line in text.splitlines()
            if re.match(r"^### .*\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", line)
        ]

    def test_milestone_comments_record_source_and_agent(self):
        header_re = re.compile(
            r"^### [^\s@]+@[^\s@]+ \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$"
        )
        path = milestone_cli.new_milestone(
            self.root, "v0.3.0", "deepseek-flash", "DSH", "建立 v0.3.0"
        )
        milestone_cli.add_milestone_plan(
            self.root, "v0.3.0", "首版方案", PLAN_BODY, "deepseek-flash", "planner"
        )
        milestone_cli.change_milestone_status(
            self.root, "v0.3.0", "In-progress", "开始版本", "deepseek-flash", "DSH"
        )
        text = path.read_text(encoding="utf-8")
        headers = self._comment_headers(text)
        self.assertEqual(len(headers), 3, headers)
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
        self.assertClean()
        self.assertEqual(ticket_cli.check_tree(self.root), [])

    def test_release_done_comment_records_source_and_agent(self):
        header_re = re.compile(
            r"^### [^\s@]+@[^\s@]+ \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$"
        )
        path = ticket_cli.new_ticket(
            self.root, "发布联动", BODY, "deepseek-flash", "DSH",
            target_version="v0.2.0",
        )
        ticket_cli.add_plan(
            self.root, "VZS-1", "发布计划", PLAN_BODY, "deepseek-flash", "planner"
        )
        ticket_cli.change_status(
            self.root, "VZS-1", "Ready to Dev", "确认方案", "deepseek-flash", "DSH"
        )
        ticket_cli.change_status(
            self.root, "VZS-1", "In-progress", "开始开发", "deepseek-flash", "DSH"
        )
        ticket_cli.change_status(
            self.root, "VZS-1", "Ready to Release", "验证完成", "deepseek-flash", "DSH"
        )
        milestone_cli.change_milestone_status(
            self.root, "v0.2.0", "In-progress", "开始版本", "deepseek-flash", "DSH"
        )
        milestone_cli.change_milestone_status(
            self.root, "v0.2.0", "Released", "发布验证通过", "deepseek-flash", "release-bot"
        )
        text = path.read_text(encoding="utf-8")
        self.assertIn("- 状态：Done", text)
        headers = self._comment_headers(text)
        self.assertTrue(
            any(header.startswith("### deepseek-flash@release-bot ") for header in headers),
            headers,
        )
        for header in headers:
            self.assertRegex(header, header_re)
            self.assertEqual(header.count("@"), 1, header)
        milestone_headers = self._comment_headers(self._milestone_text())
        self.assertTrue(
            any(
                header.startswith("### deepseek-flash@release-bot ")
                for header in milestone_headers
            ),
            milestone_headers,
        )
        self.assertClean()
        self.assertEqual(ticket_cli.check_tree(self.root), [])

    def test_cli_requires_agent_for_milestone_writes(self):
        path = self.root / "docs/milestones/v0.2.0/MILESTONE.md"
        before = path.read_text(encoding="utf-8")
        plan_dir = self.root / "docs/milestones/v0.2.0/plan"
        plans_before = sorted(p.name for p in plan_dir.iterdir())
        plan_file = self.root / "plan-body.md"
        plan_file.write_text(PLAN_BODY, encoding="utf-8")
        cases = [
            ["new", "v0.3.0", "--content", "缺 Agent"],
            ["plan", "v0.2.0", "--title", "缺 Agent", "--body-file", str(plan_file)],
            ["status", "v0.2.0", "--to", "In-progress", "--content", "缺 Agent"],
        ]
        for argv in cases:
            with self.subTest(command=argv[0]):
                stderr = io.StringIO()
                with mock.patch.object(milestone_cli, "ROOT", self.root):
                    with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
                        with self.assertRaises(SystemExit) as caught:
                            milestone_cli.main([*argv, "--source", "manual"])
                self.assertEqual(caught.exception.code, 2)
                self.assertIn("--agent", stderr.getvalue())
                self.assertEqual(path.read_text(encoding="utf-8"), before)
                self.assertEqual(
                    sorted(p.name for p in plan_dir.iterdir()), plans_before
                )
                self.assertFalse((self.root / "docs/milestones/v0.3.0").exists())

    def test_milestone_rejects_invalid_agent_and_source_without_writing(self):
        path = self.root / "docs/milestones/v0.2.0/MILESTONE.md"
        before = path.read_text(encoding="utf-8")
        with self.assertRaisesRegex(milestone_cli.TicketError, "Agent 必须是非空标识符且不含 @"):
            milestone_cli.new_milestone(self.root, "v0.3.0", "manual", "bad agent")
        self.assertFalse((self.root / "docs/milestones/v0.3.0").exists())
        for bad in ("", "   ", "bad agent", "bad\tagent", "bad@agent"):
            with self.subTest(bad_agent=bad):
                stderr = io.StringIO()
                with mock.patch.object(milestone_cli, "ROOT", self.root):
                    with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
                        code = milestone_cli.main([
                            "status", "v0.2.0", "--to", "In-progress",
                            "--content", "非法", "--source", "manual", "--agent", bad,
                        ])
                self.assertEqual(code, 1)
                self.assertIn("Agent 必须是非空标识符且不含 @", stderr.getvalue())
                self.assertEqual(path.read_text(encoding="utf-8"), before)
        for bad in ("bad model", "bad@model"):
            with self.subTest(bad_source=bad):
                stderr = io.StringIO()
                with mock.patch.object(milestone_cli, "ROOT", self.root):
                    with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
                        code = milestone_cli.main([
                            "status", "v0.2.0", "--to", "In-progress",
                            "--content", "非法", "--source", bad, "--agent", "DSH",
                        ])
                self.assertEqual(code, 1)
                self.assertIn("来源必须是非空标识符", stderr.getvalue())
                self.assertEqual(path.read_text(encoding="utf-8"), before)
        self.assertClean()

    def test_legacy_milestone_comment_stays_valid_and_unchanged(self):
        milestone_cli.new_milestone(self.root, "v0.3.0", "deepseek-flash", "DSH")
        milestone_cli.add_milestone_plan(
            self.root, "v0.3.0", "首版方案", PLAN_BODY, "deepseek-flash", "planner"
        )
        path = self.root / "docs/milestones/v0.3.0/MILESTONE.md"
        original = path.read_text(encoding="utf-8")
        current = re.search(r"(?m)^### deepseek-flash@DSH .+$", original)
        self.assertIsNotNone(current)
        legacy_header = "### deepseek-flash 2026-12-21T14:04:27+08:00"
        path.write_text(
            original.replace(current.group(0), legacy_header), encoding="utf-8"
        )
        self.assertEqual(milestone_cli.check_milestones(self.root), [])
        milestone_cli.change_milestone_status(
            self.root, "v0.3.0", "In-progress", "开始版本", "deepseek-flash", "DSH"
        )
        text = path.read_text(encoding="utf-8")
        self.assertIn(legacy_header, text)
        headers = self._comment_headers(text)
        self.assertTrue(
            any(header.startswith("### deepseek-flash@DSH ") for header in headers),
            headers,
        )
        self.assertClean()
        broken_path = milestone_cli.new_milestone(
            self.root, "v0.4.0", "manual", "manual"
        )
        broken = broken_path.read_text(encoding="utf-8").replace(
            "### manual@manual ", "### manual@@manual ", 1
        )
        broken_path.write_text(broken, encoding="utf-8")
        errors = milestone_cli.check_milestones(self.root)
        self.assertTrue(
            any("Comments 缺少标准评论头" in error for error in errors), errors
        )


if __name__ == "__main__":
    unittest.main()
