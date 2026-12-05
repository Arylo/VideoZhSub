-- 一个库装全部表：<ZHSUB_HOME>/cache/zhsub.db
--
-- 身份：
--     line.id  = md5(源语种|目标语种|规范化原文)      ← 内容一变就是另一行
--     model.id = adapters/*.json 里声明的 id         ← 模型定义不变就不变（不读权重）
--     tr / tr_sec / best 只引用这两个 id。
--
-- 老库（line.id 是自增整数那版）：0001_prepare_legacy.py 先改名成 _old_*，
-- 建完这些表之后由 0003_import_legacy.py 把数据搬进来。
--
-- 表之间只有**逻辑关联**（存对方的 id），不声明 REFERENCES、不开外键：
-- 删除一行原文不会自动清掉它的译文；历史译文指向已下线模型也不必删。
-- 谁的子行要清，由调用方自己清。

-- ── 翻译记忆库 ──────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS line (
    id         TEXT PRIMARY KEY,        -- md5(源语种|目标语种|规范化原文)
    src_text   TEXT NOT NULL,           -- 规范化原文（连续空白压成一个）
    src_lang   TEXT NOT NULL,
    tgt_lang   TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS tr (
    line_id    TEXT NOT NULL,            -- 逻辑关联 line.id（无外键）
    engine     TEXT NOT NULL,
    model_id   TEXT,                     -- 声明 id；不知道就是 NULL
                                         -- （只做逻辑关联，不加外键：老数据可能指向已下线的模型）
    text       TEXT NOT NULL,
    score      REAL,                     -- CometKiwi 分（0~100）
    created_at REAL NOT NULL DEFAULT 0,  -- 第一次写入；之后只前进 updated_at
    updated_at REAL NOT NULL,
    PRIMARY KEY (line_id, engine)
);
CREATE INDEX IF NOT EXISTS idx_tr_engine ON tr(engine);
CREATE INDEX IF NOT EXISTS idx_tr_model ON tr(model_id);

-- 每行耗时：按 line_id + model_id 关联（同一批的行数值相同，见 docs/memory.md）
CREATE TABLE IF NOT EXISTS tr_sec (
    line_id    TEXT NOT NULL,            -- 逻辑关联 line.id（同 tr）
    model_id   TEXT NOT NULL,            -- 同 tr：声明 id，逻辑关联
    sec        REAL NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (line_id, model_id)
);

CREATE TABLE IF NOT EXISTS best (
    line_id    TEXT PRIMARY KEY,         -- 逻辑关联 line.id（无外键）
    engine     TEXT,
    model_id   TEXT,                     -- 同 tr：声明 id，逻辑关联
    text       TEXT,
    score      REAL,
    created_at REAL NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_best_score ON best(score);
CREATE INDEX IF NOT EXISTS idx_best_model ON best(model_id);

-- ── 模型表 ──────────────────────────────────────────────────────────────────
-- 身份（catalog 名 + adapters/*.json 声明的 id）
CREATE TABLE IF NOT EXISTS model (
    name  TEXT PRIMARY KEY,             -- catalog 名：nllb / qwen3 / hy_mt …
    id    TEXT,                         -- 声明 id；与 name 不同名时也能对上
    label TEXT NOT NULL,
    role  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS model_id ON model(id);

-- 本机状态：会变的事实跟身份分开放（path / status / bytes / synced_at / is_fast）
CREATE TABLE IF NOT EXISTS model_file (
    name      TEXT PRIMARY KEY,         -- 逻辑关联 model.name（无外键）
    path      TEXT,                     -- 本机真实路径（NULL = 缺失）
    status    TEXT NOT NULL,            -- ok / disabled / missing
    bytes     INTEGER,                  -- 实测大小（目录递归合计）
    synced_at REAL NOT NULL,
    is_fast   INTEGER NOT NULL DEFAULT 0   -- 1 = 快速模式的固定主力（role 必须含 translate）
);
CREATE INDEX IF NOT EXISTS model_file_status ON model_file(status);
