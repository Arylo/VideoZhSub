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
- 真被另一个活进程占着时输出警告：`18:35:51 [警告] 跳过：另一个进程，PID 1234 正在处理这个视频（…）`
- 清理僵死锁：`python cli/zhsub.py --clean-work`；只有取得独占锁才删除残留 audio.wav，缓存不动
- 取锁或读取/写入标记失败时跳过该目录，不冒险继续处理或清理
- 升级时先停掉旧版处理进程；PID 标记可识别已经运行的旧进程，但旧版不使用同一操作系统锁，不能保证与新版同时启动时互斥

## 命令行日志

本程序自己的命令行输出统一为每条一行：

```
HH:MM:SS [标签] 消息
```

- 时间取该行写出时的本地时间，24 小时制、时/分/秒补零；不输出日期与毫秒，每条记录只取一次。
- 普通信息写 stdout，标签是阶段；警告与错误写 stderr，标签是级别（不带阶段）。

三级样例：

```
18:35:51 [翻译] 翻译 30.0% (12/40 句)
18:35:51 [警告] Hy-MT 显存不够，改用 CPU
18:35:51 [错误] 不认识的引擎: bogus
```

### 流向与边界

- `info` → stdout；`warn` / `error` → stderr。每次写出时取当前的 `sys.stdout` / `sys.stderr`，重定向仍然生效。
- 每条记录写完立即 flush；多线程写单行由模块级锁串行化，不会交错。
- 多行消息（如配额提示、traceback）逐行拆成多条同级别记录：每行都有时间和标签，去掉行尾空白，跳过空行，行内原文缩进保留。
- 控制台编码不支持的字符按流编码替换，单个符号不会让命令异常退出。
- 未捕获异常输出 `[错误] <异常类型>: <消息>`，随后 traceback 逐行带 `[错误]` 标签，退出码 1；传播到入口的 `KeyboardInterrupt` 输出 `[警告] 已中断`，退出码 130。

### 阶段词表

固定 19 个阶段：`启动`、`视频`、`识别`、`清洗`、`翻译`、`打分`、`择优`、`字幕`、`烧字幕`、`报告`、`模型`、`下载`、`数据库`、`迁移`、`记忆`、`同步`、`体检`、`环境`、`清理`。
`get_logger(stage)` 只接受词表内的阶段；扩展词表时同步更新本节。

### 级别语义

- **信息**（`[<阶段>]`，stdout）：正常流程、进度与结果、报表里的通过行。
  例：`18:35:51 [字幕] 字幕: out.zh.srt（已用新结果覆盖旧字幕）`、`18:35:51 [报告] 完成: 成功 2 个 / 失败 0 个, 总用时 3:12`。
- **警告**（`[警告]`，stderr）：可继续的降级、跳过、回退或失败兜底。
  例：`18:35:51 [警告] 跳过：不是视频文件 a.txt`、`18:35:51 [警告] 本机模型表同步失败，继续使用已有记录：…`。
- **错误**（`[错误]`，stderr）：让当前命令或当前视频失败的事项，以及最终失败结论。
  例：`18:35:51 [错误] 数据库启动检查失败：…`、`18:35:51 [错误] 所有翻译引擎都不可用`。
- 以非 0 退出的前置条件失败仍是错误，即使文案含「跳过」，如未配置 `ZHSUB_SYNC_URL` / `ZHSUB_SYNC_TOKEN` 时的 `跳过同步`。

### 报表与 `--json` 例外

- 报表逐行是日志：`doctor`、`migrate --status` / `--check`、`check_engines`、`zhsub --print-models`、`zhsub --memory-report`、`modelhub` 的 `list` / `verify` / `db` / `resolve` / `fetch`。
  `doctor` / `verify` 列出的问题项为警告，使退出码非 0 的总结为错误；`check_engines` 每个模型的失败行是错误，跳过不支持的模型等可继续项为警告，全通过总结是信息。退出码不变。
- `python -m videosub.modelhub list --json` 的 stdout 只有可被 `json.loads` 解析的 JSON，不带日志前缀；未知模型提示写 stderr 的 `[警告]` 行。
- `--help`、参数用法错误、`modelhub` 无子命令时的帮助文本保持 argparse 原样，不属于日志行。
- 第三方原生库与 ffmpeg 的原始输出不改格式；烧字幕编码器失败回退时会用 `sys.stdout.write` 原样回显捕获到的 ffmpeg 尾段以便排错，它不带时间戳/标签，也不代表本程序日志。程序自身的失败仍由 `[错误]` 行说明。

### 同步配额提示

配额耗尽时，完整提示的每一行各是一条 `[警告]` 记录写 stderr（三行各取当前时间、同进程最多输出一次），
例如：

```
18:36:02 [警告] D1 每日免费配额已用尽（写入配额）。
18:36:02 [警告] 本轮同步已停止；已有本地翻译不受影响，未同步的数据保留在本机，已成功写回、且本轮未再被本地改动的行不重传；之后本地新版本会按既有规则再次同步。
18:36:02 [警告] 免费配额在 UTC 00:00（北京时间 08:00）重置。重置后请运行 python cli/sync.py 续传；……程序不会自动等待或重试。
```

配额或同步锁让本轮停手时，管线内部记录 `[警告]`（如 `推送 line：…；本轮不再推送`）；
`cli/sync.py` 因配额或锁失败仍返回 1，带失败后缀的汇总行和 `手动同步未执行：…` 记录 `[错误]`；
配额三行提示本身保持 `[警告]`，不随最终退出码改级别。
