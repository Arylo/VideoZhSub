"""工作锁与 --clean-work 回归：只操作临时目录，不加载模型。"""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from filelock import FileLock

from videosub.pipelines import main
from videosub.services import work_lock

_ROOT = Path(__file__).resolve().parents[2]
_CHILD = "\n".join([
    "import os, sys",
    "from pathlib import Path",
    "from videosub.services import work_lock",
    "work = Path(sys.argv[1])",
    "if not work_lock.acquire(work): raise SystemExit(2)",
    'print("LOCKED", flush=True)',
    "command = sys.stdin.readline().strip()",
    'if command == "crash": os._exit(7)',
    "work_lock.release(work)",
])


class WorkLockTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.addCleanup(work_lock.release_all)
        self.root = Path(temporary.name)
        self.work = self.root / "video"
        self.work.mkdir()
        self.audio = self.work / "audio.wav"
        self.audio.write_bytes(b"active audio")
        self.marker = self.work / ".run.lock"
        self.guard = self.work.with_name(f".{self.work.name}.run.guard")

    def _mark(self, value: str, age: int = 0):
        self.marker.write_text(value, encoding="utf-8")
        if age:
            old = time.time() - age
            os.utime(self.marker, (old, old))

    def _assert_released_guard(self, guard):
        # Unix 保留 inode；Windows 后端允许在释放后删除锁文件。
        if os.name != "nt":
            self.assertTrue(guard.is_file())
        with FileLock(str(guard), timeout=0):
            pass

    def _clean(self):
        opts = SimpleNamespace(memory_report=False, fix_scores=False, clean_work=True)
        with (patch.object(main.env, "data_dir", return_value=self.root),
              patch.object(main, "log"), patch("atexit.register")):
            self.assertEqual(main.run(opts), 0)

    def _spawn_holder(self):
        proc = subprocess.Popen(
            [sys.executable, "-u", "-c", _CHILD, str(self.work)],
            cwd=_ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True,
        )

        def cleanup():
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=5)
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                stream.close()

        self.addCleanup(cleanup)
        lines = queue.Queue()
        reader = threading.Thread(
            target=lambda: lines.put(proc.stdout.readline()), daemon=True)
        reader.start()
        self.assertEqual(lines.get(timeout=10).strip(), "LOCKED")
        reader.join(timeout=1)
        self.assertFalse(reader.is_alive())
        return proc

    def test_live_pid_and_old_live_pid_preserve_audio_and_marker(self):
        for age in (0, 7 * 3600):
            with self.subTest(age=age):
                self._mark(str(os.getpid()), age)
                self.assertFalse(work_lock.acquire(self.work))
                self._clean()
                self.assertEqual(self.audio.read_bytes(), b"active audio")
                self.assertEqual(self.marker.read_text(), str(os.getpid()))

    def test_idle_audio_deleted_but_caches_untouched(self):
        cache = self.work / "recognition.json"
        cache.write_bytes(b"cached result")
        nested = self.work / "nested"
        nested.mkdir()
        nested_audio = nested / "audio.wav"
        nested_audio.write_bytes(b"not a work root")
        self._clean()
        self.assertFalse(self.audio.exists())
        self.assertEqual(cache.read_bytes(), b"cached result")
        self.assertEqual(nested_audio.read_bytes(), b"not a work root")
        self.assertFalse(self.marker.exists())
        self._assert_released_guard(self.guard)

    def test_dead_pid_marker_is_reclaimed(self):
        self._mark("123456789")
        with patch.object(work_lock, "_pid_alive", return_value=False) as alive:
            self._clean()
        alive.assert_called_once_with(123456789)
        self.assertFalse(self.audio.exists())
        self.assertFalse(self.marker.exists())
        self._assert_released_guard(self.guard)

    def test_old_empty_and_malformed_markers_are_reclaimed(self):
        for value in ("", "not a pid", "²", "9" * 5000, "9999999999"):
            with self.subTest(value=value):
                self.audio.write_bytes(b"audio")
                self._mark(value, 301)
                self._clean()
                self.assertFalse(self.audio.exists())
                self.assertFalse(self.marker.exists())

    def test_fresh_empty_marker_is_not_reclaimed(self):
        for value in ("", "²", "9" * 5000, "9999999999"):
            with self.subTest(value=value[:20]):
                self._mark(value)
                self._clean()
                self.assertTrue(self.audio.exists())
                self.assertEqual(self.marker.read_text(), value)

    def test_marker_without_audio_is_also_cleaned(self):
        self.audio.unlink()
        self._mark("", 301)
        self._clean()
        self.assertFalse(self.marker.exists())
        self._assert_released_guard(self.guard)

    def test_lock_acquire_permission_error_preserves_audio(self):
        with patch.object(work_lock.FileLock, "acquire",
                          side_effect=PermissionError("guard denied")):
            self.assertFalse(work_lock.acquire(self.work))
            self._clean()
        self.assertTrue(self.audio.exists())
        self.assertFalse(self.marker.exists())

    def test_lock_constructor_error_fails_closed(self):
        with patch.object(work_lock, "FileLock",
                          side_effect=PermissionError("guard creation denied")):
            self.assertFalse(work_lock.acquire(self.work))
            self._clean()
        self.assertTrue(self.audio.exists())
        self.assertFalse(self.marker.exists())

    def test_marker_write_error_fails_closed_and_releases_guard(self):
        with patch.object(Path, "write_text", side_effect=OSError("marker denied")):
            self.assertFalse(work_lock.acquire(self.work))
            self._clean()
        self.assertTrue(self.audio.exists())
        self.assertFalse(self.marker.exists())
        with FileLock(str(self.guard), timeout=0):
            pass
        self.assertTrue(work_lock.acquire(self.work))

    def test_marker_read_error_fails_closed_and_releases_guard(self):
        self._mark(str(os.getpid()))
        with patch.object(Path, "read_text", side_effect=PermissionError("marker denied")):
            self.assertFalse(work_lock.acquire(self.work))
            self._clean()
        self.assertTrue(self.audio.exists())
        self.assertEqual(self.marker.read_text(), str(os.getpid()))
        with FileLock(str(self.guard), timeout=0):
            pass

    def test_release_without_ownership_preserves_foreign_marker(self):
        self._mark("123456789")
        work_lock.release(self.work)
        work_lock.release_all()
        self.assertEqual(self.marker.read_text(), "123456789")

    def test_release_only_removes_own_marker_and_unlocks_guard(self):
        self.assertTrue(work_lock.acquire(self.work))
        self.assertEqual(self.marker.read_text(), str(os.getpid()))
        work_lock.release(self.work)
        self.assertFalse(self.marker.exists())
        self._assert_released_guard(self.guard)
        self.assertTrue(work_lock.acquire(self.work))
        self._mark("123456789")
        work_lock.release(self.work)
        self.assertEqual(self.marker.read_text(), "123456789")
        with FileLock(str(self.guard), timeout=0):
            pass

    def test_release_all_releases_every_owned_guard(self):
        other = self.root / "other"
        other.mkdir()
        self.assertTrue(work_lock.acquire(self.work))
        self.assertTrue(work_lock.acquire(other))
        work_lock.release_all()
        for directory in (self.work, other):
            self.assertFalse((directory / ".run.lock").exists())
            guard = directory.with_name(f".{directory.name}.run.guard")
            self._assert_released_guard(guard)

    def test_os_lock_blocks_cleanup_even_without_pid_marker(self):
        holder = self._spawn_holder()
        self.marker.unlink()  # 排除 PID 检查，单独证明 OS 独占生效。
        self.assertFalse(work_lock.acquire(self.work))
        self._clean()
        self.assertTrue(self.audio.exists())
        self.assertFalse(self.marker.exists())
        _, error = holder.communicate(input="release\n", timeout=10)
        self.assertEqual(holder.returncode, 0, error)
        self._clean()
        self.assertFalse(self.audio.exists())
        self._assert_released_guard(self.guard)

    def test_guard_survives_work_directory_recreation(self):
        holder = self._spawn_holder()
        shutil.rmtree(self.work)
        self.work.mkdir()
        self.audio.write_bytes(b"recreated audio")
        self.assertTrue(self.guard.is_file())
        self.assertFalse(work_lock.acquire(self.work))
        self._clean()
        self.assertEqual(self.audio.read_bytes(), b"recreated audio")
        _, error = holder.communicate(input="release\n", timeout=10)
        self.assertEqual(holder.returncode, 0, error)
        self._clean()
        self.assertFalse(self.audio.exists())

    def test_crashed_process_releases_os_lock_and_dead_pid_is_reclaimed(self):
        holder = self._spawn_holder()
        self.assertEqual(self.marker.read_text(), str(holder.pid))
        _, error = holder.communicate(input="crash\n", timeout=10)
        self.assertEqual(holder.returncode, 7, error)
        self.assertTrue(self.marker.exists())
        self.assertFalse(work_lock._pid_alive(holder.pid))
        self._clean()
        self.assertFalse(self.audio.exists())
        self.assertFalse(self.marker.exists())
        self._assert_released_guard(self.guard)


if __name__ == "__main__":
    unittest.main()
