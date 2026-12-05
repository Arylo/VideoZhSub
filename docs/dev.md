# 目录结构与开发

> [← 返回 README](../README.md)

## 代码结构

入口是 `cli/zhsub.py`（`zhsub.py` 只是转发壳）。
上层依赖下层，**不反向**；每个目录的改动规则见各自的 `AGENTS.md`。

```
cli/                 入口与命令行参数（每个脚本一对：<名字>.py + <名字>.args.py）
├─ zhsub.py          主入口：解析参数 → videosub.pipelines.main.run(opts)
├─ zhsub.args.py     主入口的参数定义（--fast / --both / --engines …）
├─ check_engines.py  引擎体检（+ .args.py）
├─ fetch_models.py   下载 / 转换模型（+ .args.py）
├─ stats_episodes.py 跨集统计（+ .args.py）
├─ gen_env_example.py 按 SPEC 生成 .env.example（+ .args.py）
└─ _args.py          加载 <脚本>.args.py 的 build_parser()
zhsub.py             兼容入口：runpy 转给 cli/zhsub.py

videosub/
├─ utils/            纯逻辑（不碰第三方、不落盘）
│  ├─ env.py         .env 加载 / 环境变量名与默认值 / data_dir() / SPEC（唯一入口）
│  ├─ util.py        日志、时间/表格、找 ffprobe/ffmpeg、output_mode、HF 环境变量
│  ├─ text.py        FLORES、语种名、简繁、标点、假名擦除、分句、模型输出判定
│  ├─ audio.py       SR / 切块 / 线程数 / 单块时长
│  └─ gguf.py        读 GGUF 头（只读）
├─ services/         第三方程序 / DB / 落盘
│  ├─ media.py       ffmpeg/ffprobe：probe / 抽音频 / 烧字幕（带进度）
│  ├─ asr.py         CrispASR 绑定：gpu_backend / load_pcm
│  ├─ llm.py         GGUF 会话引擎：开会话 / 显存不够退 CPU / 分批去重 / 计时 / 缓存
│  ├─ files.py       原子写 / JSON 读写 / work 目录
│  ├─ subtitles.py   断行、SRT/ASS 读写、现成字幕识别、清洗标记
│  ├─ memory.py      翻译记忆库（SQLite）
│  └─ models_db.py   模型表（本机路径 / 在不在 / 大小 / is_fast）
├─ db/               SQLite：连接、Store 基类、schema/
├─ modelhub/         模型清单与参数
│  ├─ catalog.py     扫 adapters/*.json → 别名/标签/角色/options/prompt/status
│  ├─ resolve.py     算本机路径；fetch/download 负责下载
│  ├─ params.py      某引擎用哪个文件、多少层上 GPU、prompt/options
│  ├─ fingerprint.py 缓存指纹（引擎 + 适配器参数 + 融合策略）
│  └─ adapters/      **模型自己的行为**：一对 <slug>.py（行为）+ <slug>.json（静态信息）
└─ pipelines/        流程编排
   ├─ main.py        命令行主流程（run）：队列 / 子进程隔离 / 每个视频
   ├─ report.py      每集报告
   ├─ asr.py         VAD → ASR → 对齐
   ├─ clean.py       多模型清洗 + 按小句融合
   ├─ translate.py   多引擎翻译 + 记忆库 + 打分 + 复译 + 择优
   ├─ scoring.py     复译目标 + --fix-scores 补分
   ├─ resident.py / batch.py   打分入库时机（逐批 / 最后统一）
   ├─ standard.py / fast.py    用哪些引擎、要不要复译
   └─ steps.py       五阶段：prepare → load_segments → clean → translate → write_outputs
```

仓库根目录：

```
zhsub.py            兼容入口（runpy → cli/zhsub.py）
cli/                所有命令行脚本与参数
videosub/           真正的代码（见上）
docs/               文档（本目录）
.env.example        .env 模板（复制成 .env 再改，.env 不进 git）
requirements.txt    venv 依赖
.venv\              独立 Python 环境
```

**没有配置层**：引擎来自模型表，每个模型的 prompt/options 在自己的 `adapters/*.json`，
本机差异只在 `.env`。`videosub/utils/env.py` 的 `SPEC` 是环境变量的唯一来源，
`cli/gen_env_example.py` 由它生成 `.env.example`（`--check` 校验是否漂移）。

`cli/*.py` 都可以从任意目录直接跑（脚本里自己把仓库根插进 `sys.path`），例如
`python cli/check_engines.py --engines hy_mt`。

## 改动约定

- 新功能先想清楚放哪一层（各目录的完整规则见该目录的 `AGENTS.md`）：
  - 某个模型的加载 / prompt / 回复解析 / 推理 / 打分 → `modelhub/adapters/*`
  - 第三方程序 / DB / 落盘 → `services/`
  - 流程顺序、打分时机、择优 / 复译 → `pipelines/`
  - 纯逻辑（文本、切块、格式化）→ `utils/`
- 加引擎 = 在 `modelhub/adapters/` 放一对 `.json` + `.py`（`roles` 决定它参与哪些环节，
  `options`/`prompt`/`aliases`/`status` 都写在 json 里），然后 `python -m videosub.modelhub db sync`；
  **没有引擎清单文件**，模型表扫出来就是清单
- 没有配置层：行为用代码默认值，模型相关写在 `adapters/*.json`，本机差异只进 `.env`
  （变量名与默认值只在 `videosub/utils/env.py` 的 `SPEC`，`cli/gen_env_example.py` 生成模板）
- 要落库的东西进 `services/`（`memory.py` / `models_db.py`）+ `videosub/migrations/`：
  翻译记忆、模型清单的本机状态；`db/` 只放连接、`Store` 与迁移执行器（`migrate.py`）
- 表结构只写在 `videosub/migrations/*.sql`；需要判断（表/列在不在）或要搬数据、换算的步骤写成 `*.py`
  （模块里一个 `up(conn, log)`）：按序号跑、每个文件一个事务、跑过的记进 `migrations` 表
  （只追加，不改已跑过的 SQL）；引用模型一律存 `model_id`（适配器 json 里的 `id`），不存文件名
- 主管线（标准 / `--fast`）下去就先跑迁移并核对账本，没跑全、内容变了、文件缺了都直接退出；
  `cli/migrate.py` 是同一个入口的手动版（`--status` / `--check` 只读，不建库）
- 缓存指纹在 `modelhub/fingerprint.py`：改了引擎选择、适配器的 prompt/options、融合策略
  都会让旧缓存失效（这是预期行为）

## 运行期数据

根目录由 `.env` 的 `ZHSUB_HOME` 决定（默认值见 [配置](config.md)）：

- 中间结果 / 缓存：`<ZHSUB_HOME>\work\<文件名>-<哈希>\`
- 数据库：`<ZHSUB_HOME>\cache\zhsub.db`（一个库里七张表：
  翻译记忆库 `line` / `tr` / `tr_sec` / `best` + 模型表 `model` / `model_file`，
  外加迁移账本 `migrations`；表结构见 `videosub/migrations/*.sql`，刷新模型表用
  `python -m videosub.modelhub db sync`）
- 模型：`<ZHSUB_HOME>\models\`（下载/转换的中间件在 `models\build\`）

提交代码前先看 [提交信息](commit.md) 的格式与 type / scope。
