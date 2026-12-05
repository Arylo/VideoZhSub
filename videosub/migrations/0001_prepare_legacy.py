"""老库先让位：把 `line`/`tr`/`best`/`model` 改名成 `_old_*`。

老库（`line` 还有 `key` 列、`tr` 还有 `sec`/`model` 列那版）跟新结构同名不同形，
不先改名的话，下一步的 `CREATE TABLE IF NOT EXISTS` 会以为表已经建好、直接跳过。
改名之后数据由 `0003_import_legacy.py` 搬进新表。

新建的库、已经迁过的库：这里什么都不做。
"""



def _has_table(conn, name: str) -> bool:
    row = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                       (name,)).fetchone()
    return row is not None


def _line_columns(conn) -> set[str]:
    try:
        return {row[1] for row in conn.execute("PRAGMA table_info(line)")}
    except Exception:            # noqa: BLE001 —— 表不在就当作没有列
        return set()


def up(conn, log=print) -> None:
    if not _has_table(conn, "line") or "key" not in _line_columns(conn):
        return
    # 索引会跟着表一起改名，留着会挡住新表的同名索引
    conn.execute("DROP INDEX IF EXISTS idx_tr_engine")
    conn.execute("DROP INDEX IF EXISTS idx_best_score")
    conn.execute("DROP INDEX IF EXISTS model_role")
    conn.execute("DROP INDEX IF EXISTS model_exists")
    if _has_table(conn, "line"):
        conn.execute("ALTER TABLE line RENAME TO _old_line")
    if _has_table(conn, "tr"):
        conn.execute("ALTER TABLE tr RENAME TO _old_tr")
    if _has_table(conn, "best"):
        conn.execute("ALTER TABLE best RENAME TO _old_best")
    if _has_table(conn, "model"):
        conn.execute("ALTER TABLE model RENAME TO _old_model")
    log("  [迁移] 老库结构先改名 _old_*，等新表建好再搬数据")
