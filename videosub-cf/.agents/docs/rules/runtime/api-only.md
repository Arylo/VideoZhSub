# 只提供接口

**只提供接口**：Hono + Workers；`GET /health` 免鉴权，`POST /sync/stat|pull|push` 用 KV 的 `token`。表在 D1、token 只在 KV；不写进代码、配置、日志或 README 示例。
