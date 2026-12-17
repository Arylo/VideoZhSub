# 模型清单与下载

> [← 返回 README](../../README.md) · [安装与依赖](install.md) · [引擎、速度与评分](engines.md)

修改 `videosub/modelhub/` 前先看 [该目录的规则](../modelhub/AGENTS.md)：身份 id、slug、文件状态和缓存指纹都在那里约定。

**一个模型 = 一对文件**，都放在 `videosub/modelhub/adapters/` 下，文件名是 label 转 slug：

```
adapters/hy-mt3-1-8b.py      行为：resolve / fetch / load / call
adapters/hy-mt3-1-8b.json    静态信息：name / id / label / roles / repo / files / pattern / status
```

`catalog.py` 只是把它们扫进来（按 JSON 里的 `name` 做键）。**没有任何配置文件写 gguf 路径**：
`json` 只声明「期望文件名/匹配规则」，真实文件在 `<ZHSUB_HOME>/models` 里自动找。

## 怎么用

```bat
python -m videosub.modelhub list            :: 支持的模型 + 现在解析到哪个文件
python -m videosub.modelhub list --missing  :: 只列缺失的
python -m videosub.modelhub verify          :: 自检 catalog 与磁盘（缺失 / 孤儿文件）
python -m videosub.modelhub resolve hy_mt   :: 单个模型解析到哪
python -m videosub.modelhub fetch hy_mt     :: 下载指定模型
python -m videosub.modelhub fetch --all     :: 下载所有启用的翻译引擎
python zhsub.py --print-models              :: 同上（流水线视角，日志里看）
```

`list` / `resolve` 查看的是 catalog 与磁盘解析，输出有路径或 `OK` 不等于已通过体检。
自动候选以 `db list` 中的本机 `model_file.status=ok` 为准；定义/磁盘自检 `verify` 也不代替加载体检。

下载默认跳过本机已经能解析到的模型；`--force` 才会重新下载并覆盖已有文件（和 `--dry-run` 同用也只打印计划，不下载、不删除）。两个下载入口都接受 `--force`。

`cli/fetch_models.py` 是同一件事的批量入口（参数在 `cli/fetch_models.args.py`）。
`cli/fetch_models.py --role vad` 按角色选模型：选的是已启用的模型，不要求本机已有文件；
某个角色下没有启用的模型时会报错并返回 2。`modelhub list --missing` 仍可用来查看本机缺哪些文件。
**Hy-MT3 直接下 GGUF，不需要本机转换**：官方已发
`tencent/Hy-MT3-1.8B-GGUF`，catalog 里按普通 GGUF 模型处理：

```bat
python cli/fetch_models.py hy_mt               :: 直接下 Hy-MT3-1.8B-Q4_K_M.gguf
python -m videosub.modelhub fetch hy_mt --dry-run
python cli/fetch_models.py hy_mt --force      :: 已存在也重新下载并覆盖
```

官方只发 safetensors 的模型暂不支持自动转换：用 llama.cpp 自己转成 GGUF，按适配器
json 的 `pattern` 命名放进 `<ZHSUB_HOME>/models` 即可。

## 模型表（SQLite 快照）

`python -m videosub.modelhub db sync` 会把「catalog 里的每条模型 + 本机解析结果」写进
`<ZHSUB_HOME>/cache/zhsub.db`（和翻译记忆库同一个库文件），拆成两张表：

**`model`（身份，几乎不变）**

| 列 | 含义 |
|---|---|
| `id` | **这个模型的入库身份，也是主键**（非空），就是 json 里写的 `id`（固定值）。`tr` / `tr_sec` / `best` 只引用它 |
| `name` | 模型名（对应 `*.json` 里的 `name`），UNIQUE，用作 `model_file` 和 catalog 的键 |
| `label` / `role` | 显示名、角色（逗号拼接） |

**`model_file`（会变的事实）**

| 列 | 含义 |
|---|---|
| `name` | 主键，指向 `model.name` |
| `path` | 本机解析到的真实路径（未解析到时为 NULL；是否缺失另看 `status`） |
| `status` | `pending`（待体检）/ `error`（体检失败）/ `ok`（可进入自动候选）/ `missing`（缺文件）/ `disabled`（停用） |
| `bytes` | 实测大小（目录递归合计） |
| `created_at` | 首次建行时间（Unix 秒），以后不变；旧行由原 `synced_at` 近似回填，不是真实创建时间 |
| `updated_at` | `status` / `path` / `bytes` / `is_fast` 实际变化时更新（Unix 秒）；旧行由原 `synced_at` 近似回填 |
| `synced_at` | 上次磁盘扫描时间（Unix 秒），不等于状态更新时间 |
| `is_fast` | **默认 0**。1 = 快速模式的固定主力（`role` 必须含 `translate`；`db sync` 不会覆盖它） |

把「身份」和「本机状态」拆开是因为两者的变化频率完全不同：`id` 写在适配器 json 里，
换名、挪位置、重下同一份权重都不变（所以历史译文不会断归属，也不用每次 sync 读几个 G 的 gguf）；
`path` / `bytes` 每次 sync 都可能变，`synced_at` 记录扫描时间；状态或其它受跟踪值未变时，
`updated_at` 不刷新，`created_at` 始终不变。
主键是 `id`；`name` 唯一，`catalog.py` 还会校验声明 ID 唯一，所以一个 `model_id` 只对应一条
模型定义。声明 ID 是固定的 26 位 ULID（例如 `01M9YH80Y094196CV5SQWZK1J0`）。
目录外的历史模型保留已有非空 `id`（空则回退 `name`）。
`tr` / `best` / `tr_sec` 里的 `model_id` 只是逻辑关联、
不加外键：模型从 catalog 里删掉后，历史译文仍要能读出来（JOIN 不上就当没有模型信息）。
`db sync` 也不会删这种模型的行，只把 `model_file.status` 标成 `disabled` ——
一删行，历史译文的归属就永远查不回去了。

仓库名、文件名、匹配规则**不落库**：唯一真相是 `adapters/*.json`，抄进库只会漂移。

```bat
python -m videosub.modelhub db sync            :: 扫一遍磁盘写库（主流程每次跑也会顺手 sync）
python -m videosub.modelhub db list            :: 全部
python -m videosub.modelhub db list --role clean
python -m videosub.modelhub db missing         :: 启用但缺失的
python -m videosub.modelhub db fast            :: 看快速模式的固定主力
python -m videosub.modelhub db fast --set hy_mt galtransl   :: 重设（其余清零）
```

**跑哪些模型**也由这张表决定，没有任何引擎清单文件：

| 模式 | 引擎来源 |
|---|---|
| 标准 | `role LIKE '%translate%'`、`status='ok'` 且路径非空，顺序 = 表里的顺序（= 并列分数时的优先级） |
| 快速 | 主力 = 上述可用翻译模型中 `is_fast=1` 的；再从同一可用池等权随机抽 1 个 → 另抽 1 个复译质量最差那 10% 的行 |
| 清洗 | `role LIKE '%clean%'` 且本机 `status='ok'`、路径非空，再与上面的翻译引擎取交集；不同模型指向同一个文件时只留排在前面的那一路 |

表里一个 `is_fast=1` 都没有时（默认就是这样），`--fast` 会**等权抽 2 个 + 再抽 1 个（共 3 路）**，
同时打印提示让你用 `db fast --set` 固定下来。引擎自己的参数（NLLB 批量、CAT 的 prompt、
CometKiwi 批量/常驻、VAD 阈值）写在 `adapters/*.json` 的 `options` / `prompt` 里。

### 本机状态与体检

| 事件 | `model_file.status` |
|---|---|
| 新发现模型，有匹配文件 | `pending` |
| 启用模型找不到文件 | `missing` |
| sync 时路径/大小未变 | 保留既有 `ok` / `pending` / `error`，不能凭文件存在升为 `ok` |
| 文件路径/大小变化，或 `missing` 重新找到文件 | `pending`，重新体检 |
| 体检通过 | `ok` |
| 体检发现文件缺失 | `missing`，立即报错并退出 `1` |
| 体检加载/推理/耗时不合格 | `error`，立即报错并退出 `1` |
| 解除停用 | 只能回 `pending`，不能直接 `ok` |

体检可以重测 `pending` / `error` / `ok` / `missing`，不测 `disabled`；
体检结果更新 `model_file`。`pending` / `error` / `missing` / `disabled` 均排除于自动候选。
新下载或新增适配器后，先 sync，再做受支持的加载体检；仅下载、解析成功或 `verify` 通过都不够。

当前 `python cli/check_engines.py` 只体检 **GGUF 翻译模型**，NLLB 被跳过，
不覆盖 ASR / 对齐 / VAD / 评分等其它角色；它们的新 `pending` 记录尚不能靠此命令验成 `ok`。
**NLLB 新增或文件变化后也会留在 `pending`，因而被排除于自动翻译候选**，不能靠本命令解除。
ASR / 对齐 / VAD / 评分的现有角色选择与 `require_roles()` 仍按 catalog 和文件解析检查，
尚未统一使用本机 `status=ok` 门禁；不要把翻译/清洗自动候选的规则外推为六角色运行时门禁。
既有且文件未变的 `ok` 保留。不可将该兼容策略当作新增模型已验过，也不可把一次引擎体检称为六角色全通过。
详见 [引擎体检](engines.md#引擎体检)。

外部工具可以直接查：

```sql
-- 缺哪些模型
select m.name, m.label, f.path from model m join model_file f on f.name = m.name
where f.status = 'missing';
-- 翻译引擎各占多少盘
select m.name, round(f.bytes/1e9,2) as gb from model m join model_file f on f.name = m.name
where m.role like '%translate%' order by f.bytes desc;
```

## 解析规则（引擎 → 文件）

在 `<ZHSUB_HOME>/models` 里按适配器 json 的 `pattern` 匹配（大小写不敏感）。
多条命中时的排序：**期望文件名优先 → 量化偏好（Q4_K_M > Q5_K_S > Q5_K_M > Q8_0 > F16 > Q4_0）→ 文件更大优先**。

匹配不到 → 自动候选不会选它；显式 `--engines` / `--polish` 指定时启动即报错退出，不会换成别的模型。
已选中的引擎若在运行时加载失败，仍只跳过该路并打印「期望的文件名 + 目录里现存的候选」，不影响其它引擎。

> 文件名里的版本号必须写全：盘上同时有 `Qwen3.5-4B`、`Qwen3.5-9B`、`Qwen3-8B-NSFW-JP`、
> `Qwen3-Swallow-8B`，所以 `qwen3` 的 pattern 是 `Qwen3.5-4B-*.gguf` 而不是 `Qwen3*`。

## 加一个新模型要改哪里

两件事：**一个 json + 一个 py**（文件名必须都是 slug(label)），然后
`python -m videosub.modelhub db sync` —— 本机有对应文件时，先以 `pending` 进模型表；
通过受支持的体检成为 `ok` 后，才参与自动候选。当前体检覆盖范围见 [上节](#本机状态与体检)。
**不用改任何配置，也不用改任何 Python 清单。**

`adapters/my-model-7b.json`：

```json
{
  "name": "my_model",
  "id": "01M9YJVBW7F0JEM8KKY71M6YQC",
  "label": "My Model 7B",
  "roles": ["translate"],
  "aliases": ["mym"],
  "repo": "someone/My-Model-7B-GGUF",
  "files": ["My-Model-7B-Q4_K_M.gguf"],
  "pattern": ["My-Model-7B-*.gguf"],
  "options": {"batch_size": 4},
  "prompt": {"mode": "single", "template": "…"}
}
```

`roles` 是**能力标签**（可多个）：`translate` / `clean` / `asr` / `align` / `vad` / `score`。

这六类**各至少要有 1 个 catalog 启用且文件能解析的模型**：主管线启动前会检查（`modelhub.require_roles()`），
缺任何一类直接退出并列出缺的角色；`python -m videosub.modelhub verify` 末尾的「角色覆盖」表可以逐类看，
但该表不是 DB 状态门禁，更不是逐角色加载体检结果。当前不能声称新装六类模型都能由 `check_engines.py` 验成 `ok`。

`id` 是入库身份（`tr` / `tr_sec` / `best` 的 `model_id`），必须是 26 位大写 ULID，全库唯一、只增不改：
改它等于说「这是另一个模型」，历史译文的归属就断了。要并行试两个权重（比如换量化），
就新建一份 `adapters/<新 slug>.json` + 新 `id`，别在原条目上改。
例如 `qwen3-5-4b.json` 是 `["translate", "clean"]`（既翻译又清洗），
`gemma3-4b.json`（name `gemma3_4b`，也叫 `clean_gemma`）是 `["translate", "clean"]`
—— 4B 通用模型，既参翻译也参清洗。

> `roles` 就是「这个模型能干这些活」，**没有第二份清单**：翻译引擎 = role 含 translate 且本机 `status=ok`、路径非空的，
> 清洗融合 = role 含 clean ∩ 翻译引擎。catalog 的启用状态由 JSON `status` 声明，本机体检状态由 `model_file` 记录。
>
> 清洗按**模型文件**去重：不同模型若解析到同一个 gguf，只留排在前面的一路
> （`modelhub.apply()` 里做的，日志里的清洗组合就是去重后的结果）。

`options` / `prompt` 是可选的：这个模型自己的运行参数 / 专用 prompt，代码直接读它，
没有第二份配置文件（临时试验就改这个 json，或直接改适配器的 `.py`）。

`adapters/my-model-7b.py`：

```python
from .roles import GGUFAdapter


class Adapter(GGUFAdapter):
    """My Model 7B"""
```

需要特殊行为时才覆写方法（例：`hy-mt3-1-8b.py` 就是 `class Adapter(GGUFAdapter)`，
因为它官方已经发了 GGUF）。最后跑
`python -m videosub.modelhub verify`：它会校验
`slug(label) == 文件名`、`.py`/`.json` 是否成对、`files[0]` 能否被 `pattern` 匹配、
盘上有没有孤儿文件。

## 缺模型时的行为

- 自动候选只包含本机模型表里 `status=ok` 且路径非空的模型；有文件的 `pending` / `error` 也不会进入候选
- 显式 `--engines` / `--polish` 指定的模型缺文件时，启动即明确报错退出，不借别的模型顶替
- 已选中的引擎若执行时加载失败，该路记日志并跳过（打印期望的文件名），其余引擎继续
- 记忆库按 `model_id` 归属：每个模型只复用、写入并评分自己的那一列；新模型来了会自动补齐
