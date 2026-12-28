"""每个视频统一子进程、父进程唯一同步与本地 best 策略的回归。"""

from __future__ import annotations

import importlib.util
import io
import sys
import time
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from videosub.pipelines import main, sync_remote
from videosub.services import memory as memory_service
from videosub.services import models_db, remote
from videosub.tests.log_capture import Streams, count_block
from videosub.tests.test_sync import FakeApi, SyncLocalBase


class SyncLockFailureTests(SyncLocalBase):
    """同步锁拿不到也是同步失败：降级继续，不能抛出主流程。"""

    def setUp(self):
        super().setUp()
        self.fake = FakeApi()
        self.use_fake(self.fake)
        lock_path = Path(str(self.mem.path) + ".sync.lock")
        lock_path.mkdir()
        self.assertTrue(lock_path.is_dir())

    def _healthy(self):
        self.mem.transport_ok = True
        self.mem.push_failed = False
        self.mem.tr_written = False
        self.mem.sync_conflicts = {}

    def _assert_lock_failure_does_not_stop(self):
        # 拿锁本身失败走不到远端：外层只记日志，不置停手状态（PLAN-7 §4）。
        self.assertTrue(self.mem.transport_ok)
        self.assertFalse(self.mem.push_failed)
        self.assertFalse(self.mem.quota_exceeded)
        self.assertFalse(self.mem.quota_notice_shown)
        self.assertEqual(self.fake.stats, [])
        self.assertEqual(self.fake.pulls, [])
        self.assertEqual(self.fake.pushes, [])

    def test_startup_lock_failure_returns_false_without_network(self):
        self._healthy()
        self.assertFalse(sync_remote.startup(self.mem, ["m1"]))
        self._assert_lock_failure_does_not_stop()

    def test_push_lines_lock_failure_is_swallowed(self):
        self.add_line()
        self._healthy()
        self.assertEqual(sync_remote.push_lines(self.mem), 0)
        self._assert_lock_failure_does_not_stop()

    def test_push_trs_lock_failure_is_swallowed(self):
        lid = self.add_line()
        self.add_tr(lid, model_id="m1")
        self._healthy()
        self.assertEqual(sync_remote.push_trs(self.mem, "m1"), 0)
        self._assert_lock_failure_does_not_stop()

    def test_repair_conflicts_lock_failure_is_swallowed(self):
        self.mem.sync_conflicts = {"tr:m1": {"line-1": "S1"}}
        self._healthy()
        self.assertEqual(sync_remote.repair_conflicts(self.mem), 0)
        self._assert_lock_failure_does_not_stop()

    def test_finish_lock_failure_is_swallowed(self):
        self.mem.tr_written = True
        self._healthy()
        self.assertEqual(sync_remote.finish(self.mem, time.time() - 1), 0)
        self._assert_lock_failure_does_not_stop()

    def test_manual_sync_cli_reports_lock_failure_without_traceback(self):
        path = Path(__file__).resolve().parents[2] / "cli" / "sync.py"
        spec = importlib.util.spec_from_file_location("_cli_sync_lock_failure", path)
        assert spec is not None and spec.loader is not None
        cli_sync = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli_sync)

        argv = ["sync.py", "--db", str(self.db_path), "--model", "hy_mt"]
        with mock.patch.object(remote, "enabled", return_value=True), \
                mock.patch.object(sys, "argv", argv), Streams() as streams:
            code = cli_sync.main()
        self.assertEqual(code, 1)
        self.assertEqual(streams.stdout, "")
        self.assertEqual(len(streams.err), 1)
        label, message = streams.err[0]
        self.assertEqual(label, "错误")
        self.assertIn("手动同步未执行", message)
        self.assertIn("IsADirectoryError", message)
        self.assertNotIn("Traceback", streams.stdout)
        self.assertNotIn("Traceback", streams.stderr)
        self.assertEqual(self.fake.stats, [])
        self.assertEqual(self.fake.pushes, [])


class ChildHandoffTests(unittest.TestCase):
    def test_flags_carry_final_engines_polish(self):
        opts = SimpleNamespace(
            both=False, video_only=False, srt_only=True, no_translate=False,
            recursive=False, no_memory=False, skip_done=True, fast=True,
            engines="old_random_engine", polish="old_polish", polish_pct=99.0,)
        flags = main._child_flags(
            opts, ["hy_mt", "qwen3"], {"engine": "galtransl", "pct": 25})
        self.assertEqual(flags, [
            "--srt-only", "--skip-done", "--engines", "hy_mt,qwen3", "--fast",
            "--polish", "galtransl", "--polish-pct", "25",
        ])
        self.assertNotIn("--remote-best-managed", flags)
        self.assertNotIn("old_random_engine", flags)
        self.assertNotIn("old_polish", flags)

    def test_worker_flags_do_not_grant_remote_sync_or_reintroduce_isolation_switch(self):
        opts = SimpleNamespace(
            both=False, video_only=False, srt_only=False, no_translate=False,
            recursive=False, no_memory=False, skip_done=False, fast=False)
        flags = main._child_flags(opts, ["hy_mt"], None)
        self.assertNotIn("--remote-best-managed", flags)
        self.assertNotIn("--sync-ready", flags)
        self.assertNotIn("--no-isolate", flags)
        self.assertNotIn("--polish", flags)

    def test_run_child_builds_command_from_final_selection(self):
        opts = SimpleNamespace(
            both=False, video_only=False, srt_only=False, no_translate=False,
            recursive=False, no_memory=False, skip_done=False, fast=True)
        with mock.patch.object(main.subprocess, "call", return_value=0) as call, \
                Streams() as streams:
            code = main._run_child(Path("a.mp4"), opts, 1, 2,
                                   engines=["hy_mt", "qwen3"],
                                   polish={"engine": "galtransl", "pct": 25})
        self.assertEqual(code, 0)
        self.assertEqual(streams.out, [("视频", "子进程 1/2 a.mp4")])
        self.assertEqual(streams.err, [])
        cmd = call.call_args.args[0]
        self.assertEqual(cmd[0], sys.executable)
        self.assertEqual(cmd[1], str(Path(main.REPO_ROOT) / "cli" / "zhsub.py"))
        self.assertEqual(cmd[2:4], ["a.mp4", "--child"])
        self.assertIn("hy_mt,qwen3", cmd)
        self.assertNotIn("--remote-best-managed", cmd)
        self.assertNotIn("--no-isolate", cmd)
        self.assertNotIn("--sync-ready", cmd)
        self.assertEqual(call.call_args.kwargs, {"cwd": str(main.REPO_ROOT)})

    def test_attach_resets_to_local_only_and_never_grants_push(self):
        with _TempMemory() as mem:
            fake = FakeApi()
            with mock.patch.object(sync_remote, "remote", fake):
                mem.transport_ok = True
                mem.tr_written = True
                mem.push_failed = True
                mem.sync_conflicts = {"tr:m1": {"line-1": "S1"}}
                sync_remote.attach(mem)
                self.assertFalse(mem.transport_ok)
                self.assertFalse(mem.tr_written)
                self.assertFalse(mem.push_failed)
                self.assertEqual(mem.sync_conflicts, {})
                self.assertFalse(hasattr(mem, "remote_best_managed"))
                self.assertEqual(sync_remote.push_lines(mem), 0)
                self.assertEqual(fake.stats, [])
                self.assertEqual(fake.pushes, [])


class CliFlagTests(unittest.TestCase):
    @staticmethod
    def _parser():
        args_path = Path(__file__).resolve().parents[2] / "cli" / "zhsub.args.py"
        spec = importlib.util.spec_from_file_location("_zhsub_args_no_legacy_flags", args_path)
        assert spec is not None and spec.loader is not None
        args_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(args_mod)
        return args_mod.build_parser()

    def test_removed_switches_are_rejected(self):
        for flag in ("--no-isolate", "--remote-best-managed", "--sync-ready"):
            with self.subTest(flag=flag), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    self._parser().parse_args(["video.mp4", flag])
                self.assertEqual(caught.exception.code, 2)

    def test_child_is_still_an_internal_worker_flag_and_hidden_from_help(self):
        parser = self._parser()
        self.assertTrue(parser.parse_args(["video.mp4", "--child"]).child)
        help_text = parser.format_help()
        for flag in ("--no-isolate", "--remote-best-managed", "--sync-ready", "--child"):
            self.assertNotIn(flag, help_text)


class _TempMemory:
    def __enter__(self):
        import tempfile

        from videosub.services import memory

        self._tmp = tempfile.TemporaryDirectory()
        self.mem = memory.Memory(Path(self._tmp.name) / "zhsub.db")
        return self.mem

    def __exit__(self, *exc):
        self.mem.close()
        self._tmp.cleanup()
        return False


class IsolatedMainTests(SyncLocalBase):
    """每个视频都交给子进程；只有父进程同步，同步失败不改变视频退出码。"""

    def setUp(self):
        super().setUp()
        self.fake = FakeApi()
        self.use_fake(self.fake)
        from videosub.modelhub import catalog

        self.hy_id = catalog.model_id("hy_mt")
        self.qwen_id = catalog.model_id("qwen3")
        self.gal_id = catalog.model_id("galtransl")

    def _opts(self, **changes):
        opts = SimpleNamespace(
            memory_report=False, fix_scores=False, clean_work=False, print_models=False,
            files=["unused.mp4"], both=False, video_only=False, srt_only=False,
            no_translate=False, recursive=False, no_memory=False, skip_done=False,
            engines="", fast=False, polish=None, polish_pct=10.0, child=False,
        )
        for key, value in changes.items():
            setattr(opts, key, value)
        return opts

    def _child_rows(self, index):
        lid = f"child-line-{index}"
        self.add_line(lid, text=f"子进程原文 {index}", created=float(index))
        self.add_tr(lid, model_id=self.hy_id, engine="hy_mt",
                    text=f"子进程译文 {index}", score=90.0, updated=float(index))
        return lid

    def _run_main(self, opts, *, targets=("a.mp4", "b.mp4"), child_fn=None,
                  process_fn=None, streams=None):
        from videosub.services import asr, llm

        child = mock.Mock(side_effect=child_fn)
        process = mock.Mock(side_effect=process_fn)
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(main.db_file, "prepare"))
            stack.enter_context(mock.patch.object(main.modelhub, "require_roles"))
            stack.enter_context(mock.patch.object(main.modelhub, "apply"))
            stack.enter_context(mock.patch.object(main.pipelines, "plan_for",
                return_value=(None, ["hy_mt", "qwen3"], {"engine": "galtransl", "pct": 25})))
            stack.enter_context(mock.patch.object(main, "translate_model",
                return_value="/models/fake.gguf"))
            stack.enter_context(mock.patch.object(models_db, "sync"))
            stack.enter_context(mock.patch.object(main, "clean_engines", return_value=[]))
            stack.enter_context(mock.patch.object(main, "translate_cfg",
                side_effect=lambda cfg: {"engines": list(cfg["translate"]["engines"]),
                                         "select": "cometkiwi"}))
            stack.enter_context(mock.patch.object(main, "find_tool", return_value="ffmpeg"))
            stack.enter_context(mock.patch.object(main, "find_ffprobe", return_value="ffprobe"))
            stack.enter_context(mock.patch.object(main, "_optional_model", return_value=None))
            stack.enter_context(mock.patch.object(main, "prepare_hf_env"))
            stack.enter_context(mock.patch.object(main, "collect_targets",
                return_value=([Path(p) for p in targets], 0)))
            stack.enter_context(mock.patch.object(main, "_run_child", child))
            stack.enter_context(mock.patch.object(main, "process", process))
            stack.enter_context(mock.patch.object(memory_service, "open_memory",
                return_value=self.mem))
            stack.enter_context(mock.patch.object(asr, "default_backend", return_value="cpu"))
            stack.enter_context(mock.patch.object(asr, "gpu_backend", return_value="cpu"))
            stack.enter_context(mock.patch.object(llm, "release_llm"))
            stack.enter_context(mock.patch("atexit.register"))
            stack.enter_context(streams if streams is not None else Streams())
            rc = main.run(opts)
        return rc, child, process

    def _push_written_rows(self, table, model_id, rows):
        rev = f"P{len(self.fake.pushes)}"
        key = "id" if table == "line" else "line_id"
        return {"rev": rev, "results": [
            {"id": row[key], "status": "written", "rev": rev} for row in rows]}

    def test_parent_pushes_each_child_rows_and_reuses_final_selection(self):
        self.fake.push_handler = self._push_written_rows
        seen = []

        def child_fn(src, opts, index, total, **kwargs):
            seen.append(index)
            self._child_rows(index)
            return 0

        rc, child, process = self._run_main(self._opts(), child_fn=child_fn)
        self.assertEqual(rc, 0)
        self.assertEqual(seen, [1, 2])
        process.assert_not_called()
        self.assertEqual(child.call_count, 2)
        for call in child.call_args_list:
            self.assertEqual(set(call.kwargs), {"engines", "polish"})
            self.assertEqual(call.kwargs["engines"], ["hy_mt", "qwen3"])
            self.assertEqual(call.kwargs["polish"], {"engine": "galtransl", "pct": 25})
        self.assertEqual([(t, m) for t, m, _rows in self.fake.pushes], [
            ("line", None), ("tr", self.hy_id),
            ("line", None), ("tr", self.hy_id),
        ])
        self.assertEqual(sum(1 for row in self.fake.stats if row[0] == "model"), 1)
        startup_prefix = [(t, m) for t, m, _rev in self.fake.stats[:6]]
        self.assertEqual(startup_prefix, [
            ("model", None), ("line", None), ("best", None),
            ("tr", self.hy_id), ("tr", self.qwen_id), ("tr", self.gal_id),
        ])
        self.assertTrue(self.mem.transport_ok)
        self.assertFalse(self.mem.push_failed)

    def test_empty_queue_still_finishes_startup_line_rejections(self):
        self.add_line("a", "！？")
        self.add_tr("a", model_id=self.hy_id, text="本地译文", score=80.0)

        def push(table, model_id, rows):
            if table == "line":
                return {"rev": None, "results": [
                    {"id": "a", "status": "rejected",
                     "reason": "invalid_source", "rev": None}]}
            return self._push_written_rows(table, model_id, rows)

        self.fake.push_handler = push
        self.fake.stat_handler = lambda table, *_: (
            "B1" if table == "best" and self.fake.pushes else None)
        rc, child, process = self._run_main(self._opts(), targets=())
        self.assertEqual(rc, 0)
        child.assert_not_called()
        process.assert_not_called()
        for table in ("line", "tr", "best"):
            key = "id" if table == "line" else "line_id"
            self.assertEqual(self.mem.db.execute(
                f"SELECT COUNT(*) FROM {table} WHERE {key}='a'").fetchone()[0], 0, table)
        self.assertIn("best", [pull[0] for pull in self.fake.pulls])

    def test_each_video_pushes_then_pulls_best_before_rejected_scoring(self):
        from videosub.pipelines import scoring

        events = []

        def child_fn(src, opts, index, total, **kwargs):
            events.append(f"child-{index}")
            if index == 2:
                self.assertEqual(self.mem.db.execute(
                    "SELECT score FROM tr WHERE line_id='child-line-1'").fetchone()[0], 80.0)
            lid = self._child_rows(index)
            if index == 1:
                with self.mem.conn:
                    self.mem.db.execute("UPDATE tr SET score=NULL WHERE line_id=?", (lid,))
            return 0

        def push(table, model_id, rows):
            events.append("push-" + table)
            if table == "tr" and rows[0]["score"] is None:
                return {"rev": None, "results": [{"id": rows[0]["line_id"],
                        "status": "rejected", "reason": "invalid_score", "rev": None}]}
            return self._push_written_rows(table, model_id, rows)

        def stat(table, model_id, local_rev):
            if table == "best" and events:
                events.append("best")
            return None

        def score(*args):
            self.assertEqual(events[-1], "best")
            events.append("score")
            return [0.8]

        self.fake.stat_handler = stat
        self.fake.push_handler = push
        with mock.patch.object(scoring, "prepare_hf_env"), \
                mock.patch.object(scoring.adapters, "get", return_value=SimpleNamespace(score=score)):
            rc, child, process = self._run_main(self._opts(), child_fn=child_fn)
        self.assertEqual(rc, 0)
        self.assertEqual(events, ["child-1", "push-line", "push-tr", "best", "score",
                                  "child-2", "push-line", "push-tr", "best"])
        self.assertEqual(self.mem.db.execute(
            "SELECT score FROM best WHERE line_id='child-line-1'").fetchone()[0], 80.0)
        self.assertEqual([r["line_id"] for r in self.mem.pending_trs(self.hy_id)], ["child-line-1"])

    def test_single_video_also_uses_child_and_parent_pushes(self):
        self.fake.push_handler = self._push_written_rows
        seen = []

        def child_fn(src, opts, index, total, **kwargs):
            seen.append((Path(src).name, index, total, kwargs))
            self._child_rows(index)
            return 0

        rc, child, process = self._run_main(
            self._opts(), targets=("only.mp4",), child_fn=child_fn)
        self.assertEqual(rc, 0)
        self.assertEqual(child.call_count, 1)
        process.assert_not_called()
        self.assertEqual(seen, [("only.mp4", 1, 1, {
            "engines": ["hy_mt", "qwen3"],
            "polish": {"engine": "galtransl", "pct": 25}})])
        self.assertEqual([(t, m) for t, m, _rows in self.fake.pushes], [
            ("line", None), ("tr", self.hy_id),
        ])

    def test_nonzero_child_still_pushes_and_finishes_then_returns_nonzero(self):
        self.fake.push_handler = self._push_written_rows

        def child_fn(src, opts, index, total, **kwargs):
            self._child_rows(index)
            return 2

        with mock.patch.object(sync_remote, "finish", wraps=sync_remote.finish) as finish:
            rc, child, process = self._run_main(
                self._opts(), targets=("bad.mp4",), child_fn=child_fn)
        self.assertEqual(rc, 2)
        self.assertEqual(child.call_count, 1)
        process.assert_not_called()
        self.assertEqual([(t, m) for t, m, _rows in self.fake.pushes], [
            ("line", None), ("tr", self.hy_id),
        ])
        finish.assert_called_once()
        self.assertGreaterEqual(
            sum(1 for table, _model, _rev in self.fake.stats if table == "best"), 2)
        self.assertTrue(self.mem.transport_ok)
        self.assertFalse(self.mem.push_failed)

    def test_parent_pushes_all_final_models_then_repairs_conflict(self):
        lid_holder = {}

        def child_fn(src, opts, index, total, **kwargs):
            lid = self._child_rows(index)
            self.add_tr(lid, model_id=self.qwen_id, engine="qwen3",
                        text="qwen 译文", score=80.0, updated=3.0)
            self.add_tr(lid, model_id=self.gal_id, engine="galtransl",
                        text="polish 译文", score=70.0, updated=4.0)
            lid_holder["lid"] = lid
            return 0

        def push_handler(table, model_id, rows):
            if table == "tr" and model_id == self.hy_id:
                return {"rev": "S1", "results": [
                    {"id": row["line_id"], "status": "conflict", "rev": "S1"}
                    for row in rows]}
            return self._push_written_rows(table, model_id, rows)

        expected_pushes = [("line", None), ("tr", self.hy_id),
                           ("tr", self.qwen_id), ("tr", self.gal_id)]

        def pull_handler(table, model_id, rev, cursor):
            self.assertEqual((table, model_id, rev), ("tr", self.hy_id, "S1"))
            self.assertEqual([(t, m) for t, m, _rows in self.fake.pushes],
                             expected_pushes)
            return {"rows": [{
                "line_id": lid_holder["lid"], "model_id": self.hy_id,
                "engine": "hy_mt", "text": "云端胜出", "score": 99.0,
                "created_at": 1.0, "updated_at": 30.0,
            }], "cursor": None, "nextRev": None}

        self.fake.push_handler = push_handler
        self.fake.pull_handler = pull_handler
        rc, child, process = self._run_main(
            self._opts(), targets=("only.mp4",), child_fn=child_fn)
        self.assertEqual(rc, 0)
        self.assertEqual([(t, m) for t, m, _rows in self.fake.pushes],
                         expected_pushes)
        self.assertEqual(self.fake.pulls, [("tr", self.hy_id, "S1", None)])
        self.assertEqual(self.mem.sync_conflicts, {})
        self.assertEqual(tuple(self.tr_row(lid_holder["lid"], self.hy_id)),
                         ("云端胜出", 99.0, "S1"))

    def test_push_failure_stops_later_push_and_next_child_cannot_push(self):
        def push_handler(table, model_id, rows):
            if table == "tr":
                raise remote.RemoteError("tr push failed")
            return self._push_written_rows(table, model_id, rows)

        self.fake.push_handler = push_handler

        def child_fn(src, opts, index, total, **kwargs):
            self._child_rows(index)
            return 0

        rc, child, process = self._run_main(self._opts(), child_fn=child_fn)
        self.assertEqual(rc, 0)
        self.assertEqual(child.call_count, 2)
        for call in child.call_args_list:
            self.assertEqual(set(call.kwargs), {"engines", "polish"})
        self.assertEqual([(t, m) for t, m, _rows in self.fake.pushes], [
            ("line", None), ("tr", self.hy_id),
        ])
        self.assertEqual(len(self.fake.stats), 6)
        self.assertFalse(self.mem.transport_ok)
        self.assertTrue(self.mem.push_failed)
        self.assertEqual(len(self.mem.pending_trs(self.hy_id)), 2)
        process.assert_not_called()

    def test_child_process_only_reads_writes_local_memory(self):
        observed = []

        def process_fn(src, ctx, opts):
            observed.append(("sync_ready" in ctx, self.mem.transport_ok,
                             sync_remote.push_lines(self.mem)))
            return True

        self.mem.transport_ok = True
        self.mem.tr_written = True
        opts = self._opts(child=True)
        rc, child, process = self._run_main(
            opts, targets=("a.mp4",), process_fn=process_fn)
        self.assertEqual(rc, 0)
        child.assert_not_called()
        process.assert_called_once()
        self.assertEqual(observed, [(False, False, 0)])
        self.assertFalse(self.mem.transport_ok)
        self.assertFalse(self.mem.tr_written)
        self.assertEqual(self.fake.stats, [])
        self.assertEqual(self.fake.pushes, [])

    def test_parent_quota_push_notifies_once_while_translation_continues(self):
        seen = []

        def push_handler(table, model_id, rows):
            if table == "tr":
                raise self.fake.QuotaExceededError("/sync/push", "write")
            return self._push_written_rows(table, model_id, rows)

        self.fake.push_handler = push_handler

        def child_fn(src, opts, index, total, **kwargs):
            seen.append((index, self.mem.quota_exceeded))
            self._child_rows(index)
            return 0

        streams = Streams()
        rc, child, process = self._run_main(
            self._opts(), child_fn=child_fn, streams=streams)
        self.assertEqual(rc, 0)
        self.assertEqual(seen, [(1, False), (2, True)])
        self.assertEqual(child.call_count, 2)
        process.assert_not_called()
        self.assertEqual([(t, m) for t, m, _rows in self.fake.pushes], [
            ("line", None), ("tr", self.hy_id),
        ])
        self.assertEqual(
            (self.mem.transport_ok, self.mem.push_failed, self.mem.quota_exceeded),
            (False, True, True))
        self.assertTrue(self.mem.quota_notice_shown)
        self.assertEqual(len(self.mem.pending_trs(self.hy_id)), 2)
        self.assertEqual(self.mem.db.execute(
            "SELECT COUNT(*) FROM tr WHERE rev IS NOT NULL").fetchone()[0], 0)
        notice = sync_remote.quota_notice()
        notice_lines = notice.splitlines()
        self.assertEqual(len(notice_lines), 3)
        self.assertEqual(streams.err, [
            ("警告", f"推送 tr:{self.hy_id}：D1 每日免费配额已用尽（写入配额）；本轮不再推送"),
        ] + [("警告", line) for line in notice_lines])
        self.assertEqual(count_block(streams.err, notice), 1)
        self.assertNotIn(notice, streams.stdout)
        report = [(label, msg) for label, msg in streams.out if label == "报告"]
        self.assertEqual(len(report), 1)
        self.assertEqual(report[0][0], "报告")
        self.assertTrue(report[0][1].startswith("完成: 成功 2 个 / 失败 0 个, 总用时 "))
        self.assertLess(streams.merged.index(notice_lines[-1]), streams.merged.index("完成:"))
        self.assertNotIn("本地翻译继续", streams.stdout)
        self.assertNotIn("本地翻译继续", streams.stderr)
        self.assertEqual(streams.stdout.count("D1 每日免费配额已用尽"), 0)

    def test_zero_target_startup_quota_notifies_once_and_exits_zero(self):
        def stat_handler(table, model_id, local_rev):
            if table == "model":
                raise self.fake.QuotaExceededError("/sync/stat", "read")
            return None

        self.fake.stat_handler = stat_handler
        streams = Streams()
        rc, child, process = self._run_main(
            self._opts(), targets=(), streams=streams)
        self.assertEqual(rc, 0)
        child.assert_not_called()
        process.assert_not_called()
        self.assertEqual(
            (self.mem.transport_ok, self.mem.push_failed, self.mem.quota_exceeded),
            (False, True, True))
        self.assertTrue(self.mem.quota_notice_shown)
        self.assertEqual(self.fake.pushes, [])
        self.assertEqual(self.fake.pulls, [])
        self.assertEqual(len(self.fake.stats), 1)
        notice = sync_remote.quota_notice()
        notice_lines = notice.splitlines()
        self.assertEqual(streams.err, [
            ("警告", "启动同步：D1 每日免费配额已用尽（读取配额）；本轮不再推送"),
        ] + [("警告", line) for line in notice_lines])
        self.assertEqual(count_block(streams.err, notice), 1)
        self.assertNotIn(notice, streams.stdout)
        self.assertEqual([(label, msg) for label, msg in streams.out if label == "报告"],
                         [("报告", "没有需要处理的视频（已跳过 0 个）。")])
        self.assertLess(streams.merged.index(notice_lines[-1]),
                        streams.merged.index("没有需要处理的视频"))
        self.assertNotIn("本地翻译继续", streams.stdout)
        self.assertNotIn("本地翻译继续", streams.stderr)
        self.assertNotIn("None", streams.stdout)
        self.assertNotIn("None", streams.stderr)

    def test_normal_finish_fallback_prints_once_after_completion_line(self):
        self.fake.push_handler = self._push_written_rows

        def child_fn(src, opts, index, total, **kwargs):
            self._child_rows(index)
            self.mem.quota_exceeded = True
            self.mem.quota_notice_shown = False
            return 0

        streams = Streams()
        rc, child, process = self._run_main(
            self._opts(), targets=("a.mp4",), child_fn=child_fn, streams=streams)
        self.assertEqual(rc, 0)
        self.assertEqual(child.call_count, 1)
        process.assert_not_called()
        self.assertTrue(self.mem.transport_ok)
        self.assertFalse(self.mem.push_failed)
        self.assertTrue(self.mem.quota_exceeded)
        self.assertTrue(self.mem.quota_notice_shown)
        notice = sync_remote.quota_notice()
        self.assertEqual(streams.err, [("警告", line) for line in notice.splitlines()])
        self.assertEqual(count_block(streams.err, notice), 1)
        self.assertNotIn(notice, streams.stdout)
        self.assertLess(streams.merged.index("完成:"), streams.merged.index(notice.splitlines()[0]))

    def test_zero_target_finish_fallback_prints_once_after_zero_line(self):
        def stat_handler(table, model_id, local_rev):
            if table == "model":
                self.mem.quota_exceeded = True
                self.mem.quota_notice_shown = False
            return None

        self.fake.stat_handler = stat_handler
        streams = Streams()
        rc, child, process = self._run_main(
            self._opts(), targets=(), streams=streams)
        self.assertEqual(rc, 0)
        child.assert_not_called()
        process.assert_not_called()
        self.assertTrue(self.mem.quota_exceeded)
        self.assertTrue(self.mem.quota_notice_shown)
        notice = sync_remote.quota_notice()
        self.assertEqual(streams.err, [("警告", line) for line in notice.splitlines()])
        self.assertEqual(count_block(streams.err, notice), 1)
        self.assertNotIn(notice, streams.stdout)
        self.assertLess(streams.merged.index("没有需要处理的视频"), streams.merged.index(notice.splitlines()[0]))
        self.assertNotIn("本地翻译继续", streams.stdout)
        self.assertNotIn("本地翻译继续", streams.stderr)

    def test_successful_run_has_no_quota_notice(self):
        self.fake.push_handler = self._push_written_rows

        def child_fn(src, opts, index, total, **kwargs):
            self._child_rows(index)
            return 0

        streams = Streams()
        rc, child, process = self._run_main(
            self._opts(), targets=("only.mp4",), child_fn=child_fn, streams=streams)
        self.assertEqual(rc, 0)
        self.assertEqual(child.call_count, 1)
        process.assert_not_called()
        self.assertFalse(self.mem.quota_exceeded)
        self.assertFalse(self.mem.quota_notice_shown)
        self.assertNotIn(sync_remote.quota_notice(), streams.stdout)
        self.assertNotIn(sync_remote.quota_notice(), streams.stderr)
        self.assertNotIn("D1 每日免费配额已用尽", streams.stdout)
        self.assertNotIn("D1 每日免费配额已用尽", streams.stderr)
        self.assertEqual(streams.err, [])


class SyncCliQuotaTests(SyncLocalBase):
    def setUp(self):
        super().setUp()
        self.fake = FakeApi()
        self.use_fake(self.fake)
        from videosub.modelhub import catalog

        self.hy_id = catalog.model_id("hy_mt")
        from cli import sync as cli_sync

        self.cli = cli_sync

    def _run_cli(self, streams):
        argv = ["sync.py", "--db", str(self.db_path), "--model", "hy_mt"]
        with mock.patch.object(remote, "enabled", return_value=True), \
                mock.patch.object(sys, "argv", argv), streams:
            return self.cli.main()

    def _written(self, table, model_id, rows):
        rev = f"P{len(self.fake.pushes)}"
        key = "id" if table == "line" else "line_id"
        return {"rev": rev, "results": [
            {"id": str(row[key]), "status": "written", "rev": rev} for row in rows]}

    def _seed_pending(self):
        lid = self.add_line("a", "原文a")
        self.add_tr(lid, model_id=self.hy_id, engine="hy_mt",
                    text="本地译文", score=90.0, updated=20.0)
        return lid

    def test_cli_startup_quota_prints_once_and_returns_one(self):
        self._seed_pending()
        self.fake.stat_handler = lambda table, *_a: (
            (_ for _ in ()).throw(self.fake.QuotaExceededError("/sync/stat", "read"))
            if table == "model" else None)
        streams = Streams()
        code = self._run_cli(streams)
        self.assertEqual(code, 1)
        self.assertEqual(streams.out, [])
        notice = sync_remote.quota_notice()
        self.assertEqual(streams.err, [
            ("警告", "启动同步：D1 每日免费配额已用尽（读取配额）；本轮不再推送"),
        ] + [("警告", line) for line in notice.splitlines()]
            + [("错误", "启动同步失败；本次不推送（本地无效评分的清理已按启动规则执行）")])
        self.assertEqual(count_block(streams.err, notice), 1)
        failure = "启动同步失败；本次不推送"
        self.assertIn(failure, streams.stderr)
        self.assertLess(streams.stderr.index(notice.splitlines()[0]), streams.stderr.index(failure))
        self.assertNotIn("本地翻译继续", streams.stdout)
        self.assertNotIn("本地翻译继续", streams.stderr)
        self.assertEqual(self.fake.pushes, [])
        self.assertEqual(self.fake.pulls, [])
        self.assertEqual(len(self.fake.stats), 1)
        self.assertEqual(len(self.mem.pending_lines()), 1)
        self.assertEqual(len(self.mem.pending_trs(self.hy_id)), 1)

    def test_cli_push_quota_uses_quota_summary_suffix_and_returns_one(self):
        lid = self._seed_pending()

        def push_handler(table, model_id, rows):
            if table == "tr":
                raise self.fake.QuotaExceededError("/sync/push", "write")
            return self._written(table, model_id, rows)

        self.fake.push_handler = push_handler
        streams = Streams()
        code = self._run_cli(streams)
        self.assertEqual(code, 1)
        self.assertEqual(streams.out, [])
        notice = sync_remote.quota_notice()
        summary = "推送 line 1 行、tr 0 行；收尾 best 拉取 0 行（D1 配额用尽，见上方提示）"
        self.assertEqual(streams.err, [
            ("警告", f"推送 tr:{self.hy_id}：D1 每日免费配额已用尽（写入配额）；本轮不再推送"),
        ] + [("警告", line) for line in notice.splitlines()] + [("错误", summary)])
        self.assertEqual(count_block(streams.err, notice), 1)
        self.assertIn(summary, streams.stderr)
        self.assertNotIn("（部分失败，本地待推编号保留为空）", streams.stdout)
        self.assertNotIn("（部分失败，本地待推编号保留为空）", streams.stderr)
        self.assertLess(streams.stderr.index(notice.splitlines()[0]), streams.stderr.index("推送 line 1 行"))
        self.assertNotIn("本地翻译继续", streams.stdout)
        self.assertNotIn("本地翻译继续", streams.stderr)
        self.assertEqual([t for t, _m, _rows in self.fake.pushes], ["line", "tr"])
        self.assertEqual(self.mem.pending_lines(), [])
        self.assertEqual([row["line_id"] for row in self.mem.pending_trs(self.hy_id)], [lid])
        self.assertIsNone(self.tr_row(lid, self.hy_id)[2])

    def test_cli_non_quota_failure_keeps_old_suffix_and_no_notice(self):
        lid = self._seed_pending()

        def push_handler(table, model_id, rows):
            if table == "tr":
                raise self.fake.RemoteError("tr push failed")
            return self._written(table, model_id, rows)

        self.fake.push_handler = push_handler
        streams = Streams()
        code = self._run_cli(streams)
        self.assertEqual(code, 1)
        self.assertEqual(streams.out, [])
        self.assertEqual(count_block(streams.err, sync_remote.quota_notice()), 0)
        self.assertNotIn("D1 每日免费配额已用尽", streams.stdout)
        self.assertNotIn("D1 每日免费配额已用尽", streams.stderr)
        summary = "推送 line 1 行、tr 0 行；收尾 best 拉取 0 行（部分失败，本地待推编号保留为空）"
        self.assertEqual(streams.err, [
            ("错误", f"推送 tr:{self.hy_id}失败，本轮不再推送：RemoteError: tr push failed"),
            ("错误", summary),
        ])
        self.assertNotIn("（D1 配额用尽，见上方提示）", streams.stdout)
        self.assertNotIn("（D1 配额用尽，见上方提示）", streams.stderr)
        self.assertEqual([row["line_id"] for row in self.mem.pending_trs(self.hy_id)], [lid])

    def test_cli_success_returns_zero_without_quota_text(self):
        self._seed_pending()
        self.fake.push_handler = self._written
        streams = Streams()
        code = self._run_cli(streams)
        self.assertEqual(code, 0)
        self.assertEqual(streams.out, [("同步", "推送 line 1 行、tr 1 行；收尾 best 拉取 0 行")])
        self.assertEqual(streams.err, [])
        self.assertNotIn("D1 每日免费配额已用尽", streams.stdout)
        self.assertNotIn("D1 配额用尽", streams.stdout)
        self.assertNotIn("部分失败", streams.stdout)
        self.assertEqual(self.mem.pending_lines(), [])
        self.assertEqual(self.mem.pending_trs(self.hy_id), [])

    def test_cli_started_false_fallback_prints_once_after_short_log(self):
        def fake_startup(mem, models):
            mem.quota_exceeded = True
            mem.quota_notice_shown = False
            return False

        streams = Streams()
        with mock.patch.object(sync_remote, "startup", side_effect=fake_startup):
            code = self._run_cli(streams)
        self.assertEqual(code, 1)
        self.assertEqual(streams.out, [])
        notice = sync_remote.quota_notice()
        failure = "启动同步失败；本次不推送（本地无效评分的清理已按启动规则执行）"
        self.assertEqual(streams.err, [("错误", failure)]
                         + [("警告", line) for line in notice.splitlines()])
        self.assertEqual(count_block(streams.err, notice), 1)
        self.assertLess(streams.stderr.index(failure), streams.stderr.index(notice.splitlines()[0]))
        self.assertNotIn("本地翻译继续", streams.stdout)
        self.assertNotIn("本地翻译继续", streams.stderr)
        self.assertNotIn("None", streams.stdout)
        self.assertNotIn("None", streams.stderr)
        self.assertEqual(self.fake.pushes, [])
        self.assertEqual(self.fake.stats, [])

    def test_cli_summary_fallback_prints_once_after_summary(self):
        self._seed_pending()
        self.fake.push_handler = self._written

        def fake_push_trs(mem, model_id, rejects=None):
            mem.quota_exceeded = True
            mem.quota_notice_shown = False
            mem.push_failed = True
            return 0

        streams = Streams()
        with mock.patch.object(sync_remote, "push_trs", side_effect=fake_push_trs):
            code = self._run_cli(streams)
        self.assertEqual(code, 1)
        self.assertEqual(streams.out, [])
        notice = sync_remote.quota_notice()
        summary = "推送 line 1 行、tr 0 行；收尾 best 拉取 0 行（D1 配额用尽，见上方提示）"
        self.assertEqual(streams.err, [("错误", summary)]
                         + [("警告", line) for line in notice.splitlines()])
        self.assertEqual(count_block(streams.err, notice), 1)
        self.assertNotIn("（部分失败，本地待推编号保留为空）", streams.stdout)
        self.assertNotIn("（部分失败，本地待推编号保留为空）", streams.stderr)
        self.assertLess(streams.stderr.index("推送 line 1 行"), streams.stderr.index(notice.splitlines()[0]))
        self.assertNotIn("本地翻译继续", streams.stdout)
        self.assertNotIn("本地翻译继续", streams.stderr)
        self.assertEqual([t for t, _m, _rows in self.fake.pushes], ["line"])
        self.assertEqual(len(self.mem.pending_trs(self.hy_id)), 1)


if __name__ == "__main__":
    unittest.main()
