"""原文 srt 的清洗标记：写进去能读回、能复用，指纹不对不误跳过清洗。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from videosub.pipelines import steps
from videosub.services import subtitles


class CleanMarkerTests(unittest.TestCase):
    FP = "0123456789abcdef"

    def _write_marked(self, root: Path):
        # 文件名带方括号：查找必须按字面前缀比，不能拿 glob 碰运气。
        src = root / "clip [1].mp4"
        src.write_bytes(b"")
        cfg = {
            "subtitle": {"keep_source_srt": True},
            "llm": {"clean_models": {"mock_clean": "/tmp/mock_clean.gguf"},
                    "clean_fuse": "strict"},
        }
        path = subtitles.write_source_srt(
            src, [{"start": 1.0, "end": 2.0, "text": "こんにちは。"}],
            cfg, {"width": 1280, "height": 720}, "ja",
            marker=subtitles.clean_marker_text(cfg, self.FP))
        self.assertIsNotNone(path)
        return src, cfg, path

    def _run(self, root: Path, src: Path, cfg: dict, clean_fp: str, found=None):
        return SimpleNamespace(
            src=src, cfg=cfg, info={"duration": 1.0}, work=root / "work",
            payload=None, clean_fp=clean_fp, reuse_clean=False,
            cached_payload=None, found=found, ctx={}, segments=[],
            detected="", is_cjk=False,
            phase={"asr": 0.0, "clean": 0.0, "translate": 0.0},
        )

    def test_written_marker_is_detected_but_hidden_from_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, _cfg, path = self._write_marked(Path(tmp))

            self.assertEqual(subtitles.read_clean_marker(path), self.FP)
            self.assertEqual(subtitles.find_clean_marked_srt(src), (path, self.FP))

            raw = subtitles.read_subtitle(path, skip_marker=False)
            self.assertTrue(raw[0]["text"].startswith(subtitles.CLEAN_MARKER_PREFIX))
            body = subtitles.read_subtitle(path)
            self.assertEqual([s["text"] for s in body], ["こんにちは。"])

    def test_matching_marker_skips_asr_and_cleaning(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src, cfg, _path = self._write_marked(root)
            run = self._run(root, src, cfg, self.FP)

            with mock.patch.object(steps, "extract_audio") as extract_audio, \
                    mock.patch.object(steps, "transcribe") as transcribe:
                self.assertTrue(steps.load_segments(run))

            extract_audio.assert_not_called()
            transcribe.assert_not_called()
            self.assertTrue(run.reuse_clean)
            self.assertEqual([s["text"] for s in run.segments], ["こんにちは。"])

    def test_mismatched_marker_does_not_reuse_cleaned_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src, cfg, path = self._write_marked(root)
            found = subtitles.find_source_subtitle(src, cfg)
            self.assertEqual(found, (path, "ja"))
            run = self._run(root, src, cfg, "ffffffffffffffff", found=found)

            with mock.patch.object(steps, "transcribe") as transcribe:
                self.assertTrue(steps.load_segments(run))

            transcribe.assert_not_called()  # 读已有原文字幕，不是重新识别
            self.assertFalse(run.reuse_clean)  # 仍要走清洗
            self.assertEqual([s["text"] for s in run.segments], ["こんにちは。"])


if __name__ == "__main__":
    unittest.main()
