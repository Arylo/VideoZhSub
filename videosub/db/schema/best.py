"""表：best —— 这一行当前最高分的那条译文。"""

from __future__ import annotations

SCHEMA = """
CREATE TABLE IF NOT EXISTS best (
    line_id    INTEGER PRIMARY KEY REFERENCES line(id) ON DELETE CASCADE,
    engine     TEXT,
    model      TEXT,
    text       TEXT,
    score      REAL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_best_score ON best(score);
"""
