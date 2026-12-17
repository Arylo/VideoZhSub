# 提交信息（commit message）

> [← 返回 README](../README.md) · [目录结构与开发](dev.md)

## 一句话

按 [Conventional Commits v1.0.0](https://www.conventionalcommits.org/en/v1.0.0/) 写：
**`type` / `scope` 用英文，正文可以用中文**；正文只记录**这次做了什么**。

## 格式

```text
<type>(<scope>): <description>

<body>

[BREAKING CHANGE: <说明>]
```

- 第一行 ≤ 72 字符。`description` 要说清**输入 / 输出 / 关键特性**，
  不要写「流水线」「优化」「更新」这种看不出动作的词。
- 正文分条列实质改动（做了什么、对外可见的行为变化）。
- 正文里**不写**架构约定、目录介绍、检查清单 —— 那些属于 `docs/dev.md` / `AGENTS.md`。
- 第一次提交没有「上一版」可比：不写「修复」类描述，也不写 `BREAKING CHANGE`；
  同一个仓库里后续的提交才用得上这两样。

> ⚠️ **正文不写「哪个文件改了什么」。** 文件清单 git 自己会列，正文只回答「行为 / 内容发生了什么变化」——用户或下游能感知到什么不同。像「README：… / docs/usage.md：… / cli/zhsub.args.py：…」这种逐文件罗列就是错误写法。

## type

| type | 用在哪 |
|---|---|
| `feat` | 新功能 / 新模型 / 新管线 |
| `fix` | 修 bug |
| `refactor` | 不改行为的重构 |
| `perf` | 只改性能 |
| `docs` | 只改文档 |
| `build` | 依赖、打包、wheel、venv |
| `chore` | 其它杂活（清理死代码、删无用 import 也算这里） |
| `revert` | 回退 |

## scope

用目录 / 层名，小写英文：

| scope | 覆盖范围 |
|---|---|
| `videosub` | 整个包（只在跨层、仓库级改动时用） |
| `pipelines` | `videosub/pipelines/`：编排、步骤、打分与择优时机 |
| `services` | `videosub/services/`：ffmpeg / crispasr / 会话 / 库 / 落盘 |
| `modelhub` | `videosub/modelhub/`：清单、解析、指纹、`adapters/` |
| `db` | `videosub/db/`：连接、schema |
| `cli` | `cli/`：入口与命令行参数 |
| `utils` | `videosub/utils/` |
| `docs` | `docs/`、`videosub/docs/`、`README.md` |
| `sync` | `videosub-cf/`、`videosub/services/remote.py`、`videosub/pipelines/sync_remote.py`、`videosub/migrations/` 同步迁移 |

## 提交前

1. 跑验证：`compileall`、各入口 `--help`、改动相关的冒烟。
2. 用**只读**命令看范围：`git status`、`git diff HEAD` —— 确认没把编辑器半成品、`.env`、模型权重、字幕产物带进去。
3. 把**文件范围**和**完整 message** 贴出来，等对方确认（见 `AGENTS.md` 的 Git 一节）。
4. 对方说 OK 后直接用 `git commit -F` 提交（不用再问一次）。`git add` 一律由对方执行，除非对方明确说「可以 add」。

## 例子

```text
feat(videosub): 本地离线把视频/文件夹转成中文字幕

- 识别：Silero VAD → Qwen3-ASR → ForcedAligner 校时；长音频按静音点切块
- 翻译：NLLB + 各 GGUF 引擎、翻译记忆库复用、CometKiwi 打分择优
- 字幕：断行 + 时间轴修正输出 .zh.srt，按需烧字幕成片
```

```text
fix(memory): 缺 best 的行在补分后仍然补不上

- refresh_best 原来只发 UPDATE，没有 best 行时影响 0 行
- 改成 INSERT … ON CONFLICT DO UPDATE，与 save_best 保持一致
```

```text
refactor(db): 两个 SQLite 库合并成 cache/zhsub.db

- line/tr/best/model 四张表同库，DDL 合并为 SCHEMA
- 数据格式版本改用 PRAGMA user_version（VERSION=2）
```
