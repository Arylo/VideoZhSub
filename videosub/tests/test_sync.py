"""云端同步本地层回归：传输重试、整条 rev、账本、推送回写与主流程时机。"""

from __future__ import annotations

import http.client
import importlib
import io
import os
import re
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from videosub.pipelines import best, sync_remote
from videosub.pipelines.push_remote_reject import RejectRun
from videosub.services import memory as tmmem
from videosub.services import remote
from videosub.tests.log_capture import Streams, records


def _assert_stderr_notice(testcase, stderr, count):
    """配额完整提示的三行正文各自在 stderr 里恰好以 ``[警告]`` 行出现 count 次。"""
    lines = sync_remote.quota_notice().splitlines()
    testcase.assertEqual(len(lines), 3)
    recs = records(stderr)
    for line in lines:
        matches = [(label, msg) for label, msg in recs if msg == line]
        testcase.assertEqual(matches, [("警告", line)] * count, line)
        stamped = re.findall(
            r"(?m)^\d{2}:\d{2}:\d{2} \[警告\] " + re.escape(line) + r"$", stderr)
        testcase.assertEqual(len(stamped), count, line)


class FakeApi:
    """只模拟 wire 层；协议细节由服务端的 Vitest 覆盖。"""

    CHUNK = remote.CHUNK
    PUSH_GAP = 0  # 测试不等推送间隔
    RemoteError = remote.RemoteError
    QuotaExceededError = remote.QuotaExceededError

    @property
    def PUSH_CHUNK(self):
        """跟着 CHUNK 走：测试改小分页时推送分页也一起变小。"""
        return self.CHUNK

    def __init__(self):
        self.stats: list[tuple] = []
        self.pulls: list[tuple] = []
        self.pushes: list[tuple] = []
        self.stat_handler = lambda table, model_id, local_rev: None
        self.pull_handler = lambda table, model_id, rev, cursor: {
            "rows": [], "cursor": None, "nextRev": None}
        self.push_handler = lambda table, model_id, rows: {
            "rev": None, "results": []}

    def enabled(self) -> bool:
        return True

    def stat(self, table, model_id=None, local_rev=None):
        self.stats.append((table, model_id, local_rev))
        return self.stat_handler(table, model_id, local_rev)

    def pull(self, table, model_id, rev, cursor=None):
        self.pulls.append((table, model_id, rev, cursor))
        return self.pull_handler(table, model_id, rev, cursor)

    def push(self, table, model_id, rows):
        self.pushes.append((table, model_id, rows))
        return self.push_handler(table, model_id, rows)


class SyncLocalBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = Path(self._tmp.name) / "zhsub.db"
        self.mem = tmmem.Memory(self.db_path)
        assert self.mem.usable, self.mem.error
        self.addCleanup(self.mem.close)

    def use_fake(self, fake: FakeApi):
        patcher = mock.patch.object(sync_remote, "remote", fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def add_line(self, lid="line-1", text="原文", lang="ja", tgt="zh", created=1.0):
        self.mem.db.execute(
            "INSERT INTO line(id, src_text, src_lang, tgt_lang, created_at) VALUES (?,?,?,?,?)",
            (lid, text, lang, tgt, created))
        self.mem.db.commit()
        return lid

    def add_tr(self, lid, model_id="m1", text="本地译文", score=90.0, updated=20.0,
               engine="e"):
        self.mem.db.execute(
            """INSERT INTO tr(line_id, model_id, engine, text, score, created_at,
                               updated_at) VALUES (?,?,?,?,?,?,?)""",
            (lid, model_id, engine, text, score, 1.0, updated))
        self.mem.db.commit()

    def tr_row(self, lid, model_id="m1"):
        return self.mem.db.execute(
            "SELECT text, score, rev FROM tr WHERE line_id=? AND model_id=?",
            (lid, model_id)).fetchone()


class MemorySyncTests(SyncLocalBase):
    def test_pending_pull_high_score_survives_and_lower_one_is_replaced(self):
        lid = self.add_line()
        self.add_tr(lid, text="本地高分", score=90.0, updated=20.0)
        row = {"line_id": lid, "model_id": "m1", "engine": "e", "text": "云端低分",
               "score": 80.0, "created_at": 1.0, "updated_at": 30.0}
        self.mem.apply_pull("tr", "m1", "R1", [row])
        self.assertEqual(tuple(self.tr_row(lid)), ("本地高分", 90.0, None))
        # 行本地保留不影响这次 pull 已成功处理完；游标仍向前。
        self.assertEqual(self.mem.local_rev("tr:m1"), "R1")

        row.update(text="云端高分", score=95.0)
        self.mem.apply_pull("tr", "m1", "R2", [row])
        self.assertEqual(tuple(self.tr_row(lid)), ("云端高分", 95.0, "R2"))

    def test_equal_score_uses_updated_at_and_server_wins_exact_tie(self):
        lid = self.add_line()
        self.add_tr(lid, text="本地译文", score=90.0, updated=20.0)
        row = {"line_id": lid, "model_id": "m1", "engine": "e", "text": "云端旧时间",
               "score": 90.0, "created_at": 1.0, "updated_at": 10.0}
        self.mem.apply_pull("tr", "m1", "R1", [row])
        self.assertEqual(tuple(self.tr_row(lid)), ("本地译文", 90.0, None))
        row["updated_at"] = 20.0
        self.mem.apply_pull("tr", "m1", "R2", [row])
        self.assertEqual(tuple(self.tr_row(lid)), ("云端旧时间", 90.0, "R2"))

    def test_push_writeback_guard_leaves_changed_local_row_pending(self):
        lid = self.add_line()
        submitted = self.mem.pending_lines()
        self.mem.db.execute("UPDATE line SET src_text='本地刚改' WHERE id=?", (lid,))
        self.mem.db.commit()
        handled = self.mem.writeback_push(
            "line", None, submitted, [{"id": lid, "status": "written", "rev": "P1"}])
        self.assertEqual(handled["written"], 0)
        self.assertIsNone(self.mem.db.execute(
            "SELECT rev FROM line WHERE id=?", (lid,)).fetchone()[0])
        self.assertIsNone(self.mem.db.execute(
            "SELECT 1 FROM rev WHERE rev='P1'").fetchone())

    def test_push_ledger_not_written_when_one_written_row_guard_fails(self):
        self.add_line("a")
        submitted = self.mem.pending_lines()
        self.mem.db.execute("UPDATE line SET src_text='变了' WHERE id='a'")
        self.mem.db.commit()
        self.mem.writeback_push(
            "line", None, submitted,
            [{"id": "a", "status": "unchanged", "rev": "old"},
             {"id": "a", "status": "written", "rev": "P1"}])
        # 同一 id 不会被服务端重复返回；这里只证明账本记账按“全部 written 写回”判定，
        # 不因最后一条无效成功状态凭空多记编号。
        self.assertIsNone(self.mem.db.execute("SELECT 1 FROM rev WHERE rev='P1'").fetchone())

    def test_conflict_is_queued_and_targeted_pull_does_not_move_local_rev(self):
        lid = self.add_line()
        self.add_tr(lid, text="本地低分", score=10.0)
        submitted = self.mem.pending_trs("m1")
        handled = self.mem.writeback_push(
            "tr", "m1", submitted,
            [{"id": lid, "status": "conflict", "rev": "S1"}])
        self.assertEqual(handled["written"], 0)
        self.assertEqual(self.mem.sync_conflicts, {"tr:m1": {lid: "S1"}})
        self.assertEqual(tuple(self.tr_row(lid)), ("本地低分", 10.0, None))
        winning = {"line_id": lid, "model_id": "m1", "engine": "e", "text": "云端胜",
                   "score": 99.0, "created_at": 1.0, "updated_at": 2.0}
        self.mem.apply_pull("tr", "m1", "S1", [winning], record=False)
        self.assertEqual(tuple(self.tr_row(lid)), ("云端胜", 99.0, "S1"))
        self.assertEqual(self.mem.sync_conflicts, {})
        self.assertIsNone(self.mem.local_rev("tr:m1"))

    def test_apply_pull_line_content_mismatch_rolls_back_whole_rev(self):
        lid = self.add_line("a")
        good = {"id": "b", "src_text": "B", "src_lang": "ja", "tgt_lang": "zh",
                "created_at": 1.0}
        bad = {"id": lid, "src_text": "不是原文", "src_lang": "ja", "tgt_lang": "zh",
               "created_at": 1.0}
        with self.assertRaises(ValueError):
            self.mem.apply_pull("line", None, "R1", [good, bad])
        self.assertEqual(self.mem.db.execute(
            "SELECT COUNT(*) FROM line").fetchone()[0], 1)
        self.assertIsNone(self.mem.db.execute(
            "SELECT 1 FROM rev WHERE rev='R1'").fetchone())

    def test_apply_pull_line_accepts_different_created_at_metadata(self):
        lid = self.add_line("a", created=1.0)
        incoming = {"id": lid, "src_text": "原文", "src_lang": "ja", "tgt_lang": "zh",
                    "created_at": 2.0}
        self.mem.apply_pull("line", None, "R1", [incoming])
        row = self.mem.db.execute(
            "SELECT src_text, src_lang, tgt_lang, created_at, rev FROM line WHERE id=?",
            (lid,)).fetchone()
        self.assertEqual(tuple(row), ("原文", "ja", "zh", 2.0, "R1"))
        self.assertEqual(self.mem.local_rev("line"), "R1")
        self.assertEqual(self.mem.pending_lines(), [])

    def test_tr_identity_is_line_and_model(self):
        self.mem.save_many([("原文", "ja", "zh",
                             {"e1": {"text": "译一", "score": 80, "model_id": "m1"}},
                             None)])
        self.mem.save_many([("原文", "ja", "zh",
                             {"e2": {"text": "译二", "score": 90, "model_id": "m2"}},
                             None)])
        lid = self.mem.db.execute("SELECT id FROM line").fetchone()[0]
        self.assertEqual(self.mem.db.execute(
            "SELECT COUNT(*) FROM tr WHERE line_id=?", (lid,)).fetchone()[0], 2)
        self.assertEqual(self.mem.db.execute(
            "SELECT COUNT(*) FROM tr WHERE line_id=? AND model_id='m1'", (lid,)
        ).fetchone()[0], 1)

    def test_model_pull_uses_id_and_rejects_inconsistent_name_mapping(self):
        row = {"name": "hy_mt", "id": "01M9YH80Y094196CV5SQWZK1J0", "label": "Hy-MT3",
               "role": "translate,clean", "updated_at": 9.0}
        self.mem.apply_pull("model", None, "MR1", [row])
        self.assertEqual(tuple(self.mem.db.execute(
            "SELECT id, name, label, role, updated_at, rev FROM model").fetchone()),
            ("01M9YH80Y094196CV5SQWZK1J0", "hy_mt", "Hy-MT3", "translate,clean", 9.0, "MR1"))

        row.update(label="Hy-MT3 new", updated_at=10.0)
        self.mem.apply_pull("model", None, "MR2", [row])
        self.assertEqual(tuple(self.mem.db.execute(
            "SELECT label, rev FROM model WHERE id='01M9YH80Y094196CV5SQWZK1J0'").fetchone()),
            ("Hy-MT3 new", "MR2"))

        bad = {"name": "hy_mt", "id": "different-id", "label": "bad",
               "role": "translate", "updated_at": 11.0}
        with self.assertRaises(ValueError):
            self.mem.apply_pull("model", None, "MR3", [bad])
        self.assertEqual(tuple(self.mem.db.execute(
            "SELECT id, rev FROM model WHERE name='hy_mt'").fetchone()),
            ("01M9YH80Y094196CV5SQWZK1J0", "MR2"))
        self.assertIsNone(self.mem.db.execute(
            "SELECT 1 FROM rev WHERE rev='MR3'").fetchone())

    def test_score_update_uses_model_id_even_when_engine_name_is_shared(self):
        lid = self.add_line()
        self.add_tr(lid, model_id="m1", engine="shared", score=None)
        self.add_tr(lid, model_id="m2", engine="shared", score=None)
        missing = self.mem.missing_scores()
        self.assertEqual({(row["line_id"], row["model_id"]) for row in missing},
                         {(lid, "m1"), (lid, "m2")})
        self.assertEqual(self.mem.set_scores([(lid, "m1", 91.0)]), 1)
        self.assertEqual(self.mem.db.execute(
            "SELECT score FROM tr WHERE line_id=? AND model_id='m1'", (lid,)).fetchone()[0],
            91.0)
        self.assertIsNone(self.mem.db.execute(
            "SELECT score FROM tr WHERE line_id=? AND model_id='m2'", (lid,)).fetchone()[0])


class BestSyncPolicyTests(SyncLocalBase):
    """本地正常路径都能写 best；新拉取的远端修订直接覆盖，没新修订保留本地。"""

    def _best(self):
        return tuple(self.mem.db.execute(
            "SELECT engine, model_id, text, score, rev FROM best").fetchone())

    def test_transport_ready_does_not_gate_save_save_best_or_recompute_best(self):
        self.use_fake(FakeApi())
        self.assertTrue(sync_remote.startup(self.mem, []))
        self.assertTrue(self.mem.transport_ok)
        self.mem.save(
            "原文", "ja", "zh",
            {"hy_mt": {"model_id": "m1", "text": "候选译文", "score": 90.0}},
            {"engine": "hy_mt", "model_id": "m1", "text": "本地首选", "score": 93.0})
        self.assertEqual(self._best(), ("hy_mt", "m1", "本地首选", 93.0, None))
        # best 仍按原择优规则：低分不挤掉现有 best，高分可以覆盖。
        self.mem.save_best([("原文", "ja", "zh",
            {"engine": "qwen3", "model_id": "m2", "text": "更低分", "score": 10.0})])
        self.assertEqual(self._best(), ("hy_mt", "m1", "本地首选", 93.0, None))
        self.mem.save_best([("原文", "ja", "zh",
            {"engine": "qwen3", "model_id": "m2", "text": "本地更高", "score": 97.0})])
        self.assertEqual(self._best(), ("qwen3", "m2", "本地更高", 97.0, None))
        self.mem.save(
            "原文", "ja", "zh",
            {"qwen3": {"model_id": "m2", "text": "重算首选", "score": 99.0}}, None)
        lid = self.mem.lookup([("原文", "ja", "zh")])[0]["line_id"]
        self.assertEqual(best.recompute(self.mem, [lid]), 1)
        self.assertEqual(self._best(), ("qwen3", "m2", "重算首选", 99.0, None))

    def test_new_remote_best_revision_overrides_local_and_no_new_revision_keeps_it(self):
        fake = FakeApi()
        self.use_fake(fake)
        self.mem.save_best([("原文", "ja", "zh",
            {"engine": "hy_mt", "model_id": "m1", "text": "本地首选", "score": 99.0})])
        lid = self.mem.lookup([("原文", "ja", "zh")])[0]["line_id"]
        rows = {
            "B1": {"line_id": lid, "engine": "hy_mt", "model_id": "m1",
                   "text": "远端第一版", "score": 60.0,
                   "created_at": 1.0, "updated_at": 2.0},
            "B2": {"line_id": lid, "engine": "qwen3", "model_id": "m2",
                   "text": "远端更新", "score": 20.0,
                   "created_at": 3.0, "updated_at": 4.0},
        }
        pending = {"b2": False}

        def stat_handler(table, model_id, local):
            if table != "best":
                return None
            if local is None:
                return "B1"
            if local == "B1" and pending["b2"]:
                return "B2"
            return None

        fake.stat_handler = stat_handler
        fake.pull_handler = lambda table, model_id, rev, cursor: {
            "rows": [rows[rev]] if table == "best" else [],
            "cursor": None, "nextRev": None}

        self.assertTrue(sync_remote.startup(self.mem, []))
        self.assertEqual(self._best(), ("hy_mt", "m1", "远端第一版", 60.0, "B1"))
        # 同步可用时本地仍能改 best，且不会改掉已确认的远端游标。
        self.mem.save_best([("原文", "ja", "zh",
            {"engine": "hy_mt", "model_id": "m1", "text": "本地改", "score": 90.0})])
        self.assertEqual(self._best(), ("hy_mt", "m1", "本地改", 90.0, None))
        self.assertEqual(self.mem.local_rev("best"), "B1")
        # 远端没有新 best 修订：本地修改保留。
        self.assertTrue(sync_remote.startup(self.mem, []))
        self.assertEqual(self._best(), ("hy_mt", "m1", "本地改", 90.0, None))
        # 拉到更新的远端 best 修订：即使分数更低也以它为准。
        pending["b2"] = True
        self.assertTrue(sync_remote.startup(self.mem, []))
        self.assertEqual(self._best(), ("qwen3", "m2", "远端更新", 20.0, "B2"))
        # 同步失败不抹掉之后的本地修改。
        self.mem.save_best([("原文", "ja", "zh",
            {"engine": "hy_mt", "model_id": "m1", "text": "失败时本地改", "score": 30.0})])
        fake.stat_handler = lambda table, model_id, local: (_ for _ in ()).throw(
            remote.RemoteError("offline"))
        self.assertFalse(sync_remote.startup(self.mem, []))
        self.assertEqual(self._best(), ("hy_mt", "m1", "失败时本地改", 30.0, None))
        self.assertFalse(self.mem.transport_ok)
        self.assertTrue(self.mem.push_failed)


class RemoteHttpTests(unittest.TestCase):
    class Response:
        def __init__(self, body: str):
            self.body = body.encode("utf-8")

        def read(self):
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def setUp(self):
        self.config = {"ZHSUB_SYNC_URL": "https://sync.invalid", "ZHSUB_SYNC_TOKEN": "x"}
        p = mock.patch.object(remote.env, "get",
                              side_effect=lambda key, default=None: self.config.get(key, default))
        p.start()
        self.addCleanup(p.stop)
        # 重试之间有退避等待，测试里不等
        s = mock.patch.object(remote.time, "sleep")
        s.start()
        self.addCleanup(s.stop)

    def test_request_carries_self_identifying_user_agent(self):
        # Cloudflare Bot Fight Mode 会把默认的 Python-urllib UA 拦成 403 error 1010
        with mock.patch.object(remote.urllib.request, "urlopen",
                               return_value=self.Response(
                                   '{"status":200,"message":"ok","data":{"nextRev":null}}')) as call:
            remote.stat("line")
        headers = {key.lower(): value for key, value in call.call_args.args[0].headers.items()}
        self.assertTrue(headers["user-agent"].startswith("zhsub/"))

    def test_5xx_is_retried_then_returns_payload(self):
        err = urllib.error.HTTPError("https://sync.invalid", 503, "busy", {}, io.BytesIO(b""))
        responses = [
            err,
            err,
            self.Response('{"status":200,"message":"ok","data":{"nextRev":"R1"}}'),
        ]
        with mock.patch.object(remote.urllib.request, "urlopen", side_effect=responses) as call:
            self.assertEqual(remote.stat("line"), "R1")
        self.assertEqual(call.call_count, 3)
        req = call.call_args.args[0]
        self.assertEqual(req.full_url, "https://sync.invalid/sync/stat")

    def test_5xx_body_is_reported_in_the_error(self):
        err = urllib.error.HTTPError("https://sync.invalid", 503, "busy", {},
                                     io.BytesIO(b"error code: 1102"))
        with mock.patch.object(remote.urllib.request, "urlopen", side_effect=err):
            with self.assertRaises(remote.RemoteError) as caught:
                remote.stat("line")
        self.assertIn("HTTP 503 error code: 1102", str(caught.exception))


    def test_4xx_is_not_retried(self):
        err = urllib.error.HTTPError("https://sync.invalid", 400, "bad", {}, io.BytesIO(b""))
        with mock.patch.object(remote.urllib.request, "urlopen", side_effect=err) as call:
            with self.assertRaises(remote.RemoteError):
                remote.pull("line", None, "R1")
        self.assertEqual(call.call_count, 1)

    def test_transport_retries_at_most_three_attempts(self):
        with mock.patch.object(remote.urllib.request, "urlopen",
                               side_effect=TimeoutError("no response")) as call:
            with self.assertRaises(remote.RemoteError):
                remote.push("line", None, [])
        self.assertEqual(call.call_count, 3)

    def test_truncated_response_is_retried_then_returns_payload(self):
        class TruncatedResponse:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                raise http.client.IncompleteRead(b'{"status":', 100)

        responses = [
            TruncatedResponse(),
            TruncatedResponse(),
            self.Response('{"status":200,"message":"ok","data":{"nextRev":"R1"}}'),
        ]
        with mock.patch.object(remote.urllib.request, "urlopen",
                               side_effect=responses) as call:
            self.assertEqual(remote.stat("line"), "R1")
        self.assertEqual(call.call_count, 3)

    def test_repeatedly_truncated_response_stops_after_three_attempts(self):
        body = self.Response("")
        body.read = mock.Mock(side_effect=http.client.IncompleteRead(b"{", 100))
        with mock.patch.object(remote.urllib.request, "urlopen",
                               return_value=body) as call:
            with self.assertRaises(remote.RemoteError) as caught:
                remote.stat("line")
        self.assertEqual(call.call_count, 3)
        self.assertIn("IncompleteRead", str(caught.exception))

    def test_invalid_response_shape_is_rejected(self):
        with mock.patch.object(remote.urllib.request, "urlopen",
                               return_value=self.Response(
                                   '{"status":200,"message":"ok","data":{"nextRev":5}}')):
            with self.assertRaises(remote.RemoteError):
                remote.stat("best")

    def test_push_accepts_only_valid_tr_rejection_receipts(self):
        for reason in ("invalid_score",):
            receipt = {"id": "a", "status": "rejected", "reason": reason, "rev": None}
            with self.subTest(reason=reason), \
                    mock.patch.object(remote, "_post", return_value={"rev": None, "results": [receipt]}):
                self.assertEqual(remote.push("tr", "m1", [{"line_id": "a"}])["results"], [receipt])
                with self.assertRaises(remote.RemoteError):
                    remote.push("line", None, [{"id": "a"}])
        receipt = {"id": "a", "status": "rejected", "reason": "invalid_score", "rev": None}
        for changes in ({"reason": "missing_score"}, {"reason": "unknown"},
                        {"rev": "R1"}, {"status": "unknown"}):
            with self.subTest(changes=changes), mock.patch.object(remote, "_post", return_value={
                    "rev": None, "results": [{**receipt, **changes}]}):
                with self.assertRaises(remote.RemoteError):
                    remote.push("tr", "m1", [{"line_id": "a"}])
        missing_rev = {k: v for k, v in receipt.items() if k != "rev"}
        with mock.patch.object(remote, "_post", return_value={"rev": None, "results": [missing_rev]}):
            with self.assertRaises(remote.RemoteError):
                remote.push("tr", "m1", [{"line_id": "a"}])

    def test_unwrapped_or_failed_response_envelope_is_rejected(self):
        for body in ('{"nextRev":"R1"}',
                     '{"status":500,"message":"internal_error","data":null}'):
            with self.subTest(body=body), \
                    mock.patch.object(remote.urllib.request, "urlopen",
                                      return_value=self.Response(body)) as call:
                with self.assertRaises(remote.RemoteError):
                    remote.stat("line")
                self.assertEqual(call.call_count, 3)



    # ---- D1 每日配额：客户端传输层一次识别、零重试 ----
    QUOTA_BODY = {
        "write": (b'{"status":429,"message":"D1 free tier daily row write limit reached; '
                  b'resets at 00:00 UTC (08:00 Beijing time)","code":"d1_daily_quota_exceeded",'
                  b'"data":null}'),
        "read": (b'{"status":429,"message":"D1 free tier daily row read limit reached; '
                 b'resets at 00:00 UTC (08:00 Beijing time)","code":"d1_daily_quota_exceeded",'
                 b'"data":null}'),
    }

    class SingleReadBody:
        """一次性响应流：第二次 read 直接让测试失败。"""

        def __init__(self, data: bytes):
            self.data = data
            self.reads = 0

        def read(self, *args, **kwargs):
            self.reads += 1
            if self.reads > 1:
                raise AssertionError("response body read more than once")
            return self.data

        def close(self):
            pass

    def _http_error(self, code: int, body: bytes, reason: str = "err"):
        return urllib.error.HTTPError("https://sync.invalid", code, reason, {}, self.SingleReadBody(body))

    def test_quota_contract_body_lengths_are_exact(self):
        self.assertEqual(len(self.QUOTA_BODY["write"]), 156)
        self.assertEqual(len(self.QUOTA_BODY["read"]), 155)

    def test_quota_exception_is_remote_error_with_fixed_text(self):
        self.assertTrue(issubclass(remote.QuotaExceededError, remote.RemoteError))
        for kind, text in (("write", "D1 每日免费配额已用尽（写入配额）"),
                           ("read", "D1 每日免费配额已用尽（读取配额）")):
            with self.subTest(kind=kind):
                err = remote.QuotaExceededError("/sync/push", kind)
                self.assertIsInstance(err, remote.RemoteError)
                self.assertEqual(err.quota, kind)
                self.assertEqual(err.path, "/sync/push")
                self.assertEqual(str(err), text)
                self.assertNotIn("None", str(err))
        for quota in (None, "", "both", "unknown"):
            with self.subTest(quota=quota):
                err = remote.QuotaExceededError("/sync/stat", quota)
                self.assertIsNone(err.quota)
                self.assertEqual(str(err), "D1 每日免费配额已用尽")
                self.assertNotIn("None", str(err))

    def test_quota_429_write_and_read_for_stat_pull_push_calls_once_and_never_sleeps(self):
        calls = (
            ("stat", lambda: remote.stat("line")),
            ("pull", lambda: remote.pull("line", None, "R1")),
            ("push", lambda: remote.push("line", None, [])),
        )
        # 即使分页被调大，配额识别仍只在 _post 里做一次判断，不影响尝试次数。
        with mock.patch.object(remote, "CHUNK", 1000), mock.patch.object(remote, "PUSH_CHUNK", 1000):
            for kind in ("write", "read"):
                for name, invoke in calls:
                    with self.subTest(kind=kind, call=name):
                        remote.time.sleep.reset_mock()
                        err = self._http_error(429, self.QUOTA_BODY[kind], "Too Many Requests")
                        with mock.patch.object(remote.urllib.request, "urlopen", side_effect=err) as call:
                            with self.assertRaises(remote.QuotaExceededError) as caught:
                                invoke()
                        self.assertEqual(call.call_count, 1)
                        self.assertEqual(err.fp.reads, 1)
                        remote.time.sleep.assert_not_called()
                        exc = caught.exception
                        self.assertIsInstance(exc, remote.RemoteError)
                        self.assertEqual(exc.quota, kind)
                        self.assertEqual(exc.path, "/sync/" + name)
                        expected = "D1 每日免费配额已用尽（写入配额）" if kind == "write" \
                            else "D1 每日免费配额已用尽（读取配额）"
                        self.assertEqual(str(exc), expected)
                        self.assertNotIn("HTTP 429", str(exc))
                        self.assertNotIn("daily row", str(exc))

    def test_quota_type_unknown_still_stops_with_generic_text(self):
        bodies = (
            b'{"status":429,"message":"D1 free tier quota reached","code":"d1_daily_quota_exceeded","data":null}',
            b'{"status":429,"code":"d1_daily_quota_exceeded","data":null}',
            b'{"status":429,"message":null,"code":"d1_daily_quota_exceeded","data":null}',
            b'{"status":429,"message":["daily row write limit"],"code":"d1_daily_quota_exceeded","data":null}',
        )
        for body in bodies:
            with self.subTest(body=body):
                remote.time.sleep.reset_mock()
                err = self._http_error(429, body)
                with mock.patch.object(remote.urllib.request, "urlopen", side_effect=err) as call:
                    with self.assertRaises(remote.QuotaExceededError) as caught:
                        remote.stat("line")
                self.assertEqual(call.call_count, 1)
                self.assertEqual(err.fp.reads, 1)
                remote.time.sleep.assert_not_called()
                self.assertIsNone(caught.exception.quota)
                self.assertEqual(str(caught.exception), "D1 每日免费配额已用尽")
                self.assertNotIn("None", str(caught.exception))

    def test_ordinary_429_or_non_matching_body_is_not_quota(self):
        bodies = (
            b'{"status":429,"message":"D1 free tier daily row write limit reached","data":null}',
            b'{"status":429,"message":"D1 free tier daily row write limit reached","code":"other_code","data":null}',
            b'{"status":429,"message":"D1 free tier daily row write limit reached","code":null,"data":null}',
            b'{"status":500,"message":"internal_error","data":null}',
            b'{"status":"429","message":"quota","code":"d1_daily_quota_exceeded","data":null}',
            b'{"status":true,"message":"quota","code":"d1_daily_quota_exceeded","data":null}',
            b'{"status":429,"message":"quota","code":"D1_DAILY_QUOTA_EXCEEDED","data":null}',
            b'[{"status":429,"code":"d1_daily_quota_exceeded"}]',
            b'"d1_daily_quota_exceeded"',
            b'<html><body>429 Too Many Requests</body></html>',
            b'{"status":429,"code":',
            b'',
        )
        for body in bodies:
            with self.subTest(body=body):
                remote.time.sleep.reset_mock()
                err = self._http_error(429, body)
                with mock.patch.object(remote.urllib.request, "urlopen", side_effect=err) as call:
                    with self.assertRaises(remote.RemoteError) as caught:
                        remote.stat("line")
                self.assertNotIsInstance(caught.exception, remote.QuotaExceededError)
                self.assertEqual(type(caught.exception), remote.RemoteError)
                self.assertEqual(call.call_count, 1)
                self.assertEqual(err.fp.reads, 1)
                remote.time.sleep.assert_not_called()
                text = str(caught.exception)
                self.assertIn("/sync/stat: HTTP 429", text)
                self.assertNotIn("配额", text)
                expected_hint = body.decode("utf-8", "replace").strip().replace("\n", " ")[:120]
                self.assertEqual(text, f"/sync/stat: HTTP 429 {expected_hint}" if expected_hint
                                 else "/sync/stat: HTTP 429")

    def test_http_500_with_quota_envelope_is_still_retried_three_times(self):
        errors = [self._http_error(500, self.QUOTA_BODY["write"], "Internal Server Error") for _ in range(3)]
        remote.time.sleep.reset_mock()
        with mock.patch.object(remote.urllib.request, "urlopen", side_effect=errors) as call:
            with self.assertRaises(remote.RemoteError) as caught:
                remote.stat("line")
        self.assertEqual(call.call_count, 3)
        self.assertEqual(remote.time.sleep.call_args_list, [mock.call(0.5), mock.call(1.5)])
        self.assertNotIsInstance(caught.exception, remote.QuotaExceededError)
        text = str(caught.exception)
        self.assertEqual(errors[0].fp.reads, 1)
        body_text = self.QUOTA_BODY["write"].decode("utf-8")
        self.assertEqual(text, f"/sync/stat: HTTP 500 {body_text[:120]}（已尝试 3 次）")
        self.assertIn('{"status":429', text)
        self.assertNotIn("D1 每日免费配额已用尽", text)

    def test_200_success_envelope_with_quota_like_fields_is_not_quota(self):
        body = self.Response(
            '{"status":200,"message":"ok","code":"d1_daily_quota_exceeded","data":{"nextRev":"R1"}}')
        with mock.patch.object(remote.urllib.request, "urlopen", return_value=body) as call:
            self.assertEqual(remote.stat("line"), "R1")
        self.assertEqual(call.call_count, 1)

    def test_body_hint_is_pure_over_already_read_bytes(self):
        self.assertEqual(remote._body_hint(b""), "")
        self.assertEqual(remote._body_hint(b"  \n\t "), "")
        self.assertEqual(remote._body_hint(b"  error code: 1102\nnext  "), " error code: 1102 next")
        self.assertEqual(remote._body_hint(b"a" * 150), " " + "a" * 120)
        self.assertEqual(remote._body_hint(("错" * 130).encode("utf-8")), " " + "错" * 120)
        self.assertEqual(remote._body_hint(b"ok\xff\xfe"), " ok\ufffd\ufffd")
        self.assertEqual(remote._body_hint(b"abcdef", limit=3), " abc")

    def test_5xx_hint_is_kept_across_attempts_even_if_later_body_is_empty(self):
        first = urllib.error.HTTPError("https://sync.invalid", 503, "busy", {},
                                       io.BytesIO(b"error code: 1102\nretry later"))
        second = urllib.error.HTTPError("https://sync.invalid", 503, "busy", {}, io.BytesIO(b""))
        third = urllib.error.HTTPError("https://sync.invalid", 503, "busy", {}, io.BytesIO(b""))
        with mock.patch.object(remote.urllib.request, "urlopen", side_effect=[first, second, third]) as call:
            with self.assertRaises(remote.RemoteError) as caught:
                remote.stat("line")
        self.assertEqual(call.call_count, 3)
        self.assertEqual(str(caught.exception), "/sync/stat: HTTP 503 error code: 1102 retry later（已尝试 3 次）")

    def test_quota_error_is_not_caught_as_generic_value_error(self):
        # QuotaExceededError 沿 RemoteError 传播；_post 的通用 ValueError/网络分支不得把它吞成重试。
        err = self._http_error(429, self.QUOTA_BODY["read"])
        with mock.patch.object(remote.urllib.request, "urlopen", side_effect=err) as call:
            with self.assertRaises(remote.QuotaExceededError) as caught:
                remote.pull("line", None, "R1")
        self.assertEqual(call.call_count, 1)
        self.assertEqual(caught.exception.quota, "read")
        self.assertEqual(str(caught.exception), "D1 每日免费配额已用尽（读取配额）")


class ChunkEnvTests(unittest.TestCase):
    """分页常量的默认值与环境变量覆盖/回退。"""

    KEYS = ("ZHSUB_SYNC_CHUNK", "ZHSUB_SYNC_PUSH_CHUNK")

    def setUp(self):
        self._saved = {key: os.environ.get(key) for key in self.KEYS}
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        importlib.reload(remote)

    def _load(self, **values):
        for key in self.KEYS:
            os.environ.pop(key, None)
        for key, value in values.items():
            os.environ[key] = value
        return importlib.reload(remote)

    def test_defaults_are_1000_for_pull_and_250_for_push(self):
        reloaded = self._load()
        self.assertEqual(reloaded.CHUNK, 1000)
        self.assertEqual(reloaded.PUSH_CHUNK, 250)
        self.assertEqual(reloaded.PUSH_GAP, 0.3)

    def test_env_overrides_take_effect_independently(self):
        reloaded = self._load(ZHSUB_SYNC_CHUNK="10")
        self.assertEqual((reloaded.CHUNK, reloaded.PUSH_CHUNK), (10, 250))
        reloaded = self._load(ZHSUB_SYNC_PUSH_CHUNK="7")
        self.assertEqual((reloaded.CHUNK, reloaded.PUSH_CHUNK), (1000, 7))
        reloaded = self._load(ZHSUB_SYNC_CHUNK="10", ZHSUB_SYNC_PUSH_CHUNK="7")
        self.assertEqual((reloaded.CHUNK, reloaded.PUSH_CHUNK), (10, 7))

    def test_invalid_env_values_fall_back_to_defaults(self):
        for value in ("", "   ", "abc", "2.5", "1e3", "0", "-5", "10 20"):
            with self.subTest(value=value):
                reloaded = self._load(ZHSUB_SYNC_CHUNK=value, ZHSUB_SYNC_PUSH_CHUNK=value)
                self.assertEqual((reloaded.CHUNK, reloaded.PUSH_CHUNK), (1000, 250))

    def test_env_int_handles_unset_blank_and_non_positive(self):
        os.environ.pop("ZHSUB_SYNC_CHUNK", None)
        self.assertEqual(remote._env_int("ZHSUB_SYNC_CHUNK", 1000), 1000)
        for value, expected in ((" 42 ", 42), ("", 1000), ("0", 1000), ("-1", 1000),
                                ("x", 1000)):
            with self.subTest(value=value):
                os.environ["ZHSUB_SYNC_CHUNK"] = value
                self.assertEqual(remote._env_int("ZHSUB_SYNC_CHUNK", 1000), expected)

class SyncFlowTests(SyncLocalBase):
    def setUp(self):
        super().setUp()
        self.fake = FakeApi()
        self.use_fake(self.fake)
        # 传输层的 enabled() 被整个 fake 替换，启动时的布尔判断也用 fake。

    def test_startup_order_is_fixed_and_model_ids_deduplicated(self):
        self.assertTrue(sync_remote.startup(self.mem, ["m1", "m2", "m1", ""]))
        self.assertEqual([(t, m) for t, m, _r in self.fake.stats],
                         [("model", None), ("line", None), ("best", None),
                          ("tr", "m1"), ("tr", "m2")])
        self.assertTrue(self.mem.transport_ok)

    def test_startup_pages_whole_rev_and_skips_known_push_rev(self):
        self.fake.stat_handler = lambda table, model, local: (
            "R1" if table == "line" and local is None else
            "R3" if table == "line" and local == "R2" else None)

        def pull_handler(table, model_id, rev, cursor):
            if table != "line":
                return {"rows": [], "cursor": None, "nextRev": None}
            if rev == "R1" and cursor is None:
                return {"rows": [{"id": "a", "src_text": "A", "src_lang": "ja",
                                  "tgt_lang": "zh", "created_at": 1.0}],
                        "cursor": "c1", "nextRev": None}
            if rev == "R1" and cursor == "c1":
                return {"rows": [{"id": "b", "src_text": "B", "src_lang": "ja",
                                  "tgt_lang": "zh", "created_at": 1.0}],
                        "cursor": None, "nextRev": "R2"}
            if rev == "R3":
                return {"rows": [{"id": "c", "src_text": "C", "src_lang": "ja",
                                  "tgt_lang": "zh", "created_at": 1.0}],
                        "cursor": None, "nextRev": None}
            raise AssertionError((rev, cursor))

        self.fake.pull_handler = pull_handler
        self.mem.record_push_rev("line", "R2")
        self.assertTrue(sync_remote.startup(self.mem, []))
        self.assertEqual([tuple(r) for r in self.mem.db.execute(
            "SELECT id FROM line ORDER BY id").fetchall()],
            [("a",), ("b",), ("c",)])
        self.assertEqual(self.mem.local_rev("line"), "R3")
        line_revs = self.mem.db.execute(
            "SELECT rev, origin FROM rev WHERE source='line' ORDER BY id").fetchall()
        self.assertEqual([tuple(r) for r in line_revs],
                         [("R2", "push"), ("R1", "pull"), ("R3", "pull")])
        self.assertEqual([(r, c) for _t, _m, r, c in self.fake.pulls],
                         [("R1", None), ("R1", "c1"), ("R3", None)])

    def test_failed_page_discards_whole_rev_and_stops_push(self):
        self.fake.stat_handler = lambda table, model, local: (
            "R1" if table == "line" else None)
        calls = []

        def pull_handler(table, model_id, rev, cursor):
            calls.append(cursor)
            if cursor is None:
                return {"rows": [{"id": "a", "src_text": "A", "src_lang": "ja",
                                  "tgt_lang": "zh", "created_at": 1.0}],
                        "cursor": "c1", "nextRev": None}
            raise remote.RemoteError("page failed")

        self.fake.pull_handler = pull_handler
        self.assertFalse(sync_remote.startup(self.mem, ["m1"]))
        self.assertEqual(calls, [None, "c1"])
        self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM line").fetchone()[0], 0)
        self.assertIsNone(self.mem.local_rev("line"))
        self.assertTrue(self.mem.push_failed)
        self.assertEqual(sync_remote.push_lines(self.mem), 0)
        self.assertEqual(self.fake.pushes, [])

    def test_push_lines_batches_and_writes_per_result_rev(self):
        with self.mem.db:
            self.mem.db.executemany(
                "INSERT INTO line(id, src_text, src_lang, tgt_lang, created_at)"
                " VALUES (?,?,?,?,?)",
                [(f"l{i:04d}", f"text {i}", "ja", "zh", 1.0) for i in range(1001)])
        self.assertTrue(sync_remote.startup(self.mem, []))

        def push_handler(table, model_id, rows):
            rev = "P1" if len(self.fake.pushes) == 1 else "P2"
            return {"rev": rev, "results": [
                {"id": row["id"], "status": "written", "rev": rev} for row in rows]}

        self.fake.push_handler = push_handler
        self.assertEqual(sync_remote.push_lines(self.mem), 1001)
        self.assertEqual([len(rows) for _t, _m, rows in self.fake.pushes], [1000, 1])
        self.assertEqual(self.mem.db.execute(
            "SELECT COUNT(*) FROM line WHERE rev IS NULL").fetchone()[0], 0)
        self.assertEqual([tuple(r) for r in self.mem.db.execute(
            "SELECT DISTINCT rev FROM rev WHERE source='line' AND origin='push'"
        ).fetchall()], [("P1",), ("P2",)])
        self.assertIsNone(self.mem.local_rev("line"))
        self.assertEqual(sync_remote.push_lines(self.mem), 0)

    def test_adjacent_pushes_are_separated_by_push_gap(self):
        for lid in ("a", "b", "c"):
            self.add_line(lid)
        self.assertTrue(sync_remote.startup(self.mem, []))
        self.fake.CHUNK = 1
        self.fake.PUSH_GAP = remote.PUSH_GAP
        self.fake.push_handler = lambda table, model_id, rows: {
            "rev": "P" + rows[0]["id"],
            "results": [{"id": row["id"], "status": "written", "rev": "P" + row["id"]}
                        for row in rows]}
        with mock.patch.object(sync_remote.time, "sleep") as sleep:
            self.assertEqual(sync_remote.push_lines(self.mem), 3)
        self.assertEqual(len(self.fake.pushes), 3)
        self.assertEqual([call.args for call in sleep.call_args_list],
                         [(remote.PUSH_GAP,), (remote.PUSH_GAP,)])

    def test_single_push_page_does_not_wait(self):
        self.add_line("a")
        self.assertTrue(sync_remote.startup(self.mem, []))
        self.fake.PUSH_GAP = remote.PUSH_GAP
        self.fake.push_handler = lambda table, model_id, rows: {
            "rev": "P1",
            "results": [{"id": row["id"], "status": "written", "rev": "P1"} for row in rows]}
        with mock.patch.object(sync_remote.time, "sleep") as sleep:
            self.assertEqual(sync_remote.push_lines(self.mem), 1)
        sleep.assert_not_called()



    def test_rejected_tr_stays_pending_while_valid_rows_and_batches_continue(self):
        for lid, score in (("a", None), ("b", 0.0), ("c", 90.0)):
            self.add_line(lid)
            self.add_tr(lid, score=score)
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.fake.CHUNK = 2
        rejects = RejectRun(self.mem, {})

        def push_handler(table, model_id, rows):
            results = [{"id": row["line_id"], "status": "rejected",
                        "reason": "invalid_score", "rev": None} if row["score"] is None else
                       {"id": row["line_id"], "status": "written", "rev": "P" + row["line_id"]}
                       for row in rows]
            return {"rev": next((r["rev"] for r in results if r["rev"]), None), "results": results}

        self.fake.push_handler = push_handler
        with mock.patch.object(sync_remote, "log") as log:
            self.assertEqual(sync_remote.push_trs(self.mem, "m1", rejects), 2)
        # 拒绝提示走模块级 Logger 的 info 级（不是 __call__ 旧回调）；逐字断言正文与只记一次。
        self.assertIn("invalid_score", str(log.info.call_args_list))
        self.assertEqual(log.info.call_count, 1)
        self.assertEqual(log.info.call_args.args,
                         ("tr:m1 行 a 被拒绝：invalid_score（拉 best 后补分，下轮再推）",))
        log.warn.assert_not_called()
        log.error.assert_not_called()
        self.assertEqual([len(rows) for _, _, rows in self.fake.pushes], [2, 1])
        self.assertEqual([r["line_id"] for r in self.mem.pending_trs("m1")], ["a"])
        self.assertEqual(tuple(self.tr_row("b")), ("本地译文", 0.0, "Pb"))
        self.assertTrue(self.mem.transport_ok)
        self.assertFalse(self.mem.push_failed)
        self.assertEqual(self.mem.sync_conflicts, {})
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", rejects), 0)
        self.assertEqual(len(self.fake.pushes), 2)
        self.assertIsNone(self.mem.local_rev("tr:m1"))
        self.assertEqual({r[0] for r in self.mem.db.execute("SELECT rev FROM rev WHERE origin='push'")},
                         {"Pb", "Pc"})
        self.assertEqual(self.mem.set_scores([("a", "m1", 80.0)]), 1)
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", rejects), 0)
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", rejects), 1)
        self.assertEqual(self.mem.pending_trs("m1"), [])

    def test_push_conflict_waits_for_next_pull_chain_to_find_current_row(self):
        lid = self.add_line()
        self.add_tr(lid, text="本地低分", score=10.0)
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.fake.push_handler = lambda table, model_id, rows: {
            "rev": None,
            "results": [{"id": lid, "status": "conflict", "rev": "S1"}]}
        self.assertEqual(sync_remote.push_trs(self.mem, "m1"), 0)
        self.assertEqual(self.mem.sync_conflicts, {"tr:m1": {lid: "S1"}})
        self.assertEqual(tuple(self.tr_row(lid)), ("本地低分", 10.0, None))

        winner = {"line_id": lid, "model_id": "m1", "engine": "e", "text": "云端胜",
                  "score": 90.0, "created_at": 1.0, "updated_at": 2.0}

        def pull_handler(table, model_id, rev, cursor):
            if rev == "S1":
                return {"rows": [], "cursor": None, "nextRev": "S2"}
            if rev == "S2":
                return {"rows": [winner], "cursor": None, "nextRev": "S3"}
            return {"rows": [], "cursor": None, "nextRev": None}

        self.fake.pull_handler = pull_handler
        self.assertEqual(sync_remote.repair_conflicts(self.mem), 1)
        self.assertEqual(tuple(self.tr_row(lid)), ("云端胜", 90.0, "S2"))
        self.assertEqual(self.mem.sync_conflicts, {})
        self.assertIsNone(self.mem.local_rev("tr:m1"))
        self.assertIsNone(self.mem.db.execute(
            "SELECT 1 FROM rev WHERE source='tr:m1'").fetchone())

    def test_finish_only_queries_best_after_a_real_tr_write(self):
        lid = self.add_line()
        self.add_tr(lid, text="译文", score=90.0)
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        since = time.time() - 1
        self.fake.stats.clear()
        self.assertEqual(sync_remote.finish(self.mem, since), 0)
        self.assertEqual(self.fake.stats, [])

        self.fake.push_handler = lambda table, model_id, rows: {
            "rev": "T1",
            "results": [{"id": row["line_id"], "status": "written", "rev": "T1"}
                        for row in rows]}
        self.assertEqual(sync_remote.push_trs(self.mem, "m1"), 1)
        self.fake.stats.clear()
        self.fake.stat_handler = lambda table, model, local: (
            "B1" if table == "best" and local is None else None)

        def pull_handler(table, model_id, rev, cursor):
            if table == "best" and rev == "B1":
                return {"rows": [{"line_id": lid, "engine": "e", "model_id": "m1",
                                  "text": "译文", "score": 90.0, "created_at": 1.0,
                                  "updated_at": 2.0}], "cursor": None,
                        "nextRev": None}
            raise AssertionError((table, rev))

        self.fake.pull_handler = pull_handler
        self.assertEqual(sync_remote.finish(self.mem, since), 1)
        self.assertEqual([(t, m) for t, m, _r in self.fake.stats], [("best", None)])
        self.assertEqual(self.mem.db.execute(
            "SELECT rev FROM best WHERE line_id=?", (lid,)).fetchone()[0], "B1")

        # 子进程场景：进程内 tr_written 不共享，但本轮 push 账本还有记录。
        reopened = tmmem.Memory(self.db_path)
        self.addCleanup(reopened.close)
        self.assertTrue(reopened.has_pushed_tr_since(since))

    def test_finish_skips_best_when_no_tr_was_written(self):
        lid = self.add_line()
        self.add_tr(lid, text="译文", score=90.0)
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        since = time.time() - 1
        self.fake.stats.clear()
        self.fake.push_handler = lambda table, model_id, rows: {
            "rev": "OLD", "results": [
                {"id": lid, "status": "unchanged", "rev": "OLD"}]}
        sync_remote.push_trs(self.mem, "m1")
        self.assertEqual(sync_remote.finish(self.mem, since), 0)
        self.assertEqual(self.fake.stats, [])


class CacheHitLocalOnlyTests(SyncLocalBase):
    def _assert_cache_hit_stays_local(self, engine: str) -> None:
        from types import SimpleNamespace

        from videosub.modelhub import catalog
        from videosub.pipelines import translate as pipeline

        model_id = catalog.model_id(engine)
        self.mem.save("こんにちは", "jpn_Jpan", "zho_Hans",
                      {engine: {"text": "你好", "score": 80.0, "model_id": model_id}}, None)
        self.assertEqual(len(self.mem.pending_trs(model_id)), 1)
        self.mem.transport_ok = True
        fake = FakeApi()
        self.use_fake(fake)
        with mock.patch.object(pipeline.tmmem, "open_memory", return_value=self.mem), \
             mock.patch.object(pipeline.adapters, "get",
                               return_value=SimpleNamespace(load=lambda cfg: None)):
            output, _stats = pipeline.translate(
                ["こんにちは"], {"cfg": {"translate": {"engines": [engine]}}},
                "jpn_Jpan", "zho_Hans", "ja", "zh")
        self.assertEqual(output, ["你好"])
        self.assertEqual(fake.stats, [])
        self.assertEqual(fake.pushes, [])
        self.assertEqual(len(self.mem.pending_trs(model_id)), 1)
        self.assertIsNone(self.mem.db.execute(
            "SELECT rev FROM tr WHERE line_id=(SELECT id FROM line) AND model_id=?",
            (model_id,)).fetchone()[0])

    def test_llm_cache_hit_stays_local_until_parent_pushes(self):
        self._assert_cache_hit_stays_local("hy_mt")

    def test_nllb_cache_hit_stays_local_until_parent_pushes(self):
        self._assert_cache_hit_stays_local("nllb")

    def test_stale_engine_label_does_not_steal_another_models_translation(self):
        """旧记录里的展示引擎名不作身份：它属于 model_id，不能挡住真模型重翻。"""
        self._assert_stale_label_translation(scoring_available=True)

    def test_scoring_failure_outputs_translation_without_saving_it(self):
        self._assert_stale_label_translation(scoring_available=False)

    def _assert_stale_label_translation(self, *, scoring_available):
        from types import SimpleNamespace

        from videosub.modelhub import catalog
        from videosub.pipelines import translate as pipeline

        old_model = catalog.model_id("gemma3_4b")
        new_model = catalog.model_id("translategemma")
        self.mem.save("こんにちは", "jpn_Jpan", "zho_Hans",
                      {"translategemma": {"text": "旧模型的译文", "score": 50.0,
                                           "model_id": old_model}}, None)
        lookup = self.mem.lookup([("こんにちは", "jpn_Jpan", "zho_Hans")])[0] or {}
        self.assertEqual(set(lookup["models"]), {old_model})

        # 假的模型加载层：覆盖评分成功与失败两条路径。
        class FakeAdapter:
            def __init__(self, name):
                self.name = name

            def load(self, cfg, **kw):
                if self.name == "cometkiwi":
                    return object() if scoring_available else None
                return SimpleNamespace(usable=True, path=kw.get("path"),
                                       last_sec_per_line=[0.1])

            def call(self, obj, texts, src_code, tgt_code, **kw):
                return ["真模型：" + t for t in texts]

            def score(self, pairs, cfg, batch):
                return [0.8] * len(pairs)

        model_file = self.db_path.parent / "translategemma.gguf"
        model_file.write_bytes(b"fake")
        cfg = {"translate": {"engines": ["translategemma"],
                             "models": {"translategemma": str(model_file)}}}
        with mock.patch.object(pipeline.tmmem, "open_memory", return_value=self.mem), \
             mock.patch.object(pipeline.adapters, "get",
                               side_effect=lambda name: FakeAdapter(name)):
            output, _stats = pipeline.translate(
                ["こんにちは"], {"cfg": cfg},
                "jpn_Jpan", "zho_Hans", "ja", "zh")
        self.assertEqual(output, ["真模型：こんにちは"])
        rows = dict(self.mem.db.execute(
            "SELECT model_id, text FROM tr WHERE line_id=?",
            (self.mem.lookup([("こんにちは", "jpn_Jpan", "zho_Hans")])[0]["line_id"],)).fetchall())
        self.assertEqual(rows[old_model], "旧模型的译文")
        if scoring_available:
            self.assertEqual(rows[new_model], "真模型：こんにちは")
        else:
            self.assertNotIn(new_model, rows)
            self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM best").fetchone()[0], 0)
            self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM tr_sec").fetchone()[0], 0)


class NoMemoryMainTests(unittest.TestCase):
    def _run_until_hf(self, *, no_memory: bool):
        from types import SimpleNamespace

        from videosub.pipelines import main
        from videosub.services import memory as memory_service
        from videosub.services import models_db

        class StopAtHf(Exception):
            pass

        opts = SimpleNamespace(
            memory_report=False, fix_scores=False, clean_work=False, print_models=False,
            files=["unused.mp4"], both=False, video_only=False, srt_only=False,
            engines="", fast=False, polish=None, no_memory=no_memory,
            recursive=False,
        )
        with mock.patch.object(main.db_file, "prepare"), \
             mock.patch.object(main.modelhub, "require_roles"), \
             mock.patch.object(main.pipelines, "plan_for",
                               return_value=(None, ["hy_mt"], None)), \
             mock.patch.object(main.modelhub, "apply"), \
             mock.patch.object(main, "translate_model", return_value="/models/fake.gguf"), \
             mock.patch.object(models_db, "sync"), \
             mock.patch.object(main, "find_tool", return_value="ffmpeg"), \
             mock.patch.object(main, "find_ffprobe", return_value="ffprobe"), \
             mock.patch.object(main, "_optional_model", return_value=None), \
             mock.patch.object(main, "prepare_hf_env", side_effect=StopAtHf), \
             mock.patch.object(memory_service, "open_memory", return_value=None) as open_memory, \
             mock.patch.object(sync_remote, "startup") as startup, \
             mock.patch.object(sync_remote, "attach") as attach, \
             mock.patch("sys.stdout", new=io.StringIO()):
            with self.assertRaises(StopAtHf):
                main.run(opts)
        return open_memory, startup, attach

    def test_no_memory_skips_opening_memory_and_remote_startup(self):
        open_memory, startup, attach = self._run_until_hf(no_memory=True)
        open_memory.assert_not_called()
        startup.assert_not_called()
        attach.assert_not_called()

    def test_default_still_opens_memory(self):
        open_memory, startup, attach = self._run_until_hf(no_memory=False)
        open_memory.assert_called_once()
        startup.assert_not_called()
        attach.assert_not_called()

    def _opts(self, **changes):
        from types import SimpleNamespace

        opts = SimpleNamespace(
            memory_report=False, fix_scores=False, clean_work=False, print_models=False,
            files=["unused.mp4"], both=False, video_only=False, srt_only=False,
            engines="", fast=False, polish=None, polish_pct=10.0, no_memory=True,
            recursive=False)
        for key, value in changes.items():
            setattr(opts, key, value)
        return opts

    def test_explicit_disabled_models_report_reason_before_path_resolution(self):
        from videosub.pipelines import main
        from videosub.services import models_db

        name = "hy_mt"
        for option in ("engines", "polish"):
            for spelling in (name, "HY_MT", main.catalog.slug(name)):
                for note in ("测试停用原因", ""):
                    with self.subTest(option=option, spelling=spelling, note=note):
                        meta = {**main.catalog.meta(name), "status": "disabled", "note": note}
                        label = main.engine_label(name)
                        opts = self._opts(**{option: spelling})
                        with Streams() as streams:
                            with (mock.patch.dict(main.catalog.MODELS, {name: meta}),
                                  mock.patch.object(main.db_file, "prepare"),
                                  mock.patch.object(main.modelhub, "require_roles"),
                                  mock.patch.object(models_db, "sync"),
                                  mock.patch.object(main.pipelines, "plan_for",
                                                    return_value=(None, ["translategemma"], None)),
                                  mock.patch.object(main.modelhub, "apply") as apply,
                                  mock.patch.object(main, "find_tool") as find_tool):
                                self.assertEqual(main.run(opts), 1)
                        out, err = streams.stdout, streams.stderr
                        # 停用属于前置条件失败：错误行只在 stderr，stdout 不应有这段文字。
                        self.assertEqual(streams.out, [])
                        self.assertEqual(streams.err, [(
                            "错误",
                            f"--{option} 指定的模型已停用：{label}（{name}）；"
                            f"原因：{note or '未提供停用原因'}")])
                        self.assertIn(f"--{option} 指定的模型已停用", err)
                        self.assertIn(label, err)
                        self.assertIn(name, err)
                        self.assertIn(note or "未提供停用原因", err)
                        self.assertNotIn("指定的模型已停用", out)
                        self.assertNotIn("文件不存在", out + err)
                        self.assertNotIn("不认识的引擎", out + err)
                        apply.assert_not_called()
                        find_tool.assert_not_called()

    def test_unknown_explicit_models_remain_distinct_from_disabled_models(self):
        from videosub.pipelines import main
        from videosub.services import models_db

        for option in ("engines", "polish"):
            with self.subTest(option=option):
                with Streams() as streams:
                    with (mock.patch.object(main.db_file, "prepare"),
                          mock.patch.object(main.modelhub, "require_roles"),
                          mock.patch.object(models_db, "sync"),
                          mock.patch.object(main.pipelines, "plan_for",
                                            return_value=(None, ["hy_mt"], None)),
                          mock.patch.object(main.modelhub, "apply") as apply):
                        self.assertEqual(main.run(self._opts(**{option: "unknown-model"})), 1)
                self.assertEqual(streams.out, [])
                self.assertEqual(streams.err, [("错误", "不认识的引擎: unknown-model")])
                self.assertIn("不认识的引擎: unknown-model", streams.stderr)
                self.assertNotIn("不认识的引擎", streams.stdout)
                self.assertNotIn("已停用", streams.stdout + streams.stderr)
                apply.assert_not_called()

    def test_explicit_engine_without_file_fails_before_loading(self):
        from videosub.pipelines import main
        from videosub.services import models_db

        opts = self._opts(engines="translategemma")
        label = main.engine_label("translategemma")
        with Streams() as streams:
            with mock.patch.object(main.db_file, "prepare"), \
                 mock.patch.object(main.modelhub, "require_roles"), \
                 mock.patch.object(main.pipelines, "plan_for",
                                   return_value=(None, ["translategemma"], None)), \
                 mock.patch.object(main.modelhub, "apply"), \
                 mock.patch.object(main, "translate_model", return_value=None), \
                 mock.patch.object(models_db, "sync"), \
                 mock.patch.object(main, "find_tool") as find_tool:
                rc = main.run(opts)
        self.assertEqual(rc, 1)
        # 选引擎的 info 行仍进 stdout；缺文件是错误，进 stderr。
        self.assertEqual(streams.out, [("启动", f"翻译引擎: {label}")])
        self.assertEqual(streams.err, [(
            "错误",
            f"--engines 指定的模型文件不存在：{label}（translategemma-4b-it-Q4_K_M.gguf）")])
        self.assertIn("--engines", streams.stderr)
        self.assertIn("translategemma-4b-it-Q4_K_M.gguf", streams.stderr)
        self.assertNotIn("--engines", streams.stdout)
        find_tool.assert_not_called()

    def test_explicit_polish_without_file_fails_and_is_passed_to_apply(self):
        from videosub.pipelines import main
        from videosub.services import models_db

        opts = self._opts(polish="translategemma")
        label = main.engine_label("translategemma")

        def which_model(cfg, name):
            return "/models/hy_mt.gguf" if name == "hy_mt" else None

        with Streams() as streams:
            with mock.patch.object(main.db_file, "prepare"), \
                 mock.patch.object(main.modelhub, "require_roles"), \
                 mock.patch.object(main.pipelines, "plan_for",
                                   return_value=(None, ["hy_mt"], None)), \
                 mock.patch.object(main.modelhub, "apply") as apply, \
                 mock.patch.object(main, "translate_model", side_effect=which_model), \
                 mock.patch.object(models_db, "sync"), \
                 mock.patch.object(main, "find_tool") as find_tool:
                rc = main.run(opts)
        self.assertEqual(rc, 1)
        self.assertEqual(streams.out, [])
        self.assertEqual(streams.err, [(
            "错误",
            f"--polish 指定的模型文件不存在：{label}（translategemma-4b-it-Q4_K_M.gguf）")])
        self.assertIn("--polish", streams.stderr)
        self.assertIn("translategemma-4b-it-Q4_K_M.gguf", streams.stderr)
        self.assertNotIn("--polish", streams.stdout)
        self.assertEqual(apply.call_args.kwargs.get("extra_engines"), ["translategemma"])
        find_tool.assert_not_called()

    def test_default_plan_drops_missing_models_without_failing(self):
        from videosub.pipelines import main
        from videosub.services import models_db

        class StopAtHf(Exception):
            pass

        opts = self._opts()
        dropped_label = main.engine_label("translategemma")

        def which_model(cfg, name):
            return "/models/hy_mt.gguf" if name == "hy_mt" else None

        with Streams() as streams:
            with mock.patch.object(main.db_file, "prepare"), \
                 mock.patch.object(main.modelhub, "require_roles"), \
                 mock.patch.object(main.pipelines, "plan_for",
                                   return_value=(None, ["hy_mt", "translategemma"], None)), \
                 mock.patch.object(main.modelhub, "apply") as apply, \
                 mock.patch.object(main, "translate_model", side_effect=which_model), \
                 mock.patch.object(models_db, "sync") as sync, \
                 mock.patch.object(main, "find_tool", return_value="ffmpeg"), \
                 mock.patch.object(main, "find_ffprobe", return_value="ffprobe"), \
                 mock.patch.object(main, "_optional_model", return_value=None), \
                 mock.patch.object(main, "prepare_hf_env", side_effect=StopAtHf) as hf:
                with self.assertRaises(StopAtHf):
                    main.run(opts)
        cfg = hf.call_args.args[0]
        self.assertEqual(cfg["translate"]["engines"], ["hy_mt"])
        # 默认计划里缺文件的引擎只警告、不失败：警告进 stderr，stdout 无跳过/错误文案。
        self.assertEqual(streams.out, [])
        self.assertEqual(streams.err, [(
            "警告", f"模型文件不存在，跳过：{dropped_label}")])
        self.assertIn("文件不存在，跳过", streams.stderr)
        self.assertNotIn("文件不存在，跳过", streams.stdout)
        self.assertNotIn("--engines", streams.stdout + streams.stderr)
        apply.assert_called_once()
        sync.assert_called_once()


class SyncCliModelSelectionTests(unittest.TestCase):
    @staticmethod
    def _parser():
        from cli._args import parser_for

        path = Path(__file__).resolve().parents[2] / "cli" / "sync.py"
        return parser_for(str(path))

    def test_model_and_all_models_cannot_be_combined(self):
        for argv in (["--model", "hy_mt", "--all-models"],
                     ["--all-models", "--model", "hy_mt"]):
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(SystemExit) as caught:
                    self._parser().parse_args(argv)
            self.assertEqual(caught.exception.code, 2)
            self.assertIn("--model", err.getvalue())
            self.assertIn("--all-models", err.getvalue())

    def test_single_model_repeated_models_all_models_and_default_still_parse(self):
        selected = self._parser().parse_args(["--model", "hy_mt", "--model", "qwen3"])
        self.assertEqual(selected.models, ["hy_mt", "qwen3"])
        self.assertFalse(selected.all_models)
        whole = self._parser().parse_args(["--all-models"])
        self.assertTrue(whole.all_models)
        self.assertEqual(whole.models, [])
        default = self._parser().parse_args([])
        self.assertFalse(default.all_models)
        self.assertEqual(default.models, [])

    def test_conflicting_flags_exit_before_network_or_database_access(self):
        from cli import sync as cli_sync
        from videosub.services import memory, remote

        argv = ["sync.py", "--model", "hy_mt", "--all-models"]
        with mock.patch.object(sys, "argv", argv), \
             mock.patch.object(remote, "enabled") as enabled, \
             mock.patch.object(memory, "open_memory") as open_memory, \
             redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            cli_sync.main()
        self.assertEqual(caught.exception.code, 2)
        enabled.assert_not_called()
        open_memory.assert_not_called()


class QuotaRuntimeTests(SyncLocalBase):
    def setUp(self):
        super().setUp()
        self.fake = FakeApi()
        self.use_fake(self.fake)

    def _quota(self, path="/sync/push", quota="write"):
        return self.fake.QuotaExceededError(path, quota)

    def test_startup_quota_in_stat_or_pull_stops_and_notifies_once(self):
        for path, quota, label in (
                ("/sync/stat", "read", "读取"),
                ("/sync/stat", "write", "写入"),
                ("/sync/pull", "read", "读取"),
                ("/sync/pull", "write", "写入")):
            with self.subTest(path=path, quota=quota):
                self.fake.stats.clear()
                self.fake.pulls.clear()
                self.fake.pushes.clear()
                self.mem.transport_ok = True
                self.mem.quota_exceeded = False
                self.mem.quota_notice_shown = False
                error = self.fake.QuotaExceededError(path, quota)
                if path == "/sync/stat":
                    def stat_handler(_table, _model_id, _local, _error=error):
                        raise _error
                    self.fake.stat_handler = stat_handler
                    self.fake.pull_handler = lambda *_a: {
                        "rows": [], "cursor": None, "nextRev": None}
                else:
                    self.fake.stat_handler = lambda table, *_a: (
                        "R1" if table == "model" else None)

                    def pull_handler(_table, _model_id, _rev, _cursor=None, _error=error):
                        raise _error
                    self.fake.pull_handler = pull_handler
                with Streams() as streams:
                    ok = sync_remote.startup(self.mem, ["m1"])
                    again = sync_remote.push_trs(self.mem, "m1")
                self.assertFalse(ok)
                self.assertEqual(again, 0)
                self.assertEqual(
                    (self.mem.transport_ok, self.mem.push_failed, self.mem.quota_exceeded),
                    (False, True, True))
                self.assertTrue(self.mem.quota_notice_shown)
                # 配额整轮停手是警告：短提示一行 + 完整提示三行，全在 stderr，stdout 为空。
                self.assertEqual(streams.stdout, "")
                self.assertEqual(streams.err[0],
                                 ("警告", f"启动同步：D1 每日免费配额已用尽（{label}配额）；本轮不再推送"))
                self.assertEqual(len(streams.err), 4)
                _assert_stderr_notice(self, streams.stderr, 1)
                self.assertNotIn("[同步]", streams.stderr)
                self.assertNotIn("None", streams.stderr)
                self.assertNotIn("本地翻译继续", streams.stderr)
                self.assertEqual(self.fake.pushes, [])
                if path == "/sync/stat":
                    self.assertEqual(self.fake.pulls, [])
                    self.assertEqual(len(self.fake.stats), 1)
                else:
                    self.assertEqual(self.fake.pulls, [("model", None, "R1", None)])
                    self.assertEqual(self.fake.stats, [("model", None, None)])

    def test_push_lines_quota_stops_all_later_remote_work_even_across_midnight(self):
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.add_line("a")
        self.fake.push_handler = lambda *_a: (_ for _ in ()).throw(
            self._quota("/sync/push", "write"))
        with Streams() as streams:
            self.assertEqual(sync_remote.push_lines(self.mem), 0)
        self.assertEqual(
            (self.mem.transport_ok, self.mem.push_failed, self.mem.quota_exceeded),
            (False, True, True))
        # 第一段：stdout 不再有旧 [同步] 行；警告短提示 + 完整三行各一次在 stderr。
        self.assertEqual(streams.stdout, "")
        self.assertEqual(streams.err, [
            ("警告", "推送 line：D1 每日免费配额已用尽（写入配额）；本轮不再推送"),
            *[("警告", line) for line in sync_remote.quota_notice().splitlines()],
        ])
        _assert_stderr_notice(self, streams.stderr, 1)
        self.assertEqual(streams.stderr.count("[警告]"), 4)
        self.assertEqual(streams.stderr.count("[同步]"), 0)
        self.assertEqual([row["id"] for row in self.mem.pending_lines()], ["a"])
        self.assertEqual(len(self.fake.pushes), 1)
        self.add_tr("a", model_id="m1")
        self.mem.sync_conflicts = {"tr:m1": {"a": "S1"}}
        self.mem.tr_written = True
        before = (len(self.fake.stats), len(self.fake.pulls), len(self.fake.pushes))
        real_time = time.time()
        # 第二段（跨午夜）：双流独立捕获，整段不再新增任何配额提示/日志。
        with Streams() as streams_later, mock.patch.object(
                sync_remote.time, "time", return_value=real_time + 3 * 86400):
            self.assertEqual(sync_remote.push_trs(self.mem, "m1"), 0)
            self.assertEqual(sync_remote.push_trs(self.mem, "m2"), 0)
            self.assertEqual(sync_remote.repair_conflicts(self.mem), 0)
            self.assertEqual(sync_remote.finish(self.mem, real_time), 0)
        self.assertEqual(streams_later.stdout, "")
        self.assertEqual(streams_later.stderr, "")
        _assert_stderr_notice(self, streams_later.stderr, 0)
        self.assertEqual(
            (len(self.fake.stats), len(self.fake.pulls), len(self.fake.pushes)), before)
        self.assertTrue(self.mem.quota_exceeded)
        self.assertTrue(self.mem.quota_notice_shown)
        self.assertEqual(len(self.mem.pending_trs("m1")), 1)

    def test_push_trs_quota_keeps_pending_rows_and_uses_stage_label(self):
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.add_line("a")
        self.add_tr("a", model_id="m1")
        self.fake.push_handler = lambda *_a: (_ for _ in ()).throw(
            self._quota("/sync/push", "write"))
        with Streams() as streams:
            self.assertEqual(sync_remote.push_trs(self.mem, "m1"), 0)
        self.assertEqual(
            (self.mem.transport_ok, self.mem.push_failed, self.mem.quota_exceeded),
            (False, True, True))
        self.assertEqual(streams.stdout, "")
        self.assertEqual(streams.err, [
            ("警告", "推送 tr:m1：D1 每日免费配额已用尽（写入配额）；本轮不再推送"),
            *[("警告", line) for line in sync_remote.quota_notice().splitlines()],
        ])
        _assert_stderr_notice(self, streams.stderr, 1)
        self.assertEqual(streams.stderr.count("[警告]"), 4)
        self.assertNotIn("[同步]", streams.stderr)
        self.assertNotIn("None", streams.stderr)
        self.assertEqual(len(self.fake.pushes), 1)
        self.assertEqual(self.fake.pushes[0][0], "tr")
        self.assertEqual([row["line_id"] for row in self.mem.pending_trs("m1")], ["a"])
        self.assertEqual(tuple(self.tr_row("a")), ("本地译文", 90.0, None))
        with Streams() as streams_later:
            self.assertEqual(sync_remote.push_trs(self.mem, "m2"), 0)
            self.assertEqual(sync_remote.repair_conflicts(self.mem), 0)
            self.assertEqual(sync_remote.finish(self.mem, time.time()), 0)
        self.assertEqual((streams_later.stdout, streams_later.stderr), ("", ""))
        _assert_stderr_notice(self, streams_later.stderr, 0)
        self.assertEqual(len(self.fake.pushes), 1)
        self.assertEqual(len(self.fake.pulls), 0)

    def test_unknown_quota_type_uses_generic_message_without_none(self):
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.add_line("a")
        self.add_tr("a", model_id="m1")
        error = self.fake.QuotaExceededError("/sync/push", "other")
        self.assertEqual(str(error), "D1 每日免费配额已用尽")
        self.assertNotIn("None", str(error))
        self.fake.push_handler = lambda *_a: (_ for _ in ()).throw(error)
        with Streams() as streams:
            self.assertEqual(sync_remote.push_trs(self.mem, "m1"), 0)
        text = streams.stderr
        self.assertEqual(streams.stdout, "")
        self.assertEqual(text.splitlines()[0].split(" [警告] ", 1)[1],
                         "推送 tr:m1：D1 每日免费配额已用尽；本轮不再推送")
        self.assertEqual(len(streams.err), 4)
        _assert_stderr_notice(self, streams.stderr, 1)
        self.assertNotIn("None", text)
        self.assertTrue(self.mem.push_failed)
        self.assertTrue(self.mem.quota_exceeded)
        self.assertEqual(len(self.mem.pending_trs("m1")), 1)

    def test_repair_conflicts_quota_stops_finish_and_keeps_pending(self):
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.mem.sync_conflicts = {"tr:m1": {"a": "S1"}}
        self.fake.pull_handler = lambda *_a: (_ for _ in ()).throw(
            self._quota("/sync/pull", "read"))
        with Streams() as streams:
            self.assertEqual(sync_remote.repair_conflicts(self.mem), 0)
        self.assertEqual(
            (self.mem.transport_ok, self.mem.push_failed, self.mem.quota_exceeded),
            (False, True, True))
        self.assertEqual(streams.stdout, "")
        self.assertEqual(streams.err, [
            ("警告", "合并冲突：D1 每日免费配额已用尽（读取配额）；本轮不再推送"),
            *[("警告", line) for line in sync_remote.quota_notice().splitlines()],
        ])
        _assert_stderr_notice(self, streams.stderr, 1)
        self.assertNotIn("[同步]", streams.stderr)
        self.assertEqual(self.fake.pulls, [("tr", "m1", "S1", None)])
        self.assertEqual(self.mem.sync_conflicts, {"tr:m1": {"a": "S1"}})
        before = (len(self.fake.stats), len(self.fake.pulls), len(self.fake.pushes))
        with Streams() as streams_later:
            self.assertEqual(sync_remote.finish(self.mem, time.time()), 0)
            self.assertEqual(sync_remote.repair_conflicts(self.mem), 0)
        self.assertEqual((streams_later.stdout, streams_later.stderr), ("", ""))
        self.assertEqual(
            (len(self.fake.stats), len(self.fake.pulls), len(self.fake.pushes)), before)

    def test_finish_quota_in_best_stat_uses_stage_label(self):
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.mem.tr_written = True
        self.fake.stat_handler = lambda *_a: (_ for _ in ()).throw(
            self._quota("/sync/stat", "read"))
        with Streams() as streams:
            self.assertEqual(sync_remote.finish(self.mem, time.time()), 0)
        self.assertEqual(
            (self.mem.transport_ok, self.mem.push_failed, self.mem.quota_exceeded),
            (False, True, True))
        self.assertEqual(streams.stdout, "")
        self.assertEqual(streams.err, [
            ("警告", "收尾同步：D1 每日免费配额已用尽（读取配额）；本轮不再推送"),
            *[("警告", line) for line in sync_remote.quota_notice().splitlines()],
        ])
        _assert_stderr_notice(self, streams.stderr, 1)
        self.assertNotIn("[同步]", streams.stderr)
        self.assertEqual(len(self.fake.stats), 5)
        self.assertEqual(self.fake.pulls, [])
        self.assertEqual(self.fake.pushes, [])

    def test_quota_notice_content_and_once_reset(self):
        notice = sync_remote.quota_notice()
        for phrase in (
                "D1 每日免费配额已用尽", "本轮同步已停止", "已有本地翻译不受影响",
                "未同步的数据保留在本机", "已成功写回、且本轮未再被本地改动的行不重传",
                "之后本地新版本会按既有规则再次同步", "UTC 00:00", "北京时间 08:00",
                "运行 python cli/sync.py 续传", "默认同步本机已安装的翻译引擎",
                "--fast", "--engines", "--model", "--all-models", "--db", "ZHSUB_HOME",
                "若原次通过 --db 指定数据库", "在相同的 ZHSUB_HOME 下运行",
                "仅重跑主程序在视频全部已完成或被跳过", "--skip-done",
                "不会补推待推译文", "不会自动等待或重试"):
            self.assertIn(phrase, notice)
        for bad in ("主程序可重新运行", "所有已写回行永远不重传", "本地翻译继续", "None"):
            self.assertNotIn(bad, notice)
        self.mem.quota_exceeded = False
        self.mem.quota_notice_shown = False
        exc = self._quota("/sync/push", "write")
        with Streams() as streams:
            sync_remote._mark_stopped(self.mem, exc)
            self.assertEqual(streams.stdout, "")
            self.assertEqual(streams.stderr, "")
            sync_remote._log_stop(self.mem, "推送 tr:m1", exc)
            self.assertEqual(
                records(streams.stderr),
                [("警告", "推送 tr:m1：D1 每日免费配额已用尽（写入配额）；本轮不再推送")]
                + [("警告", line) for line in notice.splitlines()])
            self.assertEqual(streams.stdout, "")
            self.assertTrue(self.mem.quota_notice_shown)
            _assert_stderr_notice(self, streams.stderr, 1)
            sync_remote.quota_notice_once(self.mem)
            sync_remote._log_stop(self.mem, "推送 tr:m1", exc)
            self.assertEqual(
                records(streams.stderr),
                [("警告", "推送 tr:m1：D1 每日免费配额已用尽（写入配额）；本轮不再推送")]
                + [("警告", line) for line in notice.splitlines()]
                + [("警告", "推送 tr:m1：D1 每日免费配额已用尽（写入配额）；本轮不再推送")]
                )
            self.assertEqual(streams.stdout, "")
            sync_remote._reset(self.mem)
            self.assertFalse(self.mem.quota_exceeded)
            self.assertFalse(self.mem.quota_notice_shown)
            sync_remote.quota_notice_once(self.mem)
            self.assertEqual(len(records(streams.stderr)), 5)
            sync_remote._mark_stopped(self.mem, exc)
            sync_remote.quota_notice_once(self.mem)
            sync_remote.quota_notice_once(self.mem)
            self.assertEqual(len(records(streams.stderr)), 8)
            _assert_stderr_notice(self, streams.stderr, 2)
            self.assertTrue(self.mem.quota_notice_shown)
            sync_remote._reset(self.mem)
            sync_remote._log_stop(self.mem, "推送 line", remote.RemoteError("boom"))
            self.assertEqual(
                records(streams.stderr),
                [("警告", "推送 tr:m1：D1 每日免费配额已用尽（写入配额）；本轮不再推送")]
                + [("警告", line) for line in notice.splitlines()]
                + [("警告", "推送 tr:m1：D1 每日免费配额已用尽（写入配额）；本轮不再推送")]
                + [("警告", line) for line in notice.splitlines()]
                + [("错误", "推送 line失败，本轮不再推送：RemoteError: boom")])
            self.assertEqual(streams.stdout, "")
            self.assertNotIn("[同步]", streams.stderr)
            _assert_stderr_notice(self, streams.stderr, 2)
        self.assertFalse(self.mem.quota_exceeded)
        self.assertFalse(self.mem.quota_notice_shown)

    def test_quota_notice_once_is_thread_safe_with_barrier(self):
        self.mem.quota_exceeded = True
        self.mem.quota_notice_shown = False
        barrier = threading.Barrier(8)
        errors: list[BaseException] = []

        class _LockedStringIO(io.StringIO):
            def __init__(self):
                super().__init__()
                self._lock = threading.Lock()

            def write(self, text):
                with self._lock:
                    return super().write(text)

        def worker():
            try:
                barrier.wait(timeout=5)
                sync_remote.quota_notice_once(self.mem)
            except BaseException as err:  # noqa: BLE001
                errors.append(err)

        threads = [threading.Thread(target=worker, name=f"notice-{i}") for i in range(8)]
        err = _LockedStringIO()
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(err):
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=5)
        self.assertEqual(errors, [])
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(
            records(err.getvalue()),
            [("警告", line) for line in sync_remote.quota_notice().splitlines()])
        for line in sync_remote.quota_notice().splitlines():
            self.assertEqual(err.getvalue().count(line), 1)
        self.assertTrue(self.mem.quota_notice_shown)

    def test_real_waiting_thread_observes_stop_inside_guard_before_lock_release(self):
        # sqlite 连接默认只能建库线程使用；真实等待线程用例需要两个线程共用一个 Memory。
        self.mem.close()
        conn = sqlite3.connect(str(self.db_path), timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.commit()
        self.mem.conn = conn
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.add_line("a")
        self.add_tr("a", model_id="m1")
        a_entered = threading.Event()
        release_a = threading.Event()

        def push_handler(_table, _model_id, _rows):
            a_entered.set()
            self.assertTrue(release_a.wait(timeout=5))
            raise self._quota("/sync/push", "write")

        self.fake.push_handler = push_handler
        real_lock = sync_remote.sync_lock
        events: list = []
        state = {"b_thread": None}

        @contextmanager
        def wrapped_lock(mem):
            inner = real_lock(mem)
            is_b = threading.current_thread() is state["b_thread"]
            if is_b:
                events.append("b_attempt")
            inner.__enter__()
            if is_b:
                events.append("b_locked")
            try:
                yield
            except BaseException as exc:
                events.append(("error_flags", mem.transport_ok, mem.push_failed,
                               mem.quota_exceeded))
                inner.__exit__(type(exc), exc, exc.__traceback__)
                raise
            else:
                inner.__exit__(None, None, None)

        results: dict[str, int] = {}
        thread_a = threading.Thread(
            target=lambda: results.__setitem__("a", sync_remote.push_trs(self.mem, "m1")),
            name="quota-A")
        thread_b = threading.Thread(
            target=lambda: results.__setitem__("b", sync_remote.push_trs(self.mem, "m1")),
            name="quota-B")
        state["b_thread"] = thread_b
        with Streams() as streams, mock.patch.object(sync_remote, "_mark_stopped",
                               wraps=sync_remote._mark_stopped) as mark, \
                mock.patch.object(sync_remote, "sync_lock", wrapped_lock):
            thread_a.start()
            self.assertTrue(a_entered.wait(timeout=5))
            thread_b.start()
            deadline = time.monotonic() + 5
            while "b_attempt" not in events and time.monotonic() < deadline:
                time.sleep(0.005)
            self.assertIn("b_attempt", events)
            self.assertNotIn("b_locked", events)
            self.assertTrue(thread_b.is_alive())
            release_a.set()
            thread_a.join(timeout=5)
            thread_b.join(timeout=5)
        self.assertFalse(thread_a.is_alive())
        self.assertFalse(thread_b.is_alive())
        self.assertEqual(results, {"a": 0, "b": 0})
        flag_index = next(i for i, item in enumerate(events) if isinstance(item, tuple))
        self.assertEqual(events[flag_index], ("error_flags", False, True, True))
        self.assertIn("b_locked", events[flag_index + 1:])
        self.assertEqual(mark.call_count, 1)
        self.assertEqual(len(self.fake.pushes), 1)
        self.assertEqual(len(self.fake.pulls), 0)
        self.assertEqual(len(self.fake.stats), 4)
        self.assertEqual(streams.stdout, "")
        self.assertEqual(
            records(streams.stderr),
            [("警告", "推送 tr:m1：D1 每日免费配额已用尽（写入配额）；本轮不再推送")]
            + [("警告", line) for line in sync_remote.quota_notice().splitlines()])
        _assert_stderr_notice(self, streams.stderr, 1)
        for line in sync_remote.quota_notice().splitlines():
            self.assertEqual(streams.stderr.count(line), 1)
        self.assertNotIn("[同步]", streams.stderr)
        self.assertEqual([row["line_id"] for row in self.mem.pending_trs("m1")], ["a"])
        self.assertTrue(self.mem.quota_exceeded)
        self.assertTrue(self.mem.quota_notice_shown)
        with Streams() as streams_later:
            self.assertEqual(sync_remote.repair_conflicts(self.mem), 0)
            self.assertEqual(sync_remote.finish(self.mem, time.time()), 0)
            self.assertEqual(sync_remote.push_trs(self.mem, "m1"), 0)
        self.assertEqual(streams_later.stdout, "")
        self.assertEqual(streams_later.stderr, "")
        _assert_stderr_notice(self, streams_later.stderr, 0)
        self.assertEqual(len(self.fake.pushes), 1)
        self.assertEqual(len(self.fake.pulls), 0)
        self.assertEqual(len(self.fake.stats), 4)

    def test_repair_conflicts_waiting_thread_rechecks_stop_flags_after_lock(self):
        conflicts = {"tr:m1": {"a": "S1"}}
        self.mem.sync_conflicts = conflicts

        # 同步调用在锁前预检就停手：不拿锁、不调 _repair、不碰远端，冲突原样保留。
        self.mem.transport_ok = False
        self.mem.push_failed = True
        self.mem.quota_exceeded = True
        with mock.patch.object(sync_remote, "_repair") as early_repair:
            self.assertEqual(sync_remote.repair_conflicts(self.mem), 0)
        early_repair.assert_not_called()
        self.assertEqual(self.fake.stats, [])
        self.assertEqual(self.fake.pulls, [])
        self.assertEqual(self.fake.pushes, [])
        self.assertEqual(self.mem.sync_conflicts, conflicts)

        # 本轮正常开始；线程 A 持锁走配额失败临界段，线程 B 通过锁前预检后等锁。
        self.mem.transport_ok = True
        self.mem.push_failed = False
        self.mem.quota_exceeded = False
        self.mem.quota_notice_shown = False
        a_entered = threading.Event()
        release_a = threading.Event()
        b_attempted = threading.Event()
        errors: list[BaseException] = []
        results: dict[str, int] = {}

        def quota_critical_a():
            try:
                with sync_remote._sync_guard(self.mem):
                    a_entered.set()
                    if not release_a.wait(timeout=5):
                        raise RuntimeError("等待测试释放超时")
                    raise self.fake.QuotaExceededError("/sync/push", "write")
            except self.fake.QuotaExceededError:
                pass
            except BaseException as exc:  # noqa: BLE001 - 交回主线程断言
                errors.append(exc)

        def repair_b():
            try:
                results["b"] = sync_remote.repair_conflicts(self.mem)
            except BaseException as exc:  # noqa: BLE001 - 交回主线程断言
                errors.append(exc)

        real_lock = sync_remote.sync_lock
        events: list = []
        state = {"b_thread": None}

        @contextmanager
        def wrapped_lock(mem):
            inner = real_lock(mem)
            is_b = threading.current_thread() is state["b_thread"]
            if is_b:
                events.append("b_attempt")
                b_attempted.set()
            inner.__enter__()
            events.append("b_locked" if is_b else "a_locked")
            try:
                yield
            except BaseException as exc:
                events.append(("flags", mem.transport_ok, mem.push_failed,
                               mem.quota_exceeded))
                inner.__exit__(type(exc), exc, exc.__traceback__)
                raise
            else:
                inner.__exit__(None, None, None)

        thread_a = threading.Thread(target=quota_critical_a, name="repair-quota-A")
        thread_b = threading.Thread(target=repair_b, name="repair-waiter-B")
        state["b_thread"] = thread_b
        with Streams() as streams, mock.patch.object(sync_remote, "sync_lock", wrapped_lock), \
                mock.patch.object(sync_remote, "_repair") as repair:
            thread_a.start()
            self.assertTrue(a_entered.wait(timeout=5))
            thread_b.start()
            self.assertTrue(b_attempted.wait(timeout=5))
            # B 已通过 repair_conflicts 的锁前预检并在同一把锁上真实阻塞；
            # 此时停手标志还没置位，A 仍持锁。
            self.assertEqual(events[:2], ["a_locked", "b_attempt"])
            self.assertTrue(thread_a.is_alive())
            self.assertTrue(thread_b.is_alive())
            self.assertTrue(self.mem.transport_ok)
            self.assertFalse(self.mem.push_failed)
            self.assertFalse(self.mem.quota_exceeded)
            self.assertEqual(self.fake.stats, [])
            self.assertEqual(self.fake.pulls, [])
            self.assertEqual(self.fake.pushes, [])
            # A 在锁内因配额失败置 transport_ok/push_failed/quota_exceeded 后释放锁。
            release_a.set()
            thread_a.join(timeout=5)
            thread_b.join(timeout=5)
        self.assertFalse(thread_a.is_alive())
        self.assertFalse(thread_b.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(results, {"b": 0})
        self.assertEqual(events[:2], ["a_locked", "b_attempt"])
        flag_index = next(i for i, item in enumerate(events) if isinstance(item, tuple))
        self.assertEqual(events[flag_index], ("flags", False, True, True))
        self.assertEqual(events[flag_index + 1:], ["b_locked"])
        self.assertEqual(repair.call_count, 0)
        repair.assert_not_called()
        self.assertEqual(self.fake.stats, [])
        self.assertEqual(self.fake.pulls, [])
        self.assertEqual(self.fake.pushes, [])
        self.assertEqual(self.mem.sync_conflicts, conflicts)
        self.assertEqual(
            (self.mem.transport_ok, self.mem.push_failed, self.mem.quota_exceeded),
            (False, True, True))
        self.assertEqual(streams.stdout, "")
        self.assertEqual(streams.stderr, "")

    def test_outer_log_stop_does_not_overwrite_new_round_or_reprint_old_notice(self):
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.add_line("a")
        self.add_tr("a", model_id="m1")
        self.fake.push_handler = lambda *_a: (_ for _ in ()).throw(
            self._quota("/sync/push", "write"))
        original_log_stop = sync_remote._log_stop
        log_calls = []

        def log_stop_after_new_round(mem, what, exc):
            log_calls.append(what)
            # guard 已退出锁；此时模拟另一线程的新一轮 startup/_reset 成功。
            self.assertTrue(sync_remote.startup(mem, []))
            return original_log_stop(mem, what, exc)

        with Streams() as streams, mock.patch.object(sync_remote, "_mark_stopped",
                               wraps=sync_remote._mark_stopped) as mark, \
                mock.patch.object(sync_remote, "_log_stop",
                                  side_effect=log_stop_after_new_round):
            self.assertEqual(sync_remote.push_trs(self.mem, "m1"), 0)
        self.assertEqual(log_calls, ["推送 tr:m1"])
        self.assertEqual(mark.call_count, 1)
        self.assertTrue(self.mem.transport_ok)
        self.assertFalse(self.mem.push_failed)
        self.assertFalse(self.mem.quota_exceeded)
        self.assertFalse(self.mem.quota_notice_shown)
        self.assertEqual(streams.stdout, "")
        self.assertEqual(
            records(streams.stderr),
            [("警告", "推送 tr:m1：D1 每日免费配额已用尽（写入配额）；本轮不再推送")])
        self.assertNotIn(sync_remote.quota_notice(), streams.stdout)
        self.assertNotIn(sync_remote.quota_notice(), streams.stderr)
        _assert_stderr_notice(self, streams.stderr, 0)
        self.assertNotIn("[同步]", streams.stderr)
        self.assertEqual(streams.stderr.count("推送 tr:m1："), 1)
        self.assertEqual([row["line_id"] for row in self.mem.pending_trs("m1")], ["a"])

    def test_lock_acquisition_failure_logs_only_and_does_not_set_stop_flags(self):
        self.mem.transport_ok = True
        self.mem.push_failed = False
        self.mem.quota_exceeded = False
        self.mem.quota_notice_shown = False
        self.mem.sync_conflicts = {"tr:m1": {"a": "S1"}}

        @contextmanager
        def broken_lock(_mem):
            raise RuntimeError("lock failed")
            yield

        with Streams() as streams, mock.patch.object(sync_remote, "sync_lock", broken_lock), \
                mock.patch.object(sync_remote, "_mark_stopped",
                                  wraps=sync_remote._mark_stopped) as mark:
            self.assertEqual(sync_remote.repair_conflicts(self.mem), 0)
        self.assertEqual(mark.call_count, 0)
        self.assertTrue(self.mem.transport_ok)
        self.assertFalse(self.mem.push_failed)
        self.assertFalse(self.mem.quota_exceeded)
        self.assertFalse(self.mem.quota_notice_shown)
        self.assertEqual(streams.stdout, "")
        self.assertEqual(
            records(streams.stderr),
            [("警告", "合并冲突未完成，同步锁不可用（RuntimeError: lock failed）；"
                     "后续同步步骤仍会尝试")])
        self.assertNotIn("本轮不再推送", streams.stdout)
        self.assertNotIn("本轮不再推送", streams.stderr)
        self.assertNotIn(sync_remote.quota_notice(), streams.stdout)
        self.assertNotIn(sync_remote.quota_notice(), streams.stderr)
        _assert_stderr_notice(self, streams.stderr, 0)
        self.assertEqual(self.fake.stats, [])
        self.assertEqual(self.fake.pulls, [])
        self.assertEqual(self.fake.pushes, [])


    def test_startup_lock_failure_log_says_no_push_this_round(self):
        @contextmanager
        def broken_lock(_mem):
            raise RuntimeError("lock failed")
            yield

        with Streams() as streams, mock.patch.object(sync_remote, "sync_lock", broken_lock):
            self.assertFalse(sync_remote.startup(self.mem, ["m1"]))
            self.assertEqual(sync_remote.push_lines(self.mem), 0)
        self.assertEqual(streams.stdout, "")
        self.assertEqual(
            records(streams.stderr),
            [("警告", "启动同步未完成，同步锁不可用（RuntimeError: lock failed）；本轮不再推送")])
        self.assertEqual(streams.stderr.count("[警告]"), 1)
        self.assertNotIn("[同步]", streams.stderr)
        self.assertEqual(self.fake.pushes, [])

    def test_push_lines_lock_failure_keeps_line_pending_and_later_push_sends_it(self):
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.add_line("a")
        self.fake.push_handler = lambda _table, _model_id, rows: {
            "rev": "P1", "results": [
                {"id": str(row["id"]), "status": "written", "rev": "P1"} for row in rows]}

        @contextmanager
        def broken_lock(_mem):
            raise PermissionError("lock busy")
            yield

        with Streams() as streams:
            with mock.patch.object(sync_remote, "sync_lock", broken_lock):
                self.assertEqual(sync_remote.push_lines(self.mem), 0)
            self.assertEqual(len(self.mem.pending_lines()), 1)
            self.assertEqual(self.fake.pushes, [])
            self.assertEqual(sync_remote.push_lines(self.mem), 1)
        self.assertEqual(streams.stdout, "")
        self.assertEqual(
            records(streams.stderr),
            [("警告", "推送 line未完成，同步锁不可用（PermissionError: lock busy）；"
                     "后续同步步骤仍会尝试")])
        self.assertIn("后续同步步骤仍会尝试", streams.stderr)
        self.assertNotIn("本轮不再推送", streams.stdout)
        self.assertNotIn("本轮不再推送", streams.stderr)
        self.assertEqual(self.mem.pending_lines(), [])


class QuotaRecoveryFlowTests(SyncLocalBase):
    def _seed(self, count: int):
        for i in range(count):
            lid = f"line-{i:03d}"
            self.mem.db.execute(
                """INSERT INTO line(id, src_text, src_lang, tgt_lang, created_at, rev)
                   VALUES (?,?,?,?,?,?)""",
                (lid, f"原文{i}", "ja", "zh", 1.0, "L0"))
            self.mem.db.execute(
                """INSERT INTO tr(line_id, model_id, engine, text, score,
                                   created_at, updated_at) VALUES (?,?,?,?,?,?,?)""",
                (lid, "m1", "e", f"译文{i}", 90.0, 1.0, 100.0 + i))
        self.mem.db.commit()

    def _install_upsert_fake(self):
        fake = FakeApi()
        self.use_fake(fake)
        state = {"rows": {}, "revs": {}, "next": 0}

        def content(row):
            return (row["engine"], row["text"], row["score"],
                    row["created_at"], row["updated_at"])

        def handler(_table, _model_id, rows):
            candidate = f"R{state['next'] + 1}"
            decisions = []
            new_rows = {}
            written_any = False
            for row in rows:
                lid = row["line_id"]
                old = state["rows"].get(lid)
                if old is None:
                    decision = ("written", candidate)
                    new_rows[lid] = dict(row)
                    written_any = True
                elif content(old) == content(row):
                    decision = ("unchanged", state["revs"][lid])
                elif (old["score"] is None or row["score"] > old["score"]
                      or (row["score"] == old["score"]
                          and row["updated_at"] > old["updated_at"])):
                    decision = ("written", candidate)
                    new_rows[lid] = dict(row)
                    written_any = True
                else:
                    decision = ("conflict", state["revs"][lid])
                decisions.append((lid, decision))
            if written_any:
                state["next"] += 1
                for lid in new_rows:
                    state["rows"][lid] = new_rows[lid]
                    state["revs"][lid] = candidate
            return {"rev": candidate if written_any else None, "results": [
                {"id": lid, "status": status, "rev": rev}
                for lid, (status, rev) in decisions]}

        fake.push_handler = handler
        return fake, state

    def test_partial_success_quota_rerun_pulls_committed_batch_and_pushes_tail(self):
        self._seed(300)
        first_ids = [f"line-{i:03d}" for i in range(250)]
        tail_ids = [f"line-{i:03d}" for i in range(250, 300)]
        fake = FakeApi()
        self.use_fake(fake)
        fake.CHUNK = 1000  # 一次 HTTP 推送 300 行，由 Worker 拆成 250 + 50 批
        server = {"tr": {}, "best": {}, "first_committed": False, "tail_done": False,
                  "calls": []}

        def push_handler(table, model_id, rows):
            self.assertEqual((table, model_id), ("tr", "m1"))
            server["calls"].append([row["line_id"] for row in rows])
            if not server["first_committed"]:
                self.assertEqual(len(rows), 300)
                for row in rows[:250]:
                    saved = dict(row)
                    saved["model_id"] = "m1"
                    server["tr"][row["line_id"]] = saved
                    server["best"][row["line_id"]] = dict(saved)
                server["first_committed"] = True
                # 首批 250 已真实提交，同请求次批撞配额：返回 429，不带 results。
                raise fake.QuotaExceededError("/sync/push", "write")
            self.assertEqual([row["line_id"] for row in rows], tail_ids)
            results = []
            for row in rows:
                saved = dict(row)
                saved["model_id"] = "m1"
                server["tr"][row["line_id"]] = saved
                server["best"][row["line_id"]] = dict(saved)
                results.append({"id": row["line_id"], "status": "written", "rev": "R2"})
            server["tail_done"] = True
            return {"rev": "R2", "results": results}

        def stat_handler(table, model_id, local_rev):
            if table in ("tr", "best") and (table != "tr" or model_id == "m1"):
                if local_rev is None:
                    return "R1" if server["first_committed"] else None
                if table == "tr" and local_rev == "R1" and server["tail_done"]:
                    return "R2"
            return None

        def pull_handler(table, model_id, rev, cursor):
            if table == "best" and rev == "R1":
                return {"rows": [dict(server["best"][lid]) for lid in first_ids],
                        "cursor": None, "nextRev": None}
            if table == "tr" and model_id == "m1" and rev == "R1":
                return {"rows": [dict(server["tr"][lid]) for lid in first_ids],
                        "cursor": None, "nextRev": None}
            return {"rows": [], "cursor": None, "nextRev": None}

        fake.push_handler = push_handler
        fake.stat_handler = stat_handler
        fake.pull_handler = pull_handler
        self.assertEqual(len(self.mem.pending_trs("m1")), 300)
        with Streams() as s1:
            self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
            self.assertEqual(sync_remote.push_trs(self.mem, "m1"), 0)
        self.assertEqual(s1.stdout, "")
        self.assertEqual(
            records(s1.stderr),
            [("警告", "推送 tr:m1：D1 每日免费配额已用尽（写入配额）；本轮不再推送")]
            + [("警告", line) for line in sync_remote.quota_notice().splitlines()])
        _assert_stderr_notice(self, s1.stderr, 1)
        for line in sync_remote.quota_notice().splitlines():
            self.assertEqual(s1.stderr.count(line), 1)
        self.assertNotIn(sync_remote.quota_notice(), s1.stdout)
        self.assertNotIn("[同步]", s1.stderr)
        self.assertEqual(
            (self.mem.transport_ok, self.mem.push_failed, self.mem.quota_exceeded),
            (False, True, True))
        self.assertEqual(len(fake.pushes), 1)
        self.assertEqual(len(server["calls"][0]), 300)
        self.assertEqual(len(self.mem.pending_trs("m1")), 300)
        self.assertEqual(self.mem.db.execute(
            "SELECT COUNT(*) FROM tr WHERE rev IS NULL").fetchone()[0], 300)
        self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM tr").fetchone()[0], 300)
        self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM best").fetchone()[0], 0)

        with Streams() as s2:
            self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.assertEqual(s2.stdout, "")
        self.assertEqual(s2.stderr, "")
        self.assertNotIn(sync_remote.quota_notice(), s2.stdout)
        self.assertNotIn(sync_remote.quota_notice(), s2.stderr)
        _assert_stderr_notice(self, s2.stderr, 0)
        self.assertTrue(self.mem.transport_ok)
        self.assertFalse(self.mem.push_failed)
        self.assertFalse(self.mem.quota_exceeded)
        self.assertFalse(self.mem.quota_notice_shown)
        self.assertEqual(len(fake.pushes), 1)
        pulled = [(table, model_id, rev) for table, model_id, rev, _c in fake.pulls]
        self.assertIn(("best", None, "R1"), pulled)
        self.assertIn(("tr", "m1", "R1"), pulled)
        first_revs = [self.tr_row(lid)[2] for lid in first_ids]
        tail_revs = [self.tr_row(lid)[2] for lid in tail_ids]
        self.assertEqual(set(first_revs), {"R1"})
        self.assertEqual(tail_revs, [None] * 50)
        self.assertEqual(
            [row["line_id"] for row in self.mem.pending_trs("m1")], tail_ids)
        self.assertEqual(
            self.mem.db.execute("SELECT COUNT(*) FROM best WHERE rev='R1'").fetchone()[0], 250)

        with Streams() as s3:
            self.assertEqual(sync_remote.push_trs(self.mem, "m1"), 50)
        self.assertEqual(s3.stdout, "")
        self.assertEqual(s3.stderr, "")
        self.assertNotIn(sync_remote.quota_notice(), s3.stdout)
        self.assertNotIn(sync_remote.quota_notice(), s3.stderr)
        _assert_stderr_notice(self, s3.stderr, 0)
        self.assertEqual(len(fake.pushes), 2)
        self.assertEqual([row["line_id"] for row in fake.pushes[1][2]], tail_ids)
        self.assertEqual([server["calls"][1]], [tail_ids])
        self.assertEqual(
            [self.tr_row(lid)[2] for lid in first_ids], ["R1"] * 250)
        self.assertEqual(
            [self.tr_row(lid)[2] for lid in tail_ids], ["R2"] * 50)
        self.assertEqual(self.mem.pending_trs("m1"), [])
        self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM tr").fetchone()[0], 300)
        self.assertEqual(tuple(self.tr_row("line-000")), ("译文0", 90.0, "R1"))
        self.assertEqual(tuple(self.tr_row("line-299")), ("译文299", 90.0, "R2"))

        # 成功续传后再次 startup：已写回的 R2 由账本确认，不重复拉取。
        pulls_before = len(fake.pulls)
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.assertEqual(len(fake.pulls), pulls_before + 0)
        self.assertEqual(len(self.mem.pending_trs("m1")), 0)

    def test_local_higher_score_after_writeback_is_protected_and_repushed(self):
        fake, state = self._install_upsert_fake()
        self.add_line("a", "原文a")
        self.add_line("b", "原文b")
        self.mem.db.execute("UPDATE line SET rev='L0'")
        self.mem.db.commit()
        self.add_tr("a", model_id="m1", text="旧译文a", score=90.0, updated=20.0)
        self.add_tr("b", model_id="m1", text="旧译文b", score=90.0, updated=20.0)
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.assertEqual(sync_remote.push_trs(self.mem, "m1"), 2)
        self.assertEqual(tuple(self.tr_row("a")), ("旧译文a", 90.0, "R1"))
        self.assertEqual(tuple(self.tr_row("b")), ("旧译文b", 90.0, "R1"))
        self.assertEqual(self.mem.pending_trs("m1"), [])
        old_row_a = {"line_id": "a", "model_id": "m1", **state["rows"]["a"]}

        self.assertEqual(self.mem.set_scores([("a", "m1", 95.0)]), 1)
        self.assertEqual(tuple(self.tr_row("a")), ("旧译文a", 95.0, None))
        self.assertEqual(tuple(self.tr_row("b")), ("旧译文b", 90.0, "R1"))
        self.assertEqual([row["line_id"] for row in self.mem.pending_trs("m1")], ["a"])
        # 直接应用旧 R1 不会覆盖本地更优版本；该行仍是待推行。
        self.mem.apply_pull("tr", "m1", "R1", [old_row_a], record=False)
        self.assertEqual(tuple(self.tr_row("a")), ("旧译文a", 95.0, None))
        self.assertEqual([row["line_id"] for row in self.mem.pending_trs("m1")], ["a"])

        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.assertEqual(sync_remote.push_trs(self.mem, "m1"), 1)
        self.assertEqual(len(fake.pushes), 2)
        self.assertEqual([row["line_id"] for row in fake.pushes[1][2]], ["a"])
        self.assertEqual(tuple(self.tr_row("a")), ("旧译文a", 95.0, "R2"))
        self.assertEqual(tuple(self.tr_row("b")), ("旧译文b", 90.0, "R1"))
        self.assertEqual(self.mem.pending_trs("m1"), [])
        self.assertEqual(state["revs"], {"a": "R2", "b": "R1"})

    def test_local_newer_text_after_writeback_is_protected_and_repushed(self):
        fake, state = self._install_upsert_fake()
        self.mem.save(
            "原文T", "ja", "zh",
            {"e": {"text": "旧译文T", "score": 90.0, "model_id": "m1"}}, None)
        lid = self.mem.db.execute(
            "SELECT id FROM line WHERE src_text='原文T'").fetchone()[0]
        self.mem.db.execute("UPDATE line SET rev='L0'")
        self.mem.db.commit()
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.assertEqual(sync_remote.push_trs(self.mem, "m1"), 1)
        self.assertEqual(tuple(self.tr_row(lid)), ("旧译文T", 90.0, "R1"))
        old_row = {"line_id": lid, "model_id": "m1", **state["rows"][lid]}
        old_updated = state["rows"][lid]["updated_at"]
        with mock.patch.object(tmmem.time, "time", return_value=old_updated + 100.0):
            self.mem.save(
                "原文T", "ja", "zh",
                {"e": {"text": "新译文T", "score": 90.0, "model_id": "m1"}}, None)
        local_row = self.tr_row(lid)
        self.assertEqual(local_row[0], "新译文T")
        self.assertEqual(local_row[1], 90.0)
        self.assertIsNone(local_row[2])
        self.assertEqual(
            self.mem.db.execute(
                "SELECT updated_at FROM tr WHERE line_id=? AND model_id='m1'", (lid,)
            ).fetchone()[0], old_updated + 100.0)
        self.assertEqual([row["line_id"] for row in self.mem.pending_trs("m1")], [lid])
        self.mem.apply_pull("tr", "m1", "R1", [old_row], record=False)
        self.assertEqual(tuple(self.tr_row(lid)), ("新译文T", 90.0, None))
        self.assertEqual([row["line_id"] for row in self.mem.pending_trs("m1")], [lid])

        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.assertEqual(sync_remote.push_trs(self.mem, "m1"), 1)
        self.assertEqual(len(fake.pushes), 2)
        self.assertEqual(tuple(self.tr_row(lid)), ("新译文T", 90.0, "R2"))
        self.assertEqual(self.mem.pending_trs("m1"), [])
        self.assertEqual(state["revs"], {lid: "R2"})


if __name__ == "__main__":
    unittest.main()
