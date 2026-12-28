# utils/ —— 改这里的规则

## 边界

只有**纯逻辑**：参数进 → 结果出。可以被任何层 import，自己只依赖 `env.py` + 标准库（+ numpy）。
- 某个模型怎么跑 → `modelhub/adapters/`
- 第三方程序 / DB / 落盘 → `services/`
- 顺序与时机 → `pipelines/`

## 禁止

- 禁写盘、禁建目录、禁删文件（唯一例外见下）；禁起子进程
- 禁 import 第三方重型库（`crispasr` / `transformers` / `torch` / `comet`）与 `modelhub` / `services` / `pipelines`（会成环）
- 禁裸读 `os.environ`：环境变量一律 `from . import env` 后 `env.get(...)`
- 禁 `print`：用 `videosub/utils/log.py` 的 `get_logger(<阶段>)`（阶段词表见 `STAGES`；警告/错误用 `warn`/`error`）
- 禁在函数里藏全局状态（需要的常量放模块顶层，别用可变默认参数）

## 文件分工

| 文件 | 放什么 |
|---|---|
| `env.py` | 变量名 / 默认值 / `.env` 加载 / `data_dir()` / `SPEC`（`.env.example` 与文档表都从它生成）。**唯一允许写 `os.environ`、读 `.env` 的模块** |
| `log.py` | 统一命令行日志：`get_logger(stage)`、`format_line`、`run_cli`、`silent`；每条 `HH:MM:SS [标签] 消息`，info→stdout、warn/error→stderr |
| `util.py` | 时间格式、表格渲染、`find_tool`（只找文件不起进程）、`output_mode`、`prepare_hf_env` |
| `text.py` | FLORES/语种名、简繁、标点全角、假名擦除、分句、模型输出的文本判定（噪音/可信度） |
| `audio.py` | `SR` / `DEFAULT_CHUNK` / `make_chunks` / `_split_point` / `n_threads` / `chunk_seconds`（纯 numpy） |
| `gguf.py` | 读 GGUF 头拿架构名（**只读解析**，算文件访问的例外，但绝不能写） |

## 唯一的两处例外

1. `env.py` 读 `.env` 并写 `os.environ`（启动期一次性，别的地方不许再碰）
2. `gguf.py` 只读打开文件头取元数据（不写）

## 自查

- [ ] 这个函数在只给定参数时能返回结果、且不产生副作用吗？
- [ ] 有没有偷偷 import 了 `services` / `modelhub` / `pipelines`？
- [ ] 新常量是模块级不可变的吗？
