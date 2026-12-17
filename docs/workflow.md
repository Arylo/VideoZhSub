# 总流程图

> [← 返回 README](../README.md) · [项目总架构](architecture.md) · [本地不同流程](../videosub/docs/flows.md) · [远端同步](../videosub/docs/sync.md)

从一次命令到字幕产物、以及可选的共享记忆同步，总流程如下。
一次性准备只需做一次；日常运行只走中间的视频处理和可选的同步收尾。

```mermaid
flowchart TD
    PREP["一次性准备<br/>依赖 · ffmpeg/ffprobe · 模型文件 · .env"] --> CMD
    CMD(["python zhsub.py 视频或目录"]) --> GATE["主进程启动<br/>迁移就绪 · 模型角色可用<br/>选择标准 / 快速方案 · 解析模型路径 · 刷新本机模型表"]

    GATE --> SYNCON{"ZHSUB_SYNC_URL 与 TOKEN 都配置？"}
    SYNCON -- 是 --> START["主进程启动同步一次<br/>按 model → line → best → 本轮模型 tr 拉取<br/>成功后先推所有待推 line"]
    SYNCON -- 否 --> QUEUE
    START -->|"同步失败：本轮不推送"| QUEUE
    START -->|"同步成功：可推送"| QUEUE["建立视频队列<br/>按 --skip-done / --recursive 等筛选"]

    subgraph ONE["每个视频固定单独的子进程（只有一个视频时也一样）"]
        direction TB
        PREP2["prepare<br/>ffprobe · 找原语言字幕 · work 锁 · 判断缓存"] --> CACHE{"能复用到哪一步？"}
        PREP2 -. "跳过或任一阶段失败" .-> NEXT["记录跳过或失败"]
        CACHE -- "完整 transcript.json" --> OUTPUT
        CACHE -- "带清洗标记的原字幕" --> SEGOK["复用分段<br/>跳过识别与清洗"]
        CACHE -- "旧缓存分段 / 现成原语言字幕" --> SEGREAD["读入分段，跳过 ASR<br/>需要时补清洗"]
        CACHE -- "没有可用字幕或分段" --> ASR["抽音频<br/>VAD / 语音识别 / 强制对齐 → 合并分段"]
        ASR --> CLEAN["清洗<br/>多模型按小句判断噪音并融合"]
        SEGREAD --> CLEAN
        SEGOK --> MEM["准备翻译<br/>写原文字幕 · 从本机记忆库查命中"]
        CLEAN --> MEM
        MEM --> TRANS["逐翻译模型处理缺的行<br/>CometKiwi 评分 · 只写本地 tr / tr_sec / line"]
        TRANS --> CHOOSE["复译与择优<br/>快速模式随机补位 · 最差行 polish<br/>逐句取最高分 · 只写本地 best；整理简繁/假名/标点"]
        CHOOSE --> OUTPUT["write_outputs<br/>断行 → 写 .zh.srt<br/>--both / --video-only 时烧字幕"]
        OUTPUT --> REPORT["每集报告；保留或清理 work"]
        REPORT --> NEXT["本视频子进程退出（成功或失败）"]
        NEXT --> PARENT
    end

    QUEUE -->|"还有视频：父进程启动它"| ONE
    ONE -->|"子进程退出后，父进程处理共享记忆库"| PARENT{"父进程持有记忆库？"}
    PARENT -- 是 --> PUSH["父进程推待推 line<br/>→ 各最终模型 tr → 修复冲突线索<br/>任一步失败则本轮停止后续推送"]
    PUSH --> MORE{"还有下一个视频？"}
    PARENT -- 否 --> MORE
    MORE -- 是 --> QUEUE
    MORE -- 否 --> TRR{"本轮同步已成功且有 tr 实际写入？"}
    TRR -- 是 --> FINALBEST["冲突修复后 stat(best)<br/>有 nextBest 才完整 pull 最新 best"]
    TRR -- 否 --> EXIT
    FINALBEST --> EXIT(["汇总成功 / 失败，返回退出码"])
```

## 图上的关键分支

| 判断 | 结果 |
| --- | --- |
| 没有配置同步 URL 或 token | 纯本地流程，不发起任何同步请求 |
| 启动同步失败 | 照常识别、清洗、翻译和写字幕；本轮后续不推送，本地 best 仍按分数规则可写 |
| 每个视频的模型落库 | 子进程只写本地 `line` / `tr` / `best`，不接远端传输；父进程在该子进程退出后统一先推 line、再按最终模型列表逐个推 tr，并修复冲突线索，单批不超过 1000 行 |
| 隔离子进程退出 | 无论退出码，父进程都尝试同步该视频留下的待推行；推送失败后其余子进程仍照常本地翻译和写 best |
| 本轮没有任何 tr 实际写入 | 收尾不额外查询或拉取 best |
| 某次 push 失败 | 本轮停止后续推送；待推行保持待推标记，翻译继续；下次启动再同步 |
| 已有原语言字幕 / 完整缓存 | 跳过对应的 ASR 或清洗、翻译计算 |
| 本地改了 best | 按分数规则立即写本地；启动或收尾拉到新的远端 best 修订时以远端为准，没有新修订或同步失败时保留本地值；客户端不推 best |

另一个入口 `python cli/sync.py` 不处理视频，直接执行同一套同步阶段：
启动拉取 → 推送待传 line / 选定模型 tr → 修复冲突 → 条件拉取最新 best。
选项和退出码见 [远端同步](../videosub/docs/sync.md#手动-cli)。

总流程只画主线：服务端的三条接口及其内部事务见 [云端架构](../videosub-cf/docs/architecture.md)，
本地主流程、缓存、翻译择优、快速模式和同步的细分支见 [本地不同流程](../videosub/docs/flows.md)。
