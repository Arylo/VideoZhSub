"""同步锁回归：同线程重入、线程/进程互斥与异常释放。"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from videosub.pipelines.sync_remote import sync_lock

_ROOT = Path(__file__).resolve().parents[2]
_CHILD = textwrap.dedent("""
    import sys
    from types import SimpleNamespace

    from videosub.pipelines.sync_remote import sync_lock

    mem = SimpleNamespace(path=sys.argv[1])
    mode = sys.argv[2]
    if mode == "hold":
        with sync_lock(mem):
            print("LOCKED", flush=True)
            sys.stdin.readline()
    elif mode == "try":
        print("READY", flush=True)
        with sync_lock(mem):
            print("ACQUIRED", flush=True)
    else:
        raise SystemExit(f"unknown mode: {mode}")
""")


class SyncLockTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = Path(self._tmp.name) / "zhsub.db"
        self.mem = SimpleNamespace(path=self.db_path)

    def _spawn(self, mode: str) -> subprocess.Popen:
        proc = subprocess.Popen(
            [sys.executable, "-c", _CHILD, str(self.db_path), mode],
            cwd=_ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True,
        )

        def cleanup():
            if proc.poll() is None:
                proc.kill()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    stream.close()

        self.addCleanup(cleanup)
        return proc

    def test_same_thread_nested_lock_is_reentrant(self):
        steps = []
        with sync_lock(self.mem):
            steps.append("outer")
            with sync_lock(SimpleNamespace(path=str(self.db_path))):
                steps.append("inner")
            steps.append("outer-again")
        self.assertEqual(steps, ["outer", "inner", "outer-again"])

    def test_another_thread_waits_until_release(self):
        started = threading.Event()
        entered = threading.Event()

        def worker():
            started.set()
            with sync_lock(SimpleNamespace(path=str(self.db_path))):
                entered.set()

        thread = threading.Thread(target=worker, daemon=True)
        with sync_lock(self.mem):
            thread.start()
            self.assertTrue(started.wait(2))
            self.assertFalse(entered.wait(0.3), "锁被持有，另一线程不应进入")
        self.assertTrue(entered.wait(5))
        thread.join(5)
        self.assertFalse(thread.is_alive())

    def test_thread_lock_alone_serializes_threads(self):
        entered = threading.Event()

        def worker():
            with sync_lock(self.mem):
                entered.set()

        with patch("videosub.pipelines.sync_remote.FileLock", lambda _path: nullcontext()):
            with sync_lock(self.mem):
                thread = threading.Thread(target=worker, daemon=True)
                thread.start()
                self.assertFalse(entered.wait(0.3), "文件锁被替换为空操作时，线程锁仍应互斥")
            self.assertTrue(entered.wait(5))
            thread.join(5)
            self.assertFalse(thread.is_alive())

    def test_symlink_alias_is_reentrant_in_same_thread(self):
        real_dir = Path(self._tmp.name) / "real"
        real_dir.mkdir()
        alias_dir = Path(self._tmp.name) / "alias"
        try:
            os.symlink(real_dir, alias_dir, target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"不能创建目录符号链接：{error}")
        with sync_lock(SimpleNamespace(path=real_dir / "zhsub.db")):
            with sync_lock(SimpleNamespace(path=alias_dir / "zhsub.db")):
                pass

    def test_another_process_waits_until_release(self):
        holder = self._spawn("hold")
        self.assertEqual(holder.stdout.readline().strip(), "LOCKED")
        waiter = self._spawn("try")
        self.assertEqual(waiter.stdout.readline().strip(), "READY")
        try:
            returncode = waiter.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            pass
        else:
            self.fail(f"锁被持有，另一进程却已退出：rc={returncode}")
        holder.stdin.write("\n")
        holder.stdin.flush()
        _, err = holder.communicate(timeout=5)
        self.assertEqual(holder.returncode, 0, err)
        out, err = waiter.communicate(timeout=10)
        self.assertEqual(waiter.returncode, 0, err)
        self.assertIn("ACQUIRED", out)

    def test_exception_releases_lock(self):
        with self.assertRaisesRegex(RuntimeError, "boom"):
            with sync_lock(self.mem):
                raise RuntimeError("boom")
        with sync_lock(self.mem):
            pass
        entered = threading.Event()

        def worker():
            with sync_lock(self.mem):
                entered.set()

        with sync_lock(self.mem):
            thread = threading.Thread(target=worker, daemon=True)
            thread.start()
            self.assertFalse(entered.wait(0.3), "异常后再次拿到锁时，不应残留重入标记")
        self.assertTrue(entered.wait(5))
        thread.join(5)
        self.assertFalse(thread.is_alive())
        waiter = self._spawn("try")
        out, err = waiter.communicate(timeout=10)
        self.assertEqual(waiter.returncode, 0, err)
        self.assertIn("ACQUIRED", out)


if __name__ == "__main__":
    unittest.main()
