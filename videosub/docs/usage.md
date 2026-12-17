# 用法（命令行）

> [← 返回 README](../../README.md) · [主流程与分支流程图](flows.md) · [配置（.env 与环境变量）](config.md) · [引擎、速度与评分](engines.md)

所有可执行脚本都在 `cli/`，参数定义在同目录的 `<名字>.args.py`。
根目录的 `zhsub.py` 只是转发壳（`python zhsub.py …` 与 `python cli/zhsub.py …` 等价）。

## 主入口：`cli/zhsub.py`

```bat
python cli/zhsub.py "D:\a.mp4"                 :: 只出 .zh.srt（默认）
python cli/zhsub.py "D:\a.mp4" --both          :: 字幕 + 烧好的成片
python cli/zhsub.py "D:\a.mp4" --video-only    :: 只要成片（字幕文件也会写一份）
python cli/zhsub.py "D:\a.mp4" --srt-only      :: 只要字幕
python cli/zhsub.py "D:\a.mp4" --no-translate  :: 不翻译（原语言直接做字幕）
python cli/zhsub.py "D:\视频目录" --recursive   :: 整个目录，多个文件夹排队
python cli/zhsub.py "D:\A" "D:\B"              :: 多个目录排队（每个视频固定独立子进程）
python cli/zhsub.py "D:\a.mp4" --no-memory     :: 不用翻译记忆库、也不同步（每行重新翻）
```

| 参数 | 作用 |
|---|---|
| `--both` / `--video-only` / `--srt-only` | 输出成片 / 只要成片 / 只要字幕（默认只出字幕） |
| `--no-translate` | 不做翻译，只出原语言字幕 |
| `--recursive` | 文件夹向下递归扫描 |
| `--skip-done` | 已有 `.zh.srt` 就跳过（默认总是重算并覆盖） |
| `--no-memory` | 不用翻译记忆库，也不同步（不打开记忆库） |
| `--fast` | 快速模式（见下） |
| `--engines a,b,c` | 本次只用这几个引擎（默认自动候选 = 模型表里 `status=ok` 且路径非空的翻译引擎） |
| `--polish <引擎>` / `--polish-pct N` | 再用一个引擎复译分数最低的 P<N> 行（默认 10%） |
| `--print-models` | 打印每个模型解析到哪个文件后退出 |
| `--memory-report` | 打印翻译记忆库统计后退出 |
| `--fix-scores` | 先清理无效评分并重算本地 best，再给缺分译文补 CometKiwi 分后退出 |
| `--clean-work` | 只清理能独占的闲置 work 目录：删除残留 audio.wav、回收僵死锁；活动目录跳过 |

无论输入一个还是多个视频，每个视频都固定在自己的子进程中执行；模型、显存与推理后端状态在
视频之间归还，不能合并为一个进程。子进程只读写本地库，远端同步由主进程负责（见
[远端同步](sync.md)）。

主流程启动时会用 best 管线清理本地无效评分（置为待补分）并重算 best，不改译文；即使同步未启用或失败也会执行。
清理不自动加载评分模型；补分仍靠同步拒收后的定点处理或 `--fix-scores`。

## 快速模式：`--fast`

引擎全部来自**模型表**（`<ZHSUB_HOME>/cache/zhsub.db` 的 `model` / `model_file`），没有配置文件里的池子，也没有权重。
下表中「可用」均要求 `model_file.status=ok` 且路径非空；`pending` / `error` 即便有文件也不参与：

| 位置 | 引擎 | 工作量 |
|---|---|---|
| 固定主力 | 模型表里 `is_fast=1`、`role` 含 `translate` 且本机可用的那些 | 全量 |
| 随机 ① | 从「本机可用、且不在主力里」的翻译引擎中**等权抽 1 个** | 全量 |
| 随机 ② | 同上池子（去掉已用过的）**等权抽 1 个** | **复译「质量最差那 10% 的行 + 还没合格译文的行」** |

表里一个 `is_fast` 都没标（默认）时：**等权抽 2 个 + 再抽 1 个 → 3 路**，日志会提示去标。
抽中的模型打在日志里：`快速模式: Hy-MT3 1.8B + GalTransl v4 4B + Qwen3-Swallow 8B（随机抽到 …）`。

固定主力（唯一需要手动维护的东西）：

```bat
python -m videosub.modelhub db fast                          :: 看现在固定哪几个
python -m videosub.modelhub db fast --set hy_mt galtransl    :: 重设（其余清零）
```

不想用快速模式也可以单独指定补刀：

```bat
python cli/zhsub.py "D:\a.mp4" --polish cat_translate --polish-pct 5
:: 目标 = 质量最差那 5% 的行 + 尚未翻出的行
```

## 其它脚本

```bat
:: 本机体检：数据目录 / 迁移 / 六类模型 / ffmpeg 一次看完（缺东西退出码 1）
:: 数据库只读；目录权限检查会创建缺失的数据目录，并写入自动清理的临时文件
python cli/doctor.py
python cli/doctor.py --db D:\VideoZhSub\cache\zhsub.db

:: 远端同步（手动触发；需要 .env 里 ZHSUB_SYNC_URL + ZHSUB_SYNC_TOKEN）
::   固定先拉再推；不带 --model 时用本机已有的翻译模型
python cli/sync.py                  :: 同步共享 line/best/model + 默认翻译模型
python cli/sync.py --model qwen3     :: 只同步这些翻译模型（可重复）
python cli/sync.py --all-models      :: 同步所有已启用的翻译模型

:: 迁移：跑掉还没跑的 / 只读看状态（主流程启动时也会自动跑一遍，并检查六类模型是否齐备）
python cli/migrate.py
python cli/migrate.py --status
python cli/migrate.py --check

:: 引擎体检：仅 GGUF 翻译模型，加载 + 翻 3 句 + 测速；结果更新 model_file
python cli/check_engines.py
python cli/check_engines.py --engines hy_mt,galtransl

:: 下载 / 转换模型（等价于 videosub.modelhub fetch；默认跳过已有，--force 重新下载覆盖）
python cli/fetch_models.py hy_mt
python cli/fetch_models.py --all --dry-run
python cli/fetch_models.py --role vad --dry-run

:: 按 SPEC 重新生成 .env.example；--check 只比对不写
python cli/gen_env_example.py
python cli/gen_env_example.py --check
```

`--role` 按已启用的角色模型选择，不要求本机已有文件（角色没有启用模型会报错返回 2）。
下载默认跳过已有模型，`--force` 才重新下载并覆盖；`--force --dry-run` 只打印计划。

新模型下载后先 `python -m videosub.modelhub db sync`，有文件也只记 `pending`；
`check_engines.py` 可重测 `pending` / `error` / `ok` / `missing`，通过记 `ok`，
缺文件记 `missing`、其它失败记 `error`，立即报错退出 `1`。`disabled` 须先恢复 `pending`，不能直接 `ok`。
当前跳过 NLLB，且不体检 ASR / 对齐 / VAD / 评分等其它角色；不存在「一次命令验好六角色」的保证，
NLLB 的新 `pending` 会被排除于自动翻译候选。非翻译角色仍按 catalog 与文件解析检查，尚非统一 DB 状态门禁；
也没有本机停用/解除 CLI。详见 [引擎体检](engines.md#引擎体检)。

模型管理的完整命令（`list` / `verify` / `resolve` / `fetch` / `db`）见
[模型清单与下载](models.md)。

## 生成哪些文件

| 文件 | 说明 | 默认 |
|---|---|---|
| `原名.<语种>.srt` | 原文字幕：`原名.ja.srt`、`原名.en.srt`…；语种识别不出来时叫 `原名.orig.srt` | ✅ |
| `原名.zh.srt` | 中文字幕（带时间轴） | ✅ |
| `原名.mp4` | 烧好中文字幕的成片（源文件已是 `.mp4` 时叫 `原名_中文字幕.mp4`） | 加 `--both` |

- 源语言本来就是中文时不另存原文 srt（`原名.zh.srt` 就是原文）。
- 目录里已经有 `原名.ja.srt` 这类原文字幕时，直接读它、跳过识别（这时用不到 ASR 模型）。
- 不想保留原文 srt：改 `videosub/services/subtitles.py` 里 `keep_source_srt` 的默认值（没有配置项）。
- 源文件不是 `.mp4` 时，成片统一叫 `原名.mp4`；同目录已有同名文件会被覆盖。

## 重新生成与覆盖策略

默认**不跳过已生成的字幕**，重新算一遍并覆盖：

| 情况 | 行为 |
|---|---|
| 旧 `.zh.srt` 与新结果完全相同 | 不写盘，日志 `（内容与旧文件一致，未改动）` |
| 新旧不同 | 直接覆盖，日志 `（已用新结果覆盖旧字幕）` |
| 只改了引擎/模型 | 复用 `transcript.json` 的识别+清洗结果，只重跑翻译（不重跑 ASR） |
| 改了清洗模型/融合策略 | 连清洗也重跑，ASR 仍复用 |
| 想回到「有就跳过」 | `--skip-done` |
| 成片（`--both`） | 成片已存在就不重烧 |

### 并发锁

同一个视频的处理与 `--clean-work` 共用操作系统独占锁；work 子目录内的 `.run.lock` 记录 PID，
旁边的 `.<目录名>.run.guard` 是锁载体（不属于缓存，程序不会手动清理；释放后是否保留由 FileLock 的平台后端管理）：

- 锁里写着进程 PID；**PID 已退出就自动回收**（崩掉/强杀都不会卡住下一次运行）
- 正常结束/异常退出由 `atexit` 释放；强杀后操作系统锁也会释放，残留 PID 标记在确认进程退出后回收
- 空内容或无有效 PID 的标记超过 5 分钟可回收；活 PID 不论运行多久都不因锁龄被回收
- 真被另一个活进程占着时才打印 `[跳过] 另一个进程，PID 1234 正在处理这个视频（…）`
- 清理僵死锁：`python cli/zhsub.py --clean-work`；只有取得独占锁才删除残留 audio.wav，缓存不动
- 取锁或读取/写入标记失败时跳过该目录，不冒险继续处理或清理
- 升级时先停掉旧版处理进程；PID 标记可识别已经运行的旧进程，但旧版不使用同一操作系统锁，不能保证与新版同时启动时互斥
