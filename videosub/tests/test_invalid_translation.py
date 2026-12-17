"""无效译文的统一判定、落库守卫、补分与普通翻译回归；不加载真模型。"""

import hashlib
from copy import deepcopy
import unittest
from types import SimpleNamespace
from unittest import mock

from videosub.modelhub import catalog, fingerprint
from videosub.pipelines import best, scoring, sync_remote
from videosub.pipelines.push_remote_reject import RejectRun
from videosub.services import memory as tmmem, remote
from videosub.tests.test_best import BestLocalBase
from videosub.tests.test_sync import FakeApi, SyncLocalBase
from videosub.utils.text import valid_translation


class TranslationValidityTests(unittest.TestCase):
    def test_unicode_letters_and_numbers_are_valid_but_symbols_are_not(self):
        for value in ("中文", "你好！", "かなカナ", "こんにちは……", "한국어",
                      "Русский", "العربية", "ภาษาไทย", "हिन्दी", "Hello",
                      "123", "１２３", "١٢٣", "Ⅷ", "²", "🙂中！"):
            with self.subTest(value=value):
                self.assertTrue(valid_translation(value))
        for value in (None, 123, True, [], {}, "", " \t\n", "　", "！？…—", "★+=©", "🙂🎉", "\u200d\ufe0f"):
            with self.subTest(value=value):
                self.assertFalse(valid_translation(value))

    def test_fingerprints_are_computed_from_inputs_without_manual_version(self):
        with mock.patch.object(fingerprint, "_translate_engines", return_value=[]), \
                mock.patch.object(fingerprint, "_clean_engines", return_value=[]), \
                mock.patch.object(fingerprint, "clean_engines", return_value=[]):
            expected = hashlib.sha1(b"zh||[]|{}||[]|{}|strict|{}").hexdigest()[:16]
            self.assertEqual(fingerprint.translate_fingerprint({}), expected)
            self.assertEqual(fingerprint.translate_fingerprint({}), expected)
            self.assertEqual(fingerprint.clean_fingerprint({}),
                             hashlib.sha1(b"|[]|{}|True|strict").hexdigest()[:16])

    def test_fingerprint_is_stable_and_changes_with_existing_material_inputs(self):
        cfg = {"translate": {"engines": ["hy_mt", "nllb"], "target_lang": "zh",
                             "prompts": {"hy_mt": {"system": "a", "user": "b"}}},
               "llm": {"clean_fuse": "strict"}}
        meta = {"status": "ok", "options": {"batch_size": 4}, "prompt": {"system": "a"}}
        with mock.patch.object(fingerprint, "clean_engines", return_value=[]), \
                mock.patch.object(fingerprint.catalog, "meta", return_value=meta):
            original = fingerprint.translate_fingerprint(cfg)
            same = deepcopy(cfg)
            same["translate"]["prompts"]["hy_mt"] = {"user": "b", "system": "a"}
            self.assertEqual(fingerprint.translate_fingerprint(same), original)
            for section, key, value in (("translate", "target_lang", "ja"),
                    ("translate", "engines", ["nllb", "hy_mt"]),
                    ("translate", "prompts", {"hy_mt": {"system": "changed"}}),
                    ("llm", "clean_fuse", "loose")):
                changed = deepcopy(cfg)
                changed[section][key] = value
                self.assertNotEqual(fingerprint.translate_fingerprint(changed), original)
            for key, value in (("status", "disabled"), ("options", {"batch_size": 8}),
                               ("prompt", {"system": "changed"})):
                with mock.patch.object(fingerprint.catalog, "meta", return_value={**meta, key: value}):
                    self.assertNotEqual(fingerprint.translate_fingerprint(cfg), original)


class InvalidTranslationMemoryTests(BestLocalBase):
    def snapshot(self):
        return {table: [tuple(row) for row in self.mem.db.execute(f"SELECT * FROM {table}")]
                for table in ("line", "tr", "tr_sec", "best")}

    def test_invalid_new_saves_and_overwrites_leave_all_four_tables_unchanged(self):
        for seeded in (False, True):
            if seeded:
                self.mem.save("原文", "ja", "zh", {"e": {"model_id": "m1", "text": "好译文",
                    "score": 80, "sec": 0.1}}, {"engine": "e", "model_id": "m1",
                    "text": "好最佳", "score": 80})
                self.mem.db.execute("UPDATE tr SET rev='TR-REV'")
                self.mem.db.execute("UPDATE best SET rev='BEST-REV'")
                self.mem.db.commit()
            before = self.snapshot()
            for text in ("", " \t", "！？…", "★+=", "🙂🎉", 123):
                with self.subTest(seeded=seeded, text=text):
                    candidate = {"engine": "e", "model_id": "m1", "text": text, "score": 99, "sec": 9}
                    self.assertEqual(self.mem.save_many([("原文", "ja", "zh", {"e": candidate}, candidate)]), 0)
                    self.assertEqual(self.mem.save_best([("原文", "ja", "zh", candidate)]), 0)
                    self.assertEqual(self.snapshot(), before)

    def test_direct_best_writers_reject_symbols_and_replace_invalid_current_best(self):
        self.add_line("a")
        bad = {"engine": "e", "model_id": "m1", "text": "🙂！？", "score": 100}
        self.assertEqual(self.mem.write_best("a", bad), 0)
        self.assertEqual(self.mem._save_best_row("a", bad, bad["text"], 10), 0)
        self.assertIsNone(self.best_line("a"))
        for index, writer in enumerate(("save_many", "save_best")):
            src = f"原文-{index}"
            lid = tmmem.line_id(src, "ja", "zh")
            self.add_line(lid, src)
            self.add_best(lid, text="🙂！？", score=100, rev="OLD")
            candidate = {"engine": "e", "model_id": "m1", "text": "有效低分", "score": 60}
            if writer == "save_many":
                self.mem.save_many([(src, "ja", "zh", {"e": candidate}, candidate)])
            else:
                self.mem.save_best([(src, "ja", "zh", candidate)])
            self.assertEqual(self.best_line(lid)[2:4], ("有效低分", 60.0))

    def test_history_symbols_are_neither_scored_nor_chosen_as_best(self):
        items = []
        for lid, text, score in (("bad", "🙂！？", None), ("symbols", "★+=", 99),
                                 ("good", "有效缺分", None)):
            self.add_line(lid)
            self.add_tr(lid, text=text, score=score)
            items.append({"line_id": lid, "model_id": "m1", "text": text, "updated_at": 20.0})
        before = self.tr_line("bad")
        self.assertEqual([r["line_id"] for r in self.mem.missing_scores()], ["good"])
        self.assertEqual([r["line_id"] for r in self.mem.missing_scores_for(items)], ["good"])
        self.assertEqual(self.mem.set_scores([("bad", "m1", 80)]), 0)
        self.assertEqual(self.mem.set_rejected_scores([(items[0], 80)]), [])
        self.assertEqual(self.tr_line("bad"), before)
        self.add_tr("symbols", "m2", text="有效候选", score=60)
        self.add_best("symbols", text="🎉", score=100)
        self.add_best("bad", text="！？", score=100)
        self.assertEqual(self.mem.best_candidate("symbols")["model_id"], "m2")
        self.assertIsNone(self.mem.best_candidate("bad"))
        self.assertEqual(best.repair_local(self.mem), 2)
        self.assertEqual(self.best_line("symbols")[2:4], ("有效候选", 60.0))
        self.assertIsNone(self.best_line("bad"))
        with mock.patch.object(scoring.adapters, "get") as adapter:
            self.assertEqual(scoring.rescore_rejected(self.mem, [items[0]], {}), [])
        adapter.assert_not_called()

    def test_fix_scores_skips_invalid_history_in_empty_and_mixed_batches(self):
        for lid, text in (("blank", " \t\n"), ("symbols", "！？🙂")):
            self.add_line(lid)
            self.add_tr(lid, text=text, score=None)
        score = mock.Mock(return_value=[0.8])
        with mock.patch.object(tmmem, "open_memory", return_value=self.mem), \
                mock.patch.object(scoring, "prepare_hf_env"), \
                mock.patch.object(scoring.adapters, "get", return_value=SimpleNamespace(score=score)), \
                mock.patch.object(self.mem, "close"):
            self.assertEqual(scoring.fix_scores({}), 0)
            score.assert_not_called()
            self.add_line("good")
            self.add_tr("good", text="正常缺分译文", score=None)
            self.assertEqual(scoring.fix_scores({}), 0)
        score.assert_called_once()
        self.assertEqual(score.call_args.args[0], [("原文", "正常缺分译文")])
        self.assertEqual(self.tr_line("good")[1], 80.0)
        self.assertEqual(self.best_line("good")[2:4], ("正常缺分译文", 80.0))
        self.assertIsNone(self.tr_line("blank"))
        self.assertIsNone(self.tr_line("symbols"))

    def test_pull_skips_invalid_translation_without_losing_valid_rows_or_ledger(self):
        for table in ("tr", "best"):
            with self.subTest(table=table):
                self.add_line(table + "-old")
                self.add_line(table + "-new")
                self.add_line(table + "-good")
                if table == "tr":
                    self.add_tr(table + "-old", text="旧有效译文", rev="OLD")
                else:
                    self.add_best(table + "-old", text="旧有效译文", rev="OLD")
                rows = [{"line_id": table + suffix, "model_id": "m1", "engine": "e",
                         "text": text, "score": 100, "created_at": 1.0, "updated_at": 99.0}
                        for suffix, text in (("-old", "🙂"), ("-new", "！？"), ("-good", "新有效译文"))]
                mid = "m1" if table == "tr" else None
                self.mem.apply_pull(table, mid, "R-" + table, rows)
                stored = dict(self.mem.db.execute(f"SELECT line_id, text FROM {table}"))
                self.assertEqual(stored[table + "-old"], "旧有效译文")
                self.assertNotIn(table + "-new", stored)
                self.assertEqual(stored[table + "-good"], "新有效译文")
                self.assertEqual(self.mem.local_rev(self.mem.stream_source(table, mid)), "R-" + table)


class InvalidTranslationSyncTests(SyncLocalBase):
    def test_mixed_receipts_defer_both_reasons_but_only_invalid_score_is_rescored(self):
        fake = FakeApi()
        self.use_fake(fake)
        for lid, text, score in (("a", "🙂！？", None), ("b", "待补译文", None), ("c", "正常译文", 90)):
            self.add_line(lid)
            self.add_tr(lid, text=text, score=score)
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        fake.CHUNK = 2
        rejects = RejectRun(self.mem, {})
        def push(table, mid, rows):
            results = [{"id": row["line_id"], "status": "rejected", "rev": None,
                        "reason": "invalid_translation" if row["line_id"] == "a" else "invalid_score"}
                       if row["line_id"] != "c" else
                       {"id": "c", "status": "written", "rev": "P1"} for row in rows]
            # Exercise receipt validation, not just the orchestration fake.
            with mock.patch.object(remote, "_post", return_value={"rev": "P1", "results": results}):
                return remote.push(table, mid, rows)
        fake.push_handler = push
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", rejects), 1)
        self.assertEqual(self.mem.sync_deferred, {("m1", "a"), ("m1", "b")})
        self.assertEqual(set(rejects.rejected_trs), {("m1", "a"), ("m1", "b")})
        score = mock.Mock(return_value=[0.8])
        with mock.patch.object(scoring, "prepare_hf_env"), \
                mock.patch.object(scoring.adapters, "get", return_value=SimpleNamespace(score=score)):
            sync_remote.finish(self.mem, 0, rejects=rejects)
        self.assertEqual(score.call_args.args[0], [("原文", "待补译文")])
        self.assertIsNone(self.tr_row("a"))
        self.assertEqual(tuple(self.tr_row("b")), ("待补译文", 80.0, None))
        self.assertEqual(tuple(self.tr_row("c")), ("正常译文", 90.0, "P1"))
        self.assertEqual(sync_remote.push_trs(self.mem, "m1", rejects), 0)
        self.assertEqual([len(rows) for _, _, rows in fake.pushes], [2, 1])
        self.assertTrue(self.mem.transport_ok)
        self.assertFalse(self.mem.push_failed)


class InvalidTranslationPipelineTests(BestLocalBase):
    def test_normal_translation_filters_invalid_hits_and_new_outputs_before_score(self):
        from videosub.pipelines import translate as pipeline
        from videosub.pipelines.batch import BatchPipeline
        from videosub.pipelines.resident import ResidentPipeline

        for engine, strategy in (("nllb", BatchPipeline()), ("hy_mt", BatchPipeline()),
                                 ("hy_mt", ResidentPipeline())):
            with self.subTest(engine=engine, strategy=strategy.key):
                sources = [f"原文-{engine}-{strategy.key}-{i}" for i in range(3)]
                mid = catalog.model_id(engine)
                lid = tmmem.line_id(sources[0], "jpn_Jpan", "zho_Hans")
                self.add_line(lid, sources[0])
                self.add_tr(lid, mid, text="🙂！？", score=100)
                outputs = ["有效译文", "！？🙂", "１２３"]
                adapter = SimpleNamespace(load=lambda *a, **kw: object(),
                    translate=mock.Mock(return_value=outputs), score=mock.Mock(return_value=[0.8, 0.7]))
                llm = SimpleNamespace(usable=True, path="fake.gguf", last_sec_per_line=[0.1] * 3,
                    translate_iter=lambda *args: [[(i, text, 0.1) for i, text in enumerate(outputs)]])
                cfg = {"translate": {"engines": [engine], "retry_missing": False}}
                with mock.patch.object(pipeline.tmmem, "open_memory", return_value=self.mem), \
                        mock.patch.object(pipeline.adapters, "get", return_value=adapter), \
                        mock.patch.object(pipeline.adapters, "load", return_value=llm), \
                        mock.patch.object(pipeline.adapters, "call", return_value=outputs), \
                        mock.patch.object(pipeline, "translate_model", return_value="fake.gguf"), \
                        mock.patch.object(pipeline.llm_local, "release_llm"):
                    chosen, _ = pipeline.translate(sources, {"cfg": cfg}, "jpn_Jpan", "zho_Hans",
                                                   "ja", "zh", choose=lambda _: strategy)
                self.assertEqual(chosen, ["有效译文", sources[1], "１２３"])
                adapter.score.assert_called_once()
                self.assertEqual(adapter.score.call_args.args[0], [(sources[0], "有效译文"), (sources[2], "１２３")])
                self.assertEqual(self.tr_line(lid, mid)[0], "有效译文")
                self.assertIsNone(self.mem.best_row(tmmem.line_id(sources[1], "jpn_Jpan", "zho_Hans")))


if __name__ == "__main__":
    unittest.main()
