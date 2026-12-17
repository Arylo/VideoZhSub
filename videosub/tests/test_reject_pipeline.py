"""拒收运行态的入账与结算边界：不改库，不加载模型。"""

from unittest import mock

from videosub.pipelines import best, scoring
from videosub.pipelines.push_remote_reject import RejectRun
from videosub.tests.test_sync import SyncLocalBase


class RejectRunTests(SyncLocalBase):
    def test_record_validates_reason_and_keeps_submission_snapshot(self):
        run = RejectRun(self.mem, {})
        row = {"id": "a", "src_text": "原文", "src_lang": "ja",
               "tgt_lang": "zh", "created_at": 1.0}
        run.record_line(row, "invalid_source")
        row["src_text"] = "changed"
        self.assertEqual(run.rejected_lines["a"]["src_text"], "原文")
        self.assertNotIn("reason", run.rejected_lines["a"])

        tr = {"line_id": "a", "text": "译文", "updated_at": 2.0}
        run.record_tr("m1", tr, "invalid_score")
        self.assertEqual(run.rejected_trs[("m1", "a")],
                         {"line_id": "a", "text": "译文", "updated_at": 2.0,
                          "model_id": "m1", "reason": "invalid_score"})
        with self.assertRaises(ValueError):
            run.record_line(row, "invalid_score")
        with self.assertRaises(ValueError):
            run.record_tr("m1", tr, "invalid_source")
        self.assertTrue(run.has_work())

    def test_settle_drains_pending_and_forgets_rescored_lines_after_line_purge(self):
        self.add_line("a")
        self.add_tr("a", score=None)
        run = RejectRun(self.mem, {})
        run.record_tr("m1", {"line_id": "a", "text": "本地译文", "updated_at": 1.0},
                      "invalid_score")
        with mock.patch.object(scoring, "rescore_rejected",
                               return_value=["a"]) as rescore, \
                mock.patch.object(best, "recompute") as recompute:
            result = run.settle()
        rescore.assert_called_once()
        recompute.assert_called_once_with(self.mem, {"a"})
        self.assertEqual(run.rejected_trs, {})
        self.assertEqual(run.rescored, {"a"})
        self.assertTrue(run.has_work())
        self.assertEqual(result["rescored_lines"], ["a"])
        self.assertEqual(result["affected_lines"], ["a"])

        run.record_line({"id": "a", "src_text": "旧原文", "src_lang": "ja",
                         "tgt_lang": "zh", "created_at": 1.0}, "invalid_source")
        with mock.patch.object(self.mem, "purge_rejected_lines",
                               return_value=["a"]), \
                mock.patch.object(scoring, "rescore_rejected") as rescore_again, \
                mock.patch.object(best, "recompute") as recompute_again:
            result = run.settle()
        rescore_again.assert_not_called()
        recompute_again.assert_called_once_with(self.mem, set())
        self.assertEqual(run.rescored, set())
        self.assertFalse(run.has_work())
        self.assertEqual(result["cleared_lines"], ["a"])
        self.assertEqual(result["rescored_lines"], [])
        self.assertEqual(result["affected_lines"], [])
