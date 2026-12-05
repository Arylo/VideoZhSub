"""把 `_old_*` 直接搬进最终结构，成功后删旧表。

行 id 改为 md5(源语种|目标语种|规范化原文)，模型 id 来自声明的冻结快照，
不读权重、不经过模型 MD5 中间态。旧译文的创建时间未知，以 updated_at 补齐。
没有 sec 列的旧库分数是 0~1；有 sec 列的旧库已经是百分制。
"""

import hashlib
import re
from pathlib import Path

# adapters/*.json 的声明快照；不 import 应用代码，以免历史迁移随应用变化。
DECLARED = {
    "cat_translate": "cat-translate-3-3b",
    "cometkiwi": "cometkiwi-wmt22",
    "doujinshi": "doujinshi-1-8b",
    "elyza_heretic": "elyza-jp-8b-heretic",
    "galtransl": "galtransl-v4-4b",
    "gemma3_4b": "gemma3-4b",
    "gemma4_e4b": "gemma-4-e4b-heretic",
    "hy_mt": "hy-mt3-1-8b",
    "lfm25_heretic": "lfm2-5-8b-a1b-abliterated",
    "nllb": "nllb-200-3-3b",
    "ornith_unc": "ornith-1-5-9b",
    "qwen3": "qwen3-5-4b",
    "qwen35_defiant": "qwen3-5-9b-defiant",
    "qwen3_jp_nsfw": "qwen3-8b-nsfw-jp",
    "qwen3_jp_unc": "qwen3-8b-jp-uncensored",
    "qwen3_swallow": "qwen3-swallow-8b",
    "rinna": "rinna-3-6b",
    "sakura": "sakura-1-5b",
    "translategemma": "translategemma-4b",
    "vad": "silero-vad",
    "yollisa": "llama-3-vntl-yollisa-8b",
    "aligner": "qwen3-forcedaligner-ultra",
    "asr": "qwen3-asr-1-7b-ja-anime",
}
_WS = re.compile(r"\s+")


def _has_table(conn, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                        (name,)).fetchone() is not None


def _has_sec_column(conn) -> bool:
    return any(d[1] == "sec" for d in conn.execute("PRAGMA table_info(_old_tr)"))


def _rows(cur) -> list[dict]:
    cols = [d[0] for d in cur.description or ()]
    return [dict(zip(cols, row, strict=True)) for row in cur]


def _norm(text) -> str:
    return _WS.sub(" ", (text or "").strip())


def _line_id(src_text, src_lang, tgt_lang) -> str:
    raw = f"{src_lang}|{tgt_lang}|{_norm(src_text)}"
    return hashlib.new("md5", raw.encode("utf-8"), usedforsecurity=False).hexdigest()


def _status(status, exists, path) -> str:
    if (status or "ok") != "ok":
        return "disabled"
    return "ok" if (exists if exists is not None else path) else "missing"


def _score(value, legacy_01: bool):
    try:
        score = float(value)
    except (TypeError, ValueError):
        return None
    return round(score * 100.0, 4) if legacy_01 else score


def _import_models(conn) -> dict[str, set[str]]:
    """拆分模型身份与本机状态；同名文件保留全部候选，后续按引擎消歧。"""
    files_of: dict[str, set[str]] = {}
    if not _has_table(conn, "_old_model"):
        return files_of
    for row in _rows(conn.execute("SELECT * FROM _old_model")):
        name = row["name"]
        path = row.get("path")
        conn.execute("INSERT OR REPLACE INTO model(name, id, label, role) VALUES (?,?,?,?)",
                     (name, DECLARED.get(name, name), row.get("label") or name,
                      row.get("role") or ""))
        conn.execute("""INSERT OR REPLACE INTO model_file
                        (name, path, status, bytes, synced_at, is_fast) VALUES (?,?,?,?,?,?)""",
                     (name, path, _status(row.get("status"), row.get("exists_"), path),
                      row.get("bytes"), row.get("synced_at") or 0, row.get("is_fast") or 0))
        if path:
            files_of.setdefault(Path(path).name, set()).add(name)
    return files_of


def _import_lines(conn) -> dict[int, str]:
    mapping: dict[int, str] = {}
    if not _has_table(conn, "_old_line"):
        return mapping
    for row in _rows(conn.execute("SELECT * FROM _old_line")):
        new_id = _line_id(row["src_text"], row["src_lang"], row["tgt_lang"])
        mapping[row["id"]] = new_id
        conn.execute("""INSERT OR IGNORE INTO line
                        (id, src_text, src_lang, tgt_lang, created_at) VALUES (?,?,?,?,?)""",
                     (new_id, _norm(row["src_text"]), row["src_lang"], row["tgt_lang"],
                      row.get("created_at") or 0))
    return mapping


def _model_id(row, files_of):
    candidates = files_of.get(row.get("model") or "", set())
    engine = row.get("engine")
    if not candidates or engine in candidates:
        name = engine
    elif len(candidates) == 1:
        name = next(iter(candidates))
    else:
        return None
    # 未收录的旧模型保留名字，不冒充另一个声明 id。
    return DECLARED.get(name, name)


def _import_translations(conn, mapping: dict[int, str], files_of: dict[str, set[str]],
                         legacy_01: bool) -> None:
    if _has_table(conn, "_old_tr"):
        for row in _rows(conn.execute("SELECT * FROM _old_tr ORDER BY updated_at")):
            new_id = mapping.get(row["line_id"])
            if new_id is None:
                raise RuntimeError(f"旧译文缺原文行 {row['line_id']}，保留旧表，停止迁移")
            mid = _model_id(row, files_of)
            updated = row.get("updated_at") or 0
            conn.execute("""INSERT OR REPLACE INTO tr
                            (line_id, engine, model_id, text, score, created_at, updated_at)
                            VALUES (?,?,?,?,?,?,?)""",
                         (new_id, row["engine"], mid, row["text"],
                          _score(row.get("score"), legacy_01), updated, updated))
            if mid and row.get("sec") is not None:
                conn.execute("""INSERT OR REPLACE INTO tr_sec
                                (line_id, model_id, sec, updated_at) VALUES (?,?,?,?)""",
                             (new_id, mid, row["sec"], updated))
    if _has_table(conn, "_old_best"):
        for row in _rows(conn.execute("SELECT * FROM _old_best ORDER BY updated_at")):
            new_id = mapping.get(row["line_id"])
            if new_id is None:
                raise RuntimeError(f"旧最优记录缺原文行 {row['line_id']}，保留旧表，停止迁移")
            updated = row.get("updated_at") or 0
            conn.execute("""INSERT OR REPLACE INTO best
                            (line_id, engine, model_id, text, score, created_at, updated_at)
                            VALUES (?,?,?,?,?,?,?)""",
                         (new_id, row.get("engine"), _model_id(row, files_of), row.get("text"),
                          _score(row.get("score"), legacy_01), updated, updated))


def up(conn, log=print) -> None:
    if not _has_table(conn, "_old_line") and not _has_table(conn, "_old_model"):
        return
    files_of = _import_models(conn)
    mapping = _import_lines(conn)
    legacy_01 = not _has_sec_column(conn)
    _import_translations(conn, mapping, files_of, legacy_01)
    conn.execute("DROP TABLE IF EXISTS _old_tr")
    conn.execute("DROP TABLE IF EXISTS _old_best")
    conn.execute("DROP TABLE IF EXISTS _old_line")
    conn.execute("DROP TABLE IF EXISTS _old_model")
    log(f"  [迁移] 搬完：{len(mapping)} 行原文；模型直接用声明 id"
        f"（分数口径 {'0~1 → 0~100' if legacy_01 else '0~100'}）")
