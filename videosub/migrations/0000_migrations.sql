-- 迁移账本：每跑一个 *.sql 就往里记一行，跑过的不会再跑。
-- 这个文件由 videosub/db/migrate.py 最先执行（幂等），其余文件按文件名顺序排在它后面。
CREATE TABLE IF NOT EXISTS migrations (
    name       TEXT PRIMARY KEY,     -- 文件名，如 0001_init.sql
    sha256     TEXT NOT NULL,        -- 文件内容指纹：内容变了能看出来（不会偷偷重跑）
    created_at REAL NOT NULL
);
