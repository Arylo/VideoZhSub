"""模型下载选项的回归：默认跳过已有、force 传递、空列表不回退到翻译模型。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from videosub.modelhub import __main__ as mhcli
from videosub.modelhub import catalog, download, fetch
from videosub.modelhub.adapters import roles
from videosub.utils import env


class FetchSelectionTests(unittest.TestCase):
    def test_empty_names_do_not_fall_back_to_translate_engines(self):
        logs = []
        with mock.patch.object(fetch, "fetch_one") as one:
            bad = fetch.fetch([], log=logs.append)
        self.assertEqual(bad, 0)
        one.assert_not_called()
        self.assertEqual(logs, ["ALL DONE  (失败 0 个)"])

    def test_existing_model_is_skipped_without_force(self):
        logs = []
        adapter = mock.Mock()
        target = Path("/models/vad.bin")
        with (
            mock.patch.object(fetch.resolve, "target_path", return_value=target),
            mock.patch.object(fetch.resolve, "resolve", return_value=target),
            mock.patch.object(fetch.adapters, "get", return_value=adapter),
        ):
            ok = fetch.fetch_one("vad", log=logs.append)
        self.assertTrue(ok)
        adapter.fetch.assert_not_called()
        self.assertTrue(any("[skip]" in line and "已存在" in line for line in logs))

    def test_force_reaches_adapter_even_when_model_exists(self):
        logs = []
        adapter = mock.Mock()
        adapter.fetch.return_value = True
        target = Path("/models/vad.bin")
        with (
            mock.patch.object(fetch.resolve, "target_path", return_value=target),
            mock.patch.object(fetch.resolve, "resolve", return_value=target),
            mock.patch.object(fetch.adapters, "get", return_value=adapter),
        ):
            ok = fetch.fetch_one("vad", log=logs.append, dry_run=True, force=True)
        self.assertTrue(ok)
        adapter.fetch.assert_called_once_with(log=logs.append, dry_run=True, force=True)

    def test_batch_passes_force_and_dry_run_to_each_model(self):
        logs = []

        def log(message):
            logs.append(message)

        with mock.patch.object(fetch, "fetch_one", return_value=True) as one:
            bad = fetch.fetch(["vad", "asr"], log=log, dry_run=True, force=True)
        self.assertEqual(bad, 0)
        self.assertEqual(one.call_args_list, [
            mock.call("vad", log=log, dry_run=True, force=True),
            mock.call("asr", log=log, dry_run=True, force=True),
        ])


class AdapterFetchForceTests(unittest.TestCase):
    def _adapter(self, cls, meta):
        adapter = object.__new__(cls)
        adapter.name = "fake"
        adapter.meta = meta
        return adapter

    def test_manual_file_force_is_forwarded_to_download(self):
        meta = {"label": "Fake", "repo": "org/repo", "files": ["model.gguf"],
                "kind": "file", "roles": ["translate"], "status": "ok"}
        adapter = self._adapter(roles.ManualAdapter, meta)
        with mock.patch.object(roles.download, "hf_file", return_value=True) as hf:
            ok = adapter.fetch(log=print, force=True)
        self.assertTrue(ok)
        hf.assert_called_once_with(meta, log=print, force=True)

    def test_manual_dir_force_is_forwarded_to_snapshot(self):
        meta = {"label": "Fake", "repo": "org/repo", "files": ["folder"],
                "kind": "dir", "roles": ["score"], "status": "ok"}
        adapter = self._adapter(roles.ManualAdapter, meta)
        with mock.patch.object(roles.download, "hf_snapshot", return_value=True) as snap:
            ok = adapter.fetch(log=print, force=True)
        self.assertTrue(ok)
        snap.assert_called_once_with(meta, log=print, force=True)

    def test_gguf_force_is_forwarded_to_download(self):
        meta = {"label": "Fake", "repo": "org/repo", "files": ["model.gguf"],
                "kind": "file", "roles": ["translate"], "status": "ok"}
        adapter = self._adapter(roles.GGUFAdapter, meta)
        with mock.patch.object(roles.download, "hf_file", return_value=True) as hf:
            ok = adapter.fetch(log=print, force=True)
        self.assertTrue(ok)
        hf.assert_called_once_with(meta, log=print, force=True)

    def test_dry_run_with_force_only_prints_plan(self):
        for cls, kind in ((roles.ManualAdapter, "file"), (roles.GGUFAdapter, "dir")):
            with self.subTest(cls=cls.__name__, kind=kind):
                meta = {"label": "Fake", "repo": "org/repo", "files": ["model.bin"],
                        "kind": kind, "roles": ["translate"], "status": "ok"}
                adapter = self._adapter(cls, meta)
                logs = []
                with (mock.patch.object(roles.download, "hf_file",
                                        side_effect=AssertionError("dry-run must not download")),
                      mock.patch.object(roles.download, "hf_snapshot",
                                        side_effect=AssertionError("dry-run must not download"))):
                    ok = adapter.fetch(log=logs.append, dry_run=True, force=True)
                self.assertTrue(ok)
                self.assertTrue(any(line.startswith("[plan]") for line in logs))


class DownloadPrimitiveTests(unittest.TestCase):
    def test_hf_file_passes_force_download_and_replaces_existing(self):
        for force in (False, True):
            with self.subTest(force=force), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                (root / "model.gguf").write_bytes(b"old")
                calls = []

                def fake_hub(**kw):
                    calls.append(kw)
                    path = Path(kw["local_dir"]) / kw["filename"]
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b"GGUF newer")
                    return str(path)

                meta = {"label": "Fake", "repo": "org/repo", "files": ["model.gguf"],
                        "remote": "remote.gguf"}
                with (mock.patch.object(download.resolve, "models_dir", return_value=root),
                      mock.patch.object(download, "_hub",
                                        return_value=SimpleNamespace(hf_hub_download=fake_hub))):
                    ok = download.hf_file(meta, log=lambda _: None, force=force)
                self.assertTrue(ok)
                self.assertIs(calls[0]["force_download"], force)
                self.assertEqual((root / "model.gguf").read_bytes(), b"GGUF newer")
                self.assertFalse((root / ".download").exists())

    def test_hf_snapshot_passes_force_download(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            calls = []

            def fake_snapshot(**kw):
                calls.append(kw)
                dest = Path(kw["local_dir"])
                dest.mkdir(parents=True, exist_ok=True)
                (dest / "model.safetensors").write_bytes(b"weight")
                return str(dest)

            meta = {"label": "Fake", "repo": "org/repo", "files": ["folder"],
                    "markers": ["model.safetensors"]}
            with (mock.patch.object(download.resolve, "models_dir", return_value=root),
                  mock.patch.object(download, "_hub",
                                    return_value=SimpleNamespace(snapshot_download=fake_snapshot))):
                ok = download.hf_snapshot(meta, log=lambda _: None, force=True)
            self.assertTrue(ok)
            self.assertIs(calls[0]["force_download"], True)

    def test_snapshot_without_model_marker_fails_and_preserves_partial_directory(self):
        meta = catalog.meta("cometkiwi")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dest = root / meta["files"][0]
            def partial_snapshot(**kw):
                dest.mkdir(parents=True)
                (dest / "config.json").write_text("{}")
                return str(dest)
            logs = []
            with (mock.patch.object(download.resolve, "models_dir", return_value=root),
                  mock.patch.object(download, "_hub", return_value=SimpleNamespace(
                      snapshot_download=partial_snapshot))):
                self.assertFalse(download.hf_snapshot(meta, log=logs.append))
                self.assertIsNone(download.resolve.resolve("cometkiwi"))
            self.assertEqual((dest / "config.json").read_text(), "{}")
            self.assertTrue(logs[-1].startswith("[fail]"))

    def test_snapshot_nested_and_glob_markers_match_resolver(self):
        for name, marker in (("cometkiwi", "checkpoints/model.ckpt"),
                             ("nllb", "pytorch_model-00001.bin")):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                meta = catalog.meta(name)
                dest = root / meta["files"][0]
                def complete_snapshot(**kw):
                    weight = dest / marker
                    weight.parent.mkdir(parents=True)
                    weight.write_bytes(b"weight")
                    return str(dest)
                with (mock.patch.object(download.resolve, "models_dir", return_value=root),
                      mock.patch.object(download, "_hub", return_value=SimpleNamespace(
                          snapshot_download=complete_snapshot))):
                    self.assertTrue(download.hf_snapshot(meta, log=lambda _: None))
                    self.assertEqual(download.resolve.resolve(name), dest)

    def test_snapshot_fallback_requires_target_marker_and_keeps_force(self):
        for complete in (False, True):
            with self.subTest(complete=complete), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                meta = catalog.meta("cometkiwi")
                dest = root / meta["files"][0]
                def fallback(*args, **kw):
                    dest.mkdir(parents=True)
                    (dest / "config.json").write_text("{}")
                    if complete:
                        (dest / "checkpoints").mkdir()
                        (dest / "checkpoints/model.ckpt").write_bytes(b"weight")
                    return dest
                with (mock.patch.object(download.resolve, "models_dir", return_value=root),
                      mock.patch.object(download, "_hub", return_value=SimpleNamespace(
                          snapshot_download=mock.Mock(side_effect=OSError("mirror failed")))),
                      mock.patch.object(download, "_is_mirror", return_value=True),
                      mock.patch.object(download, "_fallback", side_effect=fallback) as retry):
                    self.assertEqual(download.hf_snapshot(meta, log=lambda _: None, force=True), complete)
                    retry.assert_called_once_with("dir", meta["repo"], "", str(dest), force=True)
                self.assertTrue((dest / "config.json").is_file())

    def test_fallback_passes_force_to_subprocess(self):
        done = SimpleNamespace(returncode=0, stdout="/tmp/out\n", stderr="")
        for force, expected in ((False, "0"), (True, "1")):
            with self.subTest(force=force):
                with mock.patch.object(download.subprocess, "run", return_value=done) as run:
                    download._fallback("file", "org/repo", "remote.gguf", "/tmp/models", force=force)
                command = run.call_args.args[0]
                self.assertEqual(command[-1], expected)
                self.assertIn("force_download", command[2])
                self.assertEqual(run.call_args.kwargs.get("encoding"), "utf-8")
                self.assertIn("sys.stdout.reconfigure(encoding='utf-8'", command[2])


class DownloadEnvironmentTests(unittest.TestCase):
    def test_xet_is_disabled_by_default_before_hub_import(self):
        hub = SimpleNamespace()
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.dict(sys.modules, {"huggingface_hub": hub}):
            self.assertIs(download._hub(), hub)
            self.assertEqual(env.get(env.HF_HUB_DISABLE_XET), "1")

    def test_xet_opt_in_and_explicit_disable_value_are_preserved(self):
        for value in ("1", "true", " YES ", "0", ""):
            for disabled in (None, "0", "1", ""):
                with self.subTest(enabled=value, disabled=disabled):
                    current = {env.HF_HUB_ENABLE_XET: value}
                    if disabled is not None:
                        current[env.HF_HUB_DISABLE_XET] = disabled
                    with mock.patch.dict(os.environ, current, clear=True), \
                            mock.patch.dict(sys.modules, {"huggingface_hub": SimpleNamespace()}):
                        download._hub()
                        expected = disabled
                        if disabled is None and value.strip().lower() not in ("1", "true", "yes"):
                            expected = "1"
                        self.assertEqual(env.get(env.HF_HUB_DISABLE_XET), expected)

    def test_mirror_detection_uses_environment_endpoint(self):
        for endpoint, expected in (("", False), ("https://huggingface.co", False),
                                   (" https://hf-mirror.com ", True)):
            with self.subTest(endpoint=endpoint), \
                    mock.patch.dict(os.environ, {env.HF_ENDPOINT: endpoint}, clear=True):
                self.assertEqual(download._is_mirror(), expected)

    def test_official_fallback_only_overrides_child_environment(self):
        original = {"PATH": "test-path", "HTTPS_PROXY": "http://test-proxy",
                    env.HF_ENDPOINT: "https://hf-mirror.com", env.HF_HUB_ENABLE_XET: "1",
                    env.HF_HUB_DISABLE_XET: "0", env.HF_HUB_ENABLE_HF_TRANSFER: "1"}
        done = SimpleNamespace(returncode=0, stdout="/tmp/out\n", stderr="")
        with mock.patch.dict(os.environ, original, clear=True), \
                mock.patch.object(download.subprocess, "run", return_value=done) as run:
            self.assertEqual(download._fallback("file", "org/repo", "model.gguf", "/tmp/models"),
                             Path("/tmp/out"))
            child = run.call_args.kwargs["env"]
            self.assertEqual(child, {**original, env.HF_ENDPOINT: "https://huggingface.co",
                                   env.HF_HUB_DISABLE_XET: "1", env.HF_HUB_ENABLE_HF_TRANSFER: "0"})
            self.assertEqual(dict(os.environ), original)

    def test_environment_snapshot_is_independent_and_xet_keys_are_documented(self):
        with mock.patch.dict(os.environ, {"EXAMPLE": "parent"}, clear=True):
            copied = env.snapshot()
            copied["EXAMPLE"] = "child"
            self.assertEqual(env.get("EXAMPLE"), "parent")
        keys = [row["key"] for row in env.SPEC]
        for key in (env.HF_HUB_ENABLE_XET, env.HF_HUB_DISABLE_XET):
            self.assertEqual(keys.count(key), 1)
            self.assertIn(key, env.render_env_example())
            self.assertIn(key, env.render_doc_table())


class ModelhubCliFetchTests(unittest.TestCase):
    def test_fetch_entry_passes_force_to_fetch_layer(self):
        with mock.patch.object(mhcli.fetch, "fetch", return_value=0) as ff:
            code = mhcli.main(["fetch", "hy_mt", "--force", "--dry-run"])
        self.assertEqual(code, 0)
        ff.assert_called_once_with(["hy_mt"], dry_run=True, force=True)

    def test_fetch_default_still_selects_all_enabled_translate_engines(self):
        with mock.patch.object(mhcli.fetch, "fetch", return_value=0) as ff:
            code = mhcli.main(["fetch", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertEqual(ff.call_args.args[0], catalog.translate_engines())
        self.assertTrue(ff.call_args.kwargs["dry_run"])
        self.assertFalse(ff.call_args.kwargs["force"])


if __name__ == "__main__":
    unittest.main()
