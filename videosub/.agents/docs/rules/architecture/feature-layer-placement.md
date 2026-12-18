# 新功能按层放置

新功能先想清楚放哪一层（各目录的完整规则见该目录的 `AGENTS.md`）：

- 某个模型的加载 / prompt / 回复解析 / 推理 / 打分 → `modelhub/adapters/*`
- 第三方程序 / DB / 落盘 → `services/`
- 流程顺序、打分时机、择优 / 复译 → `pipelines/`
- 纯逻辑（文本、切块、格式化）→ `utils/`
