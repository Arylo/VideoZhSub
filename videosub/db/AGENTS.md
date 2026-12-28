# db/ —— 改这里的规则

## 这里是哪一层

`sqlite.py`（连接 + `Store` 薄包装）、`migrate.py`（跑 `videosub/migrations/` 里的迁移）。
往上：`services/` 只通过 `Store.query/execute` 读写，不自己 `sqlite3.connect`。

## 表结构在哪

**只有一个地方**：仓库根的 `videosub/migrations/`。

- 文件名 `NNNN_<英文名>.<sql|py>`，按数字顺序跑；`0000_migrations.sql` 是记账表本身，
  只在库还没有 `migrations` 表时执行一次（有账本时先只读对 sha256，对不上直接报错，不会先改库）。
- `.sql` 写 DDL / 简单数据搬移；`.py` 写需要判断的东西（表在不在、列有没有、要按旧值换算），
  模块里提供 `up(conn, log)`。
- 一个文件 = 一个事务 + 往 `migrations(name, sha256, created_at)` 记一行：
  失败整体回滚、不记账，下次打开重来。
- **`.sql` 必须能重复执行**（`CREATE TABLE/INDEX IF NOT EXISTS`、`INSERT OR IGNORE`、`ALTER` 前先看列在不在）：
  这是第二道保险。主保险是写锁 + 锁内复查：`BEGIN IMMEDIATE` 拿到锁之后再问账本，
  `.sql` 和 `.py` 一样，两个进程同时第一次打开只会有一个真的迁。
- **只追加、不改已跑过的文件**：想改结构就加新文件（`ALTER TABLE` / 数据搬移）。
  改了老文件会直接报错（`sha256` 对不上，启动失败）；账本里有、磁盘上却没有的文件同样报错。
  这两种情况都不重跑、不猜结构：要么恢复原文件，要么另加迁移。
- **表间不声明外键**：`tr`/`tr_sec`/`best` 只存 `line_id`、`model_id` 做逻辑关联，
  不开 `PRAGMA foreign_keys`、不写 `REFERENCES`：删原文不必级联清译文，历史译文指向已下线模型也能读。

## 版本怎么认

不存版本号：`migrations` 表里有哪些行，就是跑到哪了。
老库靠**结构特征**判断（`line` 还有 `key` 列那版），不靠 `PRAGMA user_version`、也不靠文件名里的版本号。

## 禁止

- 禁 `PRAGMA user_version`：判断老库只看表结构（列在不在）
- 禁在 `db/` 里 import `services/`、`modelhub/`：这一层只认 sqlite3 和标准库
- 禁 `print`：db 层用调用方注入的 Logger（`None` 时不输出）；需要自带输出时用 `utils/log.py` 的 `get_logger("数据库"/"迁移")`
- 禁把 DDL 写进 Python 字符串（DDL 只写在 `*.sql` 里）

## 必须

- 主管线启动前先 `db_file.prepare()`：迁移跑完 + 账本核对，失败就不往下跑（别靠 `Store` 的惰性迁移当门禁）；
  手动入口是 `cli/migrate.py`，`--status` / `--check` 只读，不建库不写账本
- `Store(path)` 打开即自动迁移；打不开/迁移失败时 `soft=True` 降级、`soft=False` 抛出
- 迁移文件**自包含**：要用 `line_id` / md5 这类算法就在文件里冻结一份，别 import 应用代码 ——
  以后算法改了，老迁移也要能照原样跑完。要映射「当前代码里的值」同理：
  `0003_import_legacy.py` 就把适配器的 id 冻结为字典，不 import `modelhub`
- 动老数据先 `ALTER TABLE … RENAME TO _old_xxx` 留底，搬完再删；中途出错重跑也能接上
- 当前版本的迁移如果留下 `_old_*` 备份表，就要新增工单去删除旧表，见 [SQL 备份旧表必须建单删除](../../.agents/docs/rules/milestones/sql-backup-old-table-ticket.md)
- 新增列要考虑老行：`NOT NULL` 一律带 `DEFAULT`
