# 模型清单与下载

> [← 返回 README](../README.md) · [安装与依赖](install.md) · [引擎、速度与评分](engines.md)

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

`cli/fetch_models.py` 是同一件事的批量入口（参数在 `cli/fetch_models.args.py`）。
**Hy-MT3 直接下 GGUF，不需要本机转换**：官方已发
`tencent/Hy-MT3-1.8B-GGUF`，catalog 里按普通 GGUF 模型处理：

```bat
python cli/fetch_models.py hy_mt               :: 直接下 Hy-MT3-1.8B-Q4_K_M.gguf
python -m videosub.modelhub fetch hy_mt --dry-run
```

官方只发 safetensors 的模型暂不支持自动转换：用 llama.cpp 自己转成 GGUF，按适配器
json 的 `pattern` 命名放进 `<ZHSUB_HOME>/models` 即可。

## 模型表（SQLite 快照）

`python -m videosub.modelhub db sync` 会把「catalog 里的每条模型 + 本机解析结果」写进
`<ZHSUB_HOME>/cache/zhsub.db`（和翻译记忆库同一个库文件），拆成两张表：

**`model`（身份，几乎不变）**

| 列 | 含义 |
|---|---|
| `name` | 模型名（主键，对应 `*.json` 里的 `name`） |
| `id` | **这个模型的入库身份**，就是 json 里写的 `id`（固定值）。`tr` / `tr_sec` / `best` 只引用它 |
| `label` / `role` | 显示名、角色（逗号拼接） |

**`model_file`（会变的事实）**

| 列 | 含义 |
|---|---|
| `name` | 主键，指向 `model.name` |
| `path` | 本机解析到的真实路径（NULL = 缺失） |
| `status` | `ok` / `disabled`（catalog 标了禁用）/ `missing`（启用但盘上没有） |
| `bytes` | 实测大小（目录递归合计） |
| `synced_at` | 上次扫描时间（unix 秒） |
| `is_fast` | **默认 0**。1 = 快速模式的固定主力（`role` 必须含 `translate`；`db sync` 不会覆盖它） |

把「身份」和「本机状态」拆开是因为两者的变化频率完全不同：`id` 写在适配器 json 里，
换名、挪位置、重下同一份权重都不变（所以历史译文不会断归属，也不用每次 sync 读几个 G 的 gguf）；
`path` / `bytes` / `synced_at` 每次 sync 都可能变。
主键仍是 `name`（代码里用的键），不是 `id`；`id` 由 `catalog.py` 校验唯一，
所以一个 `model_id` 只对应一条模型定义。`tr` / `best` / `tr_sec` 里的 `model_id` 只是逻辑关联、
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
| 标准 | `role LIKE '%translate%'` 且 `status='ok'`（= 盘上有文件），顺序 = 表里的顺序（= 并列分数时的优先级） |
| 快速 | 主力 = `is_fast=1`；再等权随机抽 1 个 → 另抽 1 个复译质量最差那 10% 的行 |
| 清洗 | `role LIKE '%clean%'` 且本机可用，再与上面的翻译引擎取交集（`gemma3_4b` 只做顶替，不参与融合） |

表里一个 `is_fast=1` 都没有时（默认就是这样），`--fast` 会**等权抽 2 个 + 再抽 1 个（共 3 路）**，
同时打印提示让你用 `db fast --set` 固定下来。引擎自己的参数（NLLB 批量、CAT 的 prompt、
CometKiwi 批量/常驻、VAD 阈值）写在 `adapters/*.json` 的 `options` / `prompt` 里。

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

匹配不到 → 该引擎跳过并打印「期望的文件名 + 目录里现存的候选」，不影响其它引擎。

> 文件名里的版本号必须写全：盘上同时有 `Qwen3.5-4B`、`Qwen3.5-9B`、`Qwen3-8B-NSFW-JP`、
> `Qwen3-Swallow-8B`，所以 `qwen3` 的 pattern 是 `Qwen3.5-4B-*.gguf` 而不是 `Qwen3*`。

## 加一个新模型要改哪里

两件事：**一个 json + 一个 py**（文件名必须都是 slug(label)），然后
`python -m videosub.modelhub db sync` —— 它就会自动进模型表、自动参与标准模式的引擎列表。
**不用改任何配置，也不用改任何 Python 清单。**

`adapters/my-model-7b.json`：

```json
{
  "name": "my_model",
  "id": "my-model-7b",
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

这六类**各至少要有 1 个本机可用的模型**：主管线启动前会检查（`modelhub.require_roles()`），
缺任何一类直接退出并列出缺的角色；`python -m videosub.modelhub verify` 末尾的「角色覆盖」表可以逐类看。

`id` 是入库身份（`tr` / `tr_sec` / `best` 的 `model_id`），全库唯一、只增不改：
改它等于说「这是另一个模型」，历史译文的归属就断了。要并行试两个权重（比如换量化），
就新建一份 `adapters/<新 slug>.json` + 新 `id`，别在原条目上改。
例如 `qwen3-5-4b.json` 是 `["translate", "clean"]`（既翻译又清洗），
`gemma3-4b.json`（name `gemma3_4b`，也叫 `clean_gemma`）是 `["translate", "clean"]`
—— 4B 通用模型，既参翻译也参清洗，TranslateGemma 缺文件时还用它顶替。

> `roles` 就是「这个模型能干这些活」，**没有第二份清单**：翻译引擎 = role 含 translate 且本机可用的，
> 清洗融合 = role 含 clean ∩ 翻译引擎。想让它退出，就标 `"status": "disabled"` 再 `db sync`。
>
> 清洗按**模型文件**去重：`gemma3_4b` 和「TranslateGemma 顶替位」指向同一个 gguf，只洗一遍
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

- 对应引擎打印 `跳过（还没有模型文件：xxx.gguf）`，其余引擎继续跑
- TranslateGemma 缺文件时，临时用清洗用的 `gemma-3-4b-it` 顶替，不断掉整条翻译路
- 记忆库已有的行不受影响：新模型来了会自动补齐自己那一列并参与一次评分
