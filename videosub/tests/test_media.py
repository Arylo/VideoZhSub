"""Timeout behavior for media subprocesses."""

import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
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


if __name__ == "__main__":
    unittest.main()
