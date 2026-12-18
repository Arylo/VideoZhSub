# 工单位置与命名

工单位于 `docs/tickets/VZS-N/TICKET.md`。`N` 从 1 起连续递增，不补零、不复用；编号和目录由 `ticket.py new` 创建。

```text
docs/tickets/
├── AGENTS.md
└── VZS-N/
    ├── TICKET.md
    └── plan/
        └── PLAN-N.md
```

- `docs/tickets/` 只放 `AGENTS.md` 和 `VZS-N/` 目录；工单目录只放 `TICKET.md` 和可选的 `plan/`。
- 尚未制定计划时不创建 `plan/`；计划命名、结构与更新见[计划文档](../planning/plan-documents.md)。
