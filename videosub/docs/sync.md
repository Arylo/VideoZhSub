# 远端同步（可选）

> [← 返回 README](../../README.md) · [同步流程图](flows.md#5-远端同步可选) · [本地架构](architecture.md) · [配置（`.env` 与环境变量）](config.md) · [翻译记忆库与统计](memory.md)

把本地 SQLite 的翻译记忆同步到远端，多台机器共用一个库。远端是
`videosub-cf/`（Hono + Cloudflare Workers，D1 存数据、KV 只保存 token）。
**接口、字段和部署只有一份说明：[`videosub-cf/README.md`](../../videosub-cf/README.md)**；
本文只讲客户端的账本、时机与失败处理。

同步是可选行为：`ZHSUB_SYNC_URL` 与 `ZHSUB_SYNC_TOKEN` 都非空才启用；缺一个就整轮跳过，
不影响翻译或退出码；本地 best 按 [本地择优规则](#本地待推与写入规则) 计算。

## 同步什么

| 表 | 本地身份 | 方向 | 说明 |
| --- | --- | --- | --- |
| `line` | `id`（现有内容 md5） | 推 + 拉 | `src_text` / `src_lang` / `tgt_lang` 生成后不可改，同 id 不同内容视为数据损坏；`created_at` 只是元数据 |
| `tr` | `(line_id, model_id)` | 推 + 拉 | `engine` 只是普通字段；每个模型一条独立的流 `tr:<modelId>` |
| `best` | `line_id` | 只拉 | 服务端接受 tr 后自行重算；客户端不推 |
| `model` | `name` | 只拉 | 服务端初始目录；客户端不推 |
| `rev` | `(rev, source, origin)` | 本地账本 | 记编号、所属流、来源和本地写入时间；不存分页游标 |

`tr_sec`（单句耗时）和 `model_file`（本机文件状态）不同步。`line`、`tr`、`best`、`model`
四张业务表各有一个可空 `rev TEXT` 列；`rev` 表是编号账本。
服务端的协议细节、合并胜负、best 重算、分页与字段见云端的 README，不在这里重复。

## 运行时怎么走

普通流程和 `--fast` 快速模式一致。每个顶层视频固定交给一个独立子进程处理，包括只有一个
视频时；没有关闭隔离的选项。子进程使用父进程已选定的最终翻译引擎与复译方案，**只读写
本地库，不发起任何远端同步**（`transport_ok` 始终为 `False`；`--fast` 的随机抽取不会在
子进程重来）。`--child` 只是父子间的内部工人标记，不对外展示。每轮由主进程唯一负责启动、
推送与收尾同步，同步入口用旁边的 `*.sync.lock` 文件串行化：所有平台都用 FileLock 做
跨进程互斥，同进程的不同线程也会排队；同一线程的嵌套调用可重入。**配置了同步但拿不到锁**
同样算同步失败：主流程记日志、继续翻译并关闭本轮后续同步；手动 CLI 记日志并返回 1，
不抛 traceback。

```text
主进程启动
  ├─ 启动同步（全部成功后本轮才允许推送）
  │    model → line → best → 本轮实际用到的各模型 tr
  │    每步都是：stat 拿下一条 → 有且本地账本没有才从第一页拉完整条
  │
  ├─ 先推所有待推 line（一次）
  ├─ 每个视频（单视频也一样）：
  │    ├─ 父进程启动独立子进程；子进程只做本地流程并落库，不接远端传输
  │    └─ 子进程退出后，父进程推待推 line → 对每个最终模型推 tr → 处理冲突线索
  │         → stat/pull(best) → 清理被拒收的无效原文及关联行 → 清理无效译文及耗时 → 给无效评分译文补分
  │         → 统一重算对应本地 best（包含本轮此前补分的行）
  │         同步失败就停止后续推送；补分失败只记录日志，后续子进程照常翻译
  └─ 该视频收尾完成后再处理下一个视频；补分后的译文本轮不重推
```

- “本轮实际用到的模型”是最终选中的翻译引擎（含 polish）。父进程在每个子进程退出后都按
  这个列表尝试推待推的 tr，无论该子进程的退出码是什么。子进程只读写本地库，没有远端传输权限。
- 新 `line` 通常和它的 `tr` 一起由子进程写入。父进程在子进程退出后先 `push_lines`，再按
  最终模型列表逐个 `push_trs`，保证译文上云前原文已经先到。
- 启动推送后若没有待处理视频，父进程在返回前也执行同步收尾：处理冲突线索，并按启动时对 `line` 的拒收回执拉取 best、复核清理；不会为此启动视频子进程。
- 拒收行不在接收回执时改库：主流程父进程与手动同步入口各建一个 `pipelines/push_remote_reject.py` 的 `RejectRun`（子进程不建），`push_lines` / `push_trs` 收到 `rejected` 时登记提交快照与原因，并把键放入 Memory 的本轮延后集合；`finish` 在成功拉取 best 后调用 `RejectRun.settle()`，按快照清理、补分并统一重算一次本地 best。拒绝快照与累计补分行属于本次运行的 `RejectRun`，不写入 Memory。
- 即使本轮某个模型的 `line` / `tr` 全部命中记忆库、没有新译文，也要把它此前的积压先推完，
  不能因为跳过模型就漏掉待推行。
- `--no-memory` 时不打开记忆库，启动拉取、推送、冲突补拉和收尾同步全部跳过。
- 启动同步失败（网络/协议/400 等重试用尽）就照常翻译，但本轮后面**一律不推送**；
  不重复启动拉取，也不在后台补做。下一次主流程启动再按同一套流程来。
- 启动成功后，任意一次 push 重试用尽，记 `push_failed`，本轮停止后续所有 push；翻译继续，
  没得到确认的行 `rev` 继续是 `NULL`。
- 没有 `sync_state` 表，没有持久分页游标。一次运行中的位置只在内存里；进程退出后，
  下次从账本重新开始 `stat`。

## 本地待推与写入规则

- `line` / `tr` 的 `rev IS NULL` 即待推。本地新增行、以及**内容实际改变**的更新（line 不变；tr 的译文、分数、
  engine、时间戳变化等）都要置空 `rev`。没有实际变化的重复写不置空。
- **本地写入校验原文、语种、译文与评分**：原文和译文必须是字符串，且至少含一个 Unicode 文字或数字；文字包括汉字、日文假名及各语种字母，不限英文，纯数字也有效。只有空白、标点、符号或表情而不含文字或数字的字符串无效。`src_lang` / `tgt_lang` 只接受整个字符串为 2–3 个小写 ASCII 字母，或 FLORES 码 `xxx_Xxxx`（如 `jpn_Jpan`、`zho_Hans`）。`save_many`、`save_best` 在创建 `line` 前拒绝原文或语种无效的行；翻译管线在查记忆库、调用引擎和评分前跳过这些行，保留原文本且不产生候选。`save_many`、`save_best` 与直接 best / 评分回写还会拒绝无效译文或评分：评分只接受有限且位于 `0..100` 的数值（0 分有效）。无效输入均不新增、不覆盖 `line`、`tr` / `best`，也不更新对应耗时、时间戳或 `rev`；历史无效译文不进入自动补分或 `--fix-scores` 的评分队列。
- **本地 best 的选择与重算**：普通翻译把本轮胜出的候选交给 `save_best`；启动清理、拒收补分和 `--fix-scores` 则由 `pipelines/best.py` 重算。两条路径都只接受译文与评分均有效的候选，合法的当前 `best` 也保留为候选：只有本地候选分数更高才覆盖，平分保留当前。重算路径还会在当前 `best` 无效时换成最高有效候选，没有有效候选才删除它；普通翻译的 `save_best` 只在收到有效候选时替换无效的当前 `best`，不会主动删除。写入的 `best.rev` 是 `NULL`，不是待推项，也不进 `rev` 账本。
- **启动清理**：主流程父进程在启动同步调用之后（同步未启用或失败也执行）调用一次 best 管线：先删除历史无效译文的 `tr` 及对应 `tr_sec`，再用 SQL 把有效译文的无效 `tr.score` 重置为 `NULL`、`rev=NULL`、更新 `updated_at`，最后统一重算受影响的 best；已经是无分且不待推的记录不改时间。保留有效译文及其有效评分，不删除 `line`。子进程不重复清理；`--fix-scores` 也先执行这条管线。清理不会自动加载 CometKiwi 遍历全库补分。
- `model` 仍然只由拉取结果更新。拉到一个**新的远端 `best` 修订**时，译文有效的远端行直接覆盖本地，不比较分数；没有新的远端修订或同步不可用、失败时，保留本地 `best`。客户端不推 `best`，由服务端从收到的 `tr` 重算。
- 拒收清理与补分均在拉取 best 之后进行，先清理被拒收的 `line` 及其全部关联行，再清理无效译文、给无效评分补分；这些处理完成后才统一重算一次，补分异常不阻止清理后重算。对仍保留的行，自动重算以有效远端 best 为候选，再按本地补分结果择优；不会因为该模型的 tr 未同步到本机而降低 best。
- `tr.engine` 只随模型写入，不作为 `tr` 的身份；打分写回和待推选择都按 `model_id` 区分。

## 编号账本与 localRev

本地 `rev` 表：

```text
id          INTEGER PRIMARY KEY AUTOINCREMENT
rev         TEXT NOT NULL
source      TEXT NOT NULL             -- line / best / model / tr:<modelId>
origin      TEXT NOT NULL             -- push / pull
created_at  REAL NOT NULL
UNIQUE (rev, source, origin)
```

`source` 与服务端的流名同义；`origin` 只记这个编号在本机是怎么得到的。

- 正常 `pull` **完整成功**后，把行数据和一条 `origin='pull'` 账本记录放进同一个 SQLite 事务；
  中途任何一页失败，整条 rev 的行都不应用、不记账，下次从第一页重来。
- `push` 的成功回执不推进本地拉取位置。只有同一新 `rev` 中的所有 `written` 行都通过了
  “提交后本地没再改过”的字段守卫并逐条写回编号，才给这个编号记一条 `origin='push'`。
  `unchanged` 只把服务端原编号写回仍待推的本地行；`conflict` 不写回编号。
  `rejected` 表示该行被拒绝：记录原因，不写回编号、不记账、不作为传输故障；其他行和后续批次继续。
   `line` 的无效原文返回 `invalid_source`，有效的原文但语言码无效返回 `invalid_language`，两者同时无效时取 `invalid_source`；拒收后记录提交快照，本轮后续视频跳过该行的 `line` 和所有 `tr` 推送，不补分。`tr` 的无效译文返回 `invalid_translation`，即使同时缺分也按无效译文处理。本轮全部 push 与冲突处理完成、拉取 best 后，先按快照复核 `line`：须仍匹配 `id`、`src_text`、`src_lang`、`tgt_lang`、`created_at` 且 `rev IS NULL`，并且原文或语种仍无效，才在同一事务删除该 `line`、该行全部模型的 `tr`、`tr_sec` 与 `best`。快照已变、已确认或复核有效时保留该行及其记录；已删行不再处理其 `tr` 的拒收。随后按提交快照定点删除仍无效且待推的 `tr` 与对应 `tr_sec`，快照匹配 `line_id`、`model_id`、`text`、`updated_at` 并要求 `rev IS NULL`；已变更、已确认或译文有效时不删，清理不补分、不重译、不删 `line`。
   有效评分必须是有限数值且在 `0..100` 内；缺分、`null`、非数值、`NaN`/`Infinity` 等非有限数值和越界值统一为 `invalid_score`，逐行拒绝并保持待推。无效译文清理完毕后，只给这些有效译文按提交快照调用 CometKiwi 补分。客户端发 `tr` 前会把 JSON 容不下的非有限数值转为 `null`，服务器仍逐条回 `invalid_score`。
   成功后按仍匹配的译文快照写分；失败记日志，不影响其余行；0 分有效。这些处理完成后对仍保留的相关行和本轮此前补分行统一重算本地 best 一次，即使补分失败或快照已变，也按剩余有效候选择优。
   被拒收的 `line` / `tr` 本轮后续视频都跳过；复核后保留的行下次启动可再推，清理删除的记录不再推；补分成功或仍缺分的有效译文下次启动同步后再推。不扫描全库、不改已生成字幕。
   多视频后续拉取 best 后，仍按本轮已补分行的候选重算，保证最终本地 best 包含补分结果。
   自动重算同时保留已拉取的合法 best 为候选（该模型的 tr 不一定在本地）；仅本地分数更高时覆盖，平分保留当前 best。本地 `--fix-scores` 也会先清理无效译文及耗时、重置无效分、统一重算 best，再补分。
- 同一 `rev` 可以同时有 push 与 pull 两条记录（例如自己写入的编号后来又经正常拉取路径确认）。
- 每流的 `localRev = 本地 rev 表按 id 倒序，该 source 的第一条 origin='pull' rev`。
  `origin='push'` 不参与这个取值，ULID 字符串大小也不参与排序。
- `stat(localRev)` 返回的只是“下一条”。遍历时若这把 `nextRev` 已经在本地账本里（不论 push 还是 pull），
  就直接把它作为本次**内存遍历位置**继续 `stat`，不发 `pull`；这只是跳过自己已有/已确认的编号，
  不写新账本行。否则完整拉这一条，再继续下一跳。走到 `nextRev=null` 才算这轮该流完成。
- 因此一次新进程启动时，自己的 push rev 可能还要经一次 `stat` 跳过，但不会重新下载自己的数据；
  期间若别的客户端覆盖同一行，服务端会发新 ULID，不会命中本地旧账本，所以仍会拉到。

## 拉取应用与冲突

- 拉一整条 `rev` 的所有页先放内存；**全部页成功**后一个事务应用全部行、写 `rev` 账本（`origin='pull'`）。
- 拉取 `line` 时跳过原文或语种无效的行（优先于同 id 内容冲突检查）；拉取 `tr` / `best` 时跳过无效译文，以及引用既有无效原文/语种行的记录，不覆盖已有有效记录。同批有效行照常应用，整条修订账本仍推进，避免反复拉取历史坏行；历史无效数据不自动清理。
- `tr` 拉取时若本地是待推（`rev=NULL`）且分数严格更高，保留本地待推行，之后照常推送；
  否则按服务端这版的行覆盖本地并写回它的编号。分数优先级及同分规则由服务端定义。
  如果本地优先级更高却被服务端 push 拒绝（`conflict`），客户端记下这个冲突 rev，交给后续补拉。
- `line` 的 `src_text` / `src_lang` / `tgt_lang` 与同 id 的本地行不一致会拒绝覆盖，事务回滚；
  只有 `created_at` 不同不算冲突，按服务端当前值更新本地元数据。推送时同样只比较这三项，
  同 id 仅 `created_at` 不同的重复推送服务端保留原值并按 `unchanged` 返回原 rev。
- 在**本轮内**，`conflict` 结果只留下 `(流, 行 id, 服务端给出 rev)` 在程序内存里，不立刻再发一次 push，
  也不写账本、不推进 localRev。全部翻译结束后（CLI 同步则在推送后）按这把线索拉这条 rev 的当前行；
  目标行若已被更新 rev 覆盖，就顺着每页最后返回的 `nextRev` 往后找，直到拿到该行或走到流尾。
  找到就只应用这一行（该次补拉不写账本、不动 localRev）；没走到目标则该行保持 `NULL`，
  下次启动按正常路径再拉。进程退出会丢掉这些内存线索，下次重推冲突行会重新得到线索。
- 这个补拉是为了让本轮最终 best 之前尽量合并同一行的服务端胜出值；它不是一次新的同步；
  失败时停止后续推送，本轮不做最终 best，不改写拉取游标；已有的本地 best 保留。

## HTTP 传输与重试

- `videosub/services/remote.py` 只用标准库 `urllib`；每次请求没有收到任何响应满 **120 秒**才超时。
  只要服务端正常返回就处理完所需批次/全部分页，没有整个同步的总时限。
- 同一次 HTTP 调用最多尝试 3 次（首次 + 2 次重试）：5xx、超时、断网、坏 JSON 才重试；
  4xx（请求格式、未知 rev）是请求/鉴权错误，不重试。响应结构不合法直接算这次调用失败，
  不会把半条 rev 当成功。
- 重试耗尽即该阶段失败：启动同步失败则本轮不推；push 失败则本轮后续 push 都不再发；
  不无限循环重试，也不在后台继续。每次成功响应按页/批处理完，确保失败时不丢已经确认的编号。

## 手动 CLI

入口是仓库根的 `cli/sync.py`，与主流程使用同一套启动同步和推送逻辑，不分“只拉”“只推”：

```bat
python cli/sync.py                         :: 先拉后推；默认本机已有翻译模型 + 共享 line/best/model
python cli/sync.py --model qwen3           :: 只同步这些翻译模型（名称或 model id，可重复）
python cli/sync.py --all-models            :: 同步所有已启用的翻译模型
python cli/sync.py --db D:\path\zhsub.db   :: 指定记忆库
```

`--model` 与 `--all-models` 是二选一；都省略时用模型表里的本机可用翻译模型。
不支持 `--from` / `--to` 时间窗口筛选。没配同步 URL/token 时退出码 2；启动同步失败（含同步锁失败）返回 1；
有部分推送失败也返回 1，成功返回 0。CLI 也不做首次全量上传的专门入口：旧 line/tr 迁入后编号为空，
会按主流程同样的待推行规则分批推。

## 配置与部署

`.env`：

```dotenv
ZHSUB_SYNC_URL=https://videosub-cf.<account>.workers.dev
ZHSUB_SYNC_TOKEN=<与 Cloudflare KV 里 token 同一个值>
```

首次部署、建 D1/KV、写 token、执行迁移见
[`videosub-cf/README.md`](../../videosub-cf/README.md)。token 只在 KV 的 `token` 键，不进代码/日志/文档；
轮换改 KV 即可，不用重新部署。

### 云侧放行配置

Cloudflare 的 Bot Fight Mode 会按客户端签名拦截 `Python-urllib` 默认 UA，返回 `403 error code: 1010`。放行配置：

- 在承载 Worker 的 zone 上为 Worker 绑定自定义域名，并把 `.env` 的 `ZHSUB_SYNC_URL` 指向该域名（具体值见本机 `.env`）。
- 该 zone 的 WAF 自定义规则表达式 `(http.host eq "<自定义域名>" and starts_with(lower(http.user_agent), "zhsub/"))`，动作为放行（跳过该 zone 的其余安全检查）。`starts_with(lower(http.user_agent), "zhsub/")` 对应客户端 UA `zhsub/<版本>`（版本取 `videosub/__init__.py`）的 `zhsub/` 前缀，`lower()` 忽略大小写；`http.host` 把规则限定在该自定义域名，`<自定义域名>` 换成实际绑定的域名。
- `*.workers.dev` 子域由 Cloudflare 托管，无法配置 zone 级安全规则；只走 `workers.dev` 时不能按 UA 放行，只能改走自定义域名，或关闭该 zone 的 Bot Fight Mode。

## 代码与测试入口

- 传输层：`videosub/services/remote.py`（`stat` / `pull` / `push`，超时重试与响应校验）。
- 本地账本、整条 rev 应用、逐条 push 回执写回：`videosub/services/memory.py`。
- 流程：`videosub/pipelines/sync_remote.py`（`startup` / `push_lines` / `push_trs` /
  `repair_conflicts` / `finish`）。
- 拒收结算：`videosub/pipelines/push_remote_reject.py`（`RejectRun` 记录拒收快照、清理、补分，统一重算 best）。
- 接入点：`videosub/pipelines/main.py` 的父进程与 `cli/sync.py` 各建一个 `RejectRun` 传给
  `push_lines` / `push_trs` / `finish`。主流程父进程负责启动同步、每个子进程退出后的统一推送与收尾。
  子进程在入口调用 `attach` 关闭远端传输；`translate.py` 只写本地记忆库，不直接推送。
- 测试：`videosub/tests/test_sync.py`、`test_sync_lock.py`、`test_sync_isolation.py` 等，跑
  `python -m unittest videosub.tests.test_sync -v` 或完整的 `python -m unittest discover -s videosub/tests -v`。
