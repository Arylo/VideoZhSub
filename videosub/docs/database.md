# 本地数据库结构

> [← 返回 README](../../README.md) · [翻译记忆库与统计](memory.md) · [远端同步](sync.md) · [本地架构](architecture.md) · [升级与恢复](upgrade.md)

本地只有一个 SQLite 数据库：`<ZHSUB_HOME>/cache/zhsub.db`（WAL）。
表结构由 `videosub/migrations/` 迁移得到；当前主流程会读写下面八张表。`rev` 用来记录远端同步编号，
`migrations` 只是迁移账本。
升级旧库前先读 [升级与恢复](upgrade.md)，其中说明了备份、执行、核对和回滚。

## 表关系

```mermaid
erDiagram
    line ||..o{ tr : "line_id"
    line ||..o{ tr_sec : "line_id"
    line ||..o| best : "line_id"
    model ||..o{ tr : "model_id"
    model ||..o{ tr_sec : "model_id"
    model ||..o{ best : "model_id"
    model ||..o| model_file : "name"

    line {
        TEXT id PK "md5(源语种/目标语种/规范化原文)"
        TEXT src_text "规范化原文"
        TEXT src_lang
        TEXT tgt_lang
        REAL created_at
        TEXT rev "可空；同步编号"
    }
    tr {
        TEXT line_id PK
        TEXT model_id PK "适配器声明的 ULID"
        TEXT engine
        TEXT text
        REAL score "可空"
        REAL created_at
        REAL updated_at
        TEXT rev "可空；同步编号"
    }
    tr_sec {
        TEXT line_id PK
        TEXT model_id PK "适配器声明的 ULID"
        REAL sec
        REAL updated_at
        REAL created_at
    }
    best {
        TEXT line_id PK
        TEXT engine "可空"
        TEXT model_id "可空；适配器声明的 ULID"
        TEXT text "可空"
        REAL score "可空"
        REAL created_at
        REAL updated_at
        TEXT rev "可空；同步编号"
    }
    model {
        TEXT id PK "适配器声明的 26 位 ULID，非空"
        TEXT name "catalog 名；UNIQUE，非空"
        TEXT label
        TEXT role
        REAL updated_at
        TEXT rev "可空；同步编号"
    }
    model_file {
        TEXT name PK
        TEXT path "可空；缺失时为 NULL"
        TEXT status
        INTEGER bytes "可空"
        REAL created_at "首次建行；Unix 秒"
        REAL updated_at "本机状态变化；Unix 秒"
        REAL synced_at
        INTEGER is_fast "0 或 1"
    }
    migrations {
        TEXT name PK
        TEXT sha256
        REAL created_at
    }
    rev {
        INTEGER id PK "AUTOINCREMENT"
        TEXT rev "服务端分配的 ULID 编号"
        TEXT source "line / best / model / tr:<modelId>"
        TEXT origin "push 或 pull"
        REAL created_at
    }
```

图中的一对多只是**逻辑关联**：数据库不声明、也不开启外键。`tr`、`tr_sec`、`best` 的 `model_id`
逻辑上指向 `model.id`（不是 `model.name`）；`model_file.name` 指向 `model.name`。
删除原文或模型行时，现有代码不会通过外键自动级联清理引用行。

## 各表职责

| 表 | 一行是什么 | 关键约束与用途 |
| --- | --- | --- |
| `line` | 一行规范化的原文 | PK `id`；id 就是 `md5(源语种\|目标语种\|规范化原文)`，写入后原文不修改 |
| `tr` | 某模型对某行的译文 | 复合 PK `(line_id, model_id)`；`engine` 只是普通字段，同一模型同一行只留一份译文 |
| `tr_sec` | 某模型翻某行的摊销耗时 | 复合 PK `(line_id, model_id)`；只在本机，不同步 |
| `best` | 该行当前用于输出或供查询的择优结果 | PK `line_id`；本地按分数规则更新，拉到新的远端修订时直接覆盖本地 |
| `model` | 模型目录中的一个引擎 | PK `id`（稳定模型身份，非空）；`name` 是 catalog 键且 UNIQUE；`role` 可含多个角色，`updated_at` 随目录同步更新 |
| `model_file` | 模型名在本机的文件状态 | PK `name`；`path` / `bytes` 可为空，`status` 为 `pending` / `error` / `ok` / `missing` / `disabled`，`is_fast=1` 是快速模式固定主力（参与运行仍须 `status=ok`） |
| `rev` | 本地收到的同步编号账本 | PK `id` 只用于本机先后；`UNIQUE (rev, source, origin)`；`origin` 只允许 `push`/`pull` |
| `migrations` | 已执行的迁移文件 | PK `name`，`sha256` 防改动旧迁移；由 `db/migrate.py` 维护，不属于业务数据 |

`rev` 表的 `source` 与远端流名一致：`line`、`best`、`model`、`tr:<modelId>`。
`line` / `tr` 的 `rev IS NULL` 表示待上传；`best` 的 `rev IS NULL` 表示本地更新值（不是降级标记），
不参与待推，客户端也不上传 best。
同一个 `rev` 可以既有 `origin='push'` 又有 `origin='pull'` 的记录；每流的 `localRev` 取该流按 `id`
倒序的最新一条 `origin='pull'` 记录。具体同步规则见 [远端同步](sync.md)。

### `model_file` 状态与时间

`pending` 是待体检，`error` 是体检失败，`ok` 才可进入自动候选；`missing` 是文件缺失，
`disabled` 是停用。新发现且有文件的模型先记 `pending`，不能仅凭文件存在就记 `ok`。
`db sync` 保留未变化的既有 `ok`；也保留 `pending` / `error`，不会把它们自动洗成 `ok`。
路径或大小变化、`missing` 重新找到文件时回到 `pending`；解除 `disabled` 也只能回 `pending`，须重新体检。
体检结果更新 `model_file`；状态转换和当前体检覆盖范围见 [模型清单](models.md#本机状态与体检)及 [引擎体检](engines.md#引擎体检)。

- `created_at`：本机首次建立这一行的时间，后续 sync、体检或快速主力标记均不改。
- `updated_at`：`status` / `path` / `bytes` / `is_fast` 任一值实际变化时更新；重复扫描而值未变时不改。
- `synced_at`：最近一次磁盘扫描时间，单纯体检结果或 `is_fast` 变化不应冒充新的扫描。

三列均为 Unix 秒。旧行的 `created_at` / `updated_at` 由原有 `synced_at` 近似回填，
**不是可追溯的真实首次创建时间**；字段由新增迁移补入，不改已记账的旧迁移。

## 主键与索引

除下面的显式索引外，`INTEGER PRIMARY KEY` / `TEXT PRIMARY KEY` 和复合主键由 SQLite 自动建索引。

| 表 | 显式索引 |
| --- | --- |
| `line` | `idx_line_rev(rev)` |
| `tr` | `idx_tr_engine(engine)`、`idx_tr_model(model_id)`、`idx_tr_rev(rev)`、`idx_tr_model_ts(model_id, updated_at)` |
| `tr_sec` | `idx_tr_sec_model_ts(model_id, updated_at)`、`idx_tr_sec_ts(updated_at)` |
| `best` | `idx_best_score(score)`、`idx_best_model(model_id)`、`idx_best_rev(rev)`、`idx_best_ts(updated_at)` |
| `model` | `idx_model_rev(rev)`；主键 `id` 与 `UNIQUE(name)` 自带的索引由 SQLite 维护 |
| `model_file` | `model_file_status(status)` |
| `rev` | `idx_rev_source(source, origin, id)`；另有 `UNIQUE(rev, source, origin)` |
