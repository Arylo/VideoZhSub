# 表结构与数据迁移规则

表结构只写在 `videosub/migrations/*.sql`；需要判断（表/列在不在）或要搬数据、换算的步骤写成 `*.py`（模块里一个 `up(conn, log)`）：按序号跑、每个文件一个事务、跑过的记进 `migrations` 表（只追加，不改已跑过的 SQL）；引用模型一律存 `model_id`（适配器 json 里的 26 位 ULID `id`），不存文件名。
