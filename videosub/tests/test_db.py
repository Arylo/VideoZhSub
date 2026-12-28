"""库结构与迁移回归检查 —— 不需要模型权重。

Run: python -m unittest discover -s tests -v
"""

import io
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from videosub.db import migrate
from videosub.db import sqlite as db
from videosub.modelhub import catalog as mod_catalog
from videosub.services import memory as tmmem
from videosub.services import models_db
from videosub.tests.log_capture import Streams, records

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
                                     "0002_init.sql", "0003_import_legacy.py",
                                     "0004_sync.sql", "0005_model_file_times.py",
                                     "0006_drop_0004_backups.sql"])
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
            mid = "01M9YH80Y094196CV5SQWZK1J0"          # adapters/hy-mt3-1-8b.json 里声明的 id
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
                             "01M9YH80Y094196CV5SQWZK1J0")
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
            mid = "01M9YH80Y094196CV5SQWZK1J0"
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
            self.assertEqual(counts, [1, 1, 1, 1, 7])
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
                             "01M9YH80Y094196CV5SQWZK1J0")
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
                                 {"hy_mt": "01M9YH80Y094196CV5SQWZK1J0", "qwen3": "01M9YH80Y1A0S9ZPD3YYDS84NQ",
                                  "translategemma": "01M9YH80XZCXY5EX2T6VRMKKJ3", "nllb": "01M9YH80Y0RV27RD7ZKMQRSMD1"})
                self.assertEqual(dict(mem.db.execute("SELECT model_id, sec FROM tr_sec")),
                                 {"01M9YH80Y094196CV5SQWZK1J0": 0.25, "01M9YH80Y1A0S9ZPD3YYDS84NQ": 0.9,
                                  "01M9YH80XZCXY5EX2T6VRMKKJ3": 0.2, "01M9YH80Y0RV27RD7ZKMQRSMD1": 0.5})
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

    def test_new_pk_allows_one_tr_per_line_and_model(self):
        """0005 后 tr 的主键是 (line_id, model_id)：同模型只留一份，换引擎也仍是同一模型。"""
        with tempfile.TemporaryDirectory() as tmp:
            mem = tmmem.Memory(Path(tmp) / "zhsub.db")
            mem.save_many([("一行", SRC, TGT, {"hy_mt": {"text": "一行译", "score": 80.0,
                                                          "model_id": "m-1"}},
                            None)])
            mem.db.execute("UPDATE tr SET engine='别的名字' WHERE model_id='m-1'")
            mem.db.commit()
            self.assertEqual(mem.db.execute("SELECT COUNT(*) FROM tr").fetchone()[0], 1)
            with self.assertRaises(sqlite3.IntegrityError):
                mem.db.execute(
                    "INSERT INTO tr(line_id, model_id, engine, text, created_at, updated_at)"
                    " SELECT line_id, model_id, '另一个', '重复', created_at, updated_at FROM tr")
            mem.db.rollback()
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
                self.assertEqual(raw.execute("SELECT COUNT(*) FROM migrations").fetchone()[0], 7)
                self.assertEqual(raw.execute("SELECT text FROM tr").fetchone()[0], "并发译")
            self.assertIsNone(raw.execute(
                    "SELECT 1 FROM sqlite_master WHERE name = '_old_tr'").fetchone())


BACKUP_TABLES_0004 = ("_old_model_0004", "_old_tr_0004", "_old_tr_sec_0004")
DROP_BACKUP_MIGRATION = "0006_drop_0004_backups.sql"


def _backup_tables_0004(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN "
        "('_old_model_0004', '_old_tr_0004', '_old_tr_sec_0004') ORDER BY name")]


def _db_snapshot(conn: sqlite3.Connection) -> tuple:
    """业务表逐行数据与这些表的 schema/索引；用于断言迁移未改动业务内容。"""
    tables = ("line", "tr", "tr_sec", "best", "model", "model_file", "rev")
    rows = {name: sorted(conn.execute(f"SELECT * FROM {name}").fetchall(), key=repr)
            for name in tables}
    marks = ",".join("?" * len(tables))
    schema = conn.execute(
        f"SELECT type, name, tbl_name, sql FROM sqlite_master WHERE tbl_name IN ({marks}) "
        "ORDER BY type, name", tables).fetchall()
    return rows, schema


class ModelIdAndSyncMigration(unittest.TestCase):
    def _pre_sync_db(self, root: Path) -> sqlite3.Connection:
        """仅应用至 0003，构造以 name 为主键的迁移前数据库。"""
        old = root / "migrations"
        old.mkdir()
        for path in migrate._files():
            if path.name < "0004_sync.sql":
                shutil.copy2(path, old / path.name)
        conn = sqlite3.connect(root / "zhsub.db")
        migrate.run(conn, directory=old)
        return conn

    def _v010_migrations(self, root: Path) -> Path:
        """仅复制 0006 之前的迁移（等同 v0.1.0 迁移集），保留 0004 留底断言。"""
        old = root / "v010-migrations"
        old.mkdir()
        for path in migrate._files():
            if path.name < DROP_BACKUP_MIGRATION:
                shutil.copy2(path, old / path.name)
        return old

    def test_sync_migration_aligns_models_and_rebuilds_references(self):
        """单个同步迁移：name → ULID，tr 改主键，并重映射所有 model_id。"""
        with tempfile.TemporaryDirectory() as tmp:
            conn = self._pre_sync_db(Path(tmp))
            new_hy = "01M9YH80Y094196CV5SQWZK1J0"
            new_qwen = "01M9YH80Y1A0S9ZPD3YYDS84NQ"
            new_comet = "01M9YH80XYJDD9Y11TYAV6NG57"
            conn.executemany(
                "INSERT INTO model(name, id, label, role) VALUES (?,?,?,?)",
                [("hy_mt", "old-hash", "Hy-MT3", "translate"),
                 ("qwen3", "qwen3-5-4b", "Qwen", "translate"),
                 ("cometkiwi", "cometkiwi-wmt22", "Comet", "score"),
                 ("retired-old", "legacy-id", "老模型", "translate"),
                 ("legacy-blank-id", None, "无 id 老模型", "translate")])
            conn.executemany(
                "INSERT INTO line(id, src_text, src_lang, tgt_lang, created_at) VALUES (?,?,?,?,1)",
                [("L1", "一", "ja", "zh"), ("L2", "二", "ja", "zh"),
                 ("L3", "三", "ja", "zh"), ("L4", "四", "ja", "zh"),
                 ("L5", "五", "ja", "zh")])
            conn.executemany(
                "INSERT INTO tr(line_id, engine, model_id, text, score, created_at, updated_at)"
                " VALUES (?,?,?,?,?,1,?)",
                [("L1", "hy_mt", "hy-mt3-1-8b", "低分", 70.0, 2.0),
                 ("L1", "hy_alias", "old-hash", "高分", 90.0, 3.0),
                 ("L2", "qwen3", None, "空ID", 80.0, 4.0),
                 ("L3", "old_engine", "legacy-id", "旧译", 50.0, 5.0),
                 ("L4", "unknown_engine", "   ", "无模型", 60.0, 6.0),
                 ("L5", "cometkiwi", "cometkiwi-wmt22", "无目录行", 55.0, 7.0)])
            conn.executemany(
                "INSERT INTO tr_sec(line_id, model_id, sec, updated_at) VALUES (?,?,?,?)",
                [("L1", "old-hash", 0.5, 2.0), ("L1", "hy-mt3-1-8b", 0.7, 3.0),
                 ("L2", "qwen3-5-4b", 0.7, 4.0),
                 ("L3", "legacy-id", 0.2, 5.0)])
            conn.execute(
                "INSERT INTO best(line_id, engine, model_id, text, score, created_at, updated_at)"
                " VALUES ('L1', 'hy_mt', 'old-hash', '高分', 90.0, 1.0, 3.0)")
            conn.commit()

            self.assertEqual(
                migrate.run(conn, directory=self._v010_migrations(Path(tmp))),
                ["0004_sync.sql", "0005_model_file_times.py"])

            self.assertEqual(dict(conn.execute("SELECT name, id FROM model")), {
                "hy_mt": new_hy, "qwen3": new_qwen, "cometkiwi": new_comet,
                "retired-old": "legacy-id", "legacy-blank-id": "legacy-blank-id",
            })
            # 同 (line, model) 的两条旧译文只保留较高分的一条，其余留在备份表。
            self.assertEqual(conn.execute(
                "SELECT line_id, model_id, engine, text, score FROM tr ORDER BY line_id"
            ).fetchall(), [
                ("L1", new_hy, "hy_alias", "高分", 90.0),
                ("L2", new_qwen, "qwen3", "空ID", 80.0),
                ("L3", "legacy-id", "old_engine", "旧译", 50.0),
                ("L5", new_comet, "cometkiwi", "无目录行", 55.0),
            ])
            self.assertEqual(dict(conn.execute("SELECT model_id, sec FROM tr_sec")),
                             {new_hy: 0.7, new_qwen: 0.7, "legacy-id": 0.2})
            self.assertEqual(set(conn.execute("SELECT created_at, updated_at FROM tr_sec")),
                             {(3.0, 3.0), (4.0, 4.0), (5.0, 5.0)})
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM tr_sec").fetchone()[0], 3)
            self.assertEqual(conn.execute("SELECT model_id FROM best").fetchone()[0], new_hy)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM _old_tr_0004").fetchone()[0], 6)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM _old_model_0004").fetchone()[0], 5)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM _old_tr_sec_0004").fetchone()[0], 4)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM rev").fetchone()[0], 0)
            # 所有旧 tr 都没有 rev；新 tr 的无 model_id 行被过滤。
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM tr WHERE rev IS NOT NULL").fetchone()[0], 0)
            info = {r[1]: r for r in conn.execute("PRAGMA table_info(model)")}
            self.assertEqual(info["id"][5], 1)
            self.assertEqual(info["id"][3], 1)
            self.assertEqual(info["name"][3], 1)
            indexes = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'tr_sec'")}
            self.assertTrue({"idx_tr_sec_model_ts", "idx_tr_sec_ts"} <= indexes)
            self.assertEqual([r[2] for r in conn.execute(
                "PRAGMA index_info('idx_tr_sec_model_ts')")], ["model_id", "updated_at"])
            self.assertEqual([r[2] for r in conn.execute(
                "PRAGMA index_info('idx_tr_sec_ts')")], ["updated_at"])
            before = _db_snapshot(conn)
            self.assertEqual(migrate.run(conn), [DROP_BACKUP_MIGRATION])
            self.assertEqual(_backup_tables_0004(conn), [])
            self.assertEqual(_db_snapshot(conn), before)
            self.assertEqual(migrate.run(conn), [])
            conn.close()

    def test_tr_sec_alias_collision_tie_keeps_smaller_rowid(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = self._pre_sync_db(Path(tmp))
            new_hy = "01M9YH80Y094196CV5SQWZK1J0"
            conn.execute("INSERT INTO model(name, id, label, role) VALUES (?,?,?,?)",
                         ("hy_mt", "old-hash", "Hy-MT3", "translate"))
            conn.execute(
                "INSERT INTO line(id, src_text, src_lang, tgt_lang, created_at) VALUES (?,?,?,?,1)",
                ("L1", "一", "ja", "zh"))
            # 两条旧别名的 updated_at 相同：rowid 小的旧 hash 行胜出。
            conn.executemany(
                "INSERT INTO tr_sec(line_id, model_id, sec, updated_at) VALUES (?,?,?,?)",
                [("L1", "old-hash", 0.6, 5.0), ("L1", "hy-mt3-1-8b", 0.4, 5.0)])
            conn.commit()

            self.assertEqual(
                migrate.run(conn, directory=self._v010_migrations(Path(tmp))),
                ["0004_sync.sql", "0005_model_file_times.py"])
            self.assertEqual(conn.execute(
                "SELECT line_id, model_id, sec, updated_at, created_at FROM tr_sec"
            ).fetchall(), [("L1", new_hy, 0.6, 5.0, 5.0)])
            self.assertEqual(conn.execute(
                "SELECT model_id, sec FROM _old_tr_sec_0004 ORDER BY rowid"
            ).fetchall(), [("old-hash", 0.6), ("hy-mt3-1-8b", 0.4)])
            self.assertEqual([r[1] for r in conn.execute(
                "PRAGMA table_info(_old_tr_sec_0004)")],
                ["line_id", "model_id", "sec", "updated_at"])
            before = _db_snapshot(conn)
            self.assertEqual(migrate.run(conn), [DROP_BACKUP_MIGRATION])
            self.assertEqual(_backup_tables_0004(conn), [])
            self.assertEqual(_db_snapshot(conn), before)
            conn.close()

    def test_model_table_enforces_id_pk_and_unique_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem = tmmem.Memory(Path(tmp) / "zhsub.db")
            insert = "INSERT INTO model(id, name, label, role) VALUES (?,?,?,?)"
            mem.db.execute(insert, ("m1", "one", "One", "translate"))
            mem.db.commit()
            for values in (("m1", "two", "Two", "translate"),
                           ("m2", "one", "One copy", "translate"),
                           (None, "three", "Three", "translate")):
                with self.assertRaises(sqlite3.IntegrityError):
                    mem.db.execute(insert, values)
                    mem.db.rollback()
            mem.close()

    def test_adapters_cloud_seed_and_local_mapping_match(self):
        """云端种子、本地迁移和适配器清单使用同一张 23 个模型 ULID 表。"""
        root = Path(__file__).resolve().parents[2]
        from videosub.modelhub import catalog

        declared = migrate._load(
            migrate.MIGRATIONS / "0003_import_legacy.py").DECLARED
        catalog_map = {name: catalog.model_id(name) for name in declared}
        self.assertEqual(len(set(catalog_map.values())), len(declared))
        for mid in catalog_map.values():
            self.assertRegex(mid, r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")

        cloud = (root / "videosub-cf/migrations/0001_seed_models.sql").read_text(encoding="utf-8")
        cloud_map = dict(re.findall(r"\('([^']+)', '([^']+)'", cloud))
        self.assertEqual(cloud_map, catalog_map)

        local = (migrate.MIGRATIONS / "0004_sync.sql").read_text(encoding="utf-8")
        local_map = dict(re.findall(r"\('([a-z0-9_]+)', '(01[0-9A-Z]{24})'\)", local))
        self.assertEqual(local_map, catalog_map)
        old_map = dict(re.findall(r"\('([a-z0-9]+(?:-[a-z0-9]+)+)', '(01[0-9A-Z]{24})'\)", local))
        self.assertEqual(old_map, {old: catalog_map[name] for name, old in declared.items()})
        self.assertEqual(len(re.findall(r"\('([^']+)', '([^']+)'", cloud)), 23)
        self.assertEqual(set(catalog_map), set(catalog.MODELS))


class Drop0004BackupTablesMigration(unittest.TestCase):
    """0006：只删除 0004 留底三表；业务数据与账本不动，失败整体回滚，恢复靠整库备份。"""

    def _v010_migrations(self, root: Path) -> Path:
        old = root / "v010-migrations"
        old.mkdir()
        for path in migrate._files():
            if path.name < DROP_BACKUP_MIGRATION:
                shutil.copy2(path, old / path.name)
        return old

    def _v010_db(self, root: Path, name: str = "zhsub.db") -> sqlite3.Connection:
        """应用 0000–0005 的 v0.1.0 形态库，写入业务数据与三张旧备份表数据。"""
        conn = sqlite3.connect(root / name)
        applied = migrate.run(conn, directory=self._v010_migrations(root))
        self.assertEqual(applied, ["0001_prepare_legacy.py", "0002_init.sql",
                                   "0003_import_legacy.py", "0004_sync.sql",
                                   "0005_model_file_times.py"])
        self.assertEqual(migrate.status(conn)[DROP_BACKUP_MIGRATION], "pending")
        conn.execute(
            "INSERT INTO model(id, name, label, role, updated_at, rev) VALUES (?,?,?,?,?,?)",
            ("01M9YH80Y094196CV5SQWZK1J0", "hy_mt", "Hy-MT3", "translate", 0, None))
        conn.execute(
            "INSERT INTO line(id, src_text, src_lang, tgt_lang, created_at, rev)"
            " VALUES (?,?,?,?,?,?)",
            ("L1", "一", "ja", "zh", 1.0, "rev-a"))
        conn.execute(
            "INSERT INTO tr(line_id, engine, model_id, text, score, created_at, updated_at, rev)"
            " VALUES (?,?,?,?,?,?,?,?)",
            ("L1", "hy_mt", "01M9YH80Y094196CV5SQWZK1J0", "一译", 88.0, 1.0, 2.0, "rev-a"))
        conn.execute(
            "INSERT INTO tr_sec(line_id, model_id, sec, updated_at, created_at)"
            " VALUES (?,?,?,?,?)",
            ("L1", "01M9YH80Y094196CV5SQWZK1J0", 0.4, 2.0, 2.0))
        conn.execute(
            "INSERT INTO best(line_id, engine, model_id, text, score, created_at, updated_at, rev)"
            " VALUES (?,?,?,?,?,?,?,?)",
            ("L1", "hy_mt", "01M9YH80Y094196CV5SQWZK1J0", "一译", 88.0, 1.0, 2.0, "rev-a"))
        conn.execute(
            "INSERT INTO model_file(name, path, status, bytes, synced_at, is_fast,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("hy_mt", "/models/hy_mt", "ok", 123, 10.0, 0, 10.0, 20.0))
        conn.execute(
            "INSERT INTO rev(rev, source, origin, created_at) VALUES (?,?,?,?)",
            ("rev-a", "local", "pull", 3.0))
        # 三张留底表各写一行与业务表不同的数据，证明 0006 删除的是真实内容而不是空表。
        conn.execute("INSERT INTO _old_model_0004(name, id, label, role) VALUES (?,?,?,?)",
                     ("legacy-only", "old-id", "旧模型", "translate"))
        conn.execute(
            "INSERT INTO _old_tr_0004(line_id, engine, model_id, text, score,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            ("L1", "hy_mt", "old-id", "旧译文", 42.0, 1.0, 2.0))
        conn.execute(
            "INSERT INTO _old_tr_sec_0004(line_id, model_id, sec, updated_at) VALUES (?,?,?,?)",
            ("L1", "old-id", 0.9, 2.0))
        conn.execute("CREATE TABLE _old_other_0004 (k TEXT PRIMARY KEY, v TEXT)")
        conn.execute("INSERT INTO _old_other_0004 VALUES ('keep', '不是 0004 留底')")
        conn.commit()
        return conn

    def test_upgrade_from_v010_drops_only_the_three_backup_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = self._v010_db(Path(tmp))
            before = _db_snapshot(conn)
            ledger_before = conn.execute(
                "SELECT name, sha256, created_at FROM migrations ORDER BY name").fetchall()
            self.assertEqual(len(ledger_before), 6)
            self.assertEqual(len(conn.execute("SELECT 1 FROM _old_tr_0004").fetchall()), 1)

            self.assertEqual(migrate.run(conn), [DROP_BACKUP_MIGRATION])

            self.assertEqual(_backup_tables_0004(conn), [])
            self.assertEqual(conn.execute("SELECT * FROM _old_other_0004").fetchall(),
                             [("keep", "不是 0004 留底")])
            self.assertEqual(_db_snapshot(conn), before)
            ledger_after = conn.execute(
                "SELECT name, sha256, created_at FROM migrations ORDER BY name").fetchall()
            self.assertEqual(ledger_after[:6], ledger_before)
            self.assertEqual(len(ledger_after), 7)
            self.assertEqual(ledger_after[-1][0], DROP_BACKUP_MIGRATION)
            self.assertEqual(set(migrate.status(conn).values()), {"applied"})
            migrate.check(conn)
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(migrate.run(conn), [])
            conn.close()

    def test_fresh_install_has_no_0004_backup_tables(self):
        conn = sqlite3.connect(":memory:")
        applied = migrate.run(conn)
        self.assertEqual(applied, [path.name for path in migrate._files()
                                   if path.name != migrate.BOOTSTRAP])
        self.assertEqual(applied[-1], DROP_BACKUP_MIGRATION)
        self.assertEqual(len(applied), 6)      # 0001–0006；0000 是引导文件，另记账
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM migrations").fetchone()[0], 7)
        self.assertEqual(_backup_tables_0004(conn), [])
        self.assertEqual(set(migrate.status(conn).values()), {"applied"})
        migrate.check(conn)
        conn.close()

    def test_failure_rolls_back_all_drops_and_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = self._v010_db(Path(tmp))
            before = _db_snapshot(conn)
            ledger_before = conn.execute(
                "SELECT name, sha256, created_at FROM migrations ORDER BY name").fetchall()
            backups_before = {name: conn.execute(
                f"SELECT * FROM {name} ORDER BY rowid").fetchall()
                for name in BACKUP_TABLES_0004}
            denied = []

            def authorizer(action, arg1, arg2, dbname, source):
                if action == sqlite3.SQLITE_DROP_TABLE and arg1 == "_old_tr_sec_0004":
                    denied.append(arg1)
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            conn.set_authorizer(authorizer)
            with self.assertRaises(SystemExit) as caught:
                migrate.run(conn)
            self.assertIn(DROP_BACKUP_MIGRATION, str(caught.exception))
            self.assertEqual(denied, ["_old_tr_sec_0004"])
            # Python 3.10.18 + SQLite 3.54.0 下 set_authorizer(None) 不再解除限制，
            # 后续读 sqlite_master 会被拒（not authorized）；用恒放行的回调恢复原意。
            conn.set_authorizer(lambda *_args: sqlite3.SQLITE_OK)

            # 0006 没有提交：三张表（含先被 DROP 的两张）与账本都回到执行前。
            self.assertEqual(_backup_tables_0004(conn), list(BACKUP_TABLES_0004))
            self.assertEqual({name: conn.execute(
                f"SELECT * FROM {name} ORDER BY rowid").fetchall()
                for name in BACKUP_TABLES_0004}, backups_before)
            self.assertEqual(conn.execute(
                "SELECT name, sha256, created_at FROM migrations ORDER BY name").fetchall(),
                ledger_before)
            self.assertEqual(migrate.status(conn)[DROP_BACKUP_MIGRATION], "pending")
            self.assertEqual(_db_snapshot(conn), before)

            self.assertEqual(migrate.run(conn), [DROP_BACKUP_MIGRATION])
            self.assertEqual(_backup_tables_0004(conn), [])
            migrate.check(conn)
            conn.close()

    def test_rollback_restores_pre_upgrade_whole_db_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            live = self._v010_db(root, "zhsub.db")
            backups_before = {name: live.execute(
                f"SELECT * FROM {name} ORDER BY rowid").fetchall()
                for name in BACKUP_TABLES_0004}
            ledger_before = live.execute(
                "SELECT name, sha256, created_at FROM migrations ORDER BY name").fetchall()

            backup_path = root / "zhsub-before-v0.2.0.db"
            saved = sqlite3.connect(backup_path)
            live.backup(saved)
            saved.close()

            # 升级后的当前库：旧表已删，无法只撤销 0006。
            self.assertEqual(migrate.run(live), [DROP_BACKUP_MIGRATION])
            self.assertEqual(_backup_tables_0004(live), [])
            live.close()

            # 按升级说明恢复升级前的整库备份：旧表、旧数据与 6 条账本都回来，0006 重新待执行。
            restored = sqlite3.connect(root / "restored.db")
            saved = sqlite3.connect(backup_path)
            saved.backup(restored)
            saved.close()
            self.assertEqual(_backup_tables_0004(restored), list(BACKUP_TABLES_0004))
            self.assertEqual({name: restored.execute(
                f"SELECT * FROM {name} ORDER BY rowid").fetchall()
                for name in BACKUP_TABLES_0004}, backups_before)
            self.assertEqual(restored.execute(
                "SELECT name, sha256, created_at FROM migrations ORDER BY name").fetchall(),
                ledger_before)
            self.assertEqual(migrate.status(restored)[DROP_BACKUP_MIGRATION], "pending")

            # 用含 0006 的新代码启动：待执行的 0006 会再跑一次，三张旧表再次被删除。
            self.assertEqual(migrate.run(restored), [DROP_BACKUP_MIGRATION])
            self.assertEqual(_backup_tables_0004(restored), [])
            migrate.check(restored)
            restored.close()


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
            self.assertEqual(hit["models"][mid]["text"], "测试行")
            self.assertEqual(hit["models"][mid]["sec"], 0.4)      # 从 tr_sec 关联回来
            self.assertEqual(hit["models"][mid]["model_id"], mid)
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

    def test_scored_translation_and_score_are_saved_together(self):
        for old_score, new_score in ((88.5, 0.0), (0.0, 73.0), (88.5, 90.0)):
            with self.subTest(score=new_score), tempfile.TemporaryDirectory() as tmp:
                mem = tmmem.Memory(Path(tmp) / "zhsub.db")
                mid = mod_catalog.model_id("hy_mt")
                with mock.patch.object(tmmem.time, "time", return_value=10.0):
                    mem.save_many([("原文", SRC, TGT, {"hy_mt": {
                        "text": "旧译文", "score": old_score, "model_id": mid}}, None)])
                with mem.conn:
                    mem.db.execute("UPDATE tr SET rev='SYNCED'")
                with mock.patch.object(tmmem.time, "time", return_value=20.0):
                    mem.save_many([("原文", SRC, TGT, {"hy_mt": {
                        "text": "新译文", "score": new_score, "model_id": mid}}, None)])
                self.assertEqual(tuple(mem.db.execute(
                    "SELECT text, score, created_at, updated_at, rev FROM tr").fetchone()),
                    ("新译文", new_score, 10.0, 20.0, None))
                self.assertEqual([(r["text"], r["score"]) for r in mem.pending_trs(mid)],
                                 [("新译文", new_score)])
                self.assertEqual(mem.missing_scores(), [])
                mem.close()

    def test_unscored_translation_does_not_insert_or_update(self):
        for text in ("旧译文", "新译文"):
            for scoring in ({}, {"score": None}):
                with self.subTest(text=text, scoring=scoring), tempfile.TemporaryDirectory() as tmp:
                    mem = tmmem.Memory(Path(tmp) / "zhsub.db")
                    mid = mod_catalog.model_id("hy_mt")
                    item = {"text": text, "sec": 9.0, "model_id": mid, **scoring}
                    best = {"engine": "hy_mt", **item}
                    rows = [("原文", SRC, TGT, {"hy_mt": item}, best)]
                    self.assertEqual(mem.save_many(rows), 0)
                    self.assertEqual(mem.save_best([("原文", SRC, TGT, best)]), 0)
                    for table in ("line", "tr", "tr_sec", "best"):
                        self.assertEqual(mem.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
                    old = {"text": "旧译文", "score": 88.5, "sec": 0.5, "model_id": mid}
                    mem.save_many([("原文", SRC, TGT, {"hy_mt": old}, {"engine": "hy_mt", **old})])
                    with mem.conn:
                        mem.db.execute("UPDATE tr SET rev='SYNCED'")
                        mem.db.execute("UPDATE best SET rev='SYNCED'")
                    before = {t: [tuple(r) for r in mem.db.execute(f"SELECT * FROM {t}")]
                              for t in ("line", "tr", "tr_sec", "best")}
                    self.assertEqual(mem.save_many(rows), 0)
                    self.assertEqual(mem.save_best([("原文", SRC, TGT, best)]), 0)
                    for table, records in before.items():
                        self.assertEqual([tuple(r) for r in mem.db.execute(f"SELECT * FROM {table}")], records)
                    self.assertEqual(mem.pending_trs(mid), [])
                    mem.close()

    def test_identical_translation_and_score_replay_keeps_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem = tmmem.Memory(Path(tmp) / "zhsub.db")
            mid = mod_catalog.model_id("hy_mt")
            rows = [("原文", SRC, TGT, {"hy_mt": {
                "text": "译文", "score": 88.5, "model_id": mid}}, None)]
            with mock.patch.object(tmmem.time, "time", return_value=10.0):
                mem.save_many(rows)
            with mem.conn:
                mem.db.execute("UPDATE tr SET rev='SYNCED'")
            with mock.patch.object(tmmem.time, "time", return_value=20.0):
                mem.save_many(rows)
            self.assertEqual(tuple(mem.db.execute(
                "SELECT text, score, created_at, updated_at, rev FROM tr").fetchone()),
                ("译文", 88.5, 10.0, 10.0, "SYNCED"))
            self.assertEqual(mem.pending_trs(mid), [])
            mem.close()

    def test_save_many_skips_unscored_best_but_keeps_scored_translation(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem = tmmem.Memory(Path(tmp) / "zhsub.db")
            mid = mod_catalog.model_id("hy_mt")
            item = {"text": "译文", "score": 0.0, "model_id": mid}
            self.assertEqual(mem.save_many([("原文", SRC, TGT, {"hy_mt": item},
                                            {"engine": "hy_mt", **item, "score": None})]), 1)
            self.assertEqual(mem.db.execute("SELECT COUNT(*) FROM best").fetchone()[0], 0)
            mem.save_best([("原文", SRC, TGT, {"engine": "hy_mt", **item})])
            self.assertEqual(tuple(mem.db.execute("SELECT text, score FROM best").fetchone()), ("译文", 0.0))
            mem.close()

    def test_lookup_identity_is_model_not_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem = tmmem.Memory(Path(tmp) / "zhsub.db")
            text = "同じ行"
            first, second = "a" * 32, "b" * 32
            mem.save_many([(text, SRC, TGT,
                            {"shared_engine": {"text": "甲", "score": 80.0, "model_id": first}}, None)])
            mem.save_many([(text, SRC, TGT,
                            {"shared_engine": {"text": "乙", "score": 80.0, "model_id": second}}, None)])
            hit = mem.lookup([(text, SRC, TGT)])[0] or {}
            # 同名引擎的两个不同模型各占一列，不能后写覆盖前写。
            self.assertEqual(set(hit["models"]), {first, second})
            self.assertEqual(hit["models"][first]["text"], "甲")
            self.assertEqual(hit["models"][second]["text"], "乙")
            # 同一个模型换个展示引擎名仍是同一格，只更新显示内容。
            mem.save_many([(text, SRC, TGT,
                            {"renamed_engine": {"text": "甲二", "score": 80.0, "model_id": first}}, None)])
            hit = mem.lookup([(text, SRC, TGT)])[0] or {}
            self.assertEqual(set(hit["models"]), {first, second})
            self.assertEqual(hit["models"][first]["text"], "甲二")
            rows = mem.db.execute(
                "SELECT engine FROM tr WHERE model_id=?", (first,)).fetchall()
            self.assertEqual([r[0] for r in rows], ["renamed_engine"])
            mem.close()


class DeclaredIds(unittest.TestCase):
    """适配器 json 的 id 是入库身份：唯一、能按别名取、不认识就 None。"""

    def test_catalog_ids(self):
        from videosub.modelhub import catalog

        ids = [m["id"] for m in catalog.MODELS.values()]
        self.assertEqual(len(ids), len(set(ids)))          # 唯一
        for mid in ids:
            self.assertEqual(len(mid), 26)
            self.assertRegex(mid, r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")
            self.assertEqual(catalog.model_id(mid), mid)
        self.assertEqual(catalog.model_id("hy_mt"), "01M9YH80Y094196CV5SQWZK1J0")
        self.assertEqual(catalog.model_id("hy-mt3-1-8b"), "01M9YH80Y094196CV5SQWZK1J0")   # label slug 仍认作别名
        self.assertIsNone(catalog.model_id("no-such-model"))
        self.assertNotIn("fallback", mod_catalog.MODELS["translategemma"])

    def test_best_model_id_keeps_history(self):
        """命中记忆库的行沿用库里的 model_id；这一轮真翻出来的才记当前模型。"""
        from videosub.pipelines.translate import _best_model_id

        current = mod_catalog.model_id("hy_mt")
        cached = {"models": {current: {"model_id": current}}}
        self.assertEqual(_best_model_id("hy_mt", 0, {"hy_mt": {0}}, cached), current)
        self.assertEqual(_best_model_id("hy_mt", 0, {"hy_mt": set()}, cached), current)
        self.assertEqual(_best_model_id("hy_mt", 0, {}, None), "01M9YH80Y094196CV5SQWZK1J0")
        self.assertIsNone(_best_model_id("no-such-engine", 0, {"no-such-engine": {0}}, None))
        self.assertIsNone(_best_model_id("hy_mt", 0, {},
                                        {"models": {current: {"model_id": None}}}))
        # 历史错归行的记录属于它声明的模型，不会被当成当前模型自己的命中。
        old_gemma = mod_catalog.model_id("gemma3_4b")
        stale = {"models": {old_gemma: {"model_id": old_gemma}}}
        self.assertEqual(_best_model_id("translategemma", 0, {}, stale),
                         mod_catalog.model_id("translategemma"))


class ModelApplyPaths(unittest.TestCase):
    """apply 只解析真实文件；额外引擎只为 Polish 解析路径，清洗不借别的模型。"""

    def test_extra_engine_path_is_available_without_joining_main_engines(self):
        from videosub import modelhub
        from videosub.modelhub import resolve

        real = lambda name, override=None, folder=None: Path("/fake") / f"{name}.gguf"
        with mock.patch.object(resolve, "resolve", side_effect=real), \
                mock.patch("videosub.modelhub.params.clean_engines", return_value=[]):
            cfg = modelhub.apply({"translate": {"engines": ["hy_mt"]}},
                                 extra_engines=["gemma3_4b"])
        self.assertEqual(cfg["translate"]["engines"], ["hy_mt"])
        self.assertEqual(cfg["translate"]["models"]["hy_mt"], str(Path("/fake") / "hy_mt.gguf"))
        self.assertEqual(cfg["translate"]["models"]["gemma3_4b"],
                         str(Path("/fake") / "gemma3_4b.gguf"))

    def test_clean_models_do_not_borrow_a_missing_models_file(self):
        from videosub import modelhub
        from videosub.modelhub import resolve

        def fake(name, override=None, folder=None):
            if name == "translategemma":
                return None
            return Path("/fake") / f"{name}.gguf"

        with mock.patch.object(resolve, "resolve", side_effect=fake), \
                mock.patch("videosub.modelhub.params.clean_engines",
                           return_value=["gemma3_4b", "translategemma"]):
            cfg = modelhub.apply({"translate": {"engines": ["gemma3_4b"]}})
        self.assertEqual(cfg["llm"]["clean_models"],
                         {"gemma3_4b": str(Path("/fake") / "gemma3_4b.gguf")})


class ModelTableSplit(unittest.TestCase):
    def test_status_and_fast(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "zhsub.db"
            table = models_db.ModelTable(path)
            for name, mid, role, status, fast in (
                    ("hy_mt", "b" * 32, "translate", "ok", 0),
                    ("qwen3", "c" * 32, "translate", "ok", 1),
                    ("gone", "gone", "translate", "missing", 0),
                    ("off", "off", "translate", "disabled", 0),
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

    def test_module_helpers_do_not_fall_back_to_unavailable_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "zhsub.db"
            self.assertEqual(models_db.rows(path), [])
            self.assertEqual(models_db.translate_engines(path), [])
            self.assertEqual(models_db.clean_engines(path), [])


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
                        Streams() as streams,
                        self.assertRaises(Planned),
                    ):
                        main.run(opts)
                    plan.assert_called_once()
                    self.assertEqual(streams.err, [])

                    with (
                        mock.patch.object(db_file, "path", return_value=bad),
                        mock.patch.object(main.modelhub, "require_roles"),
                        mock.patch.object(main.pipelines, "plan_for") as plan,
                        Streams() as streams,
                    ):
                        self.assertEqual(main.run(opts), 1)
                    plan.assert_not_called()
                    self.assertEqual(streams.out, [("数据库", f"db {bad}")])
                    err_rec = streams.err
                    self.assertEqual([label for label, _msg in err_rec], ["错误"] * 5)
                    self.assertTrue(err_rec[0][1].startswith("数据库启动检查失败：迁移 "))
                    self.assertIn("的内容和记账时不一致：", err_rec[0][1])
                    self.assertTrue(err_rec[1][1].startswith("记账 bad…  现在 "))
                    self.assertEqual(err_rec[2][1],
                                     "已经跑过的迁移不能改（改了不会重跑，结构也就对不上）。")
                    self.assertEqual(err_rec[3][1],
                                     "请恢复已记账的原文件；结构变更另加迁移，不要删除库或账本记录。")
                    self.assertEqual(err_rec[4], ("错误", "可用 python cli/migrate.py --status 查看迁移状态。"))
                    self.assertNotIn("数据库启动检查失败", streams.stdout)

    def test_cli_apply_status_check_and_failures(self):
        script = Path(__file__).resolve().parents[2] / "cli" / "migrate.py"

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
            Streams() as streams,
        ):
            self.assertEqual(main.run(opts), 1)
        plan.assert_not_called()
        self.assertIn("一个都没找到", streams.stderr)
        self.assertNotIn("一个都没找到", streams.stdout)
        self.assertEqual(streams.out[0], ("数据库", f"db {Path(tmp) / 'zhsub.db'}"))
        self.assertTrue(all(label == "数据库" and msg.startswith("迁移 ")
                            for label, msg in streams.out[1:]))
        self.assertEqual([label for label, _msg in streams.err], ["错误", "错误", "错误"])
        first = streams.err[0][1]
        self.assertTrue(first.startswith("这几类模型一个都没找到："))
        for role_label in ("VAD（role vad）", "ASR（role asr）", "对齐器（role align）",
                           "清洗（role clean）", "翻译（role translate）", "评分（role score）"):
            self.assertIn(role_label, first)
        self.assertEqual(streams.err[1], (
            "错误", f"把模型放进 {self.modelhub.resolve.models_dir()}，文件名按 adapters/*.json 的 pattern；"))
        self.assertEqual(streams.err[2], (
            "错误", "python -m videosub.modelhub verify 可以逐类看缺什么。"))

def _load_doctor():
    """cli/ 不是包，按路径加载（和 cli/_args.py 一个路数）。"""
    import importlib.util

    path = Path(__file__).resolve().parents[2] / "cli" / "doctor.py"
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
                Streams() as streams:
            code = doctor.main()
        return code, streams.stdout, streams.stderr

    def test_missing_role_is_reported(self):
        code, out, err = self._run(lambda *a, **k: None)
        self.assertEqual(code, 1)
        out_rec, err_rec = records(out), records(err)
        self.assertEqual({label for label, _msg in out_rec}, {"体检"})
        self.assertEqual(records(out)[0], ("体检", "运行环境"))
        self.assertIn("库还没建", out)
        for absent in ("对齐器", "的 pattern", "六类模型"):
            self.assertNotIn(absent, out)
        self.assertEqual({label for label, _msg in err_rec}, {"警告", "错误"})
        warnings = [msg for label, msg in err_rec if label == "警告"]
        self.assertTrue(any("对齐器（align）一个都没有" in msg for msg in warnings))
        self.assertTrue(any("六类模型各至少一个" in msg and msg.startswith("缺失 ") for msg in warnings))
        self.assertTrue(any(msg.startswith("缺：") and "对齐器" in msg
                            and "文件名按 videosub/modelhub/adapters/*.json 的 pattern" in msg
                            for msg in warnings))
        self.assertEqual(err_rec[-1], ("错误", "有需要处理的项目：六类模型"))
        self.assertEqual(sum(1 for label, _msg in err_rec if label == "错误"), 1)

    def test_all_present_passes(self):
        code, out, err = self._run(lambda name, *a, **k: Path("/models") / name)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        out_rec = records(out)
        self.assertEqual({label for label, _msg in out_rec}, {"体检"})
        messages = [msg for _label, msg in out_rec]
        self.assertIn("体检通过：可以跑主管线。", messages)
        self.assertTrue(any(msg.startswith("OK 迁移：库还没建（") and msg.endswith("），第一次跑主流程会建")
                            and "z.db" in msg for msg in messages))
        self.assertTrue(any(msg.startswith("OK 六类模型各至少一个（") for msg in messages))
        self.assertEqual(messages[0], "运行环境")
        self.assertNotIn("警告", [label for label, _msg in records(err)])

    def test_home_probe_preserves_existing_file_and_leaves_no_temporary_files(self):
        doctor = _load_doctor()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            existing = home / ".doctor"
            existing.write_bytes(b"existing data")
            with mock.patch.object(doctor.env, "data_dir", return_value=home), \
                    Streams() as streams:
                self.assertTrue(doctor.check_home())
            self.assertEqual(streams.out, [
                ("体检", f"OK 数据目录 {home}"),
                ("体检", f"模型目录 {home}"),   # doctor.env.data_dir 被 mock 成固定返回 home
            ])
            self.assertEqual(streams.err, [])
            self.assertEqual(existing.read_bytes(), b"existing data")
            self.assertEqual(list(home.iterdir()), [existing])

    def test_home_probe_creates_missing_directory_without_leaving_files(self):
        doctor = _load_doctor()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "new-home"
            with mock.patch.object(doctor.env, "data_dir", return_value=home), \
                    Streams() as streams:
                self.assertTrue(doctor.check_home())
            self.assertEqual(streams.out, [
                ("体检", f"OK 数据目录 {home}"),
                ("体检", f"模型目录 {home}"),   # doctor.env.data_dir 被 mock 成固定返回 home
            ])
            self.assertEqual(streams.err, [])
            self.assertTrue(home.is_dir())
            self.assertEqual(list(home.iterdir()), [])

    def test_probe_creation_failure_is_reported_with_nonzero_exit(self):
        doctor = _load_doctor()
        with (tempfile.TemporaryDirectory() as tmp,
              mock.patch.object(doctor.env, "data_dir", return_value=Path(tmp)),
              mock.patch.object(doctor.tempfile, "TemporaryFile",
                                side_effect=PermissionError("probe denied")),
              mock.patch.object(doctor, "check_python", return_value=True),
              mock.patch.object(doctor, "check_tools", return_value=True),
              mock.patch.object(doctor, "check_migrations", return_value=True),
              mock.patch.object(doctor, "check_roles", return_value=True),
              mock.patch.object(sys, "argv", ["doctor.py"]),
              Streams() as streams):
            self.assertEqual(doctor.main(), 1)
            self.assertEqual(list(Path(tmp).iterdir()), [])
        self.assertEqual(streams.out, [("体检", "运行环境"), ("体检", "数据库"), ("体检", "模型")])
        self.assertEqual(streams.err, [
            ("警告", f"缺失 数据目录 {Path(tmp)}（probe denied）"),
            ("错误", "有需要处理的项目：数据目录"),
        ])
        self.assertNotIn("probe denied", streams.stdout)
        self.assertNotIn("有需要处理的项目", streams.stdout)

    def test_probe_write_or_flush_failure_exits_temporary_file_context(self):
        doctor = _load_doctor()
        for operation in ("write", "flush"):
            with self.subTest(operation=operation), tempfile.TemporaryDirectory() as tmp:
                context = mock.MagicMock()
                probe = context.__enter__.return_value
                getattr(probe, operation).side_effect = OSError("probe failed")
                with (mock.patch.object(doctor.env, "data_dir", return_value=Path(tmp)),
                      mock.patch.object(doctor.tempfile, "TemporaryFile", return_value=context),
                      Streams() as streams):
                    self.assertFalse(doctor.check_home())
                self.assertEqual(streams.out, [])
                self.assertEqual(streams.err, [
                    ("警告", f"缺失 数据目录 {Path(tmp)}（probe failed）"),
                ])
                self.assertIn("probe failed", streams.stderr)
                self.assertNotIn("probe failed", streams.stdout)
                context.__exit__.assert_called_once()

def _load_cli(name: str):
    """cli/ 下的脚本按路径加载（它们不是包）。"""
    import importlib.util

    path = Path(__file__).resolve().parents[2] / "cli" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_cli_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class CheckEnginesCli(unittest.TestCase):
    def _run(self, statuses, *, names=None, candidates=None):
        mod = _load_cli("check_engines")
        names = names or ["hy_mt", "galtransl"][:len(statuses)]
        rows = [ok if isinstance(ok, Exception) else
                dict(engine=name, label=name, arch="", load_s=0.0, sec_per_line=0.0,
                     ok=ok is True, status="ok" if ok is True else ("missing" if ok == "missing" else "error"),
                     why="" if ok else "加载失败", sample="译文")
                for name, ok in zip(names, statuses)]
        argv = ["check_engines.py", "--engines", ",".join(names)]
        with (mock.patch.object(sys, "argv", argv),
              mock.patch.object(mod.models_db, "sync"),
              mock.patch.object(mod.models_db, "check_engines",
                                return_value=names if candidates is None else candidates),
              mock.patch.object(mod.models_db, "rows", return_value=[
                  {"name": name, "status": "pending", "bytes": 6, "updated_at": 10}
                  for name in names]),
              mock.patch.object(mod.modelhub, "apply", return_value={}),
              mock.patch.object(mod, "prepare_hf_env"),
              mock.patch.object(mod, "check", side_effect=rows) as check,
              mock.patch.object(mod.models_db, "record_check") as record,
              Streams() as streams):
            code = mod.main()
        return code, record.call_args_list, streams.stdout, streams.stderr, check.call_count

    @staticmethod
    def _banner():
        return "仅支持 GGUF 翻译体检；NLLB 与非翻译角色暂不支持，未体检状态保持不变。"

    def test_all_checks_pass_records_ok(self):
        code, changes, out, err, checked = self._run([True, True])
        self.assertEqual(code, 0)
        self.assertEqual(checked, 2)
        self.assertEqual(changes, [mock.call("hy_mt", "ok", expected_path=None,
                                   expected_updated_at=10, expected_bytes=6),
                                   mock.call("galtransl", "ok", expected_path=None,
                                   expected_updated_at=10, expected_bytes=6)])
        self.assertEqual(err, "")
        out_rec = records(out)
        self.assertEqual({label for label, _msg in out_rec}, {"体检"})
        messages = [msg for _label, msg in out_rec]
        self.assertEqual(messages[0], self._banner())
        self.assertIn("测 Hy-MT3 1.8B (hy_mt)", messages)
        self.assertIn("测 GalTransl v4 4B (galtransl)", messages)
        self.assertEqual(messages.count("样例: 译文"), 2)
        self.assertEqual(messages[-1], "体检通过: hy_mt, galtransl")
        for name in ("hy_mt", "galtransl"):
            self.assertTrue(any(msg.startswith(f"通过 {name}") and "load   0.0s" in msg
                                and "0.0s/行" in msg and "|" not in msg for msg in messages))
        for stream in (out, err):
            self.assertNotIn("[FAIL]", stream)
            self.assertNotIn("失败", stream)

    def test_failed_check_records_error_and_stops_immediately(self):
        for statuses in ([False, True], [False, False]):
            with self.subTest(statuses=statuses):
                code, changes, out, err, checked = self._run(statuses)
                self.assertEqual(code, 1)
                self.assertEqual(checked, 1)
                self.assertEqual(changes, [mock.call("hy_mt", "error", expected_path=None,
                                          expected_updated_at=10, expected_bytes=6)])
                self.assertEqual(records(out), [
                    ("体检", self._banner()),
                    ("体检", "测 Hy-MT3 1.8B (hy_mt)"),
                ])
                detail = f"失败 {'hy_mt':26} {'':14} load {0.0:5.1f}s  {0.0:5.1f}s/行 | 加载失败"
                self.assertEqual(records(err), [
                    ("错误", detail),
                    ("错误", "hy_mt: 加载失败"),
                ])
                for stream in (out, err):
                    self.assertNotIn("[FAIL]", stream)
                    self.assertNotIn("[警告]", stream)
                    self.assertNotIn("体检通过", stream)
                self.assertNotIn("失败", out)

    def test_disabled_model_cannot_be_checked_directly(self):
        code, changes, out, err, checked = self._run([True], candidates=[])
        self.assertEqual(code, 1)
        self.assertEqual((checked, changes), (0, []))
        self.assertEqual(records(out), [("体检", self._banner())])
        self.assertEqual(records(err), [
            ("错误", "hy_mt: 已禁用，须先恢复 pending 后再体检"),
        ])
        self.assertNotIn("pending", out)

    def test_removed_disable_bad_flag_exits_before_sync(self):
        mod = _load_cli("check_engines")
        with (mock.patch.object(sys, "argv", ["check_engines.py", "--disable-bad"]),
              mock.patch.object(mod.models_db, "sync") as sync,
              redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught):
            mod.main()
        self.assertEqual(caught.exception.code, 2)
        sync.assert_not_called()
        self.assertFalse(hasattr(mod.catalog, "set_status"))

    def test_nllb_only_is_not_reported_as_checked_successfully(self):
        code, changes, out, err, checked = self._run([True], names=["nllb"])
        self.assertEqual((code, checked, changes), (1, 0, []))
        self.assertEqual(records(out), [("体检", self._banner())])
        self.assertEqual(records(err), [
            ("警告", "跳过不支持的翻译模型: nllb"),
            ("错误", "没有可体检的 GGUF 翻译模型。"),
        ])
        self.assertNotIn("跳过", out)

    def test_missing_and_exception_record_status_before_stopping(self):
        for result, expected, label, why, tail in (
                ("missing", "missing", "hy_mt", "", "hy_mt:"),
                (RuntimeError("boom"), "error", "Hy-MT3 1.8B", "体检异常: boom",
                 "hy_mt: 体检异常: boom")):
            with self.subTest(expected=expected):
                code, changes, out, err, checked = self._run([result, True])
                self.assertEqual((code, checked), (1, 1))
                self.assertEqual(changes, [mock.call("hy_mt", expected, expected_path=None,
                                          expected_updated_at=10, expected_bytes=6)])
                self.assertEqual(records(out), [
                    ("体检", self._banner()),
                    ("体检", "测 Hy-MT3 1.8B (hy_mt)"),
                ])
                detail = (f"失败 {label:26} {'':14} load {0.0:5.1f}s  {0.0:5.1f}s/行 "
                          + (f"| {why}" if why else "")).rstrip()
                self.assertEqual(records(err), [
                    ("错误", detail),
                    ("错误", tail),
                ])
                for stream in (out, err):
                    self.assertNotIn("[FAIL]", stream)
                    self.assertNotIn("[警告]", stream)
                self.assertNotIn("失败", out)

    def test_check_releases_session_on_load_failure_exception_or_invalid_output(self):
        mod = _load_cli("check_engines")
        with tempfile.TemporaryDirectory() as tmp:
            weight = Path(tmp) / "sample.gguf"
            weight.write_bytes(b"GGUF")
            for mode in ("unusable", "exception", "symbols"):
                llm = mock.Mock(usable=mode != "unusable", error="load failed")
                llm.translate.side_effect = RuntimeError("boom") if mode == "exception" else None
                llm.translate.return_value = ["！？🙂"]
                with (mock.patch.object(mod.params, "translate_model", return_value=str(weight)),
                      mock.patch.object(mod, "gguf_meta", return_value={"arch": "test"}),
                      mock.patch.object(mod.llm_local, "get_llm", return_value=llm),
                      mock.patch.object(mod.llm_local, "release_llm") as release):
                    if mode == "exception":
                        with self.assertRaisesRegex(RuntimeError, "boom"):
                            mod.check("hy_mt", {})
                    else:
                        self.assertEqual(mod.check("hy_mt", {})["status"], "error")
                    release.assert_called_once_with("翻译")

class FetchCli(unittest.TestCase):
    """--role / --force 只决定「下哪些、怎么下」，真的下载交给 modelhub.fetch。"""

    def _run(self, argv, resolved=None):
        """resolved=None：假设本机全都有；传集合：只有集合里的能解析到。"""
        mod = _load_cli("fetch_models")
        seen: list[tuple[list[str], dict]] = []

        def fake(names, **kw):
            seen.append((list(names), dict(kw)))
            return 0

        def fake_resolve(name, *a, **k):
            return Path("/m") / name if resolved is None or name in resolved else None

        with (
            mock.patch.object(mod.fetch, "fetch", side_effect=fake),
            mock.patch.object(mod.resolve, "resolve", side_effect=fake_resolve),
            mock.patch.object(sys, "argv", ["fetch_models.py", *argv]),
            Streams() as streams,
        ):
            code = mod.main()
        names, kw = seen[0] if seen else ([], {})
        return code, names, kw, streams.stdout, streams.stderr

    def test_role_selects_that_role_even_when_all_files_are_missing(self):
        code, names, kw, out, err = self._run(["--role", "align", "--dry-run"], resolved=set())
        self.assertEqual(code, 0)
        self.assertEqual(names, mod_catalog.by_role("align"))
        self.assertEqual(kw, {"dry_run": True, "force": False})
        self.assertEqual((out, err), ("", ""))

    def test_role_without_enabled_models_is_an_error(self):
        with mock.patch.object(mod_catalog, "by_role", return_value=[]):
            code, names, _, out, err = self._run(["--role", "vad"])
        self.assertEqual(code, 2)
        self.assertEqual(names, [])
        self.assertEqual(out, "")
        self.assertEqual(records(err), [("错误", "这些角色没有启用的模型: vad")])

    def test_unknown_role_is_an_error(self):
        code, names, _, out, err = self._run(["--role", "nope"])
        self.assertEqual(code, 2)
        self.assertEqual(names, [])
        self.assertEqual(out, "")
        err_rec = records(err)
        self.assertEqual(len(err_rec), 1)
        label, message = err_rec[0]
        self.assertEqual(label, "错误")
        self.assertTrue(message.startswith("没有这些角色: nope（可选: "))
        for role in ("translate", "clean", "asr", "align", "vad", "score"):
            self.assertIn(role, message)
        self.assertEqual(err.count("[错误]"), 1)
        self.assertNotIn("[警告]", err)

    def test_force_reaches_fetch_layer(self):
        code, names, kw, out, err = self._run(["hy_mt", "--force", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertEqual(names, ["hy_mt"])
        self.assertEqual(kw, {"dry_run": True, "force": True})
        self.assertEqual((out, err), ("", ""))

    def test_force_defaults_to_off(self):
        code, names, kw, out, err = self._run(["hy_mt", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertEqual(names, ["hy_mt"])
        self.assertEqual(kw, {"dry_run": True, "force": False})
        self.assertEqual((out, err), ("", ""))

    def test_missing_flag_was_removed(self):
        mod = _load_cli("fetch_models")
        with (mock.patch.object(sys, "argv", ["fetch_models.py", "--missing"]),
              Streams() as streams,
              self.assertRaises(SystemExit) as caught):
            mod.main()
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(streams.stdout, "")
        self.assertIn("unrecognized arguments: --missing", streams.stderr)

if __name__ == "__main__":
    unittest.main()
