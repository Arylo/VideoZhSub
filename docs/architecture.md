# 项目总架构

> [← 返回 README](../README.md) · [总流程图](workflow.md) · [本地架构](../videosub/docs/architecture.md) · [云端架构](../videosub-cf/docs/architecture.md) · [目录结构与开发](../.agents/docs/dev.md)

项目由本地处理程序和可选的云端同步服务组成。视频解析、语音识别、清洗、翻译、打分和写字幕都在本机完成；
只有翻译记忆可以（不必须）通过 HTTPS 与服务端同步。没有同步配置时，整个项目是纯本地工具。

## 系统组成

```mermaid
flowchart TB
    USER["用户 / 终端"]

    subgraph LOCAL["本机机器"]
        ENTRY["入口<br/>zhsub.py · cli/*.py<br/>命令行与参数"]
        APP["videosub<br/>模型适配、流水线编排、记忆库<br/>识别 → 清洗 → 翻译择优 → 字幕"]
        STORE[("本地数据 ZHSUB_HOME<br/>cache/zhsub.db<br/>work 缓存 · 模型文件")]
        MEDIA["ffmpeg / ffprobe"]
        COMPUTE["CPU / GPU<br/>模型推理、打分"]

        USER --> ENTRY --> APP
        APP <--> STORE
        APP --> MEDIA
        APP --> COMPUTE
    end

    subgraph CF["Cloudflare（仅开启同步时）"]
        WORKER["videosub-cf<br/>Worker + Hono JSON API"]
        D1[("D1 · videosub<br/>line · tr · best · model · rev")]
        KV[("KV · token")]
        WORKER <--> D1
        WORKER -->|"校验 Bearer"| KV
    end

    APP -. "可选：HTTPS JSON<br/>ZHSUB_SYNC_URL + TOKEN" .-> WORKER
```

- **入口层**：根目录 `zhsub.py` 是 `cli/zhsub.py` 的转发壳；所有命令行脚本和参数都放在 `cli/`。
- **本地程序 `videosub/`**：`pipelines` 决定流程，`modelhub` 描述各模型及其参数，`services` 封装数据库、文件、
  媒体与推理运行时，`db` 和 `utils` 提供数据库基础设施与环境/纯逻辑工具。
- **本地数据**：一个 SQLite 文件存放翻译记忆、模型目录和本地同步账本；中间文件与模型文件都在同一个
  `ZHSUB_HOME` 下。它是日常运行的唯一持久本地状态。
- **云端 `videosub-cf/`**：Hono 运行在 Cloudflare Workers，D1 存共享记忆与编号账本，KV 只存鉴权 token。
  它只接受 stat / pull / push 请求，不解析视频、不调用模型、不生成字幕。
- **文档与验证**：`videosub/docs/` 写本地程序，`videosub-cf/docs/` 写云端服务，`docs/` 写跨项目的总览、工单与里程碑，`.agents/docs/` 写全局协作规则与说明（`rules/` 下每条约束一个文件）；
  对应测试分别在 `videosub/tests/` 和 `videosub-cf/test/`。

## 数据与职责边界

| 数据/职责 | 所在位置 | 说明 |
| --- | --- | --- |
| 视频、音频临时文件、`transcript.json` | 本机 `<ZHSUB_HOME>/work/` | 每个视频按内容/路径生成 work 目录；可复用 |
| 翻译记忆与模型目录 | 本机 `<ZHSUB_HOME>/cache/zhsub.db` | `line`、`tr`、`tr_sec`、`best`、`model`、`model_file`、`rev`、`migrations` |
| 模型权重与分词器 | 本机 `<ZHSUB_HOME>/models/` | 由适配器清单描述；`model_file` 记本机状态，不参与同步 |
| 共享翻译记忆 | D1 表 `line`、`tr`、`best`、`model`、`rev` | 只保存当前行和编号元数据，不保存历史快照 |
| 鉴权 | Worker 的 KV `token` 键 | 可使用多个以逗号/换行分隔的 token 轮换；不属于业务数据 |
| 模型运行状态、打分、缓存选择 | 本机进程内存与 work 缓存 | 同时最多驻留一个翻译模型；每视频默认独立进程 |

同步是单向依赖：本地程序可调用云端，云端不反向调用本地。冲突合并由服务端按分数、时间和内容规则裁决；
本地拉取与推送都复用同一编号协议。该协议与服务端数据访问细节见
[云端架构](../videosub-cf/docs/architecture.md)，客户端时机与账本语义见
[本地架构](../videosub/docs/architecture.md) 和 [远端同步](../videosub/docs/sync.md)。

## 仓库结构

```text
zhsub.py              兼容入口（转发到 cli/zhsub.py）
cli/                  所有命令行脚本与参数定义
videosub/             本地 Python 程序（代码 + tests/ + docs/ + migrations/）
videosub-cf/          云端同步服务（src/ + test/ + docs/ + migrations/）
docs/                 跨项目的总览、工单与里程碑
.agents/docs/         全局协作规则与说明（rules/ 下每条约束一个文件）
```

更细的本地模块关系见 [本地架构](../videosub/docs/architecture.md)，云端请求链路见
[云端架构](../videosub-cf/docs/architecture.md)，数据表和关系见
[本地数据库结构](../videosub/docs/database.md) 与 [云端数据库结构](../videosub-cf/docs/database.md)。
