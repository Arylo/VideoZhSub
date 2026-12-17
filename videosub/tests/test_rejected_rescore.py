"""拒收译文拉取 best 后清理或补分，最后统一重算；本轮延后。"""

from types import SimpleNamespace
from unittest import mock

from videosub.pipelines import best as best_pipeline, scoring, sync_remote
from videosub.pipelines.push_remote_reject import RejectRun
from videosub.tests.test_sync import FakeApi, SyncLocalBase


class RejectedRescoreTests(SyncLocalBase):
    def setUp(self):
        super().setUp()
        self.fake = FakeApi()
        self.use_fake(self.fake)
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.rejects = RejectRun(self.mem, {})
        self.fake.push_handler = self._push
        patcher = mock.patch.object(scoring, "prepare_hf_env")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _push(self, table, model_id, rows):
        results = [{"id": r["line_id"], "status": "rejected", "reason": "invalid_score", "rev": None}
                   if r["score"] is None else
                   {"id": r["line_id"], "status": "written", "rev": "P1"} for r in rows]
        return {"rev": "P1" if any(r["rev"] for r in results) else None, "results": results}

    def _missing(self, lid="a", model="m1"):
        if not self.mem.db.execute("SELECT 1 FROM line WHERE id=?", (lid,)).fetchone():
            self.add_line(lid)
        self.add_tr(lid, model_id=model, score=None)
        return {"line_id": lid, "model_id": model, "text": "本地译文", "updated_at": 20.0}

    def _adapter(self, result):
        score = mock.Mock(side_effect=result) if callable(result) else mock.Mock(return_value=result)
        patcher = mock.patch.object(scoring.adapters, "get", return_value=SimpleNamespace(score=score))
        patcher.start()
        self.addCleanup(patcher.stop)
        return score

    def test_best_is_pulled_before_scoring_and_next_startup_allows_push(self):
        self._missing()
        self._missing("untouched")
        events = []
        self.fake.push_handler = lambda table, mid, rows: (events.append("push") or self._push(table, mid, rows))
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", self.rejects), 0)
        # 只给一条已拒绝记录补分；其它历史缺分记录不应被全库扫描。
        self.rejects.rejected_trs.pop(("m1", "untouched"))
        self.fake.stat_handler = lambda table, mid, rev: "B1" if table == "best" else None
        def pull(table, mid, rev, cursor):
            events.append("pull-best")
            return {"rows": [{"line_id": "a", "engine": "old", "model_id": "old",
                              "text": "远端最佳", "score": 1.0, "created_at": 1.0, "updated_at": 2.0}],
                    "cursor": None, "nextRev": None}
        self.fake.pull_handler = pull
        def score(pairs, cfg, batch):
            events.append("score")
            self.assertEqual(pairs, [("原文", "本地译文")])
            self.assertEqual(self.mem.db.execute("SELECT text FROM best").fetchone()[0], "远端最佳")
            return [0.8]
        adapter = self._adapter(score)
        self.assertEqual(sync_remote.finish(self.mem, 0, rejects=self.rejects), 1)
        self.assertEqual(events, ["push", "pull-best", "score"])
        self.assertEqual(tuple(self.tr_row("a")), ("本地译文", 80.0, None))
        self.assertIsNone(self.tr_row("untouched")[1])
        self.assertEqual(tuple(self.mem.db.execute("SELECT text, score, rev FROM best").fetchone()),
                         ("本地译文", 80.0, None))
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", self.rejects), 0)
        self.assertEqual(len(self.fake.pushes), 1)
        # 后续视频拉到新 best，最终本地仍要包含此前的补分结果。
        self.fake.stat_handler = lambda table, mid, rev: "B2" if table == "best" else None
        self.mem.tr_written = False
        with mock.patch.object(best_pipeline, "recompute",
                               wraps=best_pipeline.recompute) as recompute:
            self.assertEqual(sync_remote.finish(
                self.mem, float("inf"), rejects=self.rejects), 1)
        recompute.assert_called_once_with(self.mem, {"a"})
        self.assertEqual(self.mem.db.execute("SELECT score FROM best").fetchone()[0], 80.0)
        adapter.assert_called_once()
        self.fake.stat_handler = lambda *args: None
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", self.rejects), 1)
        self.assertEqual(self.tr_row("a")[2], "P1")

    def test_zero_score_and_exact_snapshot_filter(self):
        item = self._missing()
        self._missing("other")
        adapter = self._adapter([0.0])
        with mock.patch.object(best_pipeline, "recompute") as recompute:
            self.assertEqual(scoring.rescore_rejected(self.mem, [item], {}), ["a"])
        recompute.assert_not_called()
        self.assertEqual(self.tr_row("a")[1], 0.0)
        self.assertIsNone(self.tr_row("other")[1])
        self.assertEqual(self.rejects.rescored, set())
        self.assertEqual(scoring.rescore_rejected(self.mem, [item], {}), [])
        adapter.assert_called_once()

    def test_remote_best_without_local_model_is_kept_when_higher_or_equal(self):
        for remote_score in (80.0, 95.0):
            with self.subTest(remote_score=remote_score):
                lid = str(remote_score)
                self._missing(lid)
                sync_remote.push_trs(self.mem, "m1", self.rejects)
                self.fake.stat_handler = lambda *args: "B" + lid
                self.fake.pull_handler = lambda *args: {"rows": [{
                    "line_id": lid, "engine": "remote-only", "model_id": "remote-only",
                    "text": "远端高分", "score": remote_score, "created_at": 1.0, "updated_at": 2.0}],
                    "cursor": None, "nextRev": None}
                self._adapter([0.8])
                sync_remote.finish(self.mem, 0, rejects=self.rejects)
                self.assertEqual(tuple(self.mem.db.execute(
                    "SELECT text, score, rev FROM best WHERE line_id=?", (lid,)).fetchone()),
                    ("远端高分", remote_score, "B" + lid))
                self.assertEqual(self.tr_row(lid)[1], 80.0)
                # 后续视频的远端 best 更高，之前的补分也不能把它降级。
                self.fake.stat_handler = lambda *args: "NEW" + lid
                remote_score = 99.0
                self.mem.tr_written = True
                sync_remote.finish(self.mem, 0, rejects=self.rejects)
                self.assertEqual(self.mem.db.execute(
                    "SELECT score FROM best WHERE line_id=?", (lid,)).fetchone()[0], 99.0)

    def test_bad_or_short_scores_do_not_write_or_stop_sync(self):
        self._missing()
        sync_remote.push_trs(self.mem, "m1", self.rejects)
        for result in (None, [], [0.4, 0.5], [float("nan")], [float("inf")], ["bad"], [-0.01], [1.01]):
            with self.subTest(result=result), mock.patch.object(scoring.adapters, "get",
                    return_value=SimpleNamespace(score=lambda *args: result)):
                item = dict(self.rejects.rejected_trs[("m1", "a")])
                self.assertEqual(scoring.rescore_rejected(self.mem, [item], {}), [])
                self.assertIsNone(self.tr_row("a")[1])
        self._adapter(lambda *args: (_ for _ in ()).throw(RuntimeError("score failed")))
        sync_remote.finish(self.mem, 0, rejects=self.rejects)
        self.assertTrue(self.mem.transport_ok)
        self.assertFalse(self.mem.push_failed)
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", self.rejects), 0)
        self.assertEqual(len(self.fake.pushes), 1)

    def test_score_is_not_written_to_changed_record(self):
        for field, value in (("text", "另一版"), ("updated_at", 99.0), ("score", 92.0), ("rev", "REMOTE")):
            with self.subTest(field=field):
                lid = field
                item = self._missing(lid)
                def score(*args):
                    with self.mem.conn:
                        self.mem.db.execute(f"UPDATE tr SET {field}=? WHERE line_id=?", (value, lid))
                    return [0.7]
                with mock.patch.object(scoring.adapters, "get", return_value=SimpleNamespace(score=score)):
                    self.assertEqual(scoring.rescore_rejected(self.mem, [item], {}), [])
                self.assertEqual(self.mem.db.execute(f"SELECT {field} FROM tr WHERE line_id=?",
                                                    (lid,)).fetchone()[0], value)
                if field != "score":
                    self.assertIsNone(self.tr_row(lid)[1])

    def test_invalid_score_does_not_shift_other_rows(self):
        items = [self._missing(lid) for lid in ("a", "b", "c")]
        self._adapter([0.6, float("nan"), 0.9])
        self.assertEqual(scoring.rescore_rejected(self.mem, items, {}), ["a", "c"])
        self.assertEqual([self.tr_row(lid)[1] for lid in ("a", "b", "c")], [60.0, None, 90.0])

    def test_invalid_score_is_rejected_then_rescored_and_deferred_for_this_round(self):
        self.add_line("a")
        self.add_tr("a", score=101.0)
        # 另一个模型的越界译文也不能被自动重算选为 best。
        self.add_tr("a", model_id="m2", score=101.0, text="另一条越界译文")
        self.mem.save_best([("原文", "ja", "zh", {
            "engine": "e", "model_id": "m1", "text": "本地译文", "score": 101.0})])
        self.mem.db.execute(
            "INSERT INTO best(line_id, engine, model_id, text, score, created_at, updated_at) "
            "VALUES ('a', 'e', 'm1', '本地译文', 101.0, 1.0, 1.0)")
        self.mem.db.commit()
        self.assertEqual(self.mem.db.execute(
            "SELECT score FROM best WHERE line_id='a'").fetchone()[0], 101.0)
        def push(table, mid, rows):
            self.assertEqual([row["score"] for row in rows], [101.0])
            return {"rev": None, "results": [{"id": "a", "status": "rejected",
                    "reason": "invalid_score", "rev": None}]}
        self.fake.push_handler = push
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", self.rejects), 0)
        self.assertEqual(self.mem.sync_deferred, {("m1", "a")})
        self.assertEqual(self.rejects.rejected_trs[("m1", "a")]["score"], 101.0)
        self._adapter([0.9])
        self.assertEqual(sync_remote.finish(self.mem, 0, rejects=self.rejects), 0)
        self.assertEqual(self.tr_row("a")[1], 90.0)
        self.assertEqual(tuple(self.mem.db.execute(
            "SELECT text, score FROM best WHERE line_id='a'").fetchone()),
                         ("本地译文", 90.0))
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", self.rejects), 0)
        self.assertEqual(len(self.fake.pushes), 1)
        # 下一轮启动才清空延后集合；补出来的有效分可推送。
        self.fake.push_handler = self._push
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", self.rejects), 1)
        self.assertEqual(self.tr_row("a")[2], "P1")

    def test_full_deferred_pages_do_not_hide_later_rows(self):
        self.fake.CHUNK = 2
        for lid in ("a", "b", "c", "d", "e"):
            self._missing(lid)
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", self.rejects), 0)
        self.assertEqual(len(self.fake.pushes), 3)
        self.add_line("z")
        self.add_tr("z", score=90.0)
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", self.rejects), 1)
        self.assertEqual([r["line_id"] for r in self.fake.pushes[-1][2]], ["z"])

    def test_failed_best_pull_does_not_start_scoring(self):
        self._missing()
        sync_remote.push_trs(self.mem, "m1", self.rejects)
        self.fake.stat_handler = lambda *args: (_ for _ in ()).throw(RuntimeError("offline"))
        score = self._adapter([0.9])
        self.assertEqual(sync_remote.finish(self.mem, 0, rejects=self.rejects), 0)
        score.assert_not_called()
        self.assertTrue(self.mem.push_failed)
        self.assertIsNone(self.tr_row("a")[1])

    def _invalid(self, lid="bad"):
        self.add_line(lid)
        self.add_tr(lid, text="🙂！？", score=None)
        self.mem.db.execute(
            "INSERT INTO tr_sec(line_id, model_id, sec, updated_at) VALUES (?, 'm1', 1, 20)",
            (lid,))
        self.mem.db.execute(
            "INSERT INTO best(line_id, engine, model_id, text, score, created_at, updated_at) "
            "VALUES (?, 'e', 'm1', '🙂！？', 99, 1, 20)", (lid,))
        self.mem.db.commit()

    def _mixed_push(self, table, mid, rows):
        return {"rev": None, "results": [
            {"id": row["line_id"], "status": "rejected", "rev": None,
             "reason": "invalid_translation" if row["text"] == "🙂！？" else "invalid_score"}
            for row in rows]}

    def test_mixed_rejections_pull_then_purge_then_score_then_recompute_once(self):
        self._invalid()
        self._missing("score")
        self.fake.push_handler = self._mixed_push
        events = []
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", self.rejects), 0)
        self.assertEqual(self.mem.sync_deferred, {("m1", "bad"), ("m1", "score")})
        self.assertEqual({item["reason"] for item in self.rejects.rejected_trs.values()},
                         {"invalid_translation", "invalid_score"})
        self.fake.stat_handler = lambda *args: "B1"
        def pull(*args):
            events.append("pull")
            self.assertIsNotNone(self.tr_row("bad"))
            return {"rows": [], "cursor": None, "nextRev": None}
        self.fake.pull_handler = pull
        purge = self.mem.purge_invalid_translations
        def clear(items):
            events.append("purge")
            self.assertEqual([item["line_id"] for item in items], ["bad"])
            return purge(items)
        def score(pairs, *args):
            events.append("score")
            self.assertIsNone(self.tr_row("bad"))
            self.assertEqual(pairs, [("原文", "本地译文")])
            # best 在清理与补分均结束之前保持原样。
            self.assertEqual(self.mem.best_row("bad")["text"], "🙂！？")
            return [0.8]
        self._adapter(score)
        recompute = best_pipeline.recompute
        def choose(mem, lines):
            events.append("recompute")
            self.assertEqual(lines, {"bad", "score"})
            self.assertEqual(self.tr_row("score")[1], 80.0)
            return recompute(mem, lines)
        with mock.patch.object(self.mem, "purge_invalid_translations", side_effect=clear), \
                mock.patch.object(best_pipeline, "recompute", side_effect=choose) as run:
            self.assertEqual(sync_remote.finish(self.mem, 0, rejects=self.rejects), 0)
        self.assertEqual(events, ["pull", "purge", "score", "recompute"])
        run.assert_called_once()
        self.assertIsNone(self.mem.best_row("bad"))
        self.assertEqual(self.mem.best_row("score")["score"], 80.0)
        self.assertIsNone(self.mem.db.execute(
            "SELECT 1 FROM tr_sec WHERE line_id='bad'").fetchone())
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", self.rejects), 0)
        self.assertEqual(len(self.fake.pushes), 1)

    def test_invalid_translation_only_is_deleted_without_loading_scorer(self):
        self._invalid()
        self.fake.push_handler = self._mixed_push
        sync_remote.push_trs(self.mem, "m1", self.rejects)
        with mock.patch.object(scoring.adapters, "get") as adapter, \
                mock.patch.object(best_pipeline, "recompute",
                                  wraps=best_pipeline.recompute) as recompute:
            sync_remote.finish(self.mem, 0, rejects=self.rejects)
        adapter.assert_not_called()
        recompute.assert_called_once_with(self.mem, {"bad"})
        self.assertIsNone(self.tr_row("bad"))
        self.assertIsNone(self.mem.best_row("bad"))

    def test_score_exception_still_recomputes_after_purge_and_keeps_remote_best(self):
        self._invalid()
        self._invalid("remote")
        self._missing("score")
        self.add_tr("score", model_id="m2", text="剩余有效候选", score=70.0)
        self.mem.db.execute(
            "INSERT INTO best(line_id, engine, model_id, text, score, created_at, updated_at) "
            "VALUES ('score', 'e', 'm1', '本地译文', 101, 1, 20)")
        self.mem.db.commit()
        self.fake.push_handler = self._mixed_push
        sync_remote.push_trs(self.mem, "m1", self.rejects)
        self.fake.stat_handler = lambda *args: "B1"
        self.fake.pull_handler = lambda *args: {"rows": [{
            "line_id": "remote", "engine": "other", "model_id": "other",
            "text": "有效远端", "score": 95.0, "created_at": 1.0, "updated_at": 2.0}],
            "cursor": None, "nextRev": None}
        self._adapter(lambda *args: (_ for _ in ()).throw(RuntimeError("score failed")))
        with mock.patch.object(best_pipeline, "recompute",
                               wraps=best_pipeline.recompute) as recompute:
            self.assertEqual(sync_remote.finish(self.mem, 0, rejects=self.rejects), 1)
        recompute.assert_called_once_with(self.mem, {"bad", "remote", "score"})
        self.assertIsNone(self.mem.best_row("bad"))
        self.assertEqual(self.mem.best_row("remote")["text"], "有效远端")
        self.assertIsNone(self.tr_row("score")[1])
        self.assertEqual(self.mem.best_row("score")["text"], "剩余有效候选")
        self.assertTrue(self.mem.transport_ok)
        self.assertFalse(self.mem.push_failed)

    def test_changed_rejected_snapshots_survive_and_still_recompute_best(self):
        for lid in ("text", "updated_at", "rev"):
            self._invalid(lid)
        self.fake.push_handler = self._mixed_push
        sync_remote.push_trs(self.mem, "m1", self.rejects)
        with self.mem.conn:
            self.mem.db.execute("UPDATE tr SET text='有效新译文', score=85 WHERE line_id='text'")
            self.mem.db.execute("UPDATE tr SET updated_at=99 WHERE line_id='updated_at'")
            self.mem.db.execute("UPDATE tr SET rev='R1' WHERE line_id='rev'")
        with mock.patch.object(scoring.adapters, "get") as adapter, \
                mock.patch.object(best_pipeline, "recompute",
                                  wraps=best_pipeline.recompute) as recompute:
            sync_remote.finish(self.mem, 0, rejects=self.rejects)
        adapter.assert_not_called()
        recompute.assert_called_once_with(self.mem, {"text", "updated_at", "rev"})
        for lid in ("text", "updated_at", "rev"):
            self.assertIsNotNone(self.tr_row(lid))
            self.assertIsNotNone(self.mem.db.execute(
                "SELECT 1 FROM tr_sec WHERE line_id=?", (lid,)).fetchone())
        self.assertEqual(self.mem.best_row("text")["text"], "有效新译文")
        self.assertIsNone(self.mem.best_row("updated_at"))
        self.assertIsNone(self.mem.best_row("rev"))
