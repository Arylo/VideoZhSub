# 落库持久化的放置

要落库的东西进 `services/`（`memory.py` / `models_db.py`）+ `videosub/migrations/`：翻译记忆、模型清单的本机状态；`db/` 只放连接、`Store` 与迁移执行器（`migrate.py`）。
