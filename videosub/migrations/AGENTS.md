# videosub/migrations 约束

仓库全局规范见[根 rules 索引](../../.agents/docs/rules/AGENTS.md)，`videosub` 结构规则见 [`videosub` rules 索引](../.agents/docs/rules/AGENTS.md)。

- 只允许完整文件名匹配 `^\d{4}_[^.]+\.(sql|py)$` 的直接迁移文件：四位数字编号、`_`、至少一个不含点的名称主体，扩展名只能是 `.sql` 或 `.py`。
- 除本 `AGENTS.md` 与 Python 自动生成的 `__pycache__/` 外，不允许其他文件或子目录。
- lint 结果不替代本约束；不满足上述规则的文件不得放入本目录。
