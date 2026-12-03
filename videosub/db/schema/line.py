"""表：line —— 一行原文（按 语种 + 规范化文本 去重）。"""

from __future__ import annotations

SCHEMA = """
CREATE TABLE IF NOT EXISTS line (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    key       TEXT NOT NULL UNIQUE,
    src_text  TEXT NOT NULL,
    src_lang  TEXT NOT NULL,
    tgt_lang  TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""
