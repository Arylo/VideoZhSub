"""表：tr —— 某个模型对某一行的译文 + 得分（一个引擎一行）。"""

from __future__ import annotations

SCHEMA = """
CREATE TABLE IF NOT EXISTS tr (
    line_id    INTEGER NOT NULL REFERENCES line(id) ON DELETE CASCADE,
    engine     TEXT NOT NULL,
    model      TEXT,
    text       TEXT NOT NULL,
    score      REAL,
    sec        REAL,                       -- 这一行该模型翻译耗的秒数
    updated_at REAL NOT NULL,
    PRIMARY KEY (line_id, engine)
);
CREATE INDEX IF NOT EXISTS idx_tr_engine ON tr(engine);
"""
