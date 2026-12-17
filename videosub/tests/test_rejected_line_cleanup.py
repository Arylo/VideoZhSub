"""同步拒收 line 的快照复核、关联数据清理与混合回执回归。"""

from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest import mock

from videosub.pipelines import scoring, sync_remote
from videosub.pipelines.push_remote_reject import RejectRun
from videosub.services import remote
from videosub.tests.test_sync import FakeApi, SyncLocalBase


class RejectedLineCleanupTests(SyncLocalBase):
    def setUp(self):
        super().setUp()
        self.rejects = RejectRun(self.mem, {})

    def add_best(self, lid, model_id="m1", text="最佳译文", score=90.0, rev=None):
        self.mem.db.execute(
            """INSERT INTO best(line_id, engine, model_id, text, score, created_at,
                                 updated_at, rev) VALUES (?,?,?,?,?,?,?,?)""",
            (lid, "e", model_id, text, score, 1.0, 20.0, rev))
        self.mem.db.commit()

    def add_sec(self, lid, model_id="m1"):
        self.mem.db.execute(
            """INSERT INTO tr_sec(line_id, model_id, sec, updated_at, created_at)
               VALUES (?,?,?,?,?)""", (lid, model_id, 0.5, 20.0, 1.0))
        self.mem.db.commit()

    def ids(self, table):
        key = "id" if table == "line" else "line_id"
        return {row[0] for row in self.mem.db.execute(f"SELECT {key} FROM {table}")}

    def test_rejected_lines_delete_every_related_row_after_best_pull(self):
        fake = FakeApi()
        self.use_fake(fake)
        self.add_line("a", "！？")
        self.add_line("b", "有效原文B", lang="EN")
        self.add_line("c", "有效原文C")
        for lid in ("a", "b"):
            for model_id, score in (("m1", 80.0), ("m2", 85.0)):
                self.add_tr(lid, model_id, text="译文" + lid, score=score)
                self.add_sec(lid, model_id)
            self.add_best(lid, model_id="m2", text="译文" + lid, score=85.0)
        self.add_best("c", text="保留的最佳", score=88.0)
        self.assertTrue(sync_remote.startup(self.mem, ["m1", "m2"]))
        fake.CHUNK = 2

        def push(table, mid, rows):
            self.assertEqual(table, "line")
            results = []
            for row in rows:
                lid = row["id"]
                if lid == "a":
                    results.append({"id": lid, "status": "rejected",
                                    "reason": "invalid_source", "rev": None})
                elif lid == "b":
                    results.append({"id": lid, "status": "rejected",
                                    "reason": "invalid_language", "rev": None})
                else:
                    results.append({"id": lid, "status": "written", "rev": "L1"})
            with mock.patch.object(remote, "_post",
                                   return_value={"rev": "L1", "results": results}):
                return remote.push(table, mid, rows)

        fake.push_handler = push
        self.assertEqual(sync_remote.push_lines(self.mem, self.rejects), 1)
        self.assertEqual(len(fake.pushes), 2)
        self.assertEqual(dict(self.mem.db.execute("SELECT id, rev FROM line")),
                         {"a": None, "b": None, "c": "L1"})
        self.assertEqual(set(self.rejects.rejected_lines), {"a", "b"})
        self.assertEqual(self.rejects.rejected_lines["a"]["src_text"], "！？")
        self.assertEqual(len(self.rejects.rejected_lines["b"]), 5)
        # 被拒收的行及其译文本轮都不再推；清理前数据仍在。
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", self.rejects), 0)
        self.assertEqual(len(fake.pushes), 2)
        for table in ("line", "tr", "tr_sec", "best"):
            expected = {"a", "b", "c"} if table in ("line", "best") else {"a", "b"}
            self.assertEqual(self.ids(table), expected, table)

        pulled_at = []

        def pull(table, mid, rev, cursor):
            pulled_at.append(len(self.ids("line")))
            return {"rows": [], "cursor": None, "nextRev": None}

        fake.stat_handler = lambda table, *_: "B1" if table == "best" else None
        fake.pull_handler = pull
        with mock.patch.object(scoring, "rescore_rejected") as rescore:
            self.assertEqual(sync_remote.finish(self.mem, 0, {}, rejects=self.rejects), 0)
            rescore.assert_not_called()
        self.assertEqual(pulled_at, [3])
        self.assertEqual(self.ids("line"), {"c"})
        self.assertEqual(self.ids("tr"), set())
        self.assertEqual(self.ids("tr_sec"), set())
        self.assertEqual(self.ids("best"), {"c"})
        self.assertEqual(self.rejects.rejected_lines, {})
        self.assertEqual(self.rejects.rejected_trs, {})
        self.assertEqual(sync_remote.push_lines(self.mem, self.rejects), 0)
        self.assertEqual(len(fake.pushes), 2)

    def test_snapshot_mismatch_valid_or_confirmed_lines_survive_with_their_rows(self):
        for lid, text in (("a", "🙂"), ("b", "！？"), ("c", "有效C"),
                          ("d", "有效D"), ("e", "🙂")):
            self.add_line(lid, text)
        for lid in ("a", "b", "c", "d", "e"):
            self.add_tr(lid, text="译文" + lid, score=80.0)
            self.add_sec(lid)
            self.add_best(lid, text="译文" + lid, score=80.0)
        snapshots = [row for row in self.mem.pending_lines() if row["id"] != "e"]
        self.mem.db.execute("UPDATE line SET src_text='！？!' WHERE id='b'")
        self.mem.db.execute("UPDATE line SET src_text='有效C改' WHERE id='c'")
        self.mem.db.execute("UPDATE line SET rev='R1' WHERE id='d'")
        self.mem.db.commit()
        self.mem.sync_conflicts = {"line": {"a": "R1"},
                                    "tr:m1": {"a": "T1", "e": "T2"}}

        self.assertEqual(self.mem.purge_rejected_lines(snapshots), ["a"])
        for table in ("line", "tr", "tr_sec", "best"):
            self.assertEqual(self.ids(table), {"b", "c", "d", "e"}, table)
        self.assertEqual(self.mem.sync_conflicts, {"tr:m1": {"e": "T2"}})

    def test_valid_line_rejected_by_server_is_kept_and_retried_next_round(self):
        fake = FakeApi()
        self.use_fake(fake)
        self.add_line("a", "有效原文")
        self.add_tr("a", text="有效译文", score=80.0)
        self.add_sec("a")
        self.add_best("a", text="有效译文", score=80.0)
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))

        def reject(table, mid, rows):
            results = [{"id": row["id"], "status": "rejected",
                        "reason": "invalid_source", "rev": None} for row in rows]
            with mock.patch.object(remote, "_post",
                                   return_value={"rev": None, "results": results}):
                return remote.push(table, mid, rows)

        fake.push_handler = reject
        self.assertEqual(sync_remote.push_lines(self.mem, self.rejects), 0)
        self.assertEqual(set(self.rejects.rejected_lines), {"a"})
        self.assertEqual(sync_remote.finish(self.mem, 0, {}, rejects=self.rejects), 0)
        for table in ("line", "tr", "tr_sec", "best"):
            self.assertEqual(self.ids(table), {"a"}, table)
        self.assertEqual(tuple(self.tr_row("a")), ("有效译文", 80.0, None))
        self.assertEqual(self.rejects.rejected_lines, {})
        # 本轮已拒收的行仍延后；仅下一次启动才清掉延后标记并允许重推。
        self.assertEqual(sync_remote.push_lines(self.mem, self.rejects), 0)
        self.assertEqual(len(fake.pushes), 1)
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        self.assertEqual(self.mem.sync_deferred, set())
        fake.push_handler = lambda table, mid, rows: {
            "rev": "L1", "results": [{"id": row["id"], "status": "written", "rev": "L1"}
                                       for row in rows]}
        self.assertEqual(sync_remote.push_lines(self.mem, self.rejects), 1)
        self.assertEqual(dict(self.mem.db.execute("SELECT id, rev FROM line")), {"a": "L1"})

    def test_cleared_line_skips_its_invalid_score_rescore_while_other_lines_still_get_scores(self):
        fake = FakeApi()
        self.use_fake(fake)
        self.add_line("a", "！？")
        self.add_line("b", "原B")
        self.add_tr("a", text="译文A", score=None)
        self.add_tr("b", text="待补译文B", score=None)
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))

        def push(table, mid, rows):
            results = []
            for row in rows:
                if table == "line" and row["id"] == "b":
                    results.append({"id": "b", "status": "written", "rev": "L1"})
                elif table == "line":
                    results.append({"id": "a", "status": "rejected",
                                    "reason": "invalid_source", "rev": None})
                else:
                    results.append({"id": row["line_id"], "status": "rejected",
                                    "reason": "invalid_score", "rev": None})
            rev = "L1" if table == "line" else None
            with mock.patch.object(remote, "_post",
                                   return_value={"rev": rev, "results": results}):
                return remote.push(table, mid, rows)

        fake.push_handler = push
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", self.rejects), 0)
        self.assertEqual(set(self.rejects.rejected_trs), {("m1", "a"), ("m1", "b")})
        self.assertEqual(sync_remote.push_lines(self.mem, self.rejects), 1)
        score = mock.Mock(return_value=[0.8])
        with mock.patch.object(scoring, "prepare_hf_env"), \
                mock.patch.object(scoring.adapters, "get",
                                  return_value=SimpleNamespace(score=score)):
            sync_remote.finish(self.mem, 0, {}, rejects=self.rejects)
        score.assert_called_once()
        self.assertEqual(score.call_args.args[0], [("原B", "待补译文B")])
        for table in ("line", "tr", "tr_sec", "best"):
            self.assertNotIn("a", self.ids(table), table)
        self.assertEqual(tuple(self.tr_row("b")), ("待补译文B", 80.0, None))
        best = self.mem.db.execute("SELECT line_id, text, score FROM best").fetchall()
        self.assertEqual([tuple(row) for row in best], [("b", "待补译文B", 80.0)])
        self.assertEqual(self.rejects.rejected_trs, {})


if __name__ == "__main__":
    unittest.main()
