# 本地架构

> [← 返回 README](../../README.md) · [本地数据库结构](database.md) · [不同流程的流程图](flows.md) · [流水线详解](pipeline.md) · [目录结构与开发](../../.agents/docs/dev.md)

`videosub` 是本机 Python 程序：CLI 交给流程层编排，模型层描述各模型怎样工作，
服务层负责数据库、第三方程序和文件，基础层提供环境与纯逻辑工具。
它不依赖常驻服务；可选地把翻译记忆同步到 [远端服务](../../videosub-cf/README.md)。

## 模块与主要调用

```mermaid
flowchart TB
    USER["用户 / 终端"] --> CLI

    subgraph ENTRY["入口 cli/"]
        CLI["zhsub.py<br/>主入口（另有 sync / migrate / doctor / modelhub …）"]
    end

    subgraph ORCH["流程编排 videosub/pipelines/"]
        MAIN["main.py<br/>启动门禁、队列、主/子进程、总控与收尾"]
        PLAN["standard.py / fast.py<br/>选择翻译引擎与是否复译"]
        STEPS["steps.py<br/>单视频五阶段<br/>prepare → load_segments → clean → translate → write_outputs"]
        TRANS["translate.py<br/>记忆命中、逐模型翻译、落库与择优"]
        RANK["scoring.py<br/>CometKiwi 打分与复译目标"]
        SYNC["sync_remote.py<br/>启动同步、推送时机、冲突线索、最终 best"]
        REJECT["push_remote_reject.py<br/>拒收回执结算：清理、补分、重算 best"]
        REPORT["report.py<br/>每集报告"]
    end

    subgraph HUB["模型层 videosub/modelhub/"]
        CAT["catalog.py / params.py<br/>适配器清单、角色、参数、提示词"]
        ADP["adapters/<br/>VAD、ASR、对齐、清洗、翻译、评分的模型行为"]
        FPRINT["fingerprint.py<br/>缓存指纹"]
        RESOLVE["resolve.py / fetch.py / download.py<br/>路径、校验、获取模型"]
    end

    subgraph SVC["服务层 videosub/services/"]
        MEDIA["media.py<br/>ffmpeg / ffprobe"]
        ASR["asr.py"]
        LLM["llm.py<br/>GGUF 会话、清洗与翻译生成"]
        SUB["subtitles.py / files.py<br/>字幕读写、原子写文件"]
        MEM["memory.py<br/>翻译记忆、best、同步编号账本"]
        MDB["models_db.py<br/>模型目录与本机文件状态"]
        REMOTE["remote.py<br/>stat / pull / push、超时与重试"]
        DBF["db_file.py<br/>执行并核对迁移"]
    end

    subgraph BASE["基础层"]
        DB["db/<br/>sqlite.py · migrate.py"]
        UTIL["utils/<br/>env · util · text · audio · gguf"]
    end

    DISK[("本地数据<br/>zhsub.db · work 缓存 · 模型文件")]
    TOOLS["外部程序 / 运行时<br/>ffmpeg · ffprobe · 模型推理后端"]

    CLI --> MAIN
    CLI -. 独立命令 .-> MDB
    CLI -. 独立命令 .-> DBF
    CLI -. 独立命令 .-> SYNC
    MAIN --> DBF
    MAIN --> MEM
    MAIN --> MDB
    MAIN --> SYNC
    MAIN --> PLAN
    MAIN --> STEPS
    MAIN --> REPORT
    PLAN --> STEPS
    STEPS --> MEDIA
    STEPS --> SUB
    STEPS --> TRANS
    STEPS --> FPRINT
    STEPS --> ADP
    TRANS --> MEM
    TRANS --> RANK
    TRANS --> ADP
    RANK --> ADP
    SYNC --> MEM
    SYNC --> REMOTE
    CF["videosub-cf<br/>Cloudflare Workers + D1 + KV"]
    REMOTE -->|"HTTPS JSON<br/>可选"| CF
    CAT <-->|"扫适配器 / 读目录"| MDB
    CAT --> FPRINT
    CAT --> RESOLVE
    CAT --> ADP
    LLM --> CAT
    MDB --> DB
    MEM --> DB
    DBF --> DB
    MEM --> DISK
    MDB --> DISK
    MEDIA --> TOOLS
    ASR --> TOOLS
    LLM --> TOOLS
    UTIL -. "环境、日志、纯逻辑" .- ORCH
```

箭头表示主要依赖或调用，不逐个列出 import。`utils`、环境变量入口与日志被各层共用，图中只画一条示意线；
`modelhub` 与 `services` 在读取模型参数、生成模型表时也有少量互相配合。

## 分层职责

| 目录 | 负责 | 不应放这里 |
| --- | --- | --- |
| `cli/` | 参数解析、脚本入口；每个脚本由 `<名字>.py` 和 `<名字>.args.py` 组成 | 流程编排、数据库实现 |
| `pipelines/` | 先后顺序、选哪个引擎、失败降级、打分/复译/择优时机、同步时机 | 某个模型的 prompt / 推理实现 |
| `modelhub/` | 翻译、识别等模型自己的参数和行为；适配器清单、路径解析、缓存指纹 | 跨模型的流程顺序 |
| `services/` | 与具体模型无关的运行时：数据库读写、字幕/文件、第三方程序封装、HTTP 传输 | 模型提示词；跨阶段编排 |
| `db/` | SQLite 连接、`Store`、迁移执行与账本核对 | 业务表读写 |
| `utils/` | 纯逻辑与环境变量唯一入口（`env.py`）；文本、音频、日志等 | 写数据库、起进程、落盘（`env.py` 加载配置和 `gguf.py` 只读文件头除外） |

具体改动边界见各目录的 `AGENTS.md`（根与一级子项目的入口指向各自的 `.agents/docs/rules/AGENTS.md`）；代码目录的完整清单见 [目录结构与开发](../../.agents/docs/dev.md)。

## 一次运行的组成

1. `cli/zhsub.py` 解析参数，调用 `pipelines.main.run()`。主流程先做启动门禁：
   检查迁移（`db_file.prepare`）、确认六类角色都有可用模型，再选标准或快速方案。
2. 主进程准备翻译记忆并可选地做启动同步；随后逐视频处理。每个顶层视频（只有一个时也一样）
   都在单独的子进程中执行，不能关闭；子进程继承父进程最终选定的 engines / polish，只读写本地库
   （不接远端传输），`--fast` 不会在子进程重新随机选模型。父进程是唯一同步者：启动拉取后，
   每个子进程退出时由父进程推待推 line、各最终模型的 tr 并处理冲突线索，失败就停止后续推送。
   本地 best 仍可按分数规则写入；新拉取的远端 best 修订覆盖本地。
3. 每个视频走共同的五个阶段；差异只在 `standard.py` / `fast.py` 选出的翻译引擎和复译策略。
4. 输出中文字幕后打印每集报告；子进程退出码决定是否继续。翻译记忆保存在共享的 SQLite 文件里，
   本地运行数据与模型文件都在 `ZHSUB_HOME` 下；模型和缓存的具体位置见 [配置](config.md)。

`sync_remote` 只在 `ZHSUB_SYNC_URL` 与 `ZHSUB_SYNC_TOKEN` 同时非空时启用；网络、协议或取锁
失败都不阻塞翻译，也不会改变视频的成败或退出码；
它的阶段与分支见 [不同流程的流程图](flows.md#5-远端同步可选)。
推送回执中被拒收行的本地结算（按快照清理、补分和重算 best）由 `push_remote_reject.py` 的 `RejectRun`
统一负责，与传输及冲突处理分离。
