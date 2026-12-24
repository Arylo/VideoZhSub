# PLAN-1 同步分页常量与推送间隔的环境变量覆盖

- 制定时间：2026-12-24T22:08:34+08:00
- Git 基线：feature/vzs-4-push-chunk-gap@077836（tree 380016）
- 工作区：未提交修改 7 项（HEAD tree 不包含）
- 替代计划：无

## 目标与依据

依据 VZS-4 工单：推送分页与拉取分页解耦并保留容量余量、相邻 push 留短间隔；分页值可由环境变量覆盖，云侧容量变化无需改代码。

现状：

- 工作区已有 VZS-4 初版改动（未提交）：`remote.py` 的 `PUSH_CHUNK = 250`、`PUSH_GAP = 0.3`；`sync_remote._push_pending` 的取页与 `full_page` 判定都用 `PUSH_CHUNK`，相邻两次 push 之间 `time.sleep(PUSH_GAP)`；`test_sync.py` 的 `FakeApi.PUSH_CHUNK` 跟随 `CHUNK`、`PUSH_GAP = 0`。分页值与间隔写死在代码里，云侧容量变化要发版才能调。
- `videosub/utils/env.py` 的 `SPEC` 只有数据目录、ffmpeg、HuggingFace 与同步地址/token，没有同步分页项；`videosub/docs/config.md` 的环境变量总表与 `.env.example` 以 `SPEC` 为准。
- 工作区同时还包含 VZS-2/VZS-3 的改动（`USER_AGENT`、`_body_hint`、`_BACKOFF`、相应测试），本计划不触碰。

本计划保留已实现的推送分页与间隔，补充环境变量覆盖（`ZHSUB_SYNC_CHUNK` / `ZHSUB_SYNC_PUSH_CHUNK`）、`SPEC` 与文档同步、回归测试；不改 Worker、不改拉取默认值 1000、不改同步协议与写入配额语义（见 VZS-5）。

## 详细方案

### 1. 常量与读取规则（videosub/services/remote.py）

- 新增 `_env_int(key: str, default: int) -> int`：`env.get(key)` 未设、去首尾空白后为空、非纯 ASCII 数字（`abc`、`2.5`、`1e3`、`10 20`、带负号）或非正数（`0`）时返回 `default`；纯数字返回其整数值（`" 42 "` → 42）。
- `CHUNK = _env_int(env.SYNC_CHUNK, 1000)`；`PUSH_CHUNK = _env_int(env.SYNC_PUSH_CHUNK, 250)`；`PUSH_GAP = 0.3` 保留为常量。注释只写职责、行为与限制（默认值、可覆盖、D1 batch 语句数约为行数两倍），不写修复过程。
- `pull` / `push` 里写死「1000 行」的错误文案与 docstring 改为按 `CHUNK` 显示；`push` 的传输上限仍按 `CHUNK` 校验，推送分页只由 `sync_remote` 取页决定。

### 2. 推送编排（videosub/pipelines/sync_remote.py）

- 保持现有实现不变：`_push_pending` 取页与 `full_page` 判断都用 `remote.PUSH_CHUNK`；相邻两次成功 push 之间 `time.sleep(remote.PUSH_GAP)`；单页推送不等待。

### 3. 环境变量定义（videosub/utils/env.py）

- 新增变量名常量 `SYNC_CHUNK = "ZHSUB_SYNC_CHUNK"`、`SYNC_PUSH_CHUNK = "ZHSUB_SYNC_PUSH_CHUNK"`。
- 在 `SPEC` 的「远端同步」组末尾新增两行：`ZHSUB_SYNC_CHUNK`（sample/default `1000`，note 写「拉取每页行数；未设、空、非整数或非正数时回退默认值」）与 `ZHSUB_SYNC_PUSH_CHUNK`（sample/default `250`，note 同义写「推送每页行数」）。变量名、默认值与说明只写在这一处。

### 4. 文档与模板同步

- 运行 `python cli/gen_env_example.py` 重新生成 `.env.example`（不手改；保持文件原有 LF 行尾），只新增这两行。
- `videosub/docs/config.md` 的环境变量总表替换为 `env.render_doc_table()` 的输出，使表与 `SPEC` 完全一致（含新增两行；既有 `ZHSUB_SYNC_URL` / `ZHSUB_SYNC_TOKEN` 两行的默认值与说明写法也随生成结果对齐）。
- 不改 `videosub/docs/sync.md`。

### 5. 测试（videosub/tests/test_sync.py）

- 保留现有适配：`FakeApi.PUSH_CHUNK` 跟随 `FakeApi.CHUNK`（测试改小分页时推送分页也变小）、`FakeApi.PUSH_GAP = 0`（测试内不等间隔）；`RemoteHttpTests` 已屏蔽 `time.sleep`。
- 新增 `ChunkEnvTests`：保存并改写 `os.environ` 对应键后 `importlib.reload(remote)` 取常量，`addCleanup` 恢复原环境变量并再次 reload，避免影响其它用例与模块状态。覆盖：
  - 未设时 `CHUNK == 1000`、`PUSH_CHUNK == 250`、`PUSH_GAP == 0.3`；
  - 只设 `ZHSUB_SYNC_CHUNK` 时 `PUSH_CHUNK` 保持 250，只设 `ZHSUB_SYNC_PUSH_CHUNK` 时 `CHUNK` 保持 1000，两者都设时都生效；
  - 空串、空白、`abc`、`2.5`、`1e3`、`0`、`-5`、`10 20` 都回退各自默认值；
  - `_env_int` 直接调用对未设、带空白、空、非正数、非整数的处理。
- `SyncFlowTests` 新增两条：3 行、推送分页为 1 时相邻两次 push 各调用一次 `time.sleep(PUSH_GAP)`（用 `mock.patch.object(sync_remote.time, "sleep")` 断言参数，不真实等待）；单页推送不调用 sleep。
- 既有推/拉分批断言不改（如 1001 行按 1000 + 1 分批）。

## 实施步骤

1. 确认工作区已有 VZS-4 初版改动（`PUSH_CHUNK`、`PUSH_GAP`、`_push_pending`、`FakeApi` 适配）保持不动；不修改 VZS-2/VZS-3 相关代码（`USER_AGENT`、`_body_hint`、`_BACKOFF` 等）。
2. 改 `videosub/utils/env.py`：加 `SYNC_CHUNK` / `SYNC_PUSH_CHUNK` 常量与 `SPEC` 两行。
3. 改 `videosub/services/remote.py`：加 `_env_int`，`CHUNK` / `PUSH_CHUNK` 改为环境变量读取带默认值，更新注释与 `pull` / `push` 文案、docstring。
4. 运行 `python cli/gen_env_example.py` 重新生成 `.env.example`，确认只新增两行且保持 LF 行尾。
5. 改 `videosub/docs/config.md`：环境变量总表更新为 `env.render_doc_table()` 输出。
6. 改 `videosub/tests/test_sync.py`：加 `ChunkEnvTests` 与 `SyncFlowTests` 的间隔用例。
7. 验证：`python -m unittest videosub.tests.test_sync`、`python cli/gen_env_example.py --check`、`python -m compileall videosub cli`，并与 `env.render_doc_table()` 对照 `config.md` 表。
8. 复核 `git diff` 范围；不执行 git add / git commit。

## 详细验收标准

- [ ] 未设环境变量时 `remote.CHUNK == 1000`、`remote.PUSH_CHUNK == 250`、`remote.PUSH_GAP == 0.3`。
- [ ] `ZHSUB_SYNC_CHUNK=10` 时 `CHUNK == 10`、`PUSH_CHUNK == 250`；只设 `ZHSUB_SYNC_PUSH_CHUNK=7` 时 `CHUNK == 1000`、`PUSH_CHUNK == 7`；两者都设时分别为给定值。
- [ ] 两个变量为空串、空白、`abc`、`2.5`、`1e3`、`0`、`-5`、`10 20` 时都回退各自默认值。
- [ ] `_push_pending` 取页与 `full_page` 均以 `PUSH_CHUNK` 为准；相邻两次 push 之间调用 `time.sleep(PUSH_GAP)`，单页不等待；测试用 mock 记录 sleep，不真实等待。
- [ ] `env.SPEC` 含两条新变量（默认 1000 / 250，note 说明作用与非法值回退）；`python cli/gen_env_example.py --check` 退出码 0，`.env.example` 含两行新变量且由生成器产生。
- [ ] `videosub/docs/config.md` 的环境变量总表与 `env.render_doc_table()` 输出逐字一致；`videosub/docs/sync.md` 未修改。
- [ ] `python -m unittest videosub.tests.test_sync` 全部通过，新增用例不引入真实 sleep；`python -m compileall videosub cli` 通过。
- [ ] 未改动 `USER_AGENT`、`_body_hint`、`_BACKOFF`、Worker 代码、拉取默认值 1000 与同步协议。

## 风险与恢复方式

- 测试间模块状态：`importlib.reload(remote)` 会重建模块内对象。缓解：只在 `ChunkEnvTests` 使用，`addCleanup` 恢复原环境变量后再 reload，用例内即时断言。
- 本机 `.env` 或系统环境变量可能已设同名变量：默认值用例先移除这两个键再 reload，避免受外部配置影响。
- 生成器在 Windows 上可能写出 CRLF 造成整文件 diff：生成后保持 LF 行尾，`--check` 比较的是文本内容。
- 非法环境变量值导致分页异常：`_env_int` 一律回退默认值；`push` / `pull` 仍有 `CHUNK` 上限校验。
- 恢复：改动只涉及 `videosub/utils/env.py`、`videosub/services/remote.py`、`videosub/docs/config.md`、`.env.example`、`videosub/tests/test_sync.py` 与工单文档；删除这两个环境变量即回到默认行为，也可用 git 回退本次改动。

## 待确认事项

无。默认值（拉取 1000、推送 250）、环境变量名 `ZHSUB_SYNC_CHUNK` / `ZHSUB_SYNC_PUSH_CHUNK`、非法值回退默认、`PUSH_GAP = 0.3`、不改 `sync.md` 与不改 Worker 均按工单与用户指示执行。
