"""model_file 时间迁移；仅使用内存 SQLite，不读写真实 DB。"""

import sqlite3
import unittest
from contextlib import closing

from videosub.db import migrate


MIGRATION = migrate.MIGRATIONS / "0005_model_file_times.py"


class ModelFileMigration(unittest.TestCase):
    def old_schema(self, conn):
        migrate._run_sql(conn, (migrate.MIGRATIONS / "0002_init.sql").read_text(
            encoding="utf-8"))
        conn.execute(
            "INSERT INTO model_file(name, path, status, bytes, synced_at, is_fast)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            ("existing", "weight.gguf", "ok", 42, 1234.125, 1))
        conn.commit()

    def test_empty_database_and_defaults(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            self.assertIn(MIGRATION.name, migrate.run(conn))
            columns = {r[1]: r for r in conn.execute("PRAGMA table_info(model_file)")}
            for name in ("created_at", "updated_at"):
                self.assertEqual(columns[name][2:5], ("REAL", 1, "0"))
            conn.execute("INSERT INTO model_file(name, status, synced_at)"
                         " VALUES (?, ?, ?)", ("new", "pending", 10))
            self.assertEqual(conn.execute(
                "SELECT created_at, updated_at FROM model_file").fetchone(), (0, 0))
            conn.commit()
            self.assertEqual(migrate.run(conn), [])

    def test_backfill_preserves_existing_row(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            self.old_schema(conn)
            before = conn.execute("SELECT * FROM model_file").fetchone()
            migrate._load(MIGRATION).up(conn, lambda *_: None)
            self.assertEqual(conn.execute("SELECT * FROM model_file").fetchone(),
                             before + (1234.125, 1234.125))

    def test_repeated_up_preserves_times_including_zero(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            self.old_schema(conn)
            migration = migrate._load(MIGRATION)
            migration.up(conn, lambda *_: None)
            conn.execute("UPDATE model_file SET created_at = 0, updated_at = 2000.5,"
                         " synced_at = 3000")
            migration.up(conn, lambda *_: None)
            self.assertEqual(conn.execute(
                "SELECT created_at, updated_at FROM model_file").fetchone(), (0, 2000.5))

    def test_partial_schema_preserves_existing_column(self):
        for existing, missing in (("created_at", "updated_at"),
                                  ("updated_at", "created_at")):
            with self.subTest(existing=existing), closing(sqlite3.connect(":memory:")) as conn:
                self.old_schema(conn)
                conn.execute(f"ALTER TABLE model_file ADD COLUMN {existing} REAL NOT NULL DEFAULT 0")
                conn.execute(f"UPDATE model_file SET {existing} = 99.5")
                migrate._load(MIGRATION).up(conn, lambda *_: None)
                self.assertEqual(conn.execute(
                    f"SELECT {existing}, {missing} FROM model_file").fetchone(),
                    (99.5, 1234.125))

    def test_failure_rolls_back_columns_data_and_ledger(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            self.old_schema(conn)
            migrate._book(conn)
            before = conn.execute("SELECT * FROM model_file").fetchone()
            updates = []

            def deny_second_update(action, table, column, *_):
                if action == sqlite3.SQLITE_UPDATE and table == "model_file":
                    updates.append(column)
                    if column == "updated_at":
                        return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            conn.set_authorizer(deny_second_update)
            with self.assertRaises(sqlite3.DatabaseError):
                migrate._apply(conn, MIGRATION, migrate._sha256(MIGRATION), None)
            conn.set_authorizer(lambda *_: sqlite3.SQLITE_OK)
            self.assertEqual(updates, ["created_at", "updated_at"])
            self.assertEqual(conn.execute("SELECT * FROM model_file").fetchone(), before)
            self.assertNotIn("created_at",
                             {r[1] for r in conn.execute("PRAGMA table_info(model_file)")})
            self.assertIsNone(conn.execute("SELECT name FROM migrations WHERE name = ?",
                                           (MIGRATION.name,)).fetchone())
            self.assertTrue(migrate._apply(conn, MIGRATION, migrate._sha256(MIGRATION), None))
            self.assertEqual(conn.execute(
                "SELECT created_at, updated_at FROM model_file").fetchone(),
                (1234.125, 1234.125))


if __name__ == "__main__":
    unittest.main()
