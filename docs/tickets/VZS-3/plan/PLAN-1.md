# PLAN-1 5xx 响应体摘要与重试退避实施方案

- 制定时间：2026-12-24T21:59:06+08:00
- Git 基线：feature/vzs-3-5xx-body-backoff@077836（tree 380016）
- 工作区：未提交修改 3 项（HEAD tree 不包含）
- 替代计划：无

## 目标与依据

目标：远端同步 `_post()` 在 5xx（以及其它 HTTP 错误）失败时把响应体摘要拼进 `RemoteError`，重试之间按退避等待；保持最多 3 次尝试、4xx 不重试的既有语义。

依据：
- 工单 VZS-3 的背景与 Comments 记录：远端同步 5xx 此前只报状态码，Cloudflare 503（`error code: NNNN`）与 Worker 500（`{"status":500,"message":"internal_error"}`）的真实原因只在响应体中；2026-12-18 联调记录重试之间零等待。
- 目标版本 v0.2.0 的里程碑当前为 `In-progress`，已有当前计划。
- 实现已在当前 worktree（分支 `feature/vzs-3-5xx-body-backoff`）工作区完成但未提交，本计划以该实际实现为准，并明确范围边界。

范围排除（不属于 VZS-3，实施与提交时不得混入本计划的验证/验收口径）：
- VZS-2：`videosub/services/remote.py` 的 `USER_AGENT` 常量与 `user-agent` 请求头，以及 `test_sync.py` 的 `test_request_carries_self_identifying_user_agent`。
- VZS-4：`remote.py` 的 `PUSH_CHUNK`/`PUSH_GAP`、`test_sync.py` 的 `FakeApi.PUSH_CHUNK`/`PUSH_GAP`，以及 `videosub/pipelines/sync_remote.py` 的全部分页与推送间隔改动。

## 详细方案

1. `videosub/services/remote.py`
   - 新增 `_body_hint(exc: urllib.error.HTTPError, limit: int = 120) -> str`：`exc.read()` 读取响应体，读取失败返回空串；解码用 `utf-8` + `replace`，`strip()` 后把换行替换为空格；非空时返回前 120 字符并以一个空格前缀拼接，空则返回空串。
   - `_post()` 在 `for attempt in range(_ATTEMPTS)` 循环外维护 `hint = ""`（同一 `HTTPError` 对象重试时响应体已被消费，只能读一次）；`except urllib.error.HTTPError` 分支执行 `hint = _body_hint(exc) or hint`，随后 `last = f"HTTP {exc.code}{hint}"`；4xx 仍立即 `raise RemoteError(f"{path}: {last}")`，其余进入重试。
   - 其它异常分支（`URLError`/`HTTPException`/`TimeoutError`/`socket.timeout`/`OSError`/`UnicodeDecodeError`/`ValueError`）保持 `last = f"{type(exc).__name__}: {exc}"`。
   - 新增模块常量 `_BACKOFF = (0.5, 1.5)`；每轮循环末尾（含 4xx 直接抛出后不再走到）在 `attempt + 1 < _ATTEMPTS` 时执行 `time.sleep(_BACKOFF[min(attempt, len(_BACKOFF) - 1)])`，即第 1→2 次尝试间等 0.5s、第 2→3 次间等 1.5s、第 3 次之后不等。
   - 需要 `import time`。`URL`、`TIMEOUT`、`_ATTEMPTS`、`RemoteError` 语义不变。
2. `videosub/tests/test_sync.py`
   - `RemoteHttpTests` 新增 `test_5xx_body_is_reported_in_the_error`：mock `urlopen` 抛出带 `b"error code: 1102"` 响应体的 503 `HTTPError`，断言 `RemoteError` 信息包含 `HTTP 503 error code: 1102`。
   - `RemoteHttpTests.setUp()` 用 `mock.patch.object(remote.time, "sleep")`（配 `addCleanup` 停止）屏蔽退避等待，避免测试变慢。
   - 保留既有 `test_5xx_is_retried_then_returns_payload`（3 次尝试后成功）、`test_4xx_is_not_retried`（1 次调用）、`test_transport_retries_at_most_three_attempts`（最多 3 次）对重试次数与 4xx 不重试的断言。

## 实施步骤

1. 确认工作区现有 VZS-3 改动与上述方案一致：`git diff -- videosub/services/remote.py videosub/tests/test_sync.py`（只核对 VZS-3 相关 hunk，忽略 VZS-2/VZS-4 的 hunk）。
2. 运行 VZS-3 的回归测试（`pytest videosub/tests/test_sync.py` 或 `python -m unittest videosub.tests.test_sync -v`），确认 `test_5xx_body_is_reported_in_the_error`、重试次数、4xx 不重试等用例全部通过。
3. 若测试中退避导致耗时或断言异常，检查 `RemoteHttpTests.setUp()` 的 `remote.time.sleep` mock 是否生效。
4. 如需手工冒烟，可仅通过单元测试覆盖；不在本计划中执行真实远端请求。
5. 改动按工单范围拆分提交（不把 VZS-2/VZS-4 的改动混入 VZS-3 提交），提交前用 `ticket.py status VZS-3 --to "Ready to Release"` 写入完成与验证说明；提交信息与 git add 需按仓库规则经用户确认。
6. 完成后运行 `python .agents/skills/ticket/scripts/ticket.py check` 确保工单格式与列表一致。

## 详细验收标准

- 5xx 失败的错误信息包含状态码与响应体摘要：503 + `error code: 1102` 时，`RemoteError` 文本包含 `HTTP 503 error code: 1102`；读取响应体失败或响应体为空时，退化为只含 `HTTP <code>`，且不抛出新异常。
- 多次重试时同一次 `_post()` 调用复用首个非空摘要（响应体只能读一次，后续 `HTTPError` 响应体已消费时不得把摘要清空）。
- 4xx 仍不重试（`urlopen` 只被调用 1 次）；5xx 与传输异常最多 3 次尝试。
- 退避：最多 2 次等待（0.5s、1.5s），第 3 次尝试后不等待。
- `videosub/tests/test_sync.py` 的相关用例全部通过；测试不因真实等待而明显变慢。
- 不改变服务端错误响应格式，不增加重试次数；不改动 VZS-2/VZS-4 的范围。

## 风险与恢复方式

- 风险：`RemoteHttpTests.setUp()` 全局 mock `remote.time.sleep`，会同时屏蔽其他依赖 `time.sleep` 的代码；若某个用例需要真实等待则失效。恢复：必要时改为在具体用例内 mock。
- 风险：`_body_hint` 截断 120 字符可能截掉长响应体的关键字段；可通过手工观察真实 5xx 响应确认，若需更长摘要则后续调整 `limit`（不在本计划擅自改）。
- 风险：`hint` 复用把首个响应体摘要沿用到后续不同状态的 5xx（如先 503 空体、后 500 有体再复用空/有体逻辑）；当前实现 `_body_hint(exc) or hint` 优先取本次非空摘要，需在验收中确认。
- 恢复方式：本计划的改动均在 worktree 工作区未提交，可用 `git diff` 查看、`git checkout -- <file>` 按需回退（按规则回退前先与用户确认，且需只针对 VZS-3 的 hunk，避免连带回退 VZS-2/VZS-4 的工作区改动）。

## 待确认事项

- 当前工作区实现尚未在本计划制定阶段运行过测试，测试结果需在开发/验证阶段实际运行后记录。
- VZS-2 与 VZS-4 的工作区改动如何拆分提交（是否由各自工单分别处理）需用户确认；本计划只覆盖 VZS-3 的 `remote.py` 与 `test_sync.py` 范围。
