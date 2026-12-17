-- 本地同步结构一次完成，同时把 model 身份切到 26 位 ULID。
--
-- model：name 是按适配器声明对齐的目录键；id 是稳定业务主键（ULID，非空）。
-- 旧 model / tr / tr_sec 整表留备份；目录外的历史模型保留原 id，空 id 回退到 name。
-- tr：身份改为 (line_id, model_id)，engine 是普通字段；同键多条按分数/更新时间取一条。
-- tr_sec 也按映射后的 model_id 去重（updated_at 新、同时间 rowid 小），旧表留底。
-- 四张数据表加可空 rev；rev 账本只记本地编号来源，不保存历史行内容。

ALTER TABLE line ADD COLUMN rev TEXT;
CREATE INDEX idx_line_rev ON line(rev);

ALTER TABLE best ADD COLUMN rev TEXT;
CREATE INDEX idx_best_rev ON best(rev);
CREATE INDEX idx_best_ts ON best(updated_at);

ALTER TABLE model RENAME TO _old_model_0004;
DROP INDEX IF EXISTS model_id;
DROP INDEX IF EXISTS idx_model_rev;

CREATE TABLE model (
    id         TEXT PRIMARY KEY NOT NULL,
    name       TEXT NOT NULL UNIQUE,
    label      TEXT NOT NULL,
    role       TEXT NOT NULL,
    updated_at REAL NOT NULL DEFAULT 0,
    rev        TEXT
);
CREATE INDEX idx_model_rev ON model(rev);

-- 用当前目录声明的 ULID 对齐模型；同一张表同时供云端 0001_seed_models.sql 初始化。
WITH canonical(name, new_id) AS (VALUES
    ('aligner', '01M9YH80Y2V96QSF4TGHXBY2J6'),
    ('asr', '01M9YH80Y224QVWZB3EZQ4BFE3'),
    ('cat_translate', '01M9YH80XXZZ5Z28QAH208WJBV'),
    ('cometkiwi', '01M9YH80XYJDD9Y11TYAV6NG57'),
    ('doujinshi', '01M9YH80XY1A7ZCNM2Y6QEV7D1'),
    ('elyza_heretic', '01M9YH80XZPR9FEZNV7F593SGV'),
    ('galtransl', '01M9YH80XZJJWBWZEKS8DS562B'),
    ('gemma3_4b', '01M9YH80XZCXY5EX2T6VRMKKJ3'),
    ('gemma4_e4b', '01M9YH80XZ4XW36H40E0TH86X1'),
    ('hy_mt', '01M9YH80Y094196CV5SQWZK1J0'),
    ('lfm25_heretic', '01M9YH80Y0GKE71TTW8BBK926R'),
    ('nllb', '01M9YH80Y0RV27RD7ZKMQRSMD1'),
    ('ornith_unc', '01M9YH80Y1FC860JH7EQP6PMVM'),
    ('qwen3', '01M9YH80Y1A0S9ZPD3YYDS84NQ'),
    ('qwen35_defiant', '01M9YH80Y26XC6M72M4K9K1572'),
    ('qwen3_jp_nsfw', '01M9YH80Y2PJWKYWNNW880468B'),
    ('qwen3_jp_unc', '01M9YH80Y26JSPD88NZK4BC31N'),
    ('qwen3_swallow', '01M9YH80Y2HRAZ8FZWXMQMC3TH'),
    ('rinna', '01M9YH80Y3EXWPYRXCCC4TNS0S'),
    ('sakura', '01M9YH80Y3PQZ0DATB3RPAMNWG'),
    ('translategemma', '01M9YH80Y4H4BWN0BET9YVDPPP'),
    ('vad', '01M9YH80Y4PXM0HYKB9A23K122'),
    ('yollisa', '01M9YH80Y09PW4PG2MR51P590C')
)
INSERT INTO model(id, name, label, role, updated_at, rev)
SELECT COALESCE(c.new_id, NULLIF(TRIM(m.id), ''), m.name),
       m.name, m.label, m.role, 0, NULL
  FROM _old_model_0004 m
  LEFT JOIN canonical c ON c.name = m.name;

-- 别名表覆盖：旧 model.id、catalog name 以及 0003 冻结的旧声明 slug。
-- 这样即使旧译文有 model_id 而 model 表没有对应行，也能映射到目录 ULID。
CREATE TEMP TABLE _model_map_0004 (old_id TEXT PRIMARY KEY, new_id TEXT NOT NULL);
WITH canonical(name, new_id) AS (VALUES
    ('aligner', '01M9YH80Y2V96QSF4TGHXBY2J6'),
    ('asr', '01M9YH80Y224QVWZB3EZQ4BFE3'),
    ('cat_translate', '01M9YH80XXZZ5Z28QAH208WJBV'),
    ('cometkiwi', '01M9YH80XYJDD9Y11TYAV6NG57'),
    ('doujinshi', '01M9YH80XY1A7ZCNM2Y6QEV7D1'),
    ('elyza_heretic', '01M9YH80XZPR9FEZNV7F593SGV'),
    ('galtransl', '01M9YH80XZJJWBWZEKS8DS562B'),
    ('gemma3_4b', '01M9YH80XZCXY5EX2T6VRMKKJ3'),
    ('gemma4_e4b', '01M9YH80XZ4XW36H40E0TH86X1'),
    ('hy_mt', '01M9YH80Y094196CV5SQWZK1J0'),
    ('lfm25_heretic', '01M9YH80Y0GKE71TTW8BBK926R'),
    ('nllb', '01M9YH80Y0RV27RD7ZKMQRSMD1'),
    ('ornith_unc', '01M9YH80Y1FC860JH7EQP6PMVM'),
    ('qwen3', '01M9YH80Y1A0S9ZPD3YYDS84NQ'),
    ('qwen35_defiant', '01M9YH80Y26XC6M72M4K9K1572'),
    ('qwen3_jp_nsfw', '01M9YH80Y2PJWKYWNNW880468B'),
    ('qwen3_jp_unc', '01M9YH80Y26JSPD88NZK4BC31N'),
    ('qwen3_swallow', '01M9YH80Y2HRAZ8FZWXMQMC3TH'),
    ('rinna', '01M9YH80Y3EXWPYRXCCC4TNS0S'),
    ('sakura', '01M9YH80Y3PQZ0DATB3RPAMNWG'),
    ('translategemma', '01M9YH80Y4H4BWN0BET9YVDPPP'),
    ('vad', '01M9YH80Y4PXM0HYKB9A23K122'),
    ('yollisa', '01M9YH80Y09PW4PG2MR51P590C')
)
INSERT OR IGNORE INTO _model_map_0004(old_id, new_id)
SELECT m.id, COALESCE(c.new_id, NULLIF(TRIM(m.id), ''), m.name)
  FROM _old_model_0004 m
  LEFT JOIN canonical c ON c.name = m.name
 WHERE m.id IS NOT NULL AND TRIM(m.id) <> '';

INSERT OR IGNORE INTO _model_map_0004(old_id, new_id)
SELECT m.name, n.id
  FROM _old_model_0004 m
  JOIN model n ON n.name = m.name;

INSERT OR IGNORE INTO _model_map_0004(old_id, new_id) VALUES
    ('qwen3-forcedaligner-ultra', '01M9YH80Y2V96QSF4TGHXBY2J6'),
    ('qwen3-asr-1-7b-ja-anime', '01M9YH80Y224QVWZB3EZQ4BFE3'),
    ('cat-translate-3-3b', '01M9YH80XXZZ5Z28QAH208WJBV'),
    ('cometkiwi-wmt22', '01M9YH80XYJDD9Y11TYAV6NG57'),
    ('doujinshi-1-8b', '01M9YH80XY1A7ZCNM2Y6QEV7D1'),
    ('elyza-jp-8b-heretic', '01M9YH80XZPR9FEZNV7F593SGV'),
    ('galtransl-v4-4b', '01M9YH80XZJJWBWZEKS8DS562B'),
    ('gemma3-4b', '01M9YH80XZCXY5EX2T6VRMKKJ3'),
    ('gemma-4-e4b-heretic', '01M9YH80XZ4XW36H40E0TH86X1'),
    ('hy-mt3-1-8b', '01M9YH80Y094196CV5SQWZK1J0'),
    ('lfm2-5-8b-a1b-abliterated', '01M9YH80Y0GKE71TTW8BBK926R'),
    ('nllb-200-3-3b', '01M9YH80Y0RV27RD7ZKMQRSMD1'),
    ('ornith-1-5-9b', '01M9YH80Y1FC860JH7EQP6PMVM'),
    ('qwen3-5-4b', '01M9YH80Y1A0S9ZPD3YYDS84NQ'),
    ('qwen3-5-9b-defiant', '01M9YH80Y26XC6M72M4K9K1572'),
    ('qwen3-8b-nsfw-jp', '01M9YH80Y2PJWKYWNNW880468B'),
    ('qwen3-8b-jp-uncensored', '01M9YH80Y26JSPD88NZK4BC31N'),
    ('qwen3-swallow-8b', '01M9YH80Y2HRAZ8FZWXMQMC3TH'),
    ('rinna-3-6b', '01M9YH80Y3EXWPYRXCCC4TNS0S'),
    ('sakura-1-5b', '01M9YH80Y3PQZ0DATB3RPAMNWG'),
    ('translategemma-4b', '01M9YH80Y4H4BWN0BET9YVDPPP'),
    ('silero-vad', '01M9YH80Y4PXM0HYKB9A23K122'),
    ('llama-3-vntl-yollisa-8b', '01M9YH80Y09PW4PG2MR51P590C');

-- tr_sec 的不同旧别名可能映射到同一个 ULID，直接 UPDATE 会撞复合主键。
-- 按映射后的 (line_id, model_id) 去重，保留 updated_at 最新（同时取 rowid 小）的一行；
-- 旧表留底 _old_tr_sec_0004，created_at 沿用原口径补为 updated_at。
CREATE TEMP TABLE _tr_sec_new_0004 (
    line_id    TEXT NOT NULL,
    model_id   TEXT NOT NULL,
    sec        REAL NOT NULL,
    updated_at REAL NOT NULL,
    created_at REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (line_id, model_id)
);

INSERT INTO _tr_sec_new_0004 (line_id, model_id, sec, updated_at, created_at)
SELECT line_id, model_id, sec, updated_at, updated_at
  FROM (
      SELECT s.line_id, COALESCE(m.new_id, s.model_id) AS model_id, s.sec, s.updated_at,
             ROW_NUMBER() OVER (
                 PARTITION BY s.line_id, COALESCE(m.new_id, s.model_id)
                 ORDER BY s.updated_at DESC, s.rowid ASC
             ) AS rn
        FROM tr_sec s
        LEFT JOIN _model_map_0004 m ON m.old_id = s.model_id
  )
 WHERE rn = 1;

ALTER TABLE tr_sec RENAME TO _old_tr_sec_0004;
DROP INDEX IF EXISTS idx_tr_sec_model_ts;
DROP INDEX IF EXISTS idx_tr_sec_ts;

CREATE TABLE tr_sec (
    line_id    TEXT NOT NULL,
    model_id   TEXT NOT NULL,
    sec        REAL NOT NULL,
    updated_at REAL NOT NULL,
    created_at REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (line_id, model_id)
);

INSERT INTO tr_sec (line_id, model_id, sec, updated_at, created_at)
SELECT line_id, model_id, sec, updated_at, created_at FROM _tr_sec_new_0004;

DROP TABLE _tr_sec_new_0004;
CREATE INDEX idx_tr_sec_model_ts ON tr_sec(model_id, updated_at);
CREATE INDEX idx_tr_sec_ts ON tr_sec(updated_at);

UPDATE best
   SET model_id = (SELECT new_id FROM _model_map_0004 WHERE old_id = best.model_id)
 WHERE model_id IN (SELECT old_id FROM _model_map_0004);

UPDATE tr
   SET model_id = (SELECT new_id FROM _model_map_0004 WHERE old_id = tr.model_id)
 WHERE model_id IN (SELECT old_id FROM _model_map_0004);

-- 旧译文没有 model_id 时，先按 engine（catalog name / 旧声明 slug / 旧 id）认模型。
UPDATE tr
   SET model_id = COALESCE(
       (SELECT new_id FROM _model_map_0004 WHERE old_id = tr.engine),
       (SELECT id FROM model WHERE name = tr.engine OR id = tr.engine LIMIT 1))
 WHERE model_id IS NULL OR TRIM(model_id) = '';

ALTER TABLE tr RENAME TO _old_tr_0004;
DROP INDEX IF EXISTS idx_tr_engine;
DROP INDEX IF EXISTS idx_tr_model;
DROP INDEX IF EXISTS idx_tr_ts;
DROP INDEX IF EXISTS idx_tr_model_ts;

CREATE TABLE tr (
    line_id    TEXT NOT NULL,
    model_id   TEXT NOT NULL,
    engine     TEXT NOT NULL,
    text       TEXT NOT NULL,
    score      REAL,
    created_at REAL NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL,
    rev        TEXT,
    PRIMARY KEY (line_id, model_id)
);

INSERT INTO tr(line_id, model_id, engine, text, score, created_at, updated_at, rev)
SELECT line_id, model_id, engine, text, score, created_at, updated_at, NULL
  FROM (
      SELECT line_id, model_id, engine, text, score, created_at, updated_at,
             ROW_NUMBER() OVER (
                 PARTITION BY line_id, model_id
                 ORDER BY (score IS NULL) ASC, score DESC, updated_at DESC, rowid ASC
             ) AS rn
        FROM _old_tr_0004
       WHERE model_id IS NOT NULL AND TRIM(model_id) <> ''
  )
 WHERE rn = 1;

CREATE INDEX idx_tr_engine ON tr(engine);
CREATE INDEX idx_tr_model ON tr(model_id);
CREATE INDEX idx_tr_rev ON tr(rev);
CREATE INDEX idx_tr_model_ts ON tr(model_id, updated_at);

CREATE TABLE rev (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    rev        TEXT NOT NULL,
    source     TEXT NOT NULL,
    origin     TEXT NOT NULL CHECK (origin IN ('push', 'pull')),
    created_at REAL NOT NULL,
    UNIQUE (rev, source, origin)
);
CREATE INDEX idx_rev_source ON rev(source, origin, id);

DROP TABLE _model_map_0004;
