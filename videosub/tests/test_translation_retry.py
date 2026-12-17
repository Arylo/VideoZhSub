"""每路无效译文在同一会话仅补一次；不加载真模型。"""
import contextlib
import unittest
from types import SimpleNamespace
from unittest import mock

from videosub.pipelines import translate as pipeline
from videosub.pipelines.batch import BatchPipeline
from videosub.pipelines.resident import ResidentPipeline


class TranslationRetryTests(unittest.TestCase):
    def run_translation(self, strategy, first, second, *, engine="hy_mt",
                        retry=True, other=False, polish=False, initial_error=False):
        sources = ["原文0", "原文1", "原文2"]
        engines = (["nllb", "hy_mt"] if other and engine == "nllb" else
                   ["nllb", engine] if other else [engine])
        if polish:
            engines = ["nllb"]
        cfg = {"translate": {"engines": engines, "retry_missing": retry}}
        mem = mock.Mock()
        mem.lookup.return_value = [None] * 3
        mem.save_many.side_effect = lambda rows: len(rows)
        mem.save_best.side_effect = lambda rows: len(rows)
        score = mock.Mock(side_effect=lambda pairs, *args: [0.8] * len(pairs))
        nllb_call = mock.Mock(side_effect=([RuntimeError("first failed")] if initial_error else
            [first, second]) if engine == "nllb" else None, return_value=["已有译文"] * 3)
        adapter = SimpleNamespace(load=lambda cfg: object(), score=score, translate=nllb_call)
        llm = SimpleNamespace(usable=True, path="fake.gguf", last_sec_per_line=[0.2] * 3)
        def chunks(*args):
            if initial_error:
                raise RuntimeError("first failed")
            yield [(i, text, 0.1) for i, text in enumerate(first)]
        llm.translate_iter = chunks
        call = mock.Mock(side_effect=([first] if initial_error and engine == "nllb" else
            [RuntimeError("first failed")] if initial_error else
            ([second] if strategy.resident and not polish else [first, second])))
        with contextlib.ExitStack() as stack:
            patches = [
                mock.patch.object(pipeline.tmmem, "open_memory", return_value=mem),
                mock.patch.object(pipeline.adapters, "get", return_value=adapter),
                mock.patch.object(pipeline.adapters, "load", return_value=llm),
                mock.patch.object(pipeline.adapters, "call", call),
                mock.patch.object(pipeline, "translate_model", return_value="fake.gguf"),
                mock.patch.object(pipeline.llm_local, "release_llm"),
                mock.patch.object(pipeline, "log"),
            ]
            handles = [stack.enter_context(patch) for patch in patches]
            ctx = {"cfg": cfg}
            if polish:
                ctx["polish"] = {"engine": engine, "pct": 100}
            chosen, stats = pipeline.translate(sources, ctx, "jpn_Jpan", "zho_Hans",
                "ja", "zh", choose=lambda _: strategy)
        return SimpleNamespace(chosen=chosen, stats=stats, sources=sources, score=score,
            mem=mem, call=call, nllb=nllb_call, load=handles[2], release=handles[5], llm=llm)

    def cases(self):
        return [("nllb", BatchPipeline()), ("hy_mt", BatchPipeline()),
                ("hy_mt", ResidentPipeline())]

    def test_only_invalid_indices_retry_and_valid_results_are_scored(self):
        for engine, strategy in self.cases():
            with self.subTest(engine=engine, strategy=strategy.key):
                run = self.run_translation(strategy, ["正常", "🙂！？", "１２３"], ["补回"], engine=engine)
                self.assertEqual(run.chosen, ["正常", "补回", "１２３"])
                calls = run.nllb if engine == "nllb" else run.call
                self.assertEqual(calls.call_count, 2 if engine == "nllb" or not strategy.resident else 1)
                self.assertEqual(calls.call_args.args[0 if engine == "nllb" else 2], ["原文1"])
                if engine != "nllb":
                    self.assertIs(calls.call_args.args[1], run.llm)
                    self.assertEqual(calls.call_args.kwargs, {"temperature": 0.35})
                    run.load.assert_called_once()
                    run.release.assert_called_once()
                pairs = [pair for c in run.score.call_args_list for pair in c.args[0]]
                self.assertCountEqual(pairs, [("原文0", "正常"), ("原文1", "补回"), ("原文2", "１２３")])

    def test_still_invalid_or_retry_exception_never_scores_or_retries_third_time(self):
        for engine, strategy in self.cases():
            for second in (["！？", None], RuntimeError("retry failed")):
                with self.subTest(engine=engine, strategy=strategy.key, second=second):
                    run = self.run_translation(strategy, ["🙂", None, ""], second, engine=engine)
                    self.assertEqual(run.chosen, run.sources)
                    run.score.assert_not_called()
                    run.mem.save_many.assert_not_called()
                    run.mem.save_best.assert_not_called()
                    calls = run.nllb if engine == "nllb" else run.call
                    self.assertEqual(calls.call_count, 2 if engine == "nllb" or not strategy.resident else 1)
                    detail = run.stats["engines"][0]
                    self.assertEqual((detail["fresh"], detail["failed"]), (0, 3))

    def test_explicit_retry_false_preserves_disable_semantics(self):
        for engine, strategy in self.cases():
            with self.subTest(engine=engine, strategy=strategy.key):
                run = self.run_translation(strategy, ["🙂", None, ""], ["补回"], engine=engine, retry=False)
                self.assertEqual(run.chosen, run.sources)
                calls = run.nllb if engine == "nllb" else run.call
                self.assertEqual(calls.call_count, 0 if strategy.resident else 1)
                run.score.assert_not_called()

    def test_existing_other_engine_result_does_not_suppress_current_retry(self):
        for strategy in (BatchPipeline(), ResidentPipeline()):
            run = self.run_translation(strategy, ["🙂", "好", "好"], ["补回"], other=True)
            self.assertEqual(run.call.call_args.args[2], ["原文0"])
            self.assertEqual(run.stats["engines"][1]["fresh"], 3)

    def test_initial_exception_does_not_interrupt_other_engine(self):
        for engine, strategy in self.cases():
            if engine == "nllb":
                continue
            run = self.run_translation(strategy, [], [], other=True, initial_error=True)
            self.assertEqual(run.chosen, ["已有译文"] * 3)
            self.assertEqual(run.stats["engines"][1]["failed"], 3)
        run = self.run_translation(BatchPipeline(), ["后路译文"] * 3, [],
            engine="nllb", other=True, initial_error=True)
        self.assertEqual(run.chosen, ["后路译文"] * 3)
        self.assertEqual(run.stats["engines"][0]["failed"], 3)

    def test_valid_outputs_do_not_retry(self):
        for engine, strategy in self.cases():
            run = self.run_translation(strategy, ["正常"] * 3, [], engine=engine)
            calls = run.nllb if engine == "nllb" else run.call
            self.assertEqual(calls.call_count, 0 if strategy.resident else 1)

    def test_polish_retries_only_invalid_in_same_session(self):
        for second in (["补回"], ["🙂"], RuntimeError("retry failed")):
            run = self.run_translation(BatchPipeline(), ["好", "🙂"], second, polish=True)
            self.assertEqual(run.call.call_args.args[2], ["原文1", "原文2"])
            self.assertEqual(run.call.call_args.kwargs, {"temperature": 0.35})
            self.assertEqual(run.call.call_count, 2)
            run.load.assert_called_once()
            run.release.assert_called_once()
            self.assertEqual(run.stats["engines"][1]["fresh"], 2 if second == ["补回"] else 1)
            for call in run.score.call_args_list:
                self.assertTrue(all(text not in ("🙂", "原文1", "原文2") for _, text in call.args[0]))

    def test_polish_disabled_or_initial_exception_keeps_primary_result(self):
        for retry, initial_error in ((False, False), (True, True)):
            run = self.run_translation(BatchPipeline(), ["🙂"], ["补回"],
                polish=True, retry=retry, initial_error=initial_error)
            self.assertEqual(run.chosen, ["已有译文"] * 3)
            self.assertEqual(run.call.call_count, 1)
            run.release.assert_called_once()


if __name__ == "__main__":
    unittest.main()
