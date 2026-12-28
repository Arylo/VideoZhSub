# 升级与恢复本地数据库

> [← 返回 README](../../README.md) · [数据库结构](database.md) · [配置与数据目录](config.md) · [排错与已知限制](troubleshooting.md)

已有旧库、换到带新迁移的代码时需要看这里。全新安装不用手工升级：首次启动会按正常流程建库、跑完迁移。

**程序不会自动备份。** 升级前按本文保存整库备份；如果升级失败或需要退回旧版，依据是升级前的整库备份，不是删掉某条迁移记录。各版本的变化见根目录 [更新日志](../../CHANGELOG.md)。

## 迁移怎么运行

主管线在准备阶段、处理视频前调用 `db_file.prepare()`：连接 `<ZHSUB_HOME>/cache/zhsub.db`，按文件名顺序执行 `videosub/migrations/` 里还没有记账的迁移，最后核对账本。`Store` 打开库时也会走同一套迁移，但主管线不会依赖这个兜底：迁移没成功就不开始处理视频。

- 账本在同一个库的 `migrations` 表，记录每个已执行文件及 SHA-256。执行过的迁移改了内容会报 `changed`，文件不在会报 `missing`，二者都不重跑。
- 每个迁移文件是一个事务：当前文件失败就整体回滚、不记账，下次可以重跑。**整次升级不是一个大事务**，故障前已经成功的文件仍会留在账本里。
- 不要删改 `migrations` 里的记录或已执行过的迁移文件来尝试回退/重试。回退用整库备份；修好代码后重跑迁移会从账本接着走。
- 新表结构与回填规则只通过**新增迁移**加入；不得回头修改已发布的旧迁移。

`python cli/migrate.py --status` 和 `--check` 只读，不建库、不改库；不带参数的 `python cli/migrate.py` 才会执行迁移。正常启动主流程同样会自动执行。

## 升级前：停程序、看状态、备份

1. 结束所有正在使用这个库的任务：正在跑的视频、同步和其他同时运行的 CLI 都要退出。先不要启动新版程序，直到备份完成。

2. 用准备升级到的新代码，只读查看待执行的迁移：

   ```bat
   python cli/migrate.py --status
   ```

   尚未执行的显示 `pending`，已跑过的显示 `applied`。这一步不会改库；如果直接运行 `python cli/migrate.py`（没有 `--status`），它就会开始执行迁移。

3. 建好备份目录 `<ZHSUB_HOME>/backups/`，用 SQLite 备份 API 从旧库做一份完整备份。下面只是示例，把占位路径换成实际路径，并给备份一个带日期的新文件名：

   ```bat
   python -c "import sqlite3; s=sqlite3.connect(r'<ZHSUB_HOME>/cache/zhsub.db'); d=sqlite3.connect(r'<ZHSUB_HOME>/backups/zhsub-before-upgrade.db'); s.backup(d); d.close(); s.close()"
   ```

   用 `backup()` 而不是在程序还开着时直接复制 `zhsub.db`：WAL 模式下最新提交可能还在 `zhsub.db-wal` 里，备份 API 会生成一份一致、自包含的库文件。升级前不要复用或覆盖上一份可用的备份。

4. 检查备份能读且完整；返回 `ok` 才算可用：

   ```bat
   python -c "import sqlite3; c=sqlite3.connect(r'<ZHSUB_HOME>/backups/zhsub-before-upgrade.db'); print(c.execute('PRAGMA integrity_check').fetchone()[0]); c.close()"
   ```

## 执行升级

先单独执行迁移（它和正常启动时主流程调用的是同一套迁移代码）：

```bat
python cli/migrate.py
```

看到逐个 `HH:MM:SS [迁移] ...` 行和最后的 `HH:MM:SS [迁移] 迁移已全部执行，账本核对通过。`、退出码 0，就算迁移正常完成（时间以实际输出为准）。之后再照常启动 `zhsub.py`。如果迁移失败，主流程会停止，不会带着半成品结构继续处理视频；先看报错，再决定修复后重跑还是按下文恢复备份。

## 升级后核对

- 再跑一次只读检查，应全部是 `applied`、没有 `pending` / `changed` / `missing`，退出码 0：

  ```bat
  python cli/migrate.py --check
  ```

- 需要直接核对账本时，用 SQLite 客户端（或任意能执行 SQL 的工具）只读查看：
  - `SELECT name FROM migrations ORDER BY name;`：文件名应与所用代码 `videosub/migrations/` 目录中的迁移文件一致（包含 `0000_migrations.sql`），且全部已应用；不要手改账本。

## 升级失败或需要回滚

1. 停掉新版程序。若还能保存现场，先把当前 `zhsub.db`、`zhsub.db-wal`、`zhsub.db-shm`（存在才要）移到别处留查，不要直接删掉。
2. 确保 `<ZHSUB_HOME>/cache/zhsub.db` 旁边没有旧的 `-wal` / `-shm` 残留，把升级前那份备份复制回去，作为新的 `cache/zhsub.db`。只替换主库文件却留着旧 WAL，可能把损坏状态带回来。
3. 用与备份同一代的旧代码启动并确认可用。**不要改用新版代码**；它会把备份中尚未记账的迁移当作待执行并自动重跑。

恢复到的就是做备份的那一刻：备份后新产生的译文、模型状态、同步进度都不在备份里。若迁移中途失败、无法确定哪些表已经提交，最稳妥的做法也是整库恢复，而不是手改 SQLite 结构或删账本行。
