# videosub-cf/migrations 约束

仓库全局规范见[根 rules 索引](../../.agents/docs/rules/AGENTS.md)，`videosub-cf` 约束见 [`videosub-cf` rules 索引](../.agents/docs/rules/AGENTS.md)。

- 只允许完整文件名匹配 `^\d{4}_[^.]+\.sql$` 的直接迁移文件：四位数字编号、`_`、至少一个不含点的名称主体，扩展名只能是 `.sql`。
- 除本 `AGENTS.md` 与 Drizzle 迁移元数据 `meta/` 外，不允许其他文件或子目录（包括 `.py`）。
- lint 结果不替代本约束；不满足上述规则的文件不得放入本目录。
