# PLAN-3 一次性 SQL 清理探针数据

- 制定时间：2026-12-23T01:23:57+08:00
- Git 基线：intergration/v0.2.0@077836（tree 380016）
- 工作区：未提交修改 3 项（HEAD tree 不包含）
- 替代计划：[PLAN-2](PLAN-2.md)

## 目标与依据

- 本单只处理之前联调调试遗留的一条探针数据，是一次性操作，不建设可复用的清理途径。按用户反馈，不再做完整运维方案，不新增接口、文档、SQL 脚本文件、守卫逻辑、备份流程、本地演练或自动化测试。
- 目标仍是清掉已经写入远端的 `tr` 行 `line_id='__probe__'`、`model_id='01M9YH80XZJJWBWZEKS8DS562B'`、`rev='01MA4D5SGE6ED43X139F9PC56Z'`，对应的 `best` 行，以及同批的两条 `rev`（已知 `tr` rev 与 `source='best'` 且 `created_at` 在 1797591852550～1797591852700 的 `best` 侧 rev）。
- 这批是调试遗留数据，按未被真实客户端同步消费、没有其他业务行共享这两条 rev 处理，直接删除即可，不再为此编写通用守卫或适用条件文档。本文件替代 [PLAN-2](PLAN-2.md) 和 [PLAN-1](PLAN-1.md)。

## 详细方案

- 不修改任何代码、配置、README、数据库结构或迁移，不向仓库提交 SQL 文件；不改客户端，不改 Worker。
- 一次性清理 SQL 直接采用工单评论中已有的应急 SQL（三条 DELETE，按 `best` → `tr` → `rev` 顺序）：
  - `DELETE FROM best WHERE line_id='__probe__';`
  - `DELETE FROM tr WHERE line_id='__probe__' AND model_id='01M9YH80XZJJWBWZEKS8DS562B' AND rev='01MA4D5SGE6ED43X139F9PC56Z';`
  - `DELETE FROM rev WHERE rev='01MA4D5SGE6ED43X139F9PC56Z' OR (source='best' AND created_at BETWEEN 1797591852550 AND 1797591852700);`
- 执行方式：在 `videosub-cf/` 下用 `npx wrangler d1 execute videosub --remote -c wrangler.deploy.toml --command "三条 DELETE 拼成的一条命令"` 直接对远端 D1 执行；如果本机没有 Cloudflare 登录或没有生成的 `wrangler.deploy.toml`，就把这条命令留给用户执行，不为此改部署配置或写文件。三条 DELETE 都是幂等的，个别语句失败时可以单独重跑剩余语句，不要求额外的事务包装。
- 执行前后各跑一次只读计数查询并记录结果：对目标 `line_id='__probe__'` 的 `tr`、`best` 计数，以及两条目标 `rev` 的计数；执行前应看到对应目标行存在，执行后应全为 0，同时记录 `tr`/`best` 中不再有这两条 rev 的引用。查询输出直接追加到 VZS-6 的评论里，作为这次一次性清理的记录和验证。
- 工单文档方面只用 ticket CLI 追加 PLAN-3、更新当前计划指针与评论；不手改生成的 README。VZS-6 目前未排期，不改任何 CHANGELOG。

## 实施步骤

1. 本计划确认后，先检查本机是否具备执行条件（`wrangler.deploy.toml` 存在、Cloudflare 登录可用），不具备则把清理 SQL 留在工单评论交用户执行。
2. 对远端 D1 执行只读计数查询，保存执行前结果；结果应显示目标 `tr`/`best` 及两条目标 `rev` 存在（具体行数以实际查询为准）。
3. 执行上述三条 DELETE 的一次性清理命令。
4. 再次执行只读计数查询，确认目标 `tr`、`best`、两条目标 `rev` 均为 0；把执行前后查询输出和命令追加到 VZS-6 评论。
5. 按用户指示流转工单状态；不做提交（除非后续有需要提交的文档变更并经确认）。

## 详细验收标准

1. 远端 D1 中 `line_id='__probe__'` 的探针 `tr` 行和对应 `best` 行已删除，已知 `tr` rev 与时间窗口内的 `best` 侧 rev 已删除。
2. 执行前后计数查询结果都记录在 VZS-6 评论中，执行后目标 `tr`/`best`/目标 `rev` 计数均为 0，且没有残留对这两条 rev 的引用。
3. 仓库不新增或修改业务代码、README、独立运维文档、SQL 脚本、迁移或测试；`ticket.py check` 与 `milestone.py check` 通过。

## 风险与恢复方式

- 直接硬删除没有撤销记录，也没有备份步骤；按本单范围只删除 `__probe__` 这一条调试探针数据及其同批 `best`/`rev`，不触碰其他行。若实际查询发现目标行比预期多或时间窗口命中多条无关 `rev`，先停下向用户确认，不继续删。
- 这是针对这批调试数据的一次性做法，不作为后续数据清理的依据；后续遇到其他脏数据另开工单分析。
- 若执行中途失败，剩余 DELETE 可单独重跑完成幂等清理；若错误删除了其他数据，只能依据 Cloudflare D1 的时间点恢复或另行排查，不在本计划范围内预先处理。

## 待确认事项

1. 是否现在由我直接对远端 D1 执行这次一次性清理（需要本机可用 Cloudflare 登录与 `wrangler.deploy.toml`）？如果本机条件不具备，是否接受我把 SQL 留在工单评论由你执行并把结果回填？
