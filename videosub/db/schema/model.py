"""表：model —— 模型清单的本机状态快照（路径 / 在不在 / 大小 / 是否快速主力）。"""

from __future__ import annotations

SCHEMA = """
CREATE TABLE IF NOT EXISTS model (
    name      TEXT PRIMARY KEY,
    label     TEXT NOT NULL,
    role      TEXT NOT NULL,
    status    TEXT NOT NULL,
    path      TEXT,
    exists_   INTEGER NOT NULL DEFAULT 0,
    bytes     INTEGER,
    synced_at REAL NOT NULL,
    is_fast   INTEGER NOT NULL DEFAULT 0   -- 1 = 快速模式的固定主力（role 必须含 translate）
);
CREATE INDEX IF NOT EXISTS model_role ON model(role);
CREATE INDEX IF NOT EXISTS model_exists ON model(exists_);
"""
