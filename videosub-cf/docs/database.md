# 云端数据库结构

> [← 返回 README](../README.md) · [云端架构](architecture.md) · [本地数据库结构](../../videosub/docs/database.md)

远端使用一个 Cloudflare D1（SQLite）数据库，wrangler 绑定名是 `DB`，数据库名是 `videosub`。
远程库包含下面五张表。字段定义以 `src/db/schema/*.ts` 为准，`migrations/` 保存对应的 D1 结构迁移。
KV 只保存鉴权用的 `token`，不是数据库的一部分。

## 表关系

```mermaid
erDiagram
    line ||..o{ tr : "line_id"
    line ||..o| best : "line_id"
    model ||..o{ tr : "model_id"
    model ||..o{ best : "model_id"

    line {
        TEXT id PK "客户端内容 ID"
        TEXT src_text
        TEXT src_lang
        TEXT tgt_lang
        REAL created_at
        TEXT rev "可空；当前行所属修订编号"
    }
    tr {
        TEXT line_id PK
        TEXT model_id PK
        TEXT engine
        TEXT text
        REAL score "可空；0 到 100"
        REAL created_at
        REAL updated_at
        TEXT rev "可空；当前行所属修订编号"
    }
    best {
        TEXT line_id PK
        TEXT engine "非空；来自胜出 tr"
        TEXT model_id
        TEXT text
        REAL score "可空"
        REAL created_at
        REAL updated_at
        TEXT rev "可空；最佳行变化时才更新"
    }
    model {
        TEXT id PK "适配器声明的 26 位 ULID，与本地一致，非空"
        TEXT name "catalog 名；UNIQUE，非空"
        TEXT label
        TEXT role
        REAL updated_at
        TEXT rev "可空；模型目录编号"
    }
    rev {
        INTEGER id PK "AUTOINCREMENT"
        TEXT rev "ULID；唯一"
        TEXT source "line / best / model / tr:<modelId>"
        INTEGER created_at "Unix 毫秒"
    }
```

图示的关联都是**逻辑关联**，D1 中没有声明外键：`tr` / `best` 的 `line_id` 对应 `line.id`，
`tr` / `best` 的 `model_id` 对应 `model.id`（不是 `model.name`）；`model` 没有指向别表的外键。
`rev.source` 是流名，不是外键；每张数据表的 `rev` 也只是编号字段，不是到 `rev.id` 的外键。
`rev` 记录编号元数据，不保存任何历史行内容。

## 各表职责

| 表      | 主键                       | 作用与约束                                                                                                                    |
| ------- | -------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `line`  | `id`                       | 一行原文；`id` 由客户端按内容生成，`src_text` / `src_lang` / `tgt_lang` 写入后不可变；`created_at` 是可变元数据；全部字段非空 |
| `tr`    | 复合 `(line_id, model_id)` | 某模型的译文；`engine` / `text` / 时间戳非空，`score` 可空；同一行同一模型只有一份                                            |
| `best`  | `line_id`                  | 服务端从该行所有 `tr` 重新择优；`engine` / `model_id` / `text` 非空，`score` 可空                                             |
| `model` | `id`                       | 服务端维护的模型目录（26 位 ULID、catalog 名、显示名、角色）；`name` UNIQUE；只下行，不接收推送                               |
| `rev`   | `id` 自增                  | 每条记录是一枚分配过的 ULID；`rev` 唯一，`source` 记所属流；`id` 同时决定同流编号的先后                                       |

所有表的 `rev` 列都可空；对外返回的拉取行不带 `rev`。`best` 的 `rev` 只在该行的最佳结果实际变化时更新；
所有其他数据写入都会在同一个事务里给 `rev` 表添加对应编号。模型目录的初始记录也作为一条
`source='model'` 的 `rev` 写入。

## 索引

| 表      | 索引（除主键/唯一约束自带的索引外）                                |
| ------- | ------------------------------------------------------------------ |
| `line`  | `idx_line_rev(rev)`                                                |
| `tr`    | `idx_tr_rev(rev)`、`idx_tr_model_updated_at(model_id, updated_at)` |
| `best`  | `idx_best_rev(rev)`                                                |
| `model` | `idx_model_rev(rev)`、`model_name_unique(name)`（唯一）            |
| `rev`   | `rev_rev_unique(rev)`（唯一）、`idx_rev_source_id(source, id)`     |

`rev.id` 是自增整数，不能按 ULID 字典序比较先后。服务端查询下一页时按各表的行主键递增分页；
`stat` / `pull` 则按 `rev` 表里同一 `source` 的 `id` 找下一条编号。`model` 流的主键和游标都是
`model.id`，不是 `model.name`。
