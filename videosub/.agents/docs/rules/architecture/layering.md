# 分层职责与依赖边界

**分层**：`utils/` 纯逻辑 → `services/` 第三方程序 / DB / 落盘 → `modelhub/`（清单 + 参数 + 模型行为）→ `pipelines/` 编排。

依赖边界：`utils/` 不得 import 其他层；`services/`、`modelhub/` 不得 import `pipelines/`；`services/` 与 `modelhub/` 之间的必要引用（如 `modelhub.params` ↔ `services.models_db`）允许。细则见各目录的 `AGENTS.md`。
