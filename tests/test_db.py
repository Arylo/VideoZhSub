"""库结构与迁移回归检查 —— 不需要模型权重。

Run: python -m unittest discover -s tests -v
"""

import io
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from videosub.db import migrate
from videosub.db import sqlite as db
from videosub.modelhub import catalog as mod_catalog
from videosub.services import memory as tmmem
from videosub.services import models_db

# 老库结构：自增 line.id + sha1 key，tr/best 存模型文件名，耗时挤在 tr.sec
OLD_SQL = """
CREATE TABLE line (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL UNIQUE,
  src_text TEXT NOT NULL, src_lang TEXT NOT NULL, tgt_lang TEXT NOT NULL,
  created_at REAL NOT NULL);
CREATE TABLE tr (line_id INTEGER NOT NULL, engine TEXT NOT NULL, model TEXT,
  text TEXT NOT NULL, score REAL, sec REAL, updated_at REAL NOT NULL,
  PRIMARY KEY (line_id, engine));
CREATE INDEX idx_tr_engine ON tr(engine);
CREATE TABLE best (line_id INTEGER PRIMARY KEY, engine TEXT, model TEXT, text TEXT,
  score REAL, updated_at REAL NOT NULL);
CREATE INDEX idx_best_score ON best(score);
CREATE TABLE model (name TEXT PRIMARY KEY, label TEXT NOT NULL, role TEXT NOT NULL,
  status TEXT NOT NULL, path TEXT, exists_ INTEGER NOT NULL DEFAULT 0, bytes INTEGER,
  synced_at REAL NOT NULL, is_fast INTEGER NOT NULL DEFAULT 0);
CREATE INDEX model_role ON model(role);
CREATE INDEX model_exists ON model(exists_);
PRAGMA user_version = 2;
"""

SRC, TGT = "jpn_Jpan", "zho_Hans"

# 更老的结构：tr 没有 sec 列、model 没有 is_fast 列，分数口径还是 0~1
OLDER_SQL = """
CREATE TABLE line (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL UNIQUE,
  src_text TEXT NOT NULL, src_lang TEXT NOT NULL, tgt_lang TEXT NOT NULL,
  created_at REAL NOT NULL);
CREATE TABLE tr (line_id INTEGER NOT NULL, engine TEXT NOT NULL, model TEXT,
  text TEXT NOT NULL, score REAL, updated_at REAL NOT NULL, PRIMARY KEY (line_id, engine));
CREATE TABLE best (line_id INTEGER PRIMARY KEY, engine TEXT, model TEXT, text TEXT,
  score REAL, updated_at REAL NOT NULL);
CREATE TABLE model (name TEXT PRIMARY KEY, label TEXT NOT NULL, role TEXT NOT NULL,
  status TEXT NOT NULL, path TEXT, exists_ INTEGER NOT NULL DEFAULT 0, bytes INTEGER,
  synced_at REAL NOT NULL);
"""




class MigrationLedger(unittest.TestCase):
    def test_fresh_db_and_no_rerun(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "zhsub.db"
            mem = tmmem.Memory(path)
            tables = {r[0] for r in mem.db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
            self.assertLessEqual({"line", "tr", "tr_sec", "best", "model", "model_file",
                                  "migrations"}, tables)
            ledger = [r[0] for r in mem.db.execute("SELECT name FROM migrations ORDER BY name")]
            self.assertEqual(ledger, ["0000_migrations.sql", "0001_prepare_legacy.py",
                                     "0002_init.sql", "0003_import_legacy.py"])
            self.assertEqual(migrate.run(mem.db), [])      # 第二次打开：什么都不跑
            mem.close()

    def test_legacy_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            weight = root / "Hy-MT3-1.8B-Q4_K_M.gguf"
            weight.write_bytes(b"fake-gguf-bytes")
            db = root / "zhsub.db"
            conn = sqlite3.connect(db)
            conn.executescript(OLD_SQL)
            conn.execute("INSERT INTO model(name, label, role, status, path, exists_, bytes,"
                         " synced_at, is_fast) VALUES ('hy_mt','Hy-MT3','translate','ok',?,1,16,"
                         " 1.0, 1)", (str(weight),))
            conn.execute("INSERT INTO model(name, label, role, status, path, exists_, bytes,"
                         " synced_at, is_fast) VALUES ('gone','没了','translate','ok',NULL,0,"
                         " NULL, 1.0, 0)")
            conn.execute("INSERT INTO line(id, key, src_text, src_lang, tgt_lang, created_at)"
                         " VALUES (7,'sha1',' 新 しい ',?,?, 5.0)", (SRC, TGT))
            conn.execute("INSERT INTO tr(line_id, engine, model, text, score, sec, updated_at)"
                         " VALUES (7,'hy_mt','Hy-MT3-1.8B-Q4_K_M.gguf','新的',66.5,0.25,6.0)")
            conn.execute("INSERT INTO best(line_id, engine, model, text, score, updated_at)"
                         " VALUES (7,'hy_mt','Hy-MT3-1.8B-Q4_K_M.gguf','新的',66.5,6.0)")
            conn.commit()
            conn.close()

            mem = tmmem.Memory(db)          # 打开即迁移
            want_id = tmmem.line_id(" 新 しい ", SRC, TGT)
            self.assertEqual(mem.db.execute("SELECT id FROM line").fetchone()[0], want_id)
            mid = "hy-mt3-1-8b"          # adapters/hy-mt3-1-8b.json 里声明的 id
            self.assertEqual(
                mem.db.execute("SELECT id FROM model WHERE name = 'hy_mt'").fetchone()[0], mid)
            self.assertEqual(mem.db.execute("SELECT model_id FROM tr").fetchone()[0], mid)
            self.assertEqual(mem.db.execute("SELECT model_id FROM best").fetchone()[0], mid)
            self.assertEqual(tuple(mem.db.execute(
                "SELECT created_at, updated_at FROM tr").fetchone()), (6.0, 6.0))
            self.assertEqual(tuple(mem.db.execute(
                "SELECT created_at, updated_at FROM best").fetchone()), (6.0, 6.0))
            self.assertEqual(mem.db.execute("SELECT model_id FROM tr_sec").fetchone()[0], mid)
            self.assertEqual(mem.db.execute("SELECT sec FROM tr_sec").fetchone()[0], 0.25)
            status = dict(mem.db.execute("SELECT name, status FROM model_file").fetchall())
            self.assertEqual(status, {"hy_mt": "ok", "gone": "missing"})
            # catalog 里没有的模型名：id 原样留在那，不猜也不清空
            self.assertEqual(
                mem.db.execute("SELECT id FROM model WHERE name = 'gone'").fetchone()[0], "gone")
            # 表间只有逻辑关联：不声明外键（否则删除原文会级联清掉译文）
            for table in ("line", "tr", "tr_sec", "best", "model", "model_file"):
                self.assertEqual(mem.db.execute(
                    f"PRAGMA foreign_key_list({table})").fetchall(), [], table)
            mem.close()

    def test_failed_migration_rolls_back_and_reruns(self):
        """搬数据那一步崩了：整体回滚、不记账，下次打开重跑一遍补齐。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            weight = root / "w.gguf"
            weight.write_bytes(b"fake-gguf")
            db = root / "zhsub.db"
            conn = sqlite3.connect(db)
            conn.executescript(OLD_SQL)
            conn.execute("INSERT INTO model(name, label, role, status, path, exists_, bytes,"
                         " synced_at, is_fast) VALUES ('hy_mt','Hy-MT3','translate','ok',?,1,8,1.0,0)",
                         (str(weight),))
            conn.execute("INSERT INTO line(id, key, src_text, src_lang, tgt_lang, created_at)"
                         " VALUES (3,'sha1','半路崩了',?,?, 5.0)", (SRC, TGT))
            conn.execute("INSERT INTO tr(line_id, engine, model, text, score, sec, updated_at)"
                         " VALUES (3,'hy_mt','w.gguf','搬到一半',50.0,0.3,6.0)")
            conn.commit()
            conn.close()
            real_load = migrate._load

            def broken(path):
                module = real_load(path)
                if path.name == "0003_import_legacy.py":
                    real_up = module.up            # 先取走真的（否则下面的包装会递归）

                    def up(conn, log=print):
                        real_up(conn, log)             # 先真搬一遍
                        raise RuntimeError("模拟搬到一半崩了")

                    module.__dict__["up"] = up
                return module

            with mock.patch.object(migrate, "_load", broken):
                mem = tmmem.Memory(db)                  # 记忆库是 soft：崩了只降级，不打断出字幕
            self.assertFalse(mem.usable)
            self.assertIn("模拟搬到一半崩了", mem.error)
            raw = sqlite3.connect(db)
            self.assertIsNotNone(
                raw.execute("SELECT 1 FROM sqlite_master WHERE name = '_old_line'").fetchone())
            self.assertEqual(raw.execute("SELECT COUNT(*) FROM line").fetchone()[0], 0)
            raw.close()
            mem = tmmem.Memory(db)                      # 再打开（不打补丁）：重跑、补齐
            self.assertTrue(mem.usable)
            self.assertIsNone(mem.db.execute(
                "SELECT 1 FROM sqlite_master WHERE name = '_old_line'").fetchone())
            self.assertEqual(mem.db.execute("SELECT text FROM tr").fetchone()[0], "搬到一半")
            self.assertEqual(mem.db.execute("SELECT sec FROM tr_sec").fetchone()[0], 0.3)
            self.assertEqual(mem.db.execute("SELECT model_id FROM tr").fetchone()[0],
                             "hy-mt3-1-8b")
            self.assertEqual(mem.db.execute("SELECT COUNT(*) FROM line").fetchone()[0], 1)
            mem.close()


    def test_older_legacy_import(self):
        """没有 `sec` 列的那种老库：分数按 0~1 存，搬的时候统一放大成百分制。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            weight = root / "w.gguf"
            weight.write_bytes(b"fake-gguf")
            db = root / "zhsub.db"
            conn = sqlite3.connect(db)
            conn.executescript(OLDER_SQL)
            conn.execute("INSERT INTO model(name, label, role, status, path, exists_, bytes,"
                         " synced_at) VALUES ('hy_mt','Hy-MT3','translate','ok',?,1,8,1.0)",
                         (str(weight),))
            conn.execute("INSERT INTO line(id, key, src_text, src_lang, tgt_lang, created_at)"
                         " VALUES (1,'sha1','古い库',?,?, 5.0)", (SRC, TGT))
            conn.execute("INSERT INTO tr(line_id, engine, model, text, score, updated_at)"
                         " VALUES (1,'hy_mt','w.gguf','旧库',0.6642,6.0)")
            conn.execute("INSERT INTO best(line_id, engine, model, text, score, updated_at)"
                         " VALUES (1,'hy_mt','w.gguf','旧库',0.6642,6.0)")
            conn.commit()
            conn.close()
            mem = tmmem.Memory(db)
            mid = "hy-mt3-1-8b"
            self.assertEqual(mem.db.execute("SELECT score FROM tr").fetchone()[0], 66.42)
            self.assertEqual(mem.db.execute("SELECT score FROM best").fetchone()[0], 66.42)
            self.assertEqual(mem.db.execute("SELECT model_id FROM tr").fetchone()[0], mid)
            self.assertEqual(mem.db.execute("SELECT COUNT(*) FROM tr_sec").fetchone()[0], 0)
            self.assertEqual(dict(mem.db.execute("SELECT name, is_fast FROM model_file")),
                             {"hy_mt": 0})
            mem.close()

    def test_already_migrated_reopen(self):
        """已经迁过的库再打开（下一台同事第二次跑）：不改数据、不重跑迁移。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "zhsub.db"
            mem = tmmem.Memory(path)
            mem.save_many([("一行", SRC, TGT, {"hy_mt": {"text": "一行译", "score": 80.0,
                                                         "sec": 0.2, "model_id": "e" * 32}},
                            None)])
            mem.save_best([("一行", SRC, TGT, {"engine": "hy_mt", "text": "一行译",
                                               "score": 80.0, "model_id": "e" * 32})])
            mem.close()
            again = tmmem.Memory(path)
            self.assertEqual(migrate.run(again.db), [])
            db = again.db
            counts = [db.execute("SELECT COUNT(*) FROM line").fetchone()[0],
                      db.execute("SELECT COUNT(*) FROM tr").fetchone()[0],
                      db.execute("SELECT COUNT(*) FROM tr_sec").fetchone()[0],
                      db.execute("SELECT COUNT(*) FROM best").fetchone()[0],
                      db.execute("SELECT COUNT(*) FROM migrations").fetchone()[0]]
            self.assertEqual(counts, [1, 1, 1, 1, 4])
            again.close()

    def test_missing_weight_files(self):
        """下一台机器上没有权重文件：身份仍来自声明，译文与耗时照样搬过去。"""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "zhsub.db"
            conn = sqlite3.connect(db)
            conn.executescript(OLD_SQL)
            conn.execute("INSERT INTO model(name, label, role, status, path, exists_, bytes,"
                         " synced_at, is_fast) VALUES ('hy_mt','Hy-MT3','translate','ok',"
                         " '/nowhere/w.gguf',1,8,1.0,0)")
            conn.execute("INSERT INTO line(id, key, src_text, src_lang, tgt_lang, created_at)"
                         " VALUES (9,'sha1','重装机器',?,?, 5.0)", (SRC, TGT))
            conn.execute("INSERT INTO tr(line_id, engine, model, text, score, sec, updated_at)"
                         " VALUES (9,'hy_mt','w.gguf','没权重的旧译',70.0,0.5,6.0)")
            conn.commit()
            conn.close()
            mem = tmmem.Memory(db)          # 打开即迁移，不能抛
            # 身份来自 json、不来自磁盘：权重不在也有 id，耗时也跟着搬过去
            self.assertEqual(mem.db.execute("SELECT model_id FROM tr").fetchone()[0],
                             "hy-mt3-1-8b")
            self.assertEqual(mem.db.execute("SELECT text FROM tr").fetchone()[0], "没权重的旧译")
            self.assertEqual(mem.db.execute("SELECT sec FROM tr_sec").fetchone()[0], 0.5)
            mem.close()

    def test_percent_low_score_not_inflated(self):
        """百分制那版（有 sec 列）的 0.8 分就是 0.8 分，不能按数值猜成 0~1 放大 100 倍。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            weight = root / "w.gguf"
            weight.write_bytes(b"fake-gguf")
            db = root / "zhsub.db"
            conn = sqlite3.connect(db)
            conn.executescript(OLD_SQL)
            conn.execute("INSERT INTO model(name, label, role, status, path, exists_, bytes,"
                         " synced_at, is_fast) VALUES ('hy_mt','Hy-MT3','translate','ok',?,1,8,1.0,0)",
                         (str(weight),))
            conn.execute("INSERT INTO line(id, key, src_text, src_lang, tgt_lang, created_at)"
                         " VALUES (1,'sha1','低分',?,?, 5.0)", (SRC, TGT))
            conn.execute("INSERT INTO tr(line_id, engine, model, text, score, sec, updated_at)"
                         " VALUES (1,'hy_mt','w.gguf','低分译',0.8,0.3,6.0)")
            conn.commit()
            conn.close()
            mem = tmmem.Memory(db)
            self.assertEqual(mem.db.execute("SELECT score FROM tr").fetchone()[0], 0.8)
            mem.close()

    def test_legacy_basename_collision_fallback_and_missing_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "zhsub.db"
            conn = sqlite3.connect(path)
            conn.executescript(OLD_SQL)
            for name, file in (("hy_mt", "/a/w.gguf"), ("qwen3", "/b/w.gguf"),
                               ("gemma3_4b", "/a/gemma.gguf"), ("nllb", None)):
                conn.execute("INSERT INTO model VALUES (?,?,?,'ok',?,0,8,1,0)",
                             (name, name, "translate", file))
            conn.execute("INSERT INTO line VALUES (1,'k','原文',?,?,1)", (SRC, TGT))
            for engine, file, sec in (("hy_mt", "w.gguf", 0.25), ("qwen3", "w.gguf", 0.9),
                                      ("translategemma", "gemma.gguf", 0.2),
                                      ("nllb", "gone", 0.5)):
                conn.execute("INSERT INTO tr VALUES (1,?,?,?,50,?,2)",
                             (engine, file, engine + "译", sec))
                conn.execute("INSERT OR REPLACE INTO best VALUES (1,?,?,?,50,2)",
                             (engine, file, engine + "译"))
            conn.commit()
            conn.close()
            with tmmem.Memory(path) as mem:
                self.assertTrue(mem.usable, mem.error)
                self.assertEqual(dict(mem.db.execute("SELECT engine, model_id FROM tr")),
                                 {"hy_mt": "hy-mt3-1-8b", "qwen3": "qwen3-5-4b",
                                  "translategemma": "gemma3-4b", "nllb": "nllb-200-3-3b"})
                self.assertEqual(dict(mem.db.execute("SELECT model_id, sec FROM tr_sec")),
                                 {"hy-mt3-1-8b": 0.25, "qwen3-5-4b": 0.9,
                                  "gemma3-4b": 0.2, "nllb-200-3-3b": 0.5})
                states = {r[0] for r in mem.db.execute("SELECT status FROM model_file")}
                self.assertEqual(states, {"missing"})

    def test_normalized_collision_keeps_newer_and_orphan_rolls_back(self):
        for orphan in (False, True):
            with self.subTest(orphan=orphan), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "zhsub.db"
                conn = sqlite3.connect(path)
                conn.executescript(OLD_SQL)
                for lid, text in ((1, "原文"), (2, " 原文 ")):
                    conn.execute("INSERT INTO line VALUES (?,?, ?,?,?,1)",
                                 (lid, str(lid), text, SRC, TGT))
                    conn.execute("INSERT INTO tr VALUES (?,'hy_mt',NULL,?,50,0.3,?)",
                                 (lid, "新译" if lid == 1 else "旧译", 10 if lid == 1 else 2))
                if orphan:
                    conn.execute("INSERT INTO best VALUES (3,'hy_mt',NULL,'孤儿',50,1)")
                conn.commit()
                conn.close()
                with tmmem.Memory(path) as mem:
                    self.assertEqual(mem.usable, not orphan, mem.error)
                    if not orphan:
                        self.assertEqual(mem.db.execute("SELECT text FROM tr").fetchone()[0], "新译")
                    else:
                        self.assertIn("缺原文行", mem.error)
                        with sqlite3.connect(path) as raw:
                            self.assertEqual(raw.execute("SELECT COUNT(*) FROM _old_tr").fetchone()[0], 2)
                            self.assertIsNone(raw.execute("SELECT 1 FROM migrations WHERE name = ?",
                                ("0003_import_legacy.py",)).fetchone())

class MigrationLedgerRobustness(unittest.TestCase):
    """重复执行 / 旧账本 / 内容漂移 / 并发首开：都是「打开库」时会碰到的事。"""

    def test_recorded_sql_can_rerun_without_unique_error(self):
        """`.sql` 迁移写成可重复执行：账本行被手动删掉后再跑一遍，不应报 UNIQUE。"""
        with tempfile.TemporaryDirectory() as tmp:
            mem = tmmem.Memory(Path(tmp) / "zhsub.db")
            mem.save_many([("一行", SRC, TGT, {"hy_mt": {"text": "一行译", "score": 80.0}}, None)])
            mem.db.execute("DELETE FROM migrations WHERE name = '0002_init.sql'")
            mem.db.commit()
            self.assertEqual(migrate.run(mem.db), ["0002_init.sql"])
            self.assertEqual(mem.db.execute("SELECT COUNT(*) FROM tr").fetchone()[0], 1)
            self.assertEqual(migrate.run(mem.db), [])       # 记账后又不再跑
            mem.close()

    def test_ledger_naming_removed_migrations_is_reported(self):
        """库是旧版迁移建的：账本里有已删掉的文件，直接报错，不猜结构。"""
        with tempfile.TemporaryDirectory() as tmp:
            mem = tmmem.Memory(Path(tmp) / "zhsub.db")
            mem.db.execute("INSERT INTO migrations(name, sha256, created_at)"
                           " VALUES ('0009_gone.sql', 'x', 0)")
            mem.db.commit()
            with self.assertRaises(SystemExit) as ctx:
                migrate.run(mem.db)
            self.assertIn("0009_gone.sql", str(ctx.exception))
            mem.close()

    def test_sha_drift_is_reported(self):
        """文件内容变了（库是旧版建的）：不重跑，也不静默继续，直接报错。"""
        with tempfile.TemporaryDirectory() as tmp:
            mem = tmmem.Memory(Path(tmp) / "zhsub.db")
            mem.db.execute("UPDATE migrations SET sha256 = 'stale'"
                           " WHERE name = '0003_import_legacy.py'")
            mem.db.commit()
            with self.assertRaises(SystemExit) as ctx:
                migrate.run(mem.db)
            message = str(ctx.exception)
            self.assertIn("0003_import_legacy.py", message)
            self.assertIn("不一致", message)
            mem.close()

    def test_sql_transaction_handles_literals_triggers_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp, sqlite3.connect(":memory:") as conn:
            root = Path(tmp)
            script = root / "0001_test.sql"
            script.write_text("""CREATE TABLE source (text TEXT);
                CREATE TABLE audit (text TEXT);
                CREATE TRIGGER copied AFTER INSERT ON source BEGIN
                    INSERT INTO audit VALUES (new.text);
                    INSERT INTO audit VALUES ('trigger;--literal');
                END;
                INSERT INTO source VALUES ('value;--literal');
                """, encoding="utf-8")
            self.assertEqual(migrate.run(conn, log=None, directory=root), [script.name])
            self.assertEqual(conn.execute("SELECT text FROM audit").fetchall(),
                             [("value;--literal",), ("trigger;--literal",)])
            # 非幂等 SQL 已记账就不能再执行；复查必须在 SQL 与 Python 共用的锁内。
            self.assertFalse(migrate._apply(conn, script, migrate._sha256(script), None))
            script2 = root / "0002_fail.sql"
            script2.write_text("CREATE TABLE half (id INTEGER);"
                               "INSERT INTO source VALUES ('half');"
                               "INSERT INTO missing VALUES (1);", encoding="utf-8")
            with self.assertRaises(SystemExit):
                migrate.run(conn, log=None, directory=root)
            self.assertIsNone(conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name = 'half'").fetchone())
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM source").fetchone()[0], 1)
            self.assertIsNone(conn.execute(
                "SELECT 1 FROM migrations WHERE name = ?", (script2.name,)).fetchone())
            script2.write_text("CREATE TABLE half (id INTEGER);", encoding="utf-8")
            self.assertEqual(migrate.run(conn, log=None, directory=root), [script2.name])

    def test_bootstrap_sha_drift_does_not_execute_sql(self):
        with sqlite3.connect(":memory:") as conn:
            migrate.run(conn)
            before = list(conn.iterdump())
            path = migrate.MIGRATIONS / migrate.BOOTSTRAP
            original = Path.read_bytes

            def changed(p):
                content = original(p)
                if p == path:
                    content += b"\nCREATE TABLE bootstrap_reexecuted (id INTEGER);\n"
                return content

            with mock.patch.object(Path, "read_bytes", changed), \
                    self.assertRaisesRegex(SystemExit, "不一致"):
                migrate.run(conn)
            self.assertEqual(list(conn.iterdump()), before)
            self.assertFalse(conn.in_transaction)

    def test_locked_recheck_rejects_sha_mismatch(self):
        with sqlite3.connect(":memory:") as conn:
            migrate.run(conn, log=None)
            path = migrate.MIGRATIONS / "0002_init.sql"
            with self.assertRaisesRegex(RuntimeError, "不一致"):
                migrate._apply(conn, path, "stale", None)
            self.assertFalse(conn.in_transaction)

    def test_concurrent_first_open_of_legacy_db(self):
        """三条连接都读到旧账本后再开始迁移，强制覆盖等待写锁后的复查。"""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "zhsub.db"
            conn = sqlite3.connect(db)
            conn.executescript(OLD_SQL)
            conn.execute("INSERT INTO line(id, key, src_text, src_lang, tgt_lang, created_at)"
                         " VALUES (1,'k','并发',?,?,1)", (SRC, TGT))
            conn.execute("INSERT INTO tr(line_id, engine, model, text, score, sec, updated_at)"
                         " VALUES (1,'hy_mt',NULL,'并发译',50,0.3,2)")
            conn.commit()
            conn.close()
            errors: list[BaseException] = []
            barrier = threading.Barrier(3, timeout=10)
            real_book = migrate._book

            def stale_book(conn):
                book = real_book(conn)
                barrier.wait()
                return book

            def open_it():
                try:
                    with tmmem.Memory(db) as mem:
                        self.assertTrue(mem.usable, mem.error)
                except BaseException as exc:       # noqa: BLE001 —— 线程里只能自己收
                    errors.append(exc)

            threads = [threading.Thread(target=open_it) for _ in range(3)]
            with mock.patch.object(migrate, "_book", stale_book):
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(timeout=15)
                self.assertFalse(any(t.is_alive() for t in threads))
            self.assertEqual(errors, [])
            with sqlite3.connect(db) as raw:
                self.assertEqual(raw.execute("SELECT COUNT(*) FROM migrations").fetchone()[0], 4)
                self.assertEqual(raw.execute("SELECT text FROM tr").fetchone()[0], "并发译")
                self.assertIsNone(raw.execute(
                    "SELECT 1 FROM sqlite_master WHERE name = '_old_tr'").fetchone())

class ModelTableRetention(unittest.TestCase):
    def test_sync_keeps_retired_model_as_disabled(self):
        """catalog 里删掉的模型不删行：历史译文还引用它的 id，只把状态改成 disabled。"""
        with tempfile.TemporaryDirectory() as tmp:
            table = models_db.ModelTable(Path(tmp) / "zhsub.db")
            with table.db:
                table.db.execute("INSERT INTO model(name, id, label, role) VALUES"
                                 " ('retired-old', 'retired-old', '老模型', 'translate')")
                table.db.execute("INSERT INTO model_file(name, path, status, bytes, synced_at)"
                                 " VALUES ('retired-old', '/gone/x.gguf', 'ok', 8, 1)")
            with mock.patch.object(models_db.modelhub.resolve, "resolve",
                                   lambda name, override=None: None):
                table.sync()
            states = dict(table.db.execute("SELECT name, status FROM model_file"))
            self.assertEqual(states["retired-old"], "disabled")
            self.assertNotIn("retired-old", table.translate_engines())
            self.assertIsNotNone(table.db.execute(
                "SELECT 1 FROM model WHERE name = 'retired-old'").fetchone())
            table.close()

    def test_disabled_models_do_not_resolve(self):
        from videosub.modelhub import catalog

        disabled = {name for name, meta in catalog.MODELS.items()
                    if meta.get("status", "ok") != "ok"}
        self.assertTrue(disabled)
        resolve = mock.patch.object(models_db.modelhub.resolve, "resolve",
                                    return_value=None)
        with tempfile.TemporaryDirectory() as tmp, \
                models_db.ModelTable(Path(tmp) / "zhsub.db") as table, resolve as resolve:
            table.sync()
            resolved = {call.args[0] for call in resolve.call_args_list}
            self.assertFalse(disabled & resolved)
            states = dict(table.db.execute("SELECT name, status FROM model_file"))
            for name in disabled:
                self.assertEqual(states[name], "disabled")

    def test_sync_failure_does_not_commit_partial_rows(self):
        from videosub.modelhub import catalog

        def fail_on_second(name):
            if name == enabled[1]:
                raise OSError("模拟扫描中断")
            return None

        enabled = [name for name, meta in catalog.MODELS.items()
                   if meta.get("status", "ok") == "ok"]
        resolve = mock.patch.object(models_db.modelhub.resolve, "resolve", fail_on_second)
        with tempfile.TemporaryDirectory() as tmp, \
                models_db.ModelTable(Path(tmp) / "zhsub.db") as table, resolve:
            with self.assertRaisesRegex(OSError, "模拟扫描中断"):
                table.sync()
            self.assertEqual(table.db.execute("SELECT COUNT(*) FROM model").fetchone()[0], 0)
            self.assertEqual(
                table.db.execute("SELECT COUNT(*) FROM model_file").fetchone()[0], 0)

class ReadOnlyTools(unittest.TestCase):
    def test_legacy_structure_is_refused_without_writing(self):
        """只读工具不改库：碰到旧结构就报错并让人先跑一次主流程。"""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "zhsub.db"
            conn = sqlite3.connect(db)
            conn.executescript(OLD_SQL)
            conn.close()
            with self.assertRaises(SystemExit) as ctx:
                tmmem.open_readonly(db)
            self.assertIn("旧结构", str(ctx.exception))
            with sqlite3.connect(db) as raw:
                self.assertIsNone(raw.execute(
                    "SELECT 1 FROM sqlite_master WHERE name = 'migrations'").fetchone())

    def test_current_structure_opens_readonly(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "zhsub.db"
            with tmmem.Memory(path):
                pass
            conn = tmmem.open_readonly(path)
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    conn.execute("DELETE FROM line")
            finally:
                conn.close()

    def test_stats_errors_are_visible_and_csv_failure_returns_one(self):
        from cli import stats_episodes as stats

        episodes = [{"name": "episode", "src_flores": SRC, "lines": [], "stats": {}}]
        args = SimpleNamespace(db="test.db", glob="*", no_db_table=True, csv="test.csv")
        parser = mock.Mock()
        parser.parse_args.return_value = args
        with mock.patch.object(stats._args, "parser_for", return_value=parser), \
             mock.patch.object(stats, "load_episodes", return_value=episodes):
            with mock.patch.object(stats.tmmem, "open_readonly",
                                   side_effect=SystemExit("[错误] 旧结构")):
                out = io.StringIO()
                with redirect_stdout(out):
                    self.assertEqual(stats.main(), 1)
                self.assertIn("旧结构", out.getvalue())
            conn = mock.Mock()
            conn.execute.return_value = []
            with mock.patch.object(stats.tmmem, "open_readonly", return_value=conn), \
                 mock.patch("builtins.open", side_effect=OSError("permission denied")):
                out = io.StringIO()
                with redirect_stdout(out):
                    self.assertEqual(stats.main(), 1)
                self.assertIn("写不了 CSV", out.getvalue())
                self.assertIn("permission denied", out.getvalue())
            conn.close.assert_called_once()

class MemoryRoundTrip(unittest.TestCase):
    def test_save_lookup_and_best(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem = tmmem.Memory(Path(tmp) / "zhsub.db")
            mid = "a" * 32
            text = "テストの行"
            n = mem.save_many([(text, SRC, TGT,
                                {"hy_mt": {"text": "测试行", "score": 70.0, "sec": 0.4,
                                           "model_id": mid}}, None)])
            self.assertEqual(n, 1)
            hit = mem.lookup([(text, SRC, TGT)])[0] or {}
            self.assertEqual(hit["line_id"], tmmem.line_id(text, SRC, TGT))
            self.assertEqual(hit["engines"]["hy_mt"]["text"], "测试行")
            self.assertEqual(hit["engines"]["hy_mt"]["sec"], 0.4)      # 从 tr_sec 关联回来
            self.assertEqual(hit["engines"]["hy_mt"]["model_id"], mid)
            self.assertEqual(mem.save_best([(text, SRC, TGT,
                                             {"engine": "hy_mt", "text": "改",
                                              "score": 90.0, "model_id": mid})]), 1)
            best = mem.db.execute("SELECT model_id, score FROM best").fetchone()
            self.assertEqual(tuple(best), (mid, 90.0))
            created = mem.db.execute(
                "SELECT created_at FROM tr WHERE engine = 'hy_mt'").fetchone()[0]
            self.assertGreater(created, 0)
            self.assertGreater(
                mem.db.execute("SELECT created_at FROM best").fetchone()[0], 0)
            # 再写一次：created_at 不动，updated_at 前进
            mem.save_many([(text, SRC, TGT,
                            {"hy_mt": {"text": "测试行二", "score": 75.0, "sec": 0.5,
                                       "model_id": mid}}, None)])
            row = mem.db.execute(
                "SELECT created_at, updated_at FROM tr WHERE engine = 'hy_mt'").fetchone()
            self.assertEqual(row[0], created)
            self.assertGreater(row[1], created)
            # 「等于没翻」不入库
            self.assertEqual(mem.save_many([(text, SRC, TGT,
                                             {"hy_mt": {"text": text}}, None)]), 0)
            mem.close()


class DeclaredIds(unittest.TestCase):
    """适配器 json 的 id 是入库身份：唯一、能按别名取、不认识就 None。"""

    def test_catalog_ids(self):
        from videosub.modelhub import catalog

        ids = [m["id"] for m in catalog.MODELS.values()]
        self.assertEqual(len(ids), len(set(ids)))          # 唯一
        migration = migrate._load(migrate.MIGRATIONS / "0003_import_legacy.py")
        self.assertEqual(migration.DECLARED,
                         {name: meta["id"] for name, meta in catalog.MODELS.items()})
        self.assertEqual(catalog.model_id("hy_mt"), "hy-mt3-1-8b")
        self.assertEqual(catalog.model_id("hy-mt3-1-8b"), "hy-mt3-1-8b")   # 适配器 slug 也认
        self.assertIsNone(catalog.model_id("no-such-model"))

    def test_best_model_id_keeps_history(self):
        """命中记忆库的行沿用库里的 model_id；这一轮真翻出来的才记当前模型。"""
        from videosub.pipelines.translate import _best_model_id

        cached = {"engines": {"hy_mt": {"model_id": "old-md5"}}}
        self.assertEqual(_best_model_id("hy_mt", 0, {"hy_mt": {0}}, cached), "hy-mt3-1-8b")
        self.assertEqual(_best_model_id("hy_mt", 0, {"hy_mt": set()}, cached), "old-md5")
        self.assertEqual(_best_model_id("hy_mt", 0, {}, None), "hy-mt3-1-8b")
        self.assertIsNone(_best_model_id("no-such-engine", 0, {"no-such-engine": {0}}, None))
        self.assertIsNone(_best_model_id("hy_mt", 0, {},
                                        {"engines": {"hy_mt": {"model_id": None}}}))
        self.assertEqual(_best_model_id("translategemma", 0, {"translategemma": {0}},
                                        None, {"translategemma": "gemma3_4b"}), "gemma3-4b")

class ModelTableSplit(unittest.TestCase):
    def test_status_and_fast(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "zhsub.db"
            table = models_db.ModelTable(path)
            for name, mid, role, status, fast in (
                    ("hy_mt", "b" * 32, "translate", "ok", 0),
                    ("qwen3", "c" * 32, "translate", "ok", 1),
                    ("gone", None, "translate", "missing", 0),
                    ("off", None, "translate", "disabled", 0),
                    ("comet", "d" * 32, "clean", "ok", 0)):
                table.db.execute("INSERT INTO model(name, id, label, role) VALUES (?,?,?,?)",
                                 (name, mid, name, role))
                table.db.execute(
                    "INSERT INTO model_file(name, path, status, bytes, synced_at, is_fast)"
                    " VALUES (?,?,?,?,?,?)",
                    (name, None if mid is None else f"/models/{name}.gguf", status, None, 1.0, fast))
            table.commit()
            self.assertEqual([r["name"] for r in table.rows()],
                             ["comet", "gone", "hy_mt", "off", "qwen3"])
            self.assertEqual([r["name"] for r in table.missing()], ["gone"])
            self.assertEqual(table.translate_engines(), ["hy_mt", "qwen3"])
            self.assertEqual(table.clean_engines(), ["comet"])
            self.assertEqual(table.fast_engines(), ["qwen3"])
            self.assertEqual(table.set_fast(["hy_mt", "comet"]), ["hy_mt"])   # comet 不是翻译模型
            self.assertEqual(table.fast_missing(), [])
            table.close()


class MigrationPreflight(unittest.TestCase):
    def test_status_and_check_are_readonly(self):
        with sqlite3.connect(":memory:") as conn:
            before = list(conn.iterdump())
            self.assertEqual(set(migrate.status(conn).values()), {"pending"})
            with self.assertRaisesRegex(SystemExit, "pending"):
                migrate.check(conn)
            self.assertEqual(list(conn.iterdump()), before)
            migrate.run(conn)
            migrate.check(conn)
            self.assertEqual(set(migrate.status(conn).values()), {"applied"})
            conn.execute("UPDATE migrations SET sha256='changed' WHERE name=?",
                         (migrate.BOOTSTRAP,))
            conn.execute("INSERT INTO migrations VALUES ('9999_missing.sql', 'x', 0)")
            conn.commit()
            before = list(conn.iterdump())
            states = migrate.status(conn)
            self.assertEqual(states[migrate.BOOTSTRAP], "changed")
            self.assertEqual(states["9999_missing.sql"], "missing")
            with self.assertRaisesRegex(SystemExit, "changed.*missing"):
                migrate.check(conn)
            self.assertEqual(list(conn.iterdump()), before)

    def test_prepare_closes_after_failure(self):
        conn = mock.Mock()
        with mock.patch.object(db, "connect", return_value=conn), \
                mock.patch.object(migrate, "run", side_effect=SystemExit("broken")), \
                self.assertRaisesRegex(SystemExit, "broken"):
            db.prepare("unused.db")
        conn.close.assert_called_once_with()

    def test_standard_and_fast_prepare_before_planning(self):
        from videosub.pipelines import main
        from videosub.services import db_file

        class Planned(Exception):
            pass

        with tempfile.TemporaryDirectory() as tmp:
            for fast in (False, True):
                good = Path(tmp) / f"good-{int(fast)}" / "zhsub.db"
                bad = Path(tmp) / f"bad-{int(fast)}" / "zhsub.db"
                db.prepare(bad)                      # 先建好，再把账本弄成对不上
                with sqlite3.connect(bad) as conn:
                    conn.execute("UPDATE migrations SET sha256='bad'")
                opts = SimpleNamespace(memory_report=False, fix_scores=False,
                                       clean_work=False, print_models=False,
                                       files=["unused.mp4"], both=False, video_only=False,
                                       srt_only=False, engines="", fast=fast, no_memory=True)

                def gate_passed(*_args, _path=good):
                    with db.connect_readonly(_path) as conn:
                        migrate.check(conn)          # 门必须先走过，才会有人来规划
                    raise Planned()

                with self.subTest(fast=fast):
                    with (
                        mock.patch.object(db_file, "path", return_value=good),
                        mock.patch.object(main.modelhub, "require_roles"),   # 角色检查另有测试
                        mock.patch.object(main.pipelines, "plan_for",
                                          side_effect=gate_passed) as plan,
                        redirect_stdout(io.StringIO()),
                        self.assertRaises(Planned),
                    ):
                        main.run(opts)
                    plan.assert_called_once()

                    with (
                        mock.patch.object(db_file, "path", return_value=bad),
                        mock.patch.object(main.modelhub, "require_roles"),
                        mock.patch.object(main.pipelines, "plan_for") as plan,
                        redirect_stdout(io.StringIO()) as out,
                    ):
                        self.assertEqual(main.run(opts), 1)
                    plan.assert_not_called()
                    self.assertIn("数据库启动检查失败", out.getvalue())

    def test_cli_apply_status_check_and_failures(self):
        script = Path(__file__).resolve().parents[1] / "cli" / "migrate.py"

        def run(path, *args):
            return subprocess.run([sys.executable, str(script), "--db", str(path), *args],
                                  capture_output=True, text=True, timeout=10)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "space # ? 中文.db"
            self.assertEqual(run(path, "--status").returncode, 0)
            self.assertEqual(run(path, "--check").returncode, 1)
            self.assertFalse(path.exists())
            with sqlite3.connect(path) as conn:
                conn.executescript(OLD_SQL)
            result = run(path, "--check")
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("pending", result.stdout)
            result = run(path)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(run(path, "--check").returncode, 0)
            with sqlite3.connect(path) as conn:
                before = list(conn.iterdump())
            self.assertEqual(run(path).returncode, 0)
            with sqlite3.connect(path) as conn:
                self.assertEqual(list(conn.iterdump()), before)
            with sqlite3.connect(path) as conn:
                conn.execute("UPDATE migrations SET sha256='bad' WHERE name=?",
                             (migrate.BOOTSTRAP,))
            self.assertEqual(run(path, "--status").returncode, 0)
            self.assertEqual(run(path, "--check").returncode, 1)
            result = run(path)
            self.assertEqual(result.returncode, 1)
            self.assertIn("不一致", result.stderr)
            corrupt = Path(tmp) / "corrupt.db"
            corrupt.write_bytes(b"not a database")
            result = run(corrupt, "--status")
            self.assertEqual(result.returncode, 1)
            self.assertNotIn("Traceback", result.stderr)


class ModelRoles(unittest.TestCase):
    """六类必需角色各至少一个可用模型；缺了主管线就别启动。"""

    def setUp(self):
        from videosub import modelhub

        self.modelhub = modelhub

    def test_require_roles_passes_when_all_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(self.modelhub.resolve, "resolve",
                                   side_effect=lambda n, *a, **k: Path(tmp) / n):
                states = self.modelhub.require_roles()
            self.assertEqual(sorted(states), sorted(r for r, _ in self.modelhub.REQUIRED_ROLES))
            self.assertTrue(all(states.values()))

    def test_require_roles_names_every_missing_role(self):
        def only(*wanted):
            return lambda n, *a, **k: Path("/models") / n if n in wanted else None

        with (
            mock.patch.object(self.modelhub.resolve, "resolve", side_effect=only("hy_mt")),
            self.assertRaisesRegex(SystemExit, "VAD.*ASR.*对齐器.*清洗.*评分"),
        ):
            self.modelhub.require_roles()

    def test_pipeline_refuses_to_start_without_a_role(self):
        from videosub.pipelines import main

        opts = SimpleNamespace(memory_report=False, fix_scores=False, clean_work=False,
                               print_models=False, files=["unused.mp4"], both=False,
                               video_only=False, srt_only=False, engines="", fast=False,
                               no_memory=True)
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(main.db_file, "path", return_value=Path(tmp) / "zhsub.db"),
            mock.patch.object(self.modelhub.resolve, "resolve", return_value=None),
            mock.patch.object(main.pipelines, "plan_for") as plan,
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(main.run(opts), 1)
        plan.assert_not_called()
        self.assertIn("一个都没找到", out.getvalue())

def _load_doctor():
    """cli/ 不是包，按路径加载（和 cli/_args.py 一个路数）。"""
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "cli" / "doctor.py"
    spec = importlib.util.spec_from_file_location("_doctor_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class Doctor(unittest.TestCase):
    """体检 CLI：缺角色 / 缺工具要报出来并给退出码 1，齐了就 0。"""

    def _run(self, resolve_result):
        doctor = _load_doctor()
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(doctor.env, "data_dir", return_value=Path(tmp)), \
                mock.patch.object(doctor.modelhub.resolve, "resolve",
                                  side_effect=resolve_result), \
                mock.patch.object(doctor.util, "find_tool", return_value="/bin/ffmpeg"), \
                mock.patch.object(doctor.util, "find_ffprobe", return_value="/bin/ffprobe"), \
                mock.patch.object(sys, "argv", ["doctor.py", "--db", str(Path(tmp) / "z.db")]), \
                redirect_stdout(io.StringIO()) as out:
            code = doctor.main()
        return code, out.getvalue()

    def test_missing_role_is_reported(self):
        code, out = self._run(lambda *a, **k: None)
        self.assertEqual(code, 1)
        self.assertIn("对齐器", out)
        self.assertIn("的 pattern", out)
        self.assertIn("六类模型", out)

    def test_all_present_passes(self):
        code, out = self._run(lambda name, *a, **k: Path("/models") / name)
        self.assertEqual(code, 0)
        self.assertIn("体检通过", out)
        self.assertIn("库还没建", out)

def _load_cli(name: str):
    """cli/ 下的脚本按路径加载（它们不是包）。"""
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "cli" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_cli_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class FetchCli(unittest.TestCase):
    """--role / --missing 只决定「下哪些」，真的下载交给 modelhub.fetch。"""

    def _run(self, argv, resolved=None):
        """resolved=None：假设本机全都有；传集合：只有集合里的能解析到。"""
        mod = _load_cli("fetch_models")
        seen: list[list[str]] = []

        def fake(names, **kw):
            seen.append(list(names))
            return 0

        def fake_resolve(name, *a, **k):
            return Path("/m") / name if resolved is None or name in resolved else None

        with (
            mock.patch.object(mod.fetch, "fetch", side_effect=fake),
            mock.patch.object(mod.resolve, "resolve", side_effect=fake_resolve),
            mock.patch.object(sys, "argv", ["fetch_models.py", *argv]),
            redirect_stdout(io.StringIO()) as out,
        ):
            code = mod.main()
        return code, (seen[0] if seen else []), out.getvalue()

    def test_role_selects_that_role(self):
        code, names, _ = self._run(["--role", "align", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertEqual(names, mod_catalog.by_role("align"))

    def test_missing_filters_present_models(self):
        present = mod_catalog.by_role("align")[0]
        code, names, out = self._run(["--role", "align", "--missing"], resolved={present})
        self.assertEqual(code, 0)
        self.assertNotIn(present, names)
        self.assertIn("不用下", out)

    def test_unknown_role_is_an_error(self):
        code, names, _ = self._run(["--role", "nope"])
        self.assertEqual(code, 2)
        self.assertEqual(names, [])

if __name__ == "__main__":
    unittest.main()
