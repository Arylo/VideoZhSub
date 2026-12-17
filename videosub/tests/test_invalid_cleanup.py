"""历史无效译文SQL清理：关联删除、快照保护、事务回滚。"""

from videosub.pipelines import best
from videosub.tests.test_best import BestLocalBase


class InvalidCleanupTests(BestLocalBase):
    def add_sec(self, lid, mid="m1"):
        self.mem.db.execute("INSERT INTO tr_sec(line_id,model_id,sec,updated_at) VALUES (?,?,1,1)", (lid, mid))
        self.mem.db.commit()

    def test_history_cleanup_preserves_valid_missing_scores_and_other_models(self):
        for lid in ("bad", "empty", "good"):
            self.add_line(lid)
        self.add_tr("bad", text="！？🙂", score=100, rev="OLD")
        self.add_sec("bad")
        self.add_tr("bad", "m2", text="有效候选", score=60)
        self.add_sec("bad", "m2")
        self.add_tr("empty", text=" \t", score=None)
        self.add_sec("empty")
        self.add_tr("good", text="有效缺分", score=None)
        self.add_sec("good")
        self.add_best("bad", text="！？", score=100)
        self.add_best("empty", text="🙂", score=100)
        self.assertEqual(best.repair_local(self.mem), 2)
        self.assertIsNone(self.tr_line("bad"))
        self.assertIsNone(self.tr_line("empty"))
        self.assertEqual(self.best_line("bad")[2:4], ("有效候选", 60.0))
        self.assertIsNone(self.best_line("empty"))
        self.assertEqual(self.tr_line("good")[0], "有效缺分")
        self.assertEqual([tuple(r) for r in self.mem.db.execute("SELECT line_id,model_id FROM tr_sec ORDER BY line_id")], [("bad", "m2"), ("good", "m1")])
        self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM line").fetchone()[0], 3)
        self.assertEqual(best.repair_local(self.mem), 0)

    def test_targeted_cleanup_requires_matching_pending_snapshot(self):
        items = []
        for lid in ("delete", "text", "time", "rev", "valid"):
            self.add_line(lid)
            text = "有效" if lid == "valid" else "！？"
            self.add_tr(lid, text=text, score=90)
            self.add_sec(lid)
            items.append({"line_id": lid, "model_id": "m1", "text": text, "updated_at": 20.0})
        self.mem.db.execute("UPDATE tr SET text='后来有效' WHERE line_id='text'")
        self.mem.db.execute("UPDATE tr SET updated_at=21 WHERE line_id='time'")
        self.mem.db.execute("UPDATE tr SET rev='NEW' WHERE line_id='rev'")
        self.mem.db.commit()
        self.assertEqual(self.mem.purge_invalid_translations(items), ["delete"])
        for lid in ("text", "time", "rev", "valid"):
            self.assertIsNotNone(self.tr_line(lid))
        self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM tr_sec").fetchone()[0], 4)
        self.assertEqual(self.mem.purge_invalid_translations(items), [])

    def test_delete_failure_rolls_back_translation_and_timing(self):
        self.add_line("bad")
        self.add_tr("bad", text="！？", score=90)
        self.add_sec("bad")
        self.mem.db.execute("CREATE TRIGGER reject_delete BEFORE DELETE ON tr BEGIN SELECT RAISE(ABORT, 'injected'); END")
        self.mem.db.commit()
        self.assertEqual(self.mem.purge_invalid_translations(), [])
        self.assertIsNotNone(self.tr_line("bad"))
        self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM tr_sec").fetchone()[0], 1)

    def test_cleanup_batch_is_not_limited_by_sql_bound_parameters(self):
        with self.mem.conn:
            self.mem.db.executemany(
                "INSERT INTO tr(line_id,model_id,engine,text,score,updated_at) VALUES (?,'m1','e','！？',90,1)",
                [(str(i),) for i in range(1100)])
            self.mem.db.executemany(
                "INSERT INTO tr_sec(line_id,model_id,sec,updated_at) VALUES (?,'m1',1,1)",
                [(str(i),) for i in range(1100)])
        self.assertEqual(len(self.mem.purge_invalid_translations()), 1100)
        self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM tr").fetchone()[0], 0)
        self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM tr_sec").fetchone()[0], 0)
