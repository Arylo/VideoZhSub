# 不同流程的流程图

> [← 返回 README](../../README.md) · [本地架构](architecture.md) · [本地数据库结构](database.md) · [流水线详解](pipeline.md) · [用法](usage.md) · [远端同步](sync.md)

这一页把本地程序里几条主要流程画成图。标准模式与快速模式共用同一套阶段，差别只在
`standard.py` / `fast.py` 选择哪些翻译引擎、是否安排复译；具体选项见 [用法](usage.md)。

## 1. 主流程：一次命令怎样处理视频

```mermaid
flowchart TD
    A(["python zhsub.py 文件或目录"]) --> B["main.run<br/>准备数据库 / 检查角色 / 选择方案<br/>解析模型路径、刷新本机模型表"]
    B --> S{"同步 URL 与 token 都配置？"}
    S -- 是 --> START["主进程执行一次启动同步<br/>成功后先推送待传 line"]
    S -- 否 --> C
    START --> C["收集目标视频队列<br/>已有成品且 --skip-done 时跳过"]
    C --> LOOP{"队列里还有视频？"}
    LOOP -- 否 --> END(["汇总成功 / 失败与退出码"])
    LOOP -- 是 --> CHILD["_run_child 子进程<br/>继承父进程最终选定的引擎与复译方案<br/>只读写本地库，不发起远端同步"]
    CHILD --> STAGE["steps.process<br/>prepare → load_segments → clean → translate → write_outputs"]
    STAGE --> NEXT["本视频报告成功 / 失败"]
    NEXT --> PSYNC{"父进程持有记忆库？"}
    PSYNC -- 是 --> PUSH["父进程按顺序推待推 line<br/>→ 各最终模型 tr → 处理冲突线索<br/>失败之后不再发推送请求；配额失败立即完整提示一次"]
    PUSH --> FINISH["finish：先按条件拉 best<br/>再按快照清理被拒的无效原文及关联行、清理无效译文<br/>给无效评分译文补分，最后统一重算本地 best；补分行下轮再推<br/>配额停手时不发远端请求，只按需幂等兜底提示"]
    FINISH --> LOOP
    PSYNC -- 否 --> LOOP
```

 - 主进程启动同步的顺序是 `model → line → best → 本轮实际用到的各模型 tr`；同步不可用或失败
   （包括取锁失败）时只关闭本轮推送，本地翻译照常继续。云端每日配额耗尽时客户端一次即停、
   不重试也不自动恢复，停手发生在同步锁内，本轮后续推送、补拉和收尾都不再发请求；首个失败立即
   完整提示一次，收尾只做幂等兜底。配额状态与恢复见 [远端同步](sync.md#配额耗尽)，云端契约只在
   [云端 README](../../videosub-cf/README.md)。
- 每个顶层视频（只有一个时也一样）固定单独起子进程，没有关闭隔离的开关；`--child` 只是内部
  工人标记。子进程沿用父进程最终选定的 engines / polish 与复译方案，只读写本地库
  （`transport_ok` 始终为 `False`），把显存和推理后端状态全部归还后再处理下一个。
- 子进程退出后（无论退出码），父进程按共享库中待推的行推 line、按最终模型列表推 tr 并处理
  冲突线索；任一步拿到同步锁后失败就停止后续推送，后续子进程仍照常本地翻译、也照常按本地规则写 best。
  同步锁本身不可用时只跳过当前这一步并记日志，不停手，后续同步步骤仍会尝试。
  配额失败同样停手且已有本地翻译不受影响，但额外置 `quota_exceeded`，同一进程里已在等同步锁的
  线程取得锁后也直接返回；第一批已成功写回编号且本轮未改动的行不算待推，其余待推行原地保留。
- 启动推送后若队列为空，父进程在返回前仍执行同步收尾：处理冲突线索，并按启动时对 `line` 的拒收回执拉取 best、复核清理。
  零目标早退不启动子进程或翻译；若启动同步已因配额停手，提示在失败时已立即输出，早退出口只做
  幂等兜底，主程序退出码仍按视频成功/失败数决定。
- 每个阶段返回“跳过 / 失败”时停止当前视频的后续阶段。`--print-models`、`--memory-report`、
  `--fix-scores`、`--clean-work` 等在进入队列前就提前返回。

## 2. 分段来源与缓存复用

```mermaid
flowchart TD
    P["prepare：探测视频、查找现成字幕、建立 work 并加锁"] --> FULL{"有 transcript.json<br/>且 fp 与 clean_fp 都一致？"}
    FULL -- 是 --> PAYLOAD["复用完整 payload<br/>跳过识别、清洗与翻译计算"] --> OUT["write_outputs"]
    FULL -- 否 --> MARK{"有带清洗标记的原字幕<br/>且 clean_fp 一致？"}
    MARK -- 是 --> M1["读该字幕、合并重复<br/>跳过识别与清洗"] --> TR
    MARK -- 否 --> OLD{"旧缓存仍有 segments 可复用？"}
    OLD -- 是 --> M2["复用旧 segments，不跑 ASR<br/>clean_fp 相同时跳过清洗"] --> TR
    OLD -- 否 --> FOUND{"找到现成的原语言字幕？"}
    FOUND -- 是 --> SUB["读字幕、合并重复<br/>跳过识别与对齐"] --> CLEAN
    FOUND -- 否 --> ASR["抽音频 → VAD / 语音识别 / 对齐<br/>再合并重复分段"] --> CLEAN["clean<br/>多模型按小句清洗融合、丢纯噪音"]
    CLEAN --> TR["translate<br/>写原文字幕 → 翻译 / 评分 / 择优 → 原子写 transcript.json"]
    TR --> OUT["write_outputs<br/>断行、写 .zh.srt、可选烧字幕、打印报告"]
```

`--no-memory` 只关闭翻译记忆库（含远端同步），不关闭分段缓存。源语言字幕、缓存指纹与重跑规则见
[重新生成与覆盖策略](usage.md#重新生成与覆盖策略)；缓存指纹的组成见 [本地架构](architecture.md)。
指纹由模型组合及顺序、适配器 prompt/options/status、目标语言、融合策略等输入计算。
相同输入生成相同指纹，用于判断清洗/翻译缓存是否可复用。

## 3. 多引擎翻译、评分与择优

```mermaid
flowchart TD
    A["translate_texts：过滤原文或语种无效的行<br/>有效行若该引擎有清洗融合变体则用其版本"] --> B["mem.lookup 只查有效的原文行<br/>按模型复用已有译文、分数、耗时"]
    B --> C["逐引擎处理<br/>只把该引擎缺的行交给模型；模型用完即释放"]
    C --> RETRY["每模型首次无效的目标行<br/>由该模型最多重译一次；retry_missing=False 时禁用"]
    RETRY --> D{"评分策略"}
    D -- "常驻：翻一批 → 评分 → 入库" --> E["save_many 只写本地 tr / tr_sec"]
    D -- "不常驻：全部翻完再统一评分入库" --> F["先收集结果<br/>最后统一评分并 save_many 到本地"]
    E --> I{"CometKiwi 已尝试且仍有缺分？"}
    F --> I
    I -- 是 --> J["批量补评分"]
    I -- 否 --> K
    J --> K{"配置了 polish 引擎且它还没在本轮翻译结果里？"}
    K -- 是 --> L["按当前最高分选最差 P 行 + 尚无合格译文的行<br/>让 polish 引擎只翻这些目标并写本地库"]
    K -- 否 --> M
    L --> M["逐句择优<br/>指定引擎的合格结果优先；否则取最高分，平分按引擎顺序"]
    M --> N["save_best<br/>按有效分数更新本地 best，平分保留当前"]
    N --> O["把 chosen_scores 写回分段并汇总 wins / 均分"]
```

- `score` 存 0~100；只有新产生的候选才送 CometKiwi，命中记忆库的旧译文直接复用已有分数。
  译文必须是字符串且至少含一个 Unicode 文字或数字；文字包括汉字、日文假名及各语种字母，不限英文，纯数字也有效。
  只有空白、标点、符号或表情而不含文字或数字的字符串无效；`你好！`、`こんにちは……` 这类文字与标点混合的译文有效。
  原文或语种无效的行在查记忆库、调用模型和评分前跳过，原样输出且不重译、不复译、不写库；原文/语种有效但译文无效的结果不送评分、不入库，每个模型最多重译一次。无合格候选则保留原文。
  评分不可用时仍照常输出，分数保持空；每个模型首次返回无效译文的目标行由该模型最多重译一次，
  `retry_missing=False` 时不重译，并非最后统一交给一个主 LLM 补漏。
  只有译文与评分齐全才写入本地 `tr` / `best`（0 分有效，分数须为有限数值且在 `0..100` 内）；
  缺分、非数值、非有限或越界时仍可输出字幕，但不新增、不覆盖旧记录，也不更新对应耗时。
  启动时先删除历史无效译文及对应耗时，再把有效译文的无效评分重置为缺分，最后统一重算 best；
  不会自动加载评分模型遍历全库，仅有效译文的缺分靠同步拒收补分或 `--fix-scores`。
- 翻译与择优只写本地记忆库；子进程不推送。子进程退出后由父进程统一同步，见下文。
- 普通模式下，每个模型翻完并评分后立刻落库（常驻策略逐批落库）；`--fast` 的最后一个随机引擎和
  `--polish` 都只处理“当前最差分位 + 尚无合格译文”的目标行。相关口径见
  [引擎、速度与评分](engines.md)。

## 4. 快速模式选引擎

```mermaid
flowchart TD
    A(["--fast"]) --> B{"显式指定了 --engines？"}
    B -- 是 --> C["沿用指定引擎，仅应用可能的 --polish"]
    B -- 否 --> D["从模型表取本机可用的翻译引擎"]
    D --> E{"有 is_fast=1 的固定主力？"}
    E -- 有 --> F["固定主力全量<br/>+ 从其余可用引擎等权随机抽 1 个全量"]
    E -- 无 --> G["从全部可用引擎等权随机抽 3 个全量"]
    F --> H{"还有未被选中的可用引擎？"}
    G --> H
    H -- 是 --> I["再随机抽 1 个作为 polish<br/>只复译最差 P10 行 + 尚无合格译文的行"]
    H -- 否 --> J["本轮不额外复译"]
    I --> K["与标准模式共用同一套五阶段 steps"]
    J --> K
    C --> K
```

固定主力由 `python -m videosub.modelhub db fast --set <引擎...>` 写入模型表；没有固定主力时随机抽 3 路。
`--fast` 的随机结果只在本次运行有效，不会写回模型文件或记忆库。用法与日志见
[快速模式](usage.md#快速模式--fast)。

## 5. 远端同步（可选）

### 5.1 启动拉取：每流 `stat → 完整 pull`

```mermaid
flowchart TD
    A([主进程启动或 cli/sync.py]) --> EN{"ZHSUB_SYNC_URL 与 TOKEN 都非空？"}
    EN -- 否 --> SKIP([跳过同步])
    EN -- 是 --> START["startup：拿同步锁并重置本轮状态<br/>按 model → line → best → 本轮实际模型 tr 逐流处理"]
    START --> FLOW["本地游标 = 该流账本最新 origin=pull 的 rev；首跳用 stat 取下一条<br/>配额错误不重试不等待，在锁内停手"]
    FLOW --> Q{"还有下一跳 nextRev？"}
    Q -- 否 --> DONE["该流走完；还有流就继续"]
    Q -- 是 --> KNOWN{"本地账本已有这个 rev？"}
    KNOWN -- 是 --> SKIPREV["不 pull，只推进本次内存游标<br/>再 stat 取下一条"] --> Q
    KNOWN -- 否 --> PULL["同一个 rev 分页 pull，所有页先收集在内存"]
    PULL --> OK{"全部分页成功？"}
    OK -- 否 --> FAIL["丢弃整条 rev，不应用半条<br/>启动同步失败：本轮不推送<br/>配额失败在释放同步锁前置停手状态，并立即完整提示一次"]
    OK -- 是 --> APPLY["一个 SQLite 事务<br/>应用整条 rev 的行 + 记 origin=pull 账本"] --> Q
    DONE --> ALL{"所有启动流都成功？"}
    ALL -- 是 --> READY([transport_ok：本轮可推送])
    ALL -- 否 --> FAIL
    FAIL --> DEGRADE([主流程翻译继续、CLI 不启动翻译；本轮不推送不补拉<br/>配额停手后不自动恢复；本地 best 仍按规则可写])
```

启动拉取包含最终选中的翻译引擎（含 polish）。取锁或任一拉取步骤失败都进入失败分支，
关闭本轮推送，但主流程继续翻译；本地 best 仍按有效分数择优写入。账本里已经有某个 rev
（不管来源是 push 还是 pull）时只跳过它，不写新账本；只有整条 pull 全部成功才记录 `origin=pull`
并移动该流的本地游标。best 流拉到的新远端修订直接覆盖本地，不比较分数；没有新修订时保留
本地 best。主流程的父进程在启动同步调用之后（同步未启用或失败也执行）调用 best 管线一次：
先删除无效译文及耗时，再重置无效评分，最后统一重算相关 best；子进程不重复清理。单次网络请求 120 秒超时、首次加最多两次重试，4xx 不重试。
配额耗尽单独识别、恰好尝试一次且零等待；`startup` 的读/写失败都在持有同步锁时置位停手状态，
释放后等待同一把锁的线程会复查并早退。首个配额失败在 `_log_stop` 立即输出完整提示一次，
`quota_notice_once` 只做幂等兜底；只有下一次 `startup` 的 `_reset` 或新进程才清状态，运行跨过
每日重置点也不会自动续传。客户端流程见 [远端同步](sync.md#配额耗尽)，协议细节只在
[云端 README](../../videosub-cf/README.md) 维护。

### 5.2 子进程退出后的推送、冲突与收尾

```mermaid
flowchart TD
    A([启动同步成功]) --> B["翻译前先推送所有待推 line<br/>按主键分批，每批 ≤ 1000 行"]
    B --> BC{"全部成功？"}
    BC -- 否 --> STOP["停手：push_failed / quota_exceeded<br/>本轮不再推送、补拉、finish 远端请求<br/>配额失败立即完整提示一次；后续视频仍逐个起子进程本地翻译<br/>待推行 rev 保持 NULL、本地 best 照常写"]
    BC -- 是 --> WAIT["父进程为当前视频启动子进程<br/>子进程只做本地流程并落库，不接远端传输"]
    WAIT --> EXIT["子进程退出（成功或失败）"]
    EXIT --> PUSH["父进程 push_lines →<br/>按最终模型列表（含 polish）逐个 push_trs →<br/>repair_conflicts"]
    PUSH --> RES{"全部成功？"}
    RES -- 否 --> STOP
    RES -- 是 --> WB["按 results 逐行写回<br/>written / unchanged 写编号；conflict 只记内存线索<br/>rejected 记原因并保留待推；line 记录快照留待复核，其余行继续"]
    WB --> NEW{"有 tr 实际写入、任一类拒收行<br/>或本轮此前补分行？"}
    NEW -- 否 --> MORE{"还有下一个视频？"}
    NEW -- 是 --> BEST["收尾 stat(best)<br/>有 nextRev 才完整 pull 最新 best"]
    BEST --> OK{"成功？"}
    OK -- 是 --> PURGE["先按快照复核被拒的 line：仍无效、未变且 rev=NULL 才删<br/>同一事务删除该行、全部 tr / tr_sec / best；不补分"]
    PURGE --> TR["再按提交快照清理 invalid_translation<br/>只删除仍无效且 rev=NULL 的 tr 及 tr_sec<br/>不补分、不重译、不删 line"]
    TR --> SCORE["随后只给 invalid_score 行按快照定点补分<br/>失败只记日志；本轮不重推"]
    SCORE --> CHOOSE["最后统一重算 best 一次<br/>包含仍保留的拒收行及本轮此前所有补分行<br/>保留有效远端 best 为候选"]
    CHOOSE --> MORE
    MORE -- 是 --> WAIT
    MORE -- 否 --> FIN([本轮同步完成])
    OK -- 否 --> STOP
```

`written` 由服务端分配批次 rev，`unchanged` 返回原编号，`conflict` 返回服务端胜出编号且要另行拉当前行。
`rejected` 只拒绝该行：不写编号，记录原因并保持待推，不视为传输失败，也不阻止其他行或后续批次。
`line` 的无效原文返回 `invalid_source`、无效语种码返回 `invalid_language`（原文优先）；拒收后记录提交快照，本轮后续视频跳过该行的 `line` 和所有 `tr` 推送，不补分。`tr` 的 `invalid_translation` 表示译文无效，即使同时缺分也按此原因拒收。
本轮全部推送与冲突处理后，先按条件拉远端 best，再按快照复核 `line`：须仍匹配 `id`、`src_text`、`src_lang`、`tgt_lang`、`created_at` 且 `rev IS NULL`，并且原文或语种仍无效，才在同一事务删除该 `line`、该行全部模型的 `tr`、`tr_sec` 与 `best`。快照已变、已确认或复核有效时保留该行及其记录，并清除对应冲突线索；已删行不再处理其 `tr` 的拒收。
随后按提交快照（`line_id`、`model_id`、`text`、`updated_at`）清理仍无效且 `rev IS NULL` 的 `tr` 及对应 `tr_sec`；记录已变更、已确认或译文有效时不删。清理不补分、不重译、不删 `line`。
随后仅给 `invalid_score` 行（缺分、非数值、非有限或越界）按快照定点补分，最后对仍保留的相关行和本轮所有补分行统一重算 best 一次。
被拒收的 `line` / `tr` 本轮后续视频均不重推；复核后保留的行下次启动可再推，补分结果也留待下次启动同步推送。评分失败只记日志，不阻止清理后 best 重算，也不影响同步状态或字幕输出。
拒收结算统一由 `pipelines/push_remote_reject.py` 的 `RejectRun` 承载：主流程父进程每次运行创建一个（手动同步同样创建），并传给同一轮的 `push_lines` / `push_trs` / `finish`；子进程不创建。`push` 收到 `rejected` 只登记提交快照与延后键，`finish` 在成功拉取 best 后调用 `settle()` 依次完成上述清理、补分和一次 best 重算。
`push` 永远不推进本地拉取游标。每个子进程退出后（无论退出码），父进程都按同一顺序同步：
先推待推 line，再按最终模型列表逐个推 tr，最后 `repair_conflicts`。子进程的 `transport_ok=False`，
只读写本地库。一旦 `push_failed`（含配额停手），后续同步入口直接早退、不再发请求，本轮也不做最终 best 拉取；
后续子进程仍照常翻译并写本地 best。`repair_conflicts` 沿冲突 rev 的 nextRev 只补拉目标行、
不写账本、不动 localRev；拿到锁后失败同样停止后续推送。配额停手与普通失败的置位都只发生在 `_sync_guard`
持有同步锁的正文内，同步锁本身不可用不置位；`_mark_stopped` 不打印；入口外层不再重设标志，只记日志并返回失败。`_log_stop`
首次识别时立即输出完整配额提示并置 `quota_notice_shown`，主流程正常收尾、零目标早退与 CLI 两个
出口都只由同一把提示锁保护的 `quota_notice_once` 幂等兜底，配额汇总与续传说明见
[远端同步](sync.md#配额耗尽)；协议只在 [云端 README](../../videosub-cf/README.md)。
`cli/sync.py` 走这一套顺序：启动拉取 →
`push_lines` → 对选定模型逐个 `push_trs` → `repair_conflicts` → `finish`；选项与退出码见
[远端同步](sync.md#手动-cli)。

**best 的写入规则**：本地正常写入只接受有效译文及有限且位于 `0..100` 的分数，0 分有效；无效译文或非法分数不写 `tr` / `best`，也不更新对应耗时。
普通翻译把本轮胜出候选交给 `save_best`；启动清理、拒收补分和 `--fix-scores` 则统一由
`pipelines/best.py` 重算。两条路径都只接受译文与评分均有效的候选，合法的当前 best 也参与比较，
只有本地候选更高才覆盖，平分保留当前。重算路径还会在当前 best 无效时换成最高有效候选，
没有有效候选才删除它；普通翻译的 `save_best` 只在收到有效候选时替换无效的当前 best，不会主动删除。写出的 `best.rev=NULL`，
不进入待推队列。启动或收尾同步拉到新的远端 best 修订时直接覆盖本地，不比较分数；没有新远端修订或同步失败时保留本地 best。
客户端不推 best，服务端仍从已推的 tr 重算。
拉取 `line` 时跳过原文或语种无效的行；拉取 `tr` / `best` 时跳过无效译文及引用既有无效原文/语种行的记录，不覆盖已有有效记录；同批有效行仍应用，修订账本仍推进，历史无效数据不自动清理。

## 6. 启动门禁与模型表

```mermaid
flowchart TD
    S([主流程启动]) --> ENV["加载 .env 与默认值<br/>唯一入口 utils/env.py"]
    ENV --> DB["db_file.prepare<br/>执行待跑迁移并核对账本"]
    DB --> ROLES["modelhub.require_roles<br/>检查本轮需要的模型角色"]
    ROLES --> TABLE["models_db.sync<br/>扫适配器清单并刷新 model / model_file"]
    TABLE --> PLAN["选择 standard / fast<br/>应用 --engines、--polish"]
    PLAN --> APPLY["modelhub.apply<br/>解析出模型路径与运行参数"]
    APPLY --> RUN["进入主流程 / 翻译记忆同步"]
```

`models_db.sync` 在选引擎前根据本地适配器目录和磁盘刷新本机模型表，**不动人工的 `is_fast`**；
`plan` 的自动候选只包含实际存在、解析成功的模型。
处理选项或命令行错误、模型角色缺失、迁移不可用时，主流程在进入队列前退出。
模型目录、缺模型时的降级和下载见 [模型清单与下载](models.md)。
