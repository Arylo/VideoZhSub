"""Platform seams regression check — no model weights needed.

Run: python -m unittest discover -s tests -v
"""

import contextlib
import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from videosub.services import asr, llm, media, subtitles
from videosub.utils import env, util

FFMPEG = shutil.which("ffmpeg") or ""


# Python 3.10 没有 contextlib.chdir（3.11 才有），本机单测用最小等价上下文。
@contextlib.contextmanager
def _chdir(path):
    prev = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(prev)


class PlatformDefaults(unittest.TestCase):
    def test_defaults_and_tools(self):
        for mac in (True, False):
            with self.subTest(mac=mac), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                with (mock.patch.object(env, "IS_MACOS", mac),
                      mock.patch.object(env, "IS_WINDOWS", not mac),
                      mock.patch.object(env, "get", return_value=None),
                      mock.patch.object(env, "tool_dir_patterns", return_value=[tmp]),
                      mock.patch.object(env, "expand", side_effect=str),
                      mock.patch.dict(env.os.environ, {"LOCALAPPDATA": tmp}),
                      mock.patch.object(util.shutil, "which", return_value=None)):
                    wanted = ((Path.home() / "Library" / "Application Support"
                               if mac else root) / "VideoZhSub")
                    self.assertEqual(env.default_home(), wanted)
                    self.assertEqual(asr.default_backend(), "metal" if mac else "vulkan")
                    self.assertEqual(media.default_encoder(),
                                     "libx264" if mac else "h264_amf")
                    self.assertEqual(env.font_family(),
                                     "Source Han Sans SC" if mac else "Microsoft YaHei")

                    tool = root / ("ffmpeg" if mac else "ffmpeg.exe")
                    tool.write_text("", encoding="utf-8")
                    if mac:  # 非 Windows 才要求可执行位（别依赖跑测试的主机是 POSIX）
                        with mock.patch.object(util.os, "access", return_value=False):
                            self.assertIsNone(util._first_existing(str(tool)))
                    tool.chmod(0o700)
                    self.assertEqual(util.find_tool("ffmpeg"), str(tool))
                    probe = root / ("ffprobe" if mac else "ffprobe.exe")
                    probe.write_text("", encoding="utf-8")
                    probe.chmod(0o700)
                    self.assertEqual(util.find_ffprobe(str(tool)), str(probe))


class BackendChoice(unittest.TestCase):
    def test_gpu_backend_and_vulkan_guard(self):
        for mac in (True, False):
            with (self.subTest(mac=mac), mock.patch.object(env, "IS_MACOS", mac)):
                fake = SimpleNamespace(set_gpu_backend=mock.Mock())
                guard = mock.patch.object(env, "set_default")
                with mock.patch.dict(sys.modules, {"crispasr": fake}), guard as g:
                    self.assertEqual(asr.gpu_backend(), "metal" if mac else "vulkan")
                    fake.set_gpu_backend.assert_called_once_with(
                        "metal" if mac else "vulkan")
                    self.assertEqual(g.call_count, 0 if mac else 1)
                fake.set_gpu_backend.reset_mock()
                fake.set_gpu_backend.side_effect = [RuntimeError("no backend"), None]
                with mock.patch.dict(sys.modules, {"crispasr": fake}):
                    self.assertEqual(asr.gpu_backend(), "cpu")

                guard = mock.patch.object(env, "set_default")
                with mock.patch.object(llm.LocalLLM, "_open"), guard as g:
                    llm.LocalLLM({}, path="model.gguf")
                    self.assertEqual(g.call_count, 0 if mac else 1)


class CometScoring(unittest.TestCase):
    def test_scores_on_cpu_without_fork(self):
        comet = importlib.import_module("videosub.modelhub.adapters.cometkiwi-wmt22")
        adapter = comet.Adapter("cometkiwi")
        for mps in (True, False):
            model = SimpleNamespace(predict=mock.Mock(return_value={"scores": [0.9]}))
            with (self.subTest(mps=mps),
                  mock.patch.object(adapter, "load", return_value=model),
                  mock.patch.object(comet, "_mps_available", return_value=mps),
                  mock.patch.object(comet, "_silence_lightning"),
                  mock.patch.object(comet, "_silent_io", contextlib.nullcontext)):
                self.assertEqual(adapter.score([("src", "译文")], {}), [0.9])
                self.assertEqual(model.predict.call_args.kwargs,
                                 {"batch_size": 8, "gpus": 0, "progress_bar": False,
                                  **({"num_workers": 1} if mps else {})})


class BurnBehaviour(unittest.TestCase):
    def test_windows_amf_then_libx264(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out.mp4"
            calls: list[list[str]] = []

            def fake_run(cmd, *args, **kwargs):
                calls.append(cmd)
                if len(calls) == 2:
                    out.write_bytes(b"video")
                return subprocess.CompletedProcess(cmd, 0 if len(calls) == 2 else 1,
                                                   "AMF unavailable")

            with (mock.patch.object(env, "IS_MACOS", False),
                  mock.patch.object(media, "run_with_progress", side_effect=fake_run)):
                media.burn("ffmpeg.exe", root / "src.mp4", str(root / "a.ass"), out,
                           {"duration": 1, "audio_codec": "aac"}, {})
            self.assertEqual(calls[0][calls[0].index("-c:v") + 1], "h264_amf")
            self.assertEqual(calls[1][calls[1].index("-c:v") + 1], "libx264")
            self.assertEqual(calls[0][calls[0].index("-vf") + 1], "ass=a.ass")
            self.assertEqual(calls[0][calls[0].index("-c:a") + 1], "copy")

    def test_missing_fonts_dir_is_fatal(self):
        with (tempfile.TemporaryDirectory() as tmp,
              mock.patch.object(env, "IS_MACOS", True)):
            empty = Path(tmp) / "fonts"
            empty.mkdir()  # 目录在但没有字体文件，也不能静默回流系统字体
            for fonts_dir in (Path(tmp) / "missing", empty):
                with (self.subTest(fonts_dir=fonts_dir),
                      mock.patch.object(env, "FONT_DIR", fonts_dir),
                      self.assertRaises(SystemExit)):
                    media.burn(FFMPEG or "ffmpeg", Path(tmp) / "src.mp4",
                               str(Path(tmp) / "a.ass"), Path(tmp) / "out.mp4",
                               {"duration": 1, "audio_codec": "aac"}, {})


class EnvExpansion(unittest.TestCase):
    def test_percent_and_dollar_agree(self):
        with mock.patch.dict(env.os.environ, {"ZHSUB_TEST": str(Path.home())}):
            self.assertEqual(env.expand("%ZHSUB_TEST%/models"),
                             env.expand("${ZHSUB_TEST}/models"))

    def test_home_is_absolutized(self):
        with mock.patch.dict(env.os.environ, {"ZHSUB_HOME": "relative-home"}, clear=True):
            env.apply_defaults()
            self.assertEqual(env.os.environ["ZHSUB_HOME"],
                             env.os.path.abspath("relative-home"))


class PathAnchoring(unittest.TestCase):
    def test_collect_targets_resolves_relative_input(self):
        from videosub.pipelines import main
        with tempfile.TemporaryDirectory() as tmp, _chdir(tmp):
            (Path(tmp) / "a.mp4").write_bytes(b"")
            queue, skipped = main.collect_targets(["a.mp4"])
            self.assertEqual(queue, [Path(tmp).resolve() / "a.mp4"])
            self.assertEqual(skipped, 0)

    def test_burn_uses_absolute_paths_with_ass_workdir(self):
        with tempfile.TemporaryDirectory() as tmp, _chdir(tmp):
            root = Path(tmp).resolve()
            (root / "work").mkdir()
            calls: list[tuple[list[str], str]] = []

            def fake_run(cmd, cwd, *args, **kwargs):
                calls.append((cmd, cwd))
                Path(cmd[-1]).write_bytes(b"video")
                return subprocess.CompletedProcess(cmd, 0, "")

            with (mock.patch.object(env, "IS_MACOS", False),
                  mock.patch.object(media, "run_with_progress", side_effect=fake_run)):
                media.burn("ffmpeg", Path("src.mp4"), str(Path("work") / "a.ass"),
                           Path("out.mp4"), {"duration": 1, "audio_codec": "aac"},
                           {"video": {"encoder": "libx264"}})
        self.assertEqual(len(calls), 1)
        cmd, cwd = calls[0]
        self.assertEqual(cwd, str(root / "work"))
        self.assertEqual(cmd[cmd.index("-i") + 1], str(root / "src.mp4"))
        self.assertEqual(cmd[-1], str(root / "out.mp4"))

    def test_first_existing_tries_exe_on_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "ffmpeg.exe"
            exe.write_text("", encoding="utf-8")
            with (mock.patch.object(env, "IS_WINDOWS", True),
                  mock.patch.object(env, "expand", side_effect=str)):
                self.assertEqual(util._first_existing(str(Path(tmp) / "ffmpeg")), str(exe))


@unittest.skipUnless(FFMPEG and sys.platform == "darwin", "needs macOS ffmpeg + libass")
class AssFilterEscaping(unittest.TestCase):
    """带空格/引号/冒号/方括号/反斜杠的真实路径也要渲出中文字形。"""

    def test_glyphs_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fonts = root / "fonts ' : [x],; \\ 字体"
            fonts.mkdir()
            shutil.copy2(env.FONT_DIR / "SourceHanSansSC-Regular.otf", fonts)
            ass = root / "a ' : [x],; \\ 字幕.ass"
            geo = subtitles.geometry({}, 640, 360)
            subtitles.write_ass([{"start": 0, "end": 2, "text": "中文字幕测试"}],
                               ass, {}, geo, 640, 360)
            cp = subprocess.run(
                [FFMPEG, "-hide_banner", "-loglevel", "info",
                 "-f", "lavfi", "-i", "color=black:s=640x360:d=1",
                 "-vf", "ass=" + media._filter_escape(ass.name)
                        + ":fontsdir=" + media._filter_escape(str(fonts)),
                 "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"],
                cwd=root, capture_output=True, timeout=20)
            log = cp.stderr.decode(errors="replace")
            self.assertEqual(cp.returncode, 0, log)
            self.assertIn("-> SourceHanSansSC-Regular", log)
            self.assertNotIn("Glyph 0x", log)
            self.assertNotIn("failed to find", log)
            self.assertEqual(len(cp.stdout), 640 * 360)
            self.assertGreater(max(cp.stdout), 150)  # 黑底上的白字


if __name__ == "__main__":
    unittest.main()
