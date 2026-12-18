# modelhub/ —— 改这里的规则

## 边界

- 管「有哪些模型、叫什么、用哪个权重文件、能跑哪些角色，以及各模型自己的静态参数和缓存指纹」。
- 模型怎么推理 → `adapters/<slug>.py`；模型从哪下载 → `fetch.py` + 适配器的抓取函数；路径匹配 → `resolve.py`；运行参数/角色解析 → `params.py`。
- 不安排执行顺序和选引擎的时机（选谁、重试、打分时机在 `pipelines/`）；与模型无关的运行时在 `services/`。
- 唯一的模型定义在 `adapters/*.json`；不要另加清单文件、配置层，或把数据库 `model` 表当唯一来源。

## 身份规则（改了就是 bug）

- **`id` 是持久身份**：适配器 JSON 里声明的 26 位大写 ULID，全库唯一、非空，`tr` / `tr_sec` / `best` 的 `model_id` 只存它，对应 `model.id`。它不能由权重文件名/大小/哈希算出，也不能跟着路径变。
- 入库后不要改 `id`：改了等于换模型，历史译文归属会断开。换量化、换权重版本或想并行比较时，新建 `<新 slug>.json/.py` 和新 id；废弃模型标 `status: disabled`，不要删定义来“清空”历史身份。
- `name` 是 catalog 的键，也是代码/CLI 用的规范名；和 `id` 不是一回事。`label` 是显示名。`.json` 与 `.py` 的文件名都必须等于 `catalog.slugify(label)`（小写，非字母数字改成 `-`），一对文件同名。`roles` 只用 `translate | clean | asr | align | vad | score`。
- `catalog.py` 在 import 时扫描并校验 name/id 唯一、ULID 格式、slug 与配套 `.py`。新模型或改身份后要 `python -m videosub.modelhub db sync` 刷新模型表；没有第二份引擎注册表。
- JSON `status` 的 `ok` / `disabled` 声明 catalog 是否启用；本机体检状态由 `model_file` 记录。

## 路径、状态与来源

- `resolve.py` 按 JSON 的 `pattern` / `files` 在 `<ZHSUB_HOME>/models` 找文件；匹配顺序不要在调用处另写一套。
- 数据库 `model` 是本机快照的模型身份，`model_file` 记录路径、大小和本机状态（`pending` / `error` / `ok` / `missing` / `disabled`）。sync 可重建身份与磁盘快照，但不能凭文件存在重建体检通过结论。目录外的历史模型行不能删，否则 `tr` 的归属查不回来。
- 新发现有文件的模型记 `pending`；自动候选仅取 `model_file.status='ok'` 且路径非空的模型。sync 保留未变化的既有 `ok` 及 `pending` / `error`；路径/大小变化、`missing` 重新找到文件回 `pending`。解除 `disabled` 也只能回 `pending`，不得直接设 `ok`。
- 体检可测 `pending` / `error` / `ok` / `missing`，结果更新 `model_file`：通过记 `ok`，缺文件记 `missing`，其它失败记 `error` 并立即报错退出 `1`。当前 `check_engines.py` 仅测 GGUF 翻译模型、跳过 NLLB，不能声称覆盖六类角色。
- 当前翻译/清洗自动候选受本机 `ok` 门禁；NLLB 的新 `pending` 会被排除于自动翻译候选且不能由该体检解除。其它角色的现有选择与 `require_roles()` 仍按 catalog 和文件解析检查，不得宣称已统一为六角色 DB 状态门禁。
- `model_file.created_at` 首次建行后不变；`updated_at` 只在 `status` / `path` / `bytes` / `is_fast` 变化时更新；`synced_at` 是磁盘扫描时间，均为 Unix 秒。旧行从 `synced_at` 近似回填，不是真实创建时间；只追加迁移，不改旧迁移。
- 空/缺失模型不允许自动换成另一个模型顶替。显式指定的缺失模型直接报出期望文件并退出；主流程运行时加载失败只跳过该路（其余模型继续），不要与体检立即失败混淆。

## `options` / `prompt` 与缓存指纹

- 某个模型自己的参数、prompt、别名、repo、files、pattern、status 都放它的 `adapters/*.json`，不要散落到全局配置或通用代码。
- `fingerprint.py` 算的是**缓存失效指纹**，不是模型身份：它覆盖实际参与者的名单/顺序、相关适配器 JSON 的 `status` / `prompt` / `options`、融合策略和运行参数。新增会改变结果的参数或策略要一起更新它；权重路径、文件大小/哈希不在里面，也不要为了清缓存而随意改 `id`。
- 指纹变化就应让旧清洗/翻译缓存失效；不要为了让缓存命中而删掉指纹里已有的项。

## 必须/验证

- 改完跑 `python -m videosub.modelhub verify`、`python -m videosub.modelhub list`，再按 [videosub 的验证约束](../.agents/docs/rules/verification/verify-after-change.md) 跑 `compileall`、Python 测试、`python zhsub.py --print-models` 与相关命令。
- 加模型至少给一对 `<slug>.json` + `<slug>.py`，运行 sync 后确认六类角色覆盖；真实加载验证另做，没有真跑过不要声称模型可用。
