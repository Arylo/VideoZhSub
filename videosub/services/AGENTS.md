# services/ —— 改这里的规则

## 边界（放错层就别放这）

- 跟**具体模型**有关的（加载 / prompt / 回复解析 / 推理 / 打分 / 量化）→ `modelhub/adapters/<模型>.py`
- 跟**顺序或时机**有关的（先干嘛后干嘛、失败重试几轮、什么时候打分入库）→ `pipelines/`
- 只放「与模型无关的运行时」：会话引擎、音频/设备原语、记忆库、模型表

自检：这个函数换一个模型还成立吗？不成立 → 属于适配器。

## 禁止

- 禁 `os.environ.get("ZHSUB_...")`：变量名只在 `videosub/utils/env.py`，读写用 `env.get/set_default/expand`
- 禁硬编码盘符 / `Path(__file__).parents[...]` 拼路径：只用 `env.ROOT`、`env.data_dir(...)`
- 禁自建 `sqlite3.connect`：表结构在 `videosub/migrations/`（`.sql` 建表 + `.py` 搬数据），读写只经 `services/memory.py` / `services/models_db.py`
- 禁 `print`：用 `videosub/utils/log.py` 的 `get_logger(<阶段>)`，按语义调用 `info`/`warn`/`error`
- 禁在模块顶层 import 重型依赖（crispasr / torch / transformers / comet / dotenv）—— 必须函数内延迟导入
- 禁直接 `crispasr.set_gpu_backend()` / 直接写 `GGML_VK_DISABLE_COOPMAT`：只走 `asr.gpu_backend()` 和 `env.set_default`
- 禁自己 new `ChatSession`：只有 `llm.get_llm()`（并配 `release_llm()`）
- 禁在本层写 prompt 文本、`编号|文本` 解析、回复正则
- 禁往仓库目录写运行期文件（中间件去 `env.data_dir("work")`）

## 必须

- 内部错误 → 记日志 + 返回 `None`/空/降级值，让其它支路继续；只有用户级错误（缺 ffmpeg、缺必需模型、配置写错）才 `SystemExit("中文提示")`
- 长任务要能中断：循环里给进度回调或按百分比打日志，不静默卡住
- DB 写入包在 `with self.conn:` 里；「坏了不能影响出字幕」的表用 `Store(soft=True)`，否则 `soft=False`
- 引用模型的地方一律存 `model_id`（适配器 json 里声明的 26 位 ULID `id`），别存文件名/路径：换名换路径 id 不变
- 新增表：`videosub/migrations/NNNN_<英文名>.sql` 放 DDL（只追加，不改已跑过的文件；要判断/搬数据的步骤写成同名 `.py`，函数 `up(conn, log)`），`services/<用途>.py` 放读写，库文件统一 `env.data_dir("cache")/zhsub.db`
- 会话用完即放：清洗后 `release_clean_llms()`，一个视频结束 `release_llm()`

## 改动前问三句

1. 换模型就不成立？→ 适配器
2. 关心「先后/时机」？→ pipelines
3. 需要新依赖？→ 函数内 import + 缺库时的降级路径写清楚
