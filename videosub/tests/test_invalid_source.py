"""无效原文/语种码：本地读取、写入、翻译与同步拒收回执；不加载真模型。"""

from types import SimpleNamespace
import unittest
from unittest import mock

from videosub.modelhub import catalog
from videosub.pipelines import best, sync_remote
from videosub.pipelines.push_remote_reject import RejectRun
from videosub.services import memory as tmmem, remote
from videosub.tests.test_best import BestLocalBase
from videosub.tests.test_sync import FakeApi, SyncLocalBase
from videosub.utils.text import valid_language, valid_translation


class LanguageValidityTests(unittest.TestCase):
    def test_short_and_flores_codes_must_match_the_whole_string(self):
        for value in ("ja", "zh", "eng", "jpn_Jpan", "zho_Hans", "eng_Latn"):
            with self.subTest(value=value):
                self.assertTrue(valid_language(value))
        for value in (None, 123, True, "", " ", "JA", "abcd", "english", "ja-JP",
                      "ja\n", "\nja", "jpn_jpan", "jpn_Jpan ", "jpn_Jpan\n",
                      "eng_Latin", "eng_LatnX", "zho-Hans", "日本語", "🙂"):
            with self.subTest(value=value):
                self.assertFalse(valid_language(value))

    def test_source_validity_requires_a_unicode_letter_or_number(self):
        self.assertTrue(valid_translation("Hello 123"))
        for value in ("", " \t", "！？", "🙂", None):
            with self.subTest(value=value):
                self.assertFalse(valid_translation(value))


class InvalidSourceMemoryTests(BestLocalBase):
    def snapshot(self):
        return {table: [tuple(row) for row in self.mem.db.execute(f"SELECT * FROM {table}")]
                for table in ("line", "tr", "tr_sec", "best")}

    def test_invalid_source_or_language_never_creates_rows(self):
        candidate = {"engine": "e", "model_id": "m1", "text": "有效译文", "score": 90, "sec": 0.5}
        cases = [("", "jpn_Jpan", "zho_Hans"), (" \t", "jpn_Jpan", "zho_Hans"),
                 ("！？", "jpn_Jpan", "zho_Hans"), ("🙂", "jpn_Jpan", "zho_Hans"), None,
                 ("有效原文", "EN", "zho_Hans"), ("有效原文", "jpn_Jpan", "zho_Hans\n"),
                 ("有效原文", "jpn_jpan", "zho_Hans"), ("有效原文", "jpn_Jpan", "ZHO_Hans")]
        for index, item in enumerate(cases):
            text, src_lang, tgt_lang = item or (None, "jpn_Jpan", "zho_Hans")
            with self.subTest(index=index, item=item):
                self.assertEqual(self.mem.save_many([(text, src_lang, tgt_lang,
                    {"e": candidate}, candidate)]), 0)
                self.assertEqual(self.mem.save_best([(text, src_lang, tgt_lang, candidate)]), 0)
                self.assertEqual(self.snapshot(), {"line": [], "tr": [], "tr_sec": [], "best": []})

    def test_mixed_batch_only_writes_valid_rows(self):
        candidate = {"engine": "e", "model_id": "m1", "text": "有效译文", "score": 90, "sec": 0.5}
        rows = [("有效原文A", "jpn_Jpan", "zho_Hans", {"e": candidate}, candidate),
                ("！？", "jpn_Jpan", "zho_Hans", {"e": candidate}, candidate),
                ("有效原文B", "jpn_Jpan", "zho_Hans\n", {"e": candidate}, candidate)]
        self.assertEqual(self.mem.save_many(rows), 1)
        lid = tmmem.line_id("有效原文A", "jpn_Jpan", "zho_Hans")
        self.assertEqual(tuple(self.mem.db.execute("SELECT id FROM line").fetchone()), (lid,))
        self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM tr").fetchone()[0], 1)
        self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM tr_sec").fetchone()[0], 1)
        self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM best").fetchone()[0], 1)
        self.assertEqual(self.mem.save_best([
            ("！？", "jpn_Jpan", "zho_Hans", candidate),
            ("有效原文C", "jpn_Jpan", "zho_Hans", candidate)]), 1)
        self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM line").fetchone()[0], 2)
        self.assertEqual(self.mem.db.execute("SELECT COUNT(*) FROM best").fetchone()[0], 2)

    def test_pull_skips_invalid_line_rows_and_still_advances_ledger(self):
        self.add_line("old", text="原文")
        self.mem.db.execute("UPDATE line SET rev='OLD' WHERE id='old'")
        self.mem.db.commit()
        rows = [
            {"id": "old", "src_text": "", "src_lang": "ja", "tgt_lang": "zh", "created_at": 1.0},
            {"id": "bad-lang", "src_text": "有效原文", "src_lang": "EN", "tgt_lang": "zh",
             "created_at": 1.0},
            {"id": "good", "src_text": "有效原文", "src_lang": "jpn_Jpan",
             "tgt_lang": "zho_Hans", "created_at": 1.0},
        ]
        self.mem.apply_pull("line", None, "L1", rows)
        stored = dict(self.mem.db.execute("SELECT id, src_text FROM line"))
        self.assertEqual(stored, {"old": "原文", "good": "有效原文"})
        self.assertEqual(self.mem.local_rev("line"), "L1")
        self.assertEqual(self.mem.db.execute("SELECT rev FROM line WHERE id='old'").fetchone()[0], "OLD")
        self.assertEqual(self.mem.db.execute("SELECT rev FROM line WHERE id='good'").fetchone()[0], "L1")

    def test_pull_tr_and_best_skip_rows_whose_existing_source_is_invalid(self):
        self.add_line("bad-text", text="！？")
        self.mem.db.execute("INSERT INTO line(id, src_text, src_lang, tgt_lang, created_at) VALUES (?,?,?,?,?)",
                            ("bad-lang", "有效原文", "EN", "zh", 1.0))
        self.mem.db.commit()
        self.add_line("good", text="原文")
        for table in ("tr", "best"):
            with self.subTest(table=table):
                rows = []
                for lid in ("bad-text", "bad-lang", "good", "orphan"):
                    rows.append({"line_id": lid, "model_id": "m1", "engine": "e",
                                 "text": "有效译文", "score": 80, "created_at": 1.0,
                                 "updated_at": 2.0})
                mid = "m1" if table == "tr" else None
                self.mem.apply_pull(table, mid, "R-" + table, rows)
                stored = {row[0] for row in self.mem.db.execute(f"SELECT line_id FROM {table}")}
                self.assertEqual(stored, {"good", "orphan"})
                self.assertEqual(self.mem.local_rev(self.mem.stream_source(table, mid)),
                                 "R-" + table)


class InvalidSourcePipelineTests(BestLocalBase):
    def test_all_invalid_sources_or_languages_return_untouched_before_model_or_memory(self):
        from videosub.pipelines import translate as pipeline

        cases = [(["", "！？", "🙂"], "jpn_Jpan", "zho_Hans", "ja", "zh"),
                 (["有效原文"], "EN", "zho_Hans", "en", "zh"),
                 (["有效原文"], "jpn_Jpan", "zho-hans", "ja", "zh"),
                 (["有效原文"], "jpn_Jpan", "zho_Hans\n", "ja", "zh")]
        for sources, src_flores, tgt_flores, src_code, tgt_code in cases:
            with self.subTest(src=src_flores, tgt=tgt_flores), \
                    mock.patch.object(pipeline.tmmem, "open_memory") as open_memory, \
                    mock.patch.object(pipeline.adapters, "get") as get_adapter:
                got, stats = pipeline.translate(sources, {"cfg": {"translate": {"engines": ["nllb"]}}},
                                               src_flores, tgt_flores, src_code, tgt_code,
                                               choose=mock.Mock(side_effect=AssertionError("禁止选择策略")))
                self.assertEqual(got, sources)
                self.assertEqual(stats, {"engine": "cometkiwi", "wins": {}, "engines": [],
                                         "chosen_scores": [None] * len(sources),
                                         "untranslated": len(sources)})
                open_memory.assert_not_called()
                get_adapter.assert_not_called()

    def test_partial_batch_only_looks_up_translates_scores_and_stores_allowed_rows(self):
        from videosub.pipelines import translate as pipeline
        from videosub.pipelines.batch import BatchPipeline

        sources = ["", "有效原文A", "！？", "有效原文B"]
        mid = catalog.model_id("nllb")
        lid_b = tmmem.line_id(sources[3], "jpn_Jpan", "zho_Hans")
        self.mem.db.execute("INSERT INTO line(id, src_text, src_lang, tgt_lang, created_at) VALUES (?,?,?,?,?)",
                            (lid_b, sources[3], "jpn_Jpan", "zho_Hans", 1.0))
        self.add_tr(lid_b, mid, text="记忆好译", score=88.0, updated=20.0)
        adapter = SimpleNamespace(load=lambda *a, **kw: object(),
                                  translate=mock.Mock(return_value=["新译A"]),
                                  score=mock.Mock(return_value=[0.8]))
        cfg = {"translate": {"engines": ["nllb"], "retry_missing": False}}
        lookup = mock.Mock(wraps=self.mem.lookup)
        with mock.patch.object(self.mem, "lookup", lookup), \
                mock.patch.object(pipeline.tmmem, "open_memory", return_value=self.mem), \
                mock.patch.object(pipeline.adapters, "get", return_value=adapter), \
                mock.patch.object(pipeline, "translate_model", return_value="fake.gguf"), \
                mock.patch.object(pipeline.llm_local, "release_llm"):
            chosen, stats = pipeline.translate(sources, {"cfg": cfg}, "jpn_Jpan", "zho_Hans",
                                               "ja", "zh", choose=lambda _: BatchPipeline())
        self.assertEqual(chosen, ["", "新译A", "！？", "记忆好译"])
        self.assertEqual(stats["chosen_scores"], [None, 80.0, None, 88.0])
        self.assertEqual(lookup.call_args.args[0], [
            ("有效原文A", "jpn_Jpan", "zho_Hans"), ("有效原文B", "jpn_Jpan", "zho_Hans")])
        self.assertEqual(adapter.translate.call_args.args[0], ["有效原文A"])
        self.assertEqual(adapter.translate.call_args.args[1:], (cfg, "jpn_Jpan", "zho_Hans"))
        adapter.score.assert_called_once()
        self.assertEqual(adapter.score.call_args.args[0], [("有效原文A", "新译A")])
        lid_a = tmmem.line_id("有效原文A", "jpn_Jpan", "zho_Hans")
        self.assertEqual({row[0] for row in self.mem.db.execute("SELECT id FROM line")},
                         {lid_a, lid_b})
        self.assertEqual({row[0] for row in self.mem.db.execute("SELECT line_id FROM best")},
                         {lid_a, lid_b})

    def test_polish_targets_exclude_invalid_source_rows(self):
        from videosub.pipelines import translate as pipeline
        from videosub.pipelines.batch import BatchPipeline

        sources = ["", "有效原文A", "！？"]
        adapter = SimpleNamespace(load=lambda *a, **kw: object(),
                                  translate=mock.Mock(return_value=["主译A"]),
                                  score=mock.Mock(side_effect=lambda pairs, *a: [0.8] * len(pairs)))
        llm = SimpleNamespace(usable=True, path="fake.gguf", last_sec_per_line=[0.1])
        polish = mock.Mock(return_value=["润色A"])
        cfg = {"translate": {"engines": ["nllb"], "retry_missing": False}}
        with mock.patch.object(pipeline.tmmem, "open_memory", return_value=None), \
                mock.patch.object(pipeline.adapters, "get", return_value=adapter), \
                mock.patch.object(pipeline.adapters, "load", return_value=llm), \
                mock.patch.object(pipeline.adapters, "call", polish), \
                mock.patch.object(pipeline, "translate_model", return_value="fake.gguf"), \
                mock.patch.object(pipeline.llm_local, "release_llm"):
            chosen, stats = pipeline.translate(sources,
                {"cfg": cfg, "polish": {"engine": "hy_mt", "pct": 100}},
                "jpn_Jpan", "zho_Hans", "ja", "zh", choose=lambda _: BatchPipeline())
        self.assertEqual(adapter.translate.call_args.args[0], ["有效原文A"])
        polish.assert_called_once()
        self.assertEqual(polish.call_args.args[2], ["有效原文A"])
        self.assertEqual(chosen[:2], ["", "主译A"])
        self.assertEqual(chosen[2], "！？")
        self.assertEqual(stats["chosen_scores"], [None, 80.0, None])


class SourceReceiptTests(unittest.TestCase):
    def test_line_and_tr_accept_only_their_rejection_reasons_with_null_rev(self):
        allowed = {"line": ("invalid_source", "invalid_language"),
                   "tr": ("invalid_score", "invalid_translation")}
        wrong = {"line": ("invalid_score", "invalid_translation"),
                 "tr": ("invalid_source", "invalid_language")}
        for table, reasons in allowed.items():
            payload = [{"id": "a"}] if table == "line" else [{"line_id": "a"}]
            mid = None if table == "line" else "m1"
            for reason in reasons:
                receipt = {"id": "a", "status": "rejected", "reason": reason, "rev": None}
                with self.subTest(table=table, reason=reason), \
                        mock.patch.object(remote, "_post",
                                          return_value={"rev": None, "results": [receipt]}):
                    self.assertEqual(remote.push(table, mid, payload)["results"], [receipt])
            for reason in wrong[table]:
                receipt = {"id": "a", "status": "rejected", "reason": reason, "rev": None}
                with self.subTest(table=table, wrong=reason), \
                        mock.patch.object(remote, "_post",
                                          return_value={"rev": None, "results": [receipt]}):
                    with self.assertRaises(remote.RemoteError):
                        remote.push(table, mid, payload)
            for receipt in ({"id": "a", "status": "rejected", "reason": reasons[0]},
                            {"id": "a", "status": "rejected", "reason": reasons[0], "rev": "R1"}):
                with self.subTest(table=table, receipt=receipt), \
                        mock.patch.object(remote, "_post",
                                          return_value={"rev": None, "results": [receipt]}):
                    with self.assertRaises(remote.RemoteError):
                        remote.push(table, mid, payload)


class InvalidSourceSyncTests(SyncLocalBase):
    def test_line_rejections_defer_this_round_then_clean_up_after_finish(self):
        fake = FakeApi()
        self.use_fake(fake)
        for lid, text, lang in (("a", "！？", "ja"), ("b", "有效原文B", "EN"),
                                ("c", "有效原文C", "ja")):
            self.add_line(lid, text, lang=lang)
        self.assertTrue(sync_remote.startup(self.mem, ["m1"]))
        fake.CHUNK = 2
        rejects = RejectRun(self.mem, {})

        def push(table, mid, rows):
            results = []
            for row in rows:
                if row["id"] == "a":
                    results.append({"id": "a", "status": "rejected",
                                    "reason": "invalid_source", "rev": None})
                elif row["id"] == "b":
                    results.append({"id": "b", "status": "rejected",
                                    "reason": "invalid_language", "rev": None})
                else:
                    results.append({"id": row["id"], "status": "written", "rev": "P1"})
            with mock.patch.object(remote, "_post",
                                   return_value={"rev": "P1", "results": results}):
                return remote.push(table, mid, rows)

        fake.push_handler = push
        self.assertEqual(sync_remote.push_lines(self.mem, rejects), 1)
        self.assertEqual([len(rows) for _, _, rows in fake.pushes], [2, 1])
        self.assertEqual(dict(self.mem.db.execute("SELECT id, rev FROM line")),
                         {"a": None, "b": None, "c": "P1"})
        self.assertEqual(self.mem.sync_deferred, {("line", "a"), ("line", "b")})
        self.assertEqual(rejects.rejected_trs, {})
        with mock.patch.object(best, "recompute") as recompute, \
                mock.patch("videosub.pipelines.scoring.adapters.get") as score_get:
            self.assertEqual(sync_remote.finish(self.mem, 0, {}, rejects=rejects), 0)
            score_get.assert_not_called()
            recompute.assert_called_once_with(self.mem, set())
        self.assertEqual(dict(self.mem.db.execute("SELECT id, rev FROM line")), {"c": "P1"})
        self.assertEqual(rejects.rejected_lines, {})
        self.assertEqual(sync_remote.push_lines(self.mem, rejects), 0)
        self.assertEqual(len(fake.pushes), 2)


if __name__ == "__main__":
    unittest.main()
