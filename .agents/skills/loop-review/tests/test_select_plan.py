"""Executable checks for the loop-review plan selectors.

The contract is ../SKILL.md section "1.5 计划选择脚本".  The four selectors
are tested independently against throwaway Git repositories.
"""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL_DIR / "scripts"
TICKET = "docs/tickets/{name}/TICKET.md"
PLAN = "docs/tickets/{name}/plan/PLAN-{number}.md"


def ticket_text(name, number, extra=""):
    return (
        f"# {name}\n\n"
        f"- 当前计划：[PLAN-{number}](plan/PLAN-{number}.md)\n\n"
        f"## 目标\n\n{extra or '测试工单。'}\n"
    )


def plan_text(number, body=""):
    return f"# PLAN-{number}\n\n{body or '原始正文。'}\n"


class Implementation:
    def __init__(self, name, command, reason=None):
        self.name = name
        self.command = command
        self.reason = reason

    @property
    def available(self):
        return self.reason is None


def available_implementations():
    implementations = [
        Implementation("python", [sys.executable, "-B", str(SCRIPTS / "select_plan.py")])
    ]

    node = shutil.which("node")
    implementations.append(
        Implementation(
            "node",
            [node, str(SCRIPTS / "select_plan.js")] if node else None,
            None if node else "node 不在 PATH",
        )
    )

    bash = shutil.which("bash")
    implementations.append(
        Implementation(
            "bash",
            [bash, str(SCRIPTS / "select_plan.sh")] if bash else None,
            None if bash else "bash 不在 PATH",
        )
    )

    powershell = shutil.which("pwsh") or shutil.which("powershell")
    if sys.platform == "win32" and os.environ.get("SystemRoot"):
        candidate = shutil.which("powershell")
        if candidate:
            powershell = candidate
    implementations.append(
        Implementation(
            "powershell",
            [powershell, "-NoProfile", "-NonInteractive", "-File", str(SCRIPTS / "select_plan.ps1")]
            if powershell
            else None,
            None if powershell else "没有可用的 PowerShell 运行时",
        )
    )

    if os.name == "nt" and shutil.which("cmd"):
        implementations.append(
            Implementation("bat", ["cmd.exe", "/d", "/c", str(SCRIPTS / "select_plan.bat")])
        )
    else:
        implementations.append(Implementation("bat", None, "Windows .bat 只能在 Windows 运行"))
    return implementations


IMPLEMENTATIONS = available_implementations()


class PlanSelectorTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="loop-review-select-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.empty_config = self.root / "empty.gitconfig"
        self.empty_config.write_text("", encoding="utf-8")
        self.env = os.environ.copy()
        self.env.update(
            {
                "GIT_CONFIG_GLOBAL": str(self.empty_config),
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_NO_LAZY_FETCH": "1",
            }
        )
        self._repo_count = 0

    # ---------- fixtures ----------

    def git(self, repo, *args, input_text=None):
        result = subprocess.run(
            ["git", *args],
            cwd=repo,
            env=self.env,
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode != 0:
            self.fail("git %s 失败：\n%s" % (" ".join(args), result.stderr))
        return result

    def new_repo(self):
        self._repo_count += 1
        repo = self.root / ("repo-%02d" % self._repo_count)
        repo.mkdir()
        self.git(repo, "init", "-q")
        self.git(repo, "config", "user.email", "selector@example.test")
        self.git(repo, "config", "user.name", "Selector Test")
        self.git(repo, "config", "commit.gpgsign", "false")
        return repo

    def write(self, repo, rel, text):
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def write_plan(self, repo, name="VZS-1", number=1, body=""):
        rel = PLAN.format(name=name, number=number)
        self.write(repo, rel, plan_text(number, body))
        return rel

    def write_ticket(self, repo, name="VZS-1", number=1, text=None):
        rel = TICKET.format(name=name)
        self.write(repo, rel, text if text is not None else ticket_text(name, number))
        return rel

    def make_ticket_repo(self, name="VZS-1", number=1):
        repo = self.new_repo()
        rel = self.write_plan(repo, name, number)
        self.write_ticket(repo, name, number)
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-qm", "fixture")
        return repo, rel

    def commit_all(self, repo, message="fixture"):
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-qm", message)

    def snapshot(self, repo):
        files = {}
        for path in repo.rglob("*"):
            rel = path.relative_to(repo).as_posix()
            if rel == ".git" or rel.startswith(".git/"):
                continue
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                files[rel] = ("L", os.readlink(path))
            elif stat.S_ISREG(info.st_mode):
                files[rel] = ("F", info.st_mode & 0o777, path.read_bytes())
        return (repo / ".git" / "index").read_bytes(), files

    def objects_snapshot(self, repo):
        root = repo / ".git" / "objects"
        return sorted(str(path.relative_to(root)) for path in root.rglob("*") if path.is_file())

    # ---------- invocation helpers ----------

    def run_impl(self, impl, args, repo, extra_env=None):
        env = self.env.copy()
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            list(impl.command) + list(args),
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    def each(self):
        for impl in IMPLEMENTATIONS:
            if impl.available:
                yield impl

    def assert_selected(self, result, rel):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [rel])
        self.assertEqual(result.stderr, "")

    def assert_failed(self, result, code=1):
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.strip(), "错误时必须有 stderr 说明")

    # ---------- tests ----------

    def test_missing_runtimes_are_reported(self):
        missing = [impl.name for impl in IMPLEMENTATIONS if not impl.available]
        if not missing:
            self.skipTest("当前机器四种解释器与 .bat 都可用")
        self.skipTest("本机缺少运行时（未把 skip 当通过）：" + "、".join(missing))

    def test_help_wins_anywhere_without_repo(self):
        outside = self.root / "not-a-repo"
        outside.mkdir()
        for impl in self.each():
            for args in (["-h"], ["--help"], ["VZS-1", "--help"], ["--", "-h"], ["a", "b", "--help"]):
                with self.subTest(impl=impl.name, args=args):
                    result = self.run_impl(impl, args, outside)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("select_plan", result.stdout)
                    self.assertIn("0 ", result.stdout)
                    self.assertIn("1 ", result.stdout)
                    self.assertIn("2 ", result.stdout)

    def test_bad_arguments_exit_one_without_stdout(self):
        repo, _ = self.make_ticket_repo()
        for impl in self.each():
            for args in (["-x"], ["--"], ["a", "b"], [""]):
                with self.subTest(impl=impl.name, args=args):
                    result = self.run_impl(impl, args, repo)
                    self.assert_failed(result, 1)

    def test_default_unique_zero_and_read_only(self):
        repo, rel = self.make_ticket_repo()
        before = self.snapshot(repo)
        for impl in self.each():
            with self.subTest(impl=impl.name):
                result = self.run_impl(impl, [], repo)
                self.assert_failed(result, 1)
                self.assertEqual(self.snapshot(repo), before)

        (repo / rel).write_text(plan_text(1, "有未提交改动。"), encoding="utf-8")
        before = self.snapshot(repo)
        for impl in self.each():
            with self.subTest(impl=impl.name):
                result = self.run_impl(impl, [], repo)
                self.assert_selected(result, rel)
                self.assertEqual(self.snapshot(repo), before)

    def test_default_multiple_candidates_exit_two(self):
        repo, _ = self.make_ticket_repo("VZS-1", 1)
        rel2 = self.write_plan(repo, "VZS-2", 1)
        self.write_ticket(repo, "VZS-2", 1)
        self.commit_all(repo, "second")
        rel1 = PLAN.format(name="VZS-1", number=1)
        (repo / rel1).write_text(plan_text(1, "改一"), encoding="utf-8")
        (repo / rel2).write_text(plan_text(1, "改二"), encoding="utf-8")
        for impl in self.each():
            with self.subTest(impl=impl.name):
                result = self.run_impl(impl, [], repo)
                self.assert_failed(result, 2)
                self.assertIn(rel1, result.stderr)
                self.assertIn(rel2, result.stderr)

    def test_default_requires_valid_metadata_and_existing_non_dir_plan(self):
        repo, _ = self.make_ticket_repo()
        (repo / PLAN.format(name="VZS-1", number=1)).write_text(plan_text(1, "changed"), encoding="utf-8")
        bad = self.write_ticket(repo, "VZS-2", 1, "- 当前计划：没写对\n\n## 目标\n\nx\n")
        for impl in self.each():
            with self.subTest(impl=impl.name, kind="bad metadata"):
                self.assert_failed(self.run_impl(impl, [], repo), 1)
        (repo / bad).write_text(
            "# VZS-2\n\n- 当前计划：无\n\n## 目标\n\nx\n", encoding="utf-8"
        )
        self.assert_selected(self.run_impl(self.each().__next__(), [], repo), PLAN.format(name="VZS-1", number=1))
        (repo / bad).write_text(ticket_text("VZS-2", 1), encoding="utf-8")
        # VZS-2 points to a missing plan: an error, not a smaller candidate set.
        missing_rel = PLAN.format(name="VZS-2", number=1)
        for impl in self.each():
            with self.subTest(impl=impl.name, kind="missing plan"):
                self.assert_failed(self.run_impl(impl, [], repo), 1)
        # 无 is not an error and contributes no candidate.
        (repo / "docs/tickets/VZS-2/TICKET.md").write_text(
            "# VZS-2\n\n- 当前计划：无\n\n## 目标\n\nx\n", encoding="utf-8"
        )
        for impl in self.each():
            with self.subTest(impl=impl.name, kind="none"):
                self.assert_selected(
                    self.run_impl(impl, [], repo), PLAN.format(name="VZS-1", number=1)
                )

    def test_explicit_ticket_and_path_ignore_uncommitted_state(self):
        repo, rel = self.make_ticket_repo()
        old = PLAN.format(name="VZS-1", number=1)
        new = self.write_plan(repo, "VZS-1", 2)
        self.write_ticket(repo, "VZS-1", 2)
        self.commit_all(repo, "plan 2")
        for impl in self.each():
            with self.subTest(impl=impl.name):
                # Both plans are committed, yet explicit selection still works.
                self.assert_selected(self.run_impl(impl, ["VZS-1"], repo), new)
                self.assert_selected(self.run_impl(impl, [old], repo), old)
                self.assert_selected(self.run_impl(impl, [new.replace("/", "\\")], repo), new)
                for bad in (
                    "docs/tickets/VZS-1/plan/PLAN-01.md",
                    "docs/tickets/VZS-1/plan/PLAN-0.md",
                    "docs/tickets/VZS-1/plan/PLAN-99.md",
                    "../docs/tickets/VZS-1/plan/PLAN-1.md",
                    "docs/tickets/../TICKET.md",
                    "docs/tickets/VZS-1",
                    "docs/milestones/../plan/PLAN-1.md",
                    "",
                ):
                    with self.subTest(impl=impl.name, bad=bad):
                        self.assert_failed(self.run_impl(impl, [bad], repo), 1)

    def test_explicit_ticket_none_is_error_and_milestone_path_works(self):
        repo, rel = self.make_ticket_repo()
        (repo / TICKET.format(name="VZS-1")).write_text(
            "# VZS-1\n\n- 当前计划：无\n\n## 目标\n\nx\n", encoding="utf-8"
        )
        for impl in self.each():
            with self.subTest(impl=impl.name, kind="ticket none"):
                self.assert_failed(self.run_impl(impl, ["VZS-1"], repo), 1)
        (repo / TICKET.format(name="VZS-1")).write_text(ticket_text("VZS-1", 1), encoding="utf-8")
        milestone = "docs/milestones/v0.1.0/plan/PLAN-1.md"
        self.write(repo, milestone, plan_text(1))
        self.commit_all(repo, "milestone")
        for impl in self.each():
            with self.subTest(impl=impl.name, kind="milestone"):
                self.assert_selected(self.run_impl(impl, [milestone], repo), milestone)
        # Explicit milestone path must not affect the default ticket candidates.
        (repo / rel).write_text(plan_text(1, "changed"), encoding="utf-8")
        for impl in self.each():
            with self.subTest(impl=impl.name, kind="milestone not candidate"):
                self.assert_selected(self.run_impl(impl, [], repo), rel)

    def test_index_only_and_mtime_only_are_not_candidates(self):
        repo, rel = self.make_ticket_repo()
        original = plan_text(1)
        (repo / rel).write_text(plan_text(1, "staged"), encoding="utf-8")
        self.git(repo, "add", rel)
        (repo / rel).write_text(original, encoding="utf-8")
        os.utime(repo / rel, (1700000000, 1700000000))
        before = self.snapshot(repo)
        for impl in self.each():
            with self.subTest(impl=impl.name):
                result = self.run_impl(impl, [], repo)
                self.assert_failed(result, 1)
                self.assertEqual(self.snapshot(repo), before)

    def test_untracked_and_ignored_new_plan_are_candidates(self):
        repo, _ = self.make_ticket_repo()
        self.write(repo, ".gitignore", "docs/tickets/VZS-1/plan/PLAN-2.md\n")
        self.commit_all(repo, "ignore")
        rel2 = self.write_plan(repo, "VZS-1", 2)
        self.write_ticket(repo, "VZS-1", 2)
        for impl in self.each():
            with self.subTest(impl=impl.name):
                self.assert_selected(self.run_impl(impl, [], repo), rel2)

    def test_executable_bit_and_symlink_differences(self):
        repo, rel = self.make_ticket_repo()
        target = repo / "link-target.txt"
        target.write_text("target", encoding="utf-8")
        self.commit_all(repo, "target")
        # chmod +x only: HEAD 100644 vs working tree executable bit.
        os.chmod(repo / rel, 0o755)
        for impl in self.each():
            with self.subTest(impl=impl.name, kind="chmod"):
                self.assert_selected(self.run_impl(impl, [], repo), rel)
        os.chmod(repo / rel, 0o644)

        # Replace the tracked regular plan with a symlink of the same path.
        (repo / rel).unlink()
        os.symlink("link-target.txt", repo / rel)
        for impl in self.each():
            with self.subTest(impl=impl.name, kind="type change"):
                self.assert_selected(self.run_impl(impl, [], repo), rel)

        # Commit the symlink; an unchanged symlink is not a candidate.
        self.commit_all(repo, "symlink plan")
        for impl in self.each():
            with self.subTest(impl=impl.name, kind="symlink clean"):
                self.assert_failed(self.run_impl(impl, [], repo), 1)

        # A changed symlink target is a candidate.
        (repo / rel).unlink()
        os.symlink("other-target.txt", repo / rel)
        for impl in self.each():
            with self.subTest(impl=impl.name, kind="symlink target changed"):
                self.assert_selected(self.run_impl(impl, [], repo), rel)

    def test_clean_and_process_filter_refuse_without_executing(self):
        for kind in ("clean", "process"):
            repo, rel = self.make_ticket_repo()
            self.write(repo, ".gitattributes", "docs/tickets/VZS-1/plan/PLAN-1.md filter=sentinel\n")
            self.commit_all(repo, "attributes")
            sentinel = self.root / ("sentinel-" + kind)
            command = "sh -c 'echo executed >> \"%s\"; cat'" % sentinel
            self.git(repo, "config", "filter.sentinel." + kind, command)
            (repo / rel).write_text(plan_text(1, "changed"), encoding="utf-8")
            for impl in self.each():
                with self.subTest(impl=impl.name, kind=kind):
                    result = self.run_impl(impl, [], repo)
                    self.assert_failed(result, 1)
                    self.assertFalse(sentinel.exists(), "不得执行外部 %s filter" % kind)

    def test_empty_attribute_value_filter_and_special_driver_names(self):
        repo, rel = self.make_ticket_repo()
        self.write(repo, ".gitattributes", "docs/tickets/VZS-1/plan/PLAN-1.md filter=\n")
        self.commit_all(repo, "attributes")
        sentinel = self.root / "empty-name-sentinel"
        self.git(repo, "config", "filter..clean", "sh -c 'echo executed >> \"%s\"; cat'" % sentinel)
        (repo / rel).write_text(plan_text(1, "changed"), encoding="utf-8")
        for impl in self.each():
            with self.subTest(impl=impl.name, kind="empty driver name"):
                self.assert_failed(self.run_impl(impl, [], repo), 1)
                self.assertFalse(sentinel.exists())

        # "unspecified" is also just the candidate driver name; a configured
        # filter.unspecified.clean exists and must refuse rather than execute.
        repo2, rel2 = self.make_ticket_repo()
        sentinel2 = self.root / "unspecified-sentinel"
        self.git(repo2, "config", "filter.unspecified.clean", "sh -c 'echo executed >> \"%s\"; cat'" % sentinel2)
        (repo2 / rel2).write_text(plan_text(1, "changed"), encoding="utf-8")
        for impl in self.each():
            with self.subTest(impl=impl.name, kind="unspecified driver"):
                self.assert_failed(self.run_impl(impl, [], repo2), 1)
                self.assertFalse(sentinel2.exists())

    def test_partial_clone_does_not_lazy_fetch_missing_symlink_blob(self):
        source = self.new_repo()
        self.git(source, "config", "uploadpack.allowFilter", "true")
        rel = self.write_plan(source, "VZS-1", 1)
        self.write_ticket(source, "VZS-1", 1)
        (source / rel).unlink()
        os.symlink("link-target.txt", source / rel)
        (source / "link-target.txt").write_text("target", encoding="utf-8")
        self.commit_all(source, "source symlink")
        clone = self.root / "partial"
        self.git(
            self.root,
            "clone",
            "-q",
            "--filter=blob:none",
            "--no-checkout",
            source.resolve().as_uri(),
            str(clone),
        )
        # Recreate just the two working-tree files the selector reads.  The
        # plan symlink's blob is promised but not present in .git/objects.
        self.write(clone, TICKET.format(name="VZS-1"), ticket_text("VZS-1", 1))
        (clone / rel).parent.mkdir(parents=True, exist_ok=True)
        os.symlink("link-target.txt", clone / rel)
        before_objects = self.objects_snapshot(clone)
        for impl in self.each():
            with self.subTest(impl=impl.name):
                result = self.run_impl(impl, [], clone)
                self.assert_failed(result, 1)
                self.assertEqual(self.objects_snapshot(clone), before_objects)

    def test_read_only_snapshot_for_explicit_selection_and_errors(self):
        repo, rel = self.make_ticket_repo()
        self.write(repo, "docs/milestones/v0.1.0/plan/PLAN-1.md", plan_text(1))
        before = self.snapshot(repo)
        for impl in self.each():
            with self.subTest(impl=impl.name):
                self.assert_selected(self.run_impl(impl, [rel], repo), rel)
                self.assertEqual(self.snapshot(repo), before)
                self.assert_failed(self.run_impl(impl, ["VZS-999"], repo), 1)
                self.assertEqual(self.snapshot(repo), before)

    def test_first_line_h2_ends_ticket_metadata(self):
        repo, _ = self.make_ticket_repo()
        self.write_plan(repo, "VZS-2", 1)
        self.write_ticket(
            repo,
            "VZS-2",
            1,
            "## 目标\n\n- 当前计划：[PLAN-1](plan/PLAN-1.md)\n",
        )
        for impl in self.each():
            with self.subTest(impl=impl.name):
                self.assert_failed(self.run_impl(impl, ["VZS-2"], repo), 1)

    def test_filter_is_checked_before_exec_bit_comparison(self):
        repo, rel = self.make_ticket_repo()
        self.write(repo, ".gitattributes", "docs/tickets/VZS-1/plan/PLAN-1.md filter=sentinel\n")
        self.commit_all(repo, "attributes")
        sentinel = self.root / "filter-order-sentinel"
        self.git(repo, "config", "filter.sentinel.clean", "sh -c 'echo executed >> \"%s\"; cat'" % sentinel)
        os.chmod(repo / rel, 0o755)
        for impl in self.each():
            with self.subTest(impl=impl.name):
                self.assert_failed(self.run_impl(impl, [], repo), 1)
                self.assertFalse(sentinel.exists(), "检查执行位前不得执行外部 filter")


if __name__ == "__main__":
    unittest.main()
