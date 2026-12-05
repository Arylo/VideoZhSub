# 用法（命令行）

> [← 返回 README](../README.md) · [配置（.env 与环境变量）](config.md) · [引擎、速度与评分](engines.md)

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
python cli/zhsub.py "D:\A" "D:\B"              :: 多个目录排队（每个视频独立进程）
python cli/zhsub.py "D:\视频目录" --redo        :: 忽略缓存与已生成标记，重算
python cli/zhsub.py "D:\a.mp4" --no-memory     :: 不用翻译记忆库（每行重新翻）
```

| 参数 | 作用 |
|---|---|
| `--both` / `--video-only` / `--srt-only` | 输出成片 / 只要成片 / 只要字幕（默认只出字幕） |
| `--no-translate` | 不做翻译，只出原语言字幕 |
| `--redo` | 忽略缓存、强制重算 |
| `--recursive` | 文件夹向下递归扫描 |
| `--skip-done` | 已有 `.zh.srt` 就跳过（默认总是重算并覆盖） |
| `--no-memory` | 不用翻译记忆库 |
| `--fast` | 快速模式（见下） |
| `--engines a,b,c` | 本次只用这几个引擎（默认 = 模型表里全部可用的翻译引擎） |
| `--polish <引擎>` / `--polish-pct N` | 再用一个引擎复译分数最低的 P<N> 行（默认 10%） |
| `--no-isolate` | 整批共用一个进程（默认每个视频单独起进程） |
| `--print-models` | 打印每个模型解析到哪个文件后退出 |
| `--memory-report` | 打印翻译记忆库统计后退出 |
| `--fix-scores` | 给记忆库里缺分的译文补 CometKiwi 分后退出 |
| `--clean-work` | 删掉 work 目录里残留的 audio.wav、清理僵死锁后退出 |

## 快速模式：`--fast`

引擎全部来自**模型表**（`<ZHSUB_HOME>/cache/zhsub.db` 的 `model` 表），没有配置文件里的池子，也没有权重：

| 位置 | 引擎 | 工作量 |
|---|---|---|
| 固定主力 | 模型表里 `is_fast=1` 且 `role` 含 `translate` 的那些 | 全量 |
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
:: 本机体检：数据目录 / 迁移 / 六类模型 / ffmpeg 一次看完（只读；缺东西退出码 1）
python cli/doctor.py
python cli/doctor.py --db D:\VideoZhSub\cache\zhsub.db

:: 迁移：跑掉还没跑的 / 只读看状态（主流程启动时也会自动跑一遍，并检查六类模型是否齐备）
python cli/migrate.py
python cli/migrate.py --status
python cli/migrate.py --check

:: 引擎体检（加载 + 翻 3 句 + 测速）；--disable-bad 给跑不起的模型标 status: disabled
python cli/check_engines.py
python cli/check_engines.py --engines hy_mt,galtransl

:: 下载 / 转换模型（等价于 videosub.modelhub fetch）
python cli/fetch_models.py hy_mt
python cli/fetch_models.py --all --dry-run

:: 跨集统计（成功率 / 均分 / 标准差），可导出 CSV
python cli/stats_episodes.py --glob "*" --csv stat.csv

:: 按 SPEC 重新生成 .env.example；--check 只比对不写
python cli/gen_env_example.py
python cli/gen_env_example.py --check
```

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
| 只改了引擎/模型 | 复用 `payload.json` 的识别+清洗结果，只重跑翻译（不重跑 ASR） |
| 改了清洗模型/融合策略 | 连清洗也重跑，ASR 仍复用 |
| 想回到「有就跳过」 | `--skip-done` |
| 成片（`--both`） | 成片已存在就不重烧（`--redo` 强制） |

### 并发锁

同一个视频被两个进程同时跑会互相踩缓存，所以 work 目录里有 `.run.lock`：

- 锁里写着进程 PID；**PID 已退出就自动回收**（崩掉/强杀都不会卡住下一次运行）
- 正常结束/异常退出由 `atexit` 释放；空内容 + 超 5 分钟、或超 6 小时也会回收
- 真被另一个活进程占着时才打印 `[跳过] 另一个进程，PID 1234 正在处理这个视频（…）`
- 清理僵死锁：`python cli/zhsub.py --clean-work`（顺带删掉残留 audio.wav）
