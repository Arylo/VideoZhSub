"""本机模型状态回归；只用临时 DB、小文件和替身 catalog。"""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from videosub.services import models_db


class ModelFileState(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.catalog = {
            "sample": {"id": "01AAAAAAAAAAAAAAAAAAAAAAAA", "label": "Sample",
                       "roles": ["translate", "clean"], "status": "ok"},
        }
        self.weight = self.root / "sample.gguf"
        self.weight.write_bytes(b"weight")
        self.found = {"sample": self.weight}
        for patcher in (
            mock.patch.object(models_db.modelhub.catalog, "MODELS", self.catalog),
            mock.patch.object(models_db.modelhub.catalog, "ALIASES",
                              {"sample": "sample", "sample-alias": "sample"}),
            mock.patch.object(models_db.modelhub.resolve, "resolve",
                              side_effect=lambda name: self.found.get(name)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.table = models_db.ModelTable(self.root / "models.db")
        self.addCleanup(self.table.close)
        clock = mock.patch.object(models_db.time, "time", return_value=100)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def row(self):
        return self.table.rows()[0]

    def sync(self, now):
        self.clock.return_value = now
        return self.table.sync()

    def check(self, status, now, **kwargs):
        self.clock.return_value = now
        self.table.record_check("sample", status, **kwargs)

    def assert_times(self, created, updated, synced):
        row = self.row()
        self.assertEqual((row["created_at"], row["updated_at"], row["synced_at"]),
                         (created, updated, synced))

    def test_new_found_is_pending_and_unchanged_scan_only_updates_synced_at(self):
        self.assertEqual(self.sync(100), {"total": 1, "found": 1, "missing": 0})
        self.assertEqual(self.row()["status"], "pending")
        self.assertEqual(self.row()["path"], str(self.weight))
        self.assertEqual(self.row()["bytes"], 6)
        self.assert_times(100, 100, 100)
        self.sync(200)
        self.assert_times(100, 100, 200)

    def test_checks_recover_pending_and_error_without_scan_washing_error(self):
        self.sync(100)
        self.check("ok", 110)
        self.assertEqual(self.row()["status"], "ok")
        self.assert_times(100, 110, 100)
        self.sync(120)
        self.assertEqual(self.row()["status"], "ok")
        self.assert_times(100, 110, 120)
        self.check("error", 130)
        self.sync(140)
        self.assertEqual(self.row()["status"], "error")
        self.assert_times(100, 130, 140)
        self.check("ok", 150)
        self.check("ok", 160, expected_path=str(self.weight))
        self.assertEqual(self.row()["status"], "ok")
        self.assert_times(100, 150, 140)

    def test_missing_then_found_requires_new_check(self):
        self.found["sample"] = None
        self.sync(100)
        self.assertEqual(self.row()["status"], "missing")
        self.assertIsNone(self.row()["path"])
        self.assertIsNone(self.row()["bytes"])
        self.sync(110)
        self.assert_times(100, 100, 110)
        self.found["sample"] = self.weight
        self.sync(120)
        self.assertEqual(self.row()["status"], "pending")
        self.assert_times(100, 120, 120)
        self.check("ok", 130)
        self.found["sample"] = None
        self.sync(140)
        self.assertEqual(self.row()["status"], "missing")
        self.found["sample"] = self.weight
        self.sync(150)
        self.assertEqual(self.row()["status"], "pending")

    def test_path_and_size_changes_downgrade_ok_to_pending(self):
        self.sync(100)
        self.check("ok", 110)
        replacement = self.root / "replacement.gguf"
        replacement.write_bytes(b"weight")
        self.found["sample"] = replacement
        self.sync(120)
        self.assertEqual(self.row()["status"], "pending")
        self.assert_times(100, 120, 120)
        self.check("ok", 130)
        replacement.write_bytes(b"larger weight")
        self.sync(140)
        self.assertEqual(self.row()["status"], "pending")
        self.assertEqual(self.row()["bytes"], 13)
        self.assert_times(100, 140, 140)

    def test_catalog_disabled_stays_disabled_and_reenabled_only_pending(self):
        self.sync(100)
        self.check("ok", 110)
        self.catalog["sample"]["status"] = "disabled"
        self.sync(120)
        self.assertEqual(self.row()["status"], "disabled")
        self.sync(130)
        self.assert_times(100, 120, 130)
        self.catalog["sample"]["status"] = "ok"
        self.sync(140)
        self.assertEqual(self.row()["status"], "pending")
        self.assert_times(100, 140, 140)

    def test_reenabled_missing_model_is_pending_before_next_scan(self):
        self.catalog["sample"]["status"] = "disabled"
        self.sync(100)
        self.catalog["sample"]["status"] = "ok"
        self.found["sample"] = None
        self.sync(110)
        self.assertEqual(self.row()["status"], "pending")
        self.sync(120)
        self.assertEqual(self.row()["status"], "missing")
        self.assert_times(100, 120, 120)

    def test_removed_catalog_model_is_retained_and_disabled_idempotently(self):
        self.sync(100)
        self.catalog.clear()
        self.sync(110)
        self.assertEqual(self.row()["status"], "disabled")
        self.assertEqual(self.row()["id"], "01AAAAAAAAAAAAAAAAAAAAAAAA")
        self.sync(120)
        self.assert_times(100, 110, 100)

    def test_automatic_candidates_only_ok_and_check_candidates_include_failures(self):
        self.sync(100)
        for status in ("pending", "error", "missing", "disabled", "ok"):
            with self.subTest(status=status):
                with self.table.db:
                    self.table.db.execute(
                        "UPDATE model_file SET status=?, is_fast=1 WHERE name=?",
                        (status, "sample"))
                automatic = ["sample"] if status == "ok" else []
                self.assertEqual(self.table.translate_engines(), automatic)
                self.assertEqual(self.table.clean_engines(), automatic)
                self.assertEqual(self.table.fast_engines(), automatic)
                self.assertEqual(self.table.check_engines(),
                                 [] if status == "disabled" else ["sample"])
        with self.table.db:
            self.table.db.execute("UPDATE model_file SET path=NULL")
        self.assertEqual(self.table.translate_engines(), [])
        self.assertEqual(self.table.clean_engines(), [])
        self.assertEqual(self.table.fast_engines(), [])

    def test_set_fast_updates_only_actual_changes(self):
        self.sync(100)
        self.check("ok", 110)
        self.clock.return_value = 120
        self.assertEqual(self.table.set_fast(["sample"]), ["sample"])
        self.assert_times(100, 120, 100)
        self.clock.return_value = 130
        self.assertEqual(self.table.set_fast(["sample-alias"]), ["sample"])
        self.assert_times(100, 120, 100)
        self.clock.return_value = 140
        self.assertEqual(self.table.set_fast([]), [])
        self.assert_times(100, 140, 100)
        self.clock.return_value = 150
        self.table.set_fast([])
        self.assert_times(100, 140, 100)

    def test_record_check_rejects_changed_path_size_and_expected_path(self):
        self.sync(100)
        before = self.row()
        replacement = self.root / "replacement.gguf"
        replacement.write_bytes(b"weight")
        for status in ("ok", "error"):
            for change in ("path", "size", "expected_path", "missing"):
                with self.subTest(status=status, change=change):
                    self.weight.write_bytes(b"weight")
                    self.found["sample"] = self.weight
                    kwargs = {}
                    if change == "path":
                        self.found["sample"] = replacement
                    elif change == "size":
                        self.weight.write_bytes(b"changed weight")
                    elif change == "expected_path":
                        kwargs["expected_path"] = str(replacement)
                    else:
                        self.found["sample"] = None
                    with self.assertRaisesRegex(ValueError, "模型文件已变化"):
                        self.check(status, 110, **kwargs)
                    self.assertEqual(self.row(), before)

    def test_record_check_missing_requires_absent_file_and_preserves_scan_time(self):
        self.sync(100)
        with self.assertRaisesRegex(ValueError, "模型文件仍存在"):
            self.check("missing", 110)
        self.found["sample"] = None
        self.check("missing", 120)
        self.assertEqual(self.row()["status"], "missing")
        self.assertIsNone(self.row()["path"])
        self.assertIsNone(self.row()["bytes"])
        self.assert_times(100, 120, 100)
        self.check("missing", 130)
        self.assert_times(100, 120, 100)

    def test_record_check_rejects_unscanned_invalid_and_disabled_models(self):
        with self.assertRaisesRegex(ValueError, "尚未扫描入库"):
            self.check("ok", 90)
        self.sync(100)
        before = self.row()
        for status in ("pending", "disabled", "unknown"):
            with self.subTest(status=status), self.assertRaises(ValueError):
                self.check(status, 110)
        self.assertEqual(self.row(), before)
        self.catalog["sample"]["status"] = "disabled"
        for status in ("ok", "error", "missing"):
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, "已停用"):
                self.check(status, 120)
        self.assertEqual(self.row(), before)
        self.sync(130)
        self.catalog["sample"]["status"] = "ok"
        with self.assertRaisesRegex(ValueError, "已停用"):
            self.check("ok", 140)
        self.sync(150)
        self.clock.return_value = 160
        self.table.record_check("sample-alias", "ok", expected_path=str(self.weight))
        self.assertEqual(self.row()["status"], "ok")
        self.assert_times(100, 160, 150)

    def test_old_check_cannot_approve_replacement_after_concurrent_scan(self):
        self.sync(100)
        before = self.row()
        self.weight.write_bytes(b"replacement weight")
        self.sync(110)
        for expected in ({"expected_updated_at": before["updated_at"]},
                         {"expected_bytes": before["bytes"]}):
            with self.subTest(expected=expected), self.assertRaisesRegex(ValueError, "已变化"):
                self.table.record_check("sample", "ok",
                                        expected_path=before["path"], **expected)
        self.assertEqual(self.row()["status"], "pending")

    def test_scan_holds_write_lock_before_reading_status(self):
        self.sync(100)
        self.check("ok", 110)
        ready = threading.Event()
        go = threading.Event()
        checking = threading.Event()
        finished = threading.Event()
        errors = []
        observed = []
        def check_in_other_connection():
            try:
                with models_db.ModelTable(self.table.path) as other:
                    ready.set()
                    if not go.wait(3):
                        raise TimeoutError("扫描未触发并发体检")
                    checking.set()
                    other.record_check("sample", "error")
            except BaseException as exc:
                errors.append(exc)
            finally:
                finished.set()
        def scan_trace(sql):
            if sql.startswith("INSERT INTO model (") and not observed:
                go.set()
                observed.append((checking.wait(2), finished.wait(0.05)))
        worker = threading.Thread(target=check_in_other_connection)
        worker.start()
        self.assertTrue(ready.wait(3))
        self.table.db.set_trace_callback(scan_trace)
        try:
            self.sync(120)
        finally:
            self.table.db.set_trace_callback(None)
            go.set()
            worker.join(3)
        self.assertEqual(observed, [(True, False)])
        self.assertTrue(finished.is_set())
        self.assertEqual(errors, [])
        self.assertEqual(self.row()["status"], "error")


if __name__ == "__main__":
    unittest.main()
