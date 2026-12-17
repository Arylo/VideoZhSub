"""本机模型状态时间；只回填此次新增的列，不改已有状态。"""

def up(conn, log) -> None:
    columns = {row[1] for row in conn.execute("PRAGMA table_info(model_file)")}
    for column in ("created_at", "updated_at"):
        if column not in columns:
            conn.execute(f"ALTER TABLE model_file ADD COLUMN {column} REAL NOT NULL DEFAULT 0")
            conn.execute(f"UPDATE model_file SET {column} = synced_at")
