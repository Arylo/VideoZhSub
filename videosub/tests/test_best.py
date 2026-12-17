"""本地 best 重算管线与评分有效性回归。"""

from __future__ import annotations

import json
import contextlib
import io
import math
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from videosub.pipelines import best as best_pipeline
from videosub.pipelines import scoring
from videosub.pipelines import sync_remote
from videosub.services import memory as tmmem
from videosub.services import remote
from videosub.services.memory import valid_score


class BestLocalBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = Path(self._tmp.name) / "zhsub.db"
        self.mem = tmmem.Memory(self.db_path)
        assert self.mem.usable, self.mem.error
        self.addCleanup(self.mem.close)

    def add_line(self, lid, text="原文"):
        self.mem.db.execute(
            "INSERT INTO line(id, src_text, src_lang, tgt_lang, created_at) VALUES (?,?,?,?,?)",
            (lid, text, "ja", "zh", 1.0))
        self.mem.db.commit()
        return lid

    def add_tr(self, lid, model_id="m1", text="译文", score=90.0, updated=20.0, rev=None):
        self.mem.db.execute(
            """INSERT INTO tr(line_id, model_id, engine, text, score, created_at,
                               updated_at, rev) VALUES (?,?,?,?,?,?,?,?)""",
            (lid, model_id, "e", text, score, 1.0, updated, rev))
        self.mem.db.commit()

    def add_best(self, lid, model_id="m1", text="远端最佳", score=90.0,
                 created=1.0, updated=2.0, rev=None):
        self.mem.db.execute(
            """INSERT INTO best(line_id, engine, model_id, text, score, created_at,
                                updated_at, rev) VALUES (?,?,?,?,?,?,?,?)""",
            (lid, "e", model_id, text, score, created, updated, rev))
        self.mem.db.commit()

    def tr_line(self, lid, model_id="m1"):
        row = self.mem.db.execute(
            "SELECT text, score, updated_at, rev FROM tr WHERE line_id=? AND model_id=?",
            (lid, model_id)).fetchone()
        return tuple(row) if row is not None else None

    def best_line(self, lid):
        row = self.mem.db.execute(
            """SELECT engine, model_id, text, score, created_at, updated_at, rev
                 FROM best WHERE line_id=?""", (lid,)).fetchone()
        return tuple(row) if row is not None else None


class ValidScoreTests(unittest.TestCase):
    def test_only_finite_numbers_in_percent_range_are_valid(self):
        for value, expected in [(0, 0.0), (0.0, 0.0), (100, 100.0), (88.5, 88.5),
                                (100.0, 100.0), (0.0001, 0.0001)]:
            with self.subTest(value=value):
                self.assertEqual(valid_score(value), expected)
        for value in [None, True, False, "90", float("nan"), float("inf"),
                      float("-inf"), -0.01, 100.01, 10 ** 400]:
            with self.subTest(value=value):
                self.assertIsNone(valid_score(value))


class LocalScoreWriteTests(BestLocalBase):
    def test_invalid_scores_never_enter_or_replace_local_tr_or_best(self):
        invalid = [float("nan"), float("inf"), float("-inf"), -0.01, 100.01,
                   "90", True, None]
        for index, score in enumerate(invalid):
            with self.subTest(initial=score):
                self.assertEqual(self.mem.save_many([(
                    f"原文-{index}", "ja", "zh",
                    {"hy_mt": {"model_id": "m1", "text": "新译文", "score": score}},
                    {"engine": "e", "model_id": "m1", "text": "新最佳", "score": score},
                )]), 0)
        self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM tr").fetchone()[0], 0)
        self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM best").fetchone()[0], 0)

        with mock.patch("videosub.services.memory.time.time", return_value=10.0):
            self.mem.save("原文", "ja", "zh",
                          {"hy_mt": {"model_id": "m1", "text": "好译文", "score": 88}},
                          {"engine": "e", "model_id": "m1", "text": "好最佳", "score": 88})
        lid = self.mem.lookup([("原文", "ja", "zh")])[0]["line_id"]
        self.mem.db.execute("UPDATE tr SET rev='R-TR'")
        self.mem.db.execute("UPDATE best SET rev='R-BEST'")
        self.mem.db.commit()
        before_tr = self.tr_line(lid)
        before_best = self.best_line(lid)
        updated_at = before_tr[2]

        for score in invalid:
            with self.subTest(replace=score):
                self.assertEqual(self.mem.save_many([(
                    "原文", "ja", "zh",
                    {"hy_mt": {"model_id": "m1", "text": "坏更新", "score": score}},
                    {"engine": "e", "model_id": "m1", "text": "坏最佳", "score": score},
                )]), 0)
                self.assertEqual(self.mem.save_best([("原文", "ja", "zh",
                    {"engine": "e", "model_id": "m1", "text": "坏最佳", "score": score})]), 0)
                self.assertEqual(self.mem.set_scores([(lid, "m1", score)]), 0)
                self.assertEqual(self.mem.set_rejected_scores([(
                    {"line_id": lid, "model_id": "m1", "text": "好译文",
                     "updated_at": updated_at}, score)]), [])
        self.assertEqual(self.tr_line(lid), before_tr)
        self.assertEqual(self.best_line(lid), before_best)


class DirectBestWriteTests(BestLocalBase):
    def test_equal_or_lower_direct_writes_keep_valid_best(self):
        lid = tmmem.line_id("原文", "ja", "zh")
        self.add_line(lid, "原文")
        self.add_best(lid, "remote", text="远端最佳", score=95.0, created=2.0,
                      updated=5.0, rev="REMOTE")
        before = self.best_line(lid)
        with mock.patch("videosub.services.memory.time.time", return_value=30.0):
            self.assertEqual(self.mem.save_best([("原文", "ja", "zh", {
                "engine": "local", "model_id": "m1", "text": "同分", "score": 95.0})]), 0)
            self.assertEqual(self.mem.save_many([("原文", "ja", "zh", {
                "hy_mt": {"model_id": "m1", "text": "本地译文", "score": 95.0}},
                {"engine": "local", "model_id": "m1", "text": "同分", "score": 95.0})]), 1)
            self.assertEqual(self.mem.save_best([("原文", "ja", "zh", {
                "engine": "local", "model_id": "m1", "text": "更低", "score": 94.0})]), 0)
        self.assertEqual(self.best_line(lid), before)

    def test_invalid_current_best_is_replaced_by_both_direct_writers(self):
        cases = [("save_best", 150.0, "坏分"), ("save_many", 99.0, "\t")]
        for index, (writer, bad_score, bad_text) in enumerate(cases):
            with self.subTest(writer=writer):
                src = f"原文-{index}"
                lid = tmmem.line_id(src, "ja", "zh")
                self.add_line(lid, src)
                self.add_best(lid, "remote", text=bad_text, score=bad_score, rev="BROKEN")
                candidate = {"engine": "local", "model_id": "m1",
                             "text": "新最佳", "score": 90.0}
                with mock.patch("videosub.services.memory.time.time", return_value=50.0):
                    if writer == "save_best":
                        n = self.mem.save_best([(src, "ja", "zh", candidate)])
                    else:
                        n = self.mem.save_many([(src, "ja", "zh", {
                            "hy_mt": candidate}, candidate)])
                self.assertEqual(n, 1)
                self.assertEqual(self.best_line(lid),
                                 ("local", "m1", "新最佳", 90.0, 1.0, 50.0, None))


class TranslateBestTieTests(BestLocalBase):
    def test_translation_keeps_valid_remote_tie(self):
        from types import SimpleNamespace

        from videosub.modelhub import catalog
        from videosub.pipelines import translate as pipeline

        mid = catalog.model_id("hy_mt")
        self.mem.save("こんにちは", "jpn_Jpan", "zho_Hans",
                      {"hy_mt": {"text": "你好", "score": 95.0, "model_id": mid}}, None)
        lid = self.mem.lookup([("こんにちは", "jpn_Jpan", "zho_Hans")])[0]["line_id"]
        self.add_best(lid, "m9", text="远端同分", score=95.0,
                      created=2.0, updated=5.0, rev="REMOTE")
        before = self.best_line(lid)
        with mock.patch.object(pipeline.tmmem, "open_memory", return_value=self.mem), \
                mock.patch.object(pipeline.adapters, "get",
                                  return_value=SimpleNamespace(load=lambda cfg: None)):
            output, _stats = pipeline.translate(
                ["こんにちは"], {"cfg": {"translate": {"engines": ["hy_mt"]}}},
                "jpn_Jpan", "zho_Hans", "ja", "zh")
        self.assertEqual(output, ["你好"])
        self.assertEqual(self.best_line(lid), before)


class BestRepairTests(BestLocalBase):
    def test_repair_local_recomputes_whitespace_best_and_ignores_whitespace_candidates(self):
        self.add_line("p")
        self.add_tr("p", "m1", text=" \t\n", score=95.0)
        self.add_tr("p", "m2", text="有效低分", score=70.0)
        self.add_best("p", "m9", text="\t", score=99.0, rev="REMOTE-BLANK")
        self.add_line("q")
        self.add_tr("q", "m1", text="\n\t", score=90.0)
        self.add_best("q", "m9", text="\n", score=88.0, rev="B2")
        self.add_line("r")
        self.add_tr("r", "m1", text="\u3000\t", score=90.0)

        with mock.patch("videosub.services.memory.time.time", return_value=500.0):
            self.assertEqual(best_pipeline.repair_local(self.mem), 2)
        self.assertEqual(self.best_line("p"),
                         ("e", "m2", "有效低分", 70.0, 1.0, 500.0, None))
        self.assertIsNone(self.best_line("q"))
        self.assertIsNone(self.best_line("r"))
        self.assertIsNone(self.mem.best_candidate("r"))
        # 历史空白译文连同对应耗时一起清除，不再占住模型候选。
        self.assertIsNone(self.tr_line("p", "m1"))
        with mock.patch("videosub.services.memory.time.time", return_value=900.0):
            self.assertEqual(best_pipeline.repair_local(self.mem), 0)

    def test_repair_resets_dirty_scores_recomputes_or_deletes_invalid_best(self):
        self.add_line("a")
        self.add_tr("a", "m1", text="坏分译文", score=101.0, updated=10.0, rev="SYNC-A")
        self.add_tr("a", "m2", text="有效候选", score=61.0, updated=11.0)
        self.add_best("a", "m1", text="坏分最佳", score=101.0, updated=2.0, rev="SYNC-BEST")
        self.add_line("b")
        self.add_tr("b", "m1", text="本地候选80", score=80.0, updated=12.0)
        self.add_tr("b", "m2", text="无穷分", score=float("inf"), updated=13.0)
        self.add_best("b", "m9", text="远端有效95", score=95.0, created=3.0,
                      updated=9.0, rev="REMOTE")
        self.add_line("d")
        self.add_tr("d", "m1", text="文本分", score="oops", updated=14.0)
        self.add_best("d", "m1", text="无效且无候选", score=150.0, updated=4.0, rev="BAD")
        self.add_line("e")
        self.add_tr("e", "m1", text="待推无分", score=None, updated=15.0, rev="OLD")
        self.add_line("g")
        self.add_tr("g", "m1", text="缺分已待补", score=None, updated=16.0, rev=None)
        self.add_best("g", "m9", text="有效最佳", score=85.0, updated=8.0, rev="G-REV")

        with mock.patch("videosub.services.memory.time.time", return_value=500.0):
            changed = best_pipeline.repair_local(self.mem)
        self.assertEqual(changed, 2)
        self.assertEqual(self.tr_line("a", "m1"), ("坏分译文", None, 500.0, None))
        self.assertEqual(self.tr_line("a", "m2"), ("有效候选", 61.0, 11.0, None))
        self.assertEqual(self.best_line("a"),
                         ("e", "m2", "有效候选", 61.0, 1.0, 500.0, None))
        # b 因另一条无穷分也要重算：已拉取的 95 分 best 不被本地 80 分挤掉。
        self.assertEqual(self.tr_line("b", "m2"), ("无穷分", None, 500.0, None))
        self.assertEqual(self.best_line("b"),
                         ("e", "m9", "远端有效95", 95.0, 3.0, 9.0, "REMOTE"))
        self.assertEqual(self.tr_line("d"), ("文本分", None, 500.0, None))
        self.assertIsNone(self.best_line("d"))
        self.assertEqual(self.tr_line("e"), ("待推无分", None, 500.0, None))
        self.assertEqual(self.tr_line("g"), ("缺分已待补", None, 16.0, None))
        self.assertEqual(self.best_line("g"),
                         ("e", "m9", "有效最佳", 85.0, 1.0, 8.0, "G-REV"))

        with mock.patch("videosub.services.memory.time.time", return_value=900.0):
            self.assertEqual(best_pipeline.repair_local(self.mem), 0)
        self.assertEqual(self.tr_line("e"), ("待推无分", None, 500.0, None))

    def test_valid_best_kept_on_tie_and_higher_local_candidate_replaces_it(self):
        self.add_line("t")
        self.add_tr("t", "m1", text="本地同分95", score=95.0)
        self.add_best("t", "m9", text="远端95", score=95.0, updated=9.0, rev="REMOTE")
        self.assertEqual(best_pipeline.recompute(self.mem, ["t"]), 0)
        self.assertEqual(self.best_line("t"),
                         ("e", "m9", "远端95", 95.0, 1.0, 9.0, "REMOTE"))
        self.add_tr("t", "m2", text="本地96", score=96.0)
        with mock.patch("videosub.services.memory.time.time", return_value=600.0):
            self.assertEqual(best_pipeline.recompute(self.mem, ["t"]), 1)
        self.assertEqual(self.best_line("t"),
                         ("e", "m2", "本地96", 96.0, 1.0, 600.0, None))
        self.assertEqual(best_pipeline.recompute(self.mem, ["t"]), 0)

    def test_blank_or_invalid_candidates_ignored_and_valid_best_kept_without_candidates(self):
        self.add_line("x")
        self.add_tr("x", "m1", text="有效80", score=80.0)
        self.add_tr("x", "m2", text=" ", score=100.0)
        self.add_tr("x", "m3", text="越界100.1", score=100.1)
        self.add_tr("x", "m4", text="负分", score=-1.0)
        self.add_tr("x", "m5", text="非数字", score="NaN")
        self.add_best("x", "m9", text="坏最佳", score=101.0, rev="BAD")
        self.assertEqual(best_pipeline.recompute(self.mem, ["x"]), 1)
        self.assertEqual(self.best_line("x")[1:4], ("m1", "有效80", 80.0))
        self.assertIsNone(self.best_line("x")[6])

        self.add_line("y")
        self.add_best("y", "m9", text=" \t", score=99.0, rev="BAD-TEXT")
        self.assertEqual(best_pipeline.recompute(self.mem, ["y"]), 1)
        self.assertIsNone(self.best_line("y"))

        self.add_line("z")
        self.add_best("z", "m9", text="仍有效", score=88.0, rev="KEEP")
        self.assertEqual(best_pipeline.recompute(self.mem, ["z"]), 0)
        self.assertEqual(self.best_line("z")[6], "KEEP")


class FixScoresPipelineTests(BestLocalBase):
    def test_fix_scores_resets_invalid_scores_then_scores_and_recomputes(self):
        self.add_line("a")
        self.add_tr("a", "m1", text="已越界老译文", score=101.0, rev="A-REV")
        self.add_best("a", "m1", text="已越界旧最佳", score=101.0, rev="AB-REV")
        self.add_line("b")
        self.add_tr("b", "m1", text="本来就缺分", score=None)

        class FakeComet:
            def score(self, pairs, cfg, batch):
                self.pairs = list(pairs)
                return [0.8, float("nan")]

        fake = FakeComet()
        with mock.patch("videosub.services.memory.open_memory", return_value=self.mem), \
                mock.patch.object(scoring, "prepare_hf_env"), \
                mock.patch.object(scoring, "adapters") as adapters_mock, \
                mock.patch("videosub.services.memory.time.time", return_value=700.0):
            adapters_mock.get.return_value = fake
            self.assertEqual(scoring.fix_scores({}), 0)
        self.assertEqual([p[1] for p in fake.pairs], ["已越界老译文", "本来就缺分"])
        # fix_scores 会关闭自己打开的库。
        mem = tmmem.Memory(self.db_path)
        self.addCleanup(mem.close)
        a = mem.db.execute(
            "SELECT text, score, rev FROM tr WHERE line_id=? AND model_id=?", ("a", "m1")).fetchone()
        self.assertEqual(tuple(a), ("已越界老译文", 80.0, None))
        b = mem.db.execute(
            "SELECT score, rev FROM tr WHERE line_id=? AND model_id=?", ("b", "m1")).fetchone()
        self.assertEqual(tuple(b), (None, None))
        best_a = mem.db.execute(
            """SELECT text, score, rev FROM best WHERE line_id=?""", ("a",)).fetchone()
        self.assertEqual(tuple(best_a), ("已越界老译文", 80.0, None))
        self.assertIsNone(mem.db.execute("SELECT 1 FROM best WHERE line_id='b'").fetchone())

    def test_fix_scores_rejects_out_of_range_model_output_without_writing(self):
        self.add_line("c")
        self.add_tr("c", "m1", text="待补分", score=None)

        class FakeComet:
            def score(self, pairs, cfg, batch):
                return [1.01]

        with mock.patch("videosub.services.memory.open_memory", return_value=self.mem), \
                mock.patch.object(scoring, "prepare_hf_env"), \
                mock.patch.object(scoring, "adapters") as adapters_mock:
            adapters_mock.get.return_value = FakeComet()
            self.assertEqual(scoring.fix_scores({}), 2)
        self.assertIsNone(self.mem.conn)
        mem = tmmem.Memory(self.db_path)
        self.addCleanup(mem.close)
        row = mem.db.execute(
            "SELECT score, rev FROM tr WHERE line_id=? AND model_id=?", ("c", "m1")).fetchone()
        self.assertEqual(tuple(row), (None, None))
        self.assertIsNone(mem.best_row("c"))

    def test_fix_scores_without_pending_items_closes_connection(self):
        with mock.patch("videosub.services.memory.open_memory", return_value=self.mem), \
                mock.patch.object(scoring, "prepare_hf_env"):
            self.assertEqual(scoring.fix_scores({}), 0)
        self.assertIsNone(self.mem.conn)


class FixScoresConnectionTests(unittest.TestCase):
    def test_every_return_path_closes_once(self):
        item = {"line_id": "a", "model_id": "m1", "src_text": "原文", "text": "译文"}
        for items, raw, expected in (([], None, 0), ([item], None, 2),
                ([item], [], 2), ([item], [1.01], 2), ([item], [float("nan")], 2),
                ([item], [0.8], 0)):
            with self.subTest(items=items, raw=raw):
                mem = mock.Mock()
                mem.missing_scores.return_value = items
                mem.stats.return_value = {}
                with (mock.patch.object(tmmem, "open_memory", return_value=mem),
                      mock.patch.object(scoring.best_pipeline, "repair_local"),
                      mock.patch.object(scoring.best_pipeline, "recompute", return_value=0),
                      mock.patch.object(scoring, "prepare_hf_env"),
                      mock.patch.object(scoring.adapters, "get") as adapter,
                      mock.patch.object(scoring, "log")):
                    adapter.return_value.score.return_value = raw
                    self.assertEqual(scoring.fix_scores({}), expected)
                mem.close.assert_called_once_with()

    def test_exception_and_interruption_close_before_propagating(self):
        for stage in ("repair", "environment", "score", "stats"):
            for error in (RuntimeError("failed"), KeyboardInterrupt()):
                with self.subTest(stage=stage, error=type(error).__name__):
                    mem = mock.Mock()
                    mem.missing_scores.return_value = [{"line_id": "a", "model_id": "m1",
                                                        "src_text": "原文", "text": "译文"}]
                    with (mock.patch.object(tmmem, "open_memory", return_value=mem),
                          mock.patch.object(scoring.best_pipeline, "repair_local") as repair,
                          mock.patch.object(scoring.best_pipeline, "recompute", return_value=0),
                          mock.patch.object(scoring, "prepare_hf_env") as prepare,
                          mock.patch.object(scoring.adapters, "get") as adapter,
                          mock.patch.object(scoring, "log")):
                        adapter.return_value.score.return_value = [0.8]
                        {"repair": repair, "environment": prepare,
                         "score": adapter.return_value.score, "stats": mem.stats}[stage].side_effect = error
                        with self.assertRaises(type(error)):
                            scoring.fix_scores({})
                    mem.close.assert_called_once_with()


class RemoteWireScoreTests(unittest.TestCase):
    def test_nonfinite_scores_become_null_in_wire_payload_but_finite_scores_stay(self):
        captured = []
        rows = [
            {"id": "a", "line_id": "a", "model_id": "m1", "engine": "e", "text": "t", "score": x, "updated_at": 1}
            for x in (float("nan"), float("inf"), float("-inf"), 10 ** 400, 12.5, 0)]

        def fake_post(path, payload):
            captured.append(payload)
            return {"rev": None, "results": [
                {"id": row["id"], "status": "rejected", "reason": "invalid_score", "rev": None}
                for row in rows
            ]}
        with mock.patch.object(remote, "_post", side_effect=fake_post):
            result = remote.push("tr", "m1", rows)
        self.assertEqual(len(result["results"]), len(rows))
        self.assertEqual([row["score"] for row in captured[0]["rows"]],
                         [None, None, None, None, 12.5, 0])
        json.dumps(captured[0], allow_nan=False)
        self.assertTrue(math.isnan(rows[0]["score"]))

    def test_missing_score_and_unknown_rejection_reason_are_not_silently_accepted(self):
        row = {"id": "a", "line_id": "a", "model_id": "m1", "engine": "e", "text": "t"}
        for receipt in [
                {"id": "a", "status": "rejected", "reason": "missing_score", "rev": None},
                {"id": "a", "status": "rejected", "reason": "invalid_score", "rev": "r1"},
        ]:
            with self.subTest(receipt=receipt):
                with mock.patch.object(remote, "_post", return_value={"rev": None, "results": [receipt]}):
                    with self.assertRaises(remote.RemoteError):
                        remote.push("tr", "m1", [row])



class StartupRepairTests(BestLocalBase):
    def _run_to_hf(self, *, child=False, started=False):
        from types import SimpleNamespace

        from videosub.pipelines import main
        from videosub.services import memory as memory_service
        from videosub.services import models_db

        class StopAtHf(Exception):
            pass

        opts = SimpleNamespace(
            memory_report=False, fix_scores=False, clean_work=False, print_models=False,
            files=["unused.mp4"], both=False, video_only=False, srt_only=False,
            engines="", fast=False, polish=None, polish_pct=10.0, no_memory=False,
            recursive=False, child=child,
        )
        events = []
        real_repair = best_pipeline.repair_local

        def startup(*args, **kwargs):
            events.append("startup")
            return started

        def repair(mem):
            events.append("repair")
            return real_repair(mem)

        patches = [
            mock.patch.object(main.db_file, "prepare"),
            mock.patch.object(main.modelhub, "require_roles"),
            mock.patch.object(main.pipelines, "plan_for",
                             return_value=(None, ["hy_mt"], None)),
            mock.patch.object(main.modelhub, "apply"),
            mock.patch.object(main, "translate_model", return_value="/models/fake.gguf"),
            mock.patch.object(models_db, "sync"),
            mock.patch.object(main, "find_tool", return_value="ffmpeg"),
            mock.patch.object(main, "find_ffprobe", return_value="ffprobe"),
            mock.patch.object(main, "_optional_model", return_value=None),
            mock.patch.object(main, "prepare_hf_env", side_effect=StopAtHf),
            mock.patch.object(memory_service, "open_memory", return_value=self.mem),
            mock.patch.object(best_pipeline, "repair_local", side_effect=repair),
            mock.patch("sys.stdout", new=io.StringIO()),
        ]
        with contextlib.ExitStack() as stack:
            startup_mock = stack.enter_context(
                mock.patch.object(sync_remote, "startup", side_effect=startup))
            attach_mock = stack.enter_context(mock.patch.object(sync_remote, "attach"))
            patched = [stack.enter_context(item) for item in patches]
            with self.assertRaises(StopAtHf):
                main.run(opts)
        return events, startup_mock, attach_mock, patched

    def test_parent_repairs_after_startup_even_when_sync_startup_fails(self):
        self.add_line("a")
        self.add_tr("a", "m1", text="越界老译文", score=101.0, rev="R-OLD")
        self.add_best("a", "m1", text="越界旧最佳", score=101.0, rev="RB-OLD")
        events, startup_mock, attach_mock, _ = self._run_to_hf(started=False)
        self.assertEqual(events, ["startup", "repair"])
        startup_mock.assert_called_once()
        attach_mock.assert_not_called()
        self.assertIsNone(self.best_line("a"))
        self.assertEqual(self.tr_line("a")[1:], (None, self.tr_line("a")[2], None))

    def test_child_only_attaches_and_does_not_repair_local_scores_again(self):
        self.add_line("a")
        self.add_tr("a", "m1", text="越界老译文", score=101.0, rev="R-OLD")
        self.add_best("a", "m1", text="越界旧最佳", score=101.0, rev="RB-OLD")
        events, startup_mock, attach_mock, _ = self._run_to_hf(child=True)
        self.assertEqual(events, [])
        startup_mock.assert_not_called()
        attach_mock.assert_called_once_with(self.mem)
        self.assertEqual(self.tr_line("a")[1], 101.0)
        self.assertEqual(self.best_line("a")[3], 101.0)


if __name__ == "__main__":
    unittest.main()
