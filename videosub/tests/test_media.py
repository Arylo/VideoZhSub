"""Timeout behavior for media subprocesses."""

import contextlib
import io
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from videosub.services import media


class MediaTimeoutTests(unittest.TestCase):
    def test_run_quiet_times_out(self):
        started = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            media.run_quiet([sys.executable, "-c", "import time; time.sleep(10)"],
                            timeout=0.05)
        self.assertLess(time.monotonic() - started, 2.0)

    def test_probe_default_timeout(self):
        with mock.patch.object(media, "run_quiet",
                               side_effect=subprocess.TimeoutExpired("ffprobe", 60)) as run:
            with self.assertRaises(SystemExit) as raised:
                media.probe("ffprobe", Path("demo.mp4"))
        self.assertIn("ffprobe 超时（60 秒）", str(raised.exception))
        self.assertEqual(run.call_args.kwargs["timeout"], 60.0)

    def test_extract_audio_default_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(media, "run_quiet",
                                   side_effect=subprocess.TimeoutExpired("ffmpeg", 1800)) as run:
                with self.assertRaises(SystemExit) as raised:
                    media.extract_audio("ffmpeg", Path("demo.mp4"),
                                        Path(tmp) / "audio.wav")
        self.assertIn("抽取音频超时（1800 秒）", str(raised.exception))
        self.assertEqual(run.call_args.kwargs["timeout"], 1800.0)

    def test_run_with_progress_kills_a_stalled_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            started = time.monotonic()
            cp = media.run_with_progress(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                cwd=tmp, total=1.0, label="测试", stall_timeout=0.15)
        self.assertNotEqual(cp.returncode, 0)
        self.assertIn("连续 0.15 秒没有进度", cp.stdout)
        self.assertLess(time.monotonic() - started, 2.0)

    def test_run_with_progress_activity_resets_the_timer(self):
        script = ("import time\n"
                  "for _ in range(2):\n"
                  "    print(\"out_time_us=1000000\", flush=True)\n"
                  "    time.sleep(0.6)\n")
        with tempfile.TemporaryDirectory() as tmp:
            started = time.monotonic()
            cp = media.run_with_progress(
                [sys.executable, "-c", script], cwd=tmp, total=10.0,
                label="测试", stall_timeout=1.0)
            elapsed = time.monotonic() - started
        self.assertEqual(cp.returncode, 0)
        self.assertNotIn("超时", cp.stdout)
        self.assertGreaterEqual(elapsed, 1.0)


class MediaBurnEncodingTests(unittest.TestCase):
    def test_gbk_stdout_burn_echo_falls_back_without_crashing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src.mp4"
            ass = root / "a.ass"
            out = root / "out.mp4"
            cfg = {"video": {
                "encoder": "bad_encoder",
                "fallback_encoder": "libx264",
                "fonts_dir": str(root),
            }}
            info = {"duration": 1.0, "audio_codec": "aac"}
            calls = []

            def fake_run(cmd, workdir, duration, label):
                calls.append(cmd)
                if len(calls) == 1:
                    return SimpleNamespace(
                        returncode=1,
                        stdout="第一段 🔥\n  第二段 ok\n",
                    )
                out.write_bytes(b"video")
                return SimpleNamespace(returncode=0, stdout="")

            buf = io.BytesIO()
            gbk_stdout = io.TextIOWrapper(buf, encoding="gbk", errors="strict", newline="")
            err = io.StringIO()
            with mock.patch.object(media, "run_with_progress", side_effect=fake_run), \
                    mock.patch.object(sys, "stdout", gbk_stdout), \
                    contextlib.redirect_stderr(err):
                media.burn("ffmpeg", src, str(ass), out, info, cfg)
            gbk_stdout.flush()
            stdout_text = buf.getvalue().decode("gbk")
            written = out.read_bytes()

        self.assertEqual(len(calls), 2)
        self.assertIn("bad_encoder", calls[0])
        self.assertIn("libx264", calls[1])
        self.assertEqual(written, b"video")
        self.assertIn("  第一段 ?\n    第二段 ok\n", stdout_text)
        self.assertNotIn("🔥", stdout_text)
        self.assertIn("bad_encoder 失败，改用 libx264 重试", err.getvalue())


if __name__ == "__main__":
    unittest.main()
