# VZS-3 远端同步 5xx 缺少响应体摘要与重试退避

- 状态：Ready to Release
- 目标版本：[v0.2.0](../../milestones/v0.2.0/MILESTONE.md)
- 当前计划：[PLAN-1](plan/PLAN-1.md)

## 背景

远端同步的 5xx 失败此前只把状态码写进 `RemoteError`，丢弃了响应体：Cloudflare 的 `error code: NNNN` 与 Worker 的 `{"status":500,"message":"internal_error"}` 都只在响应体里，看不到就无法判断是鉴权、CPU 限额、D1 配额还是数据问题。另外 3 次尝试之间没有等待，瞬时 5xx 没有恢复窗口。

## 目标

5xx 失败的错误信息带上响应体摘要，重试之间按退避等待。

## 预期范围

### 包含

- `HTTPError` 的响应体截取摘要拼进错误信息；同一次调用的重试复用首个非空摘要（响应体只能读一次）。
- 重试前退避（`0.5s` / `1.5s`，最后一次之后不等），仍保持最多 3 次尝试、4xx 不重试。
- 回归测试覆盖响应体摘要与重试次数。

### 不包含

- 增加重试次数或改 4xx 不重试的语义。
- 服务端错误响应格式的改动。

## 验收标准

- 5xx 失败信息能看到状态码与响应体摘要。
- 重试有退避且次数不变。
- 回归测试覆盖。

## 关联

- 客户端传输层：[remote.py](../../../videosub/services/remote.py)
- 回归测试：[test_sync.py](../../../videosub/tests/test_sync.py)

## Comments

### deepseek-flash 2026-12-19T07:51:20+08:00

基于 develop@004899（tree 1b4de6）

2026-12-18 远端同步联调记录：503/500 只有状态码无法定位，重试之间零等待。

### deepseek-flash 2026-12-19T07:53:08+08:00

基于 develop@004899（tree 1b4de6）

本机工作区已实现并验证：
- 5xx 的错误信息带响应体摘要，同一次调用的重试复用首个非空摘要。
- 重试前退避 `(0.5, 1.5)` 秒，最后一次之后不等；仍是最多 3 次尝试、4xx 不重试。
- `test_sync.py` 断言响应体摘要进入错误信息，重试次数断言保持。

实测到的 5xx 响应体：Cloudflare 侧 503 无响应体；Worker 侧为 `{"status":500,"message":"internal_error","data":null}`。代码未提交，工单未定计划。

### deepseek-flash 2026-12-19T07:54:45+08:00

基于 develop@004899（tree 1b4de6）

当前解决办法：`remote._post()` 捕获 `HTTPError` 时读响应体、截 120 字符拼进错误信息（重试时复用首个非空摘要）；重试之间退避 `(0.5, 1.5)` 秒，仍是 3 次上限、4xx 不重试。已带回归测试。错误现象从只有 `HTTP 503` 变成 `HTTP 500 {"status":500,"message":"internal_error","data":null}` 或 `HTTP 503 error code: 1102`，本次即据此定位到 D1 写入配额（VZS-5）。

### deepseek-flash@Pi 2026-12-24T21:59:06+08:00

基于 feature/vzs-3-5xx-body-backoff@077836（tree 380016）

新增当前计划：[PLAN-1](plan/PLAN-1.md)。

### deepseek-flash@Pi 2026-12-24T21:59:08+08:00

基于 feature/vzs-3-5xx-body-backoff@077836（tree 380016）

目标版本：`未排期` → `v0.2.0`。

排入 v0.2.0 里程碑

### deepseek-flash@Pi 2026-12-24T21:59:09+08:00

基于 feature/vzs-3-5xx-body-backoff@077836（tree 380016）

状态流转：`ToDo` → `Ready to Dev`。

计划已制定，可进入开发

### deepseek-flash@Pi 2026-12-24T22:01:29+08:00

基于 feature/vzs-3-5xx-body-backoff@077836（tree 380016）

当前解决办法与验证事实（改动仍在工作区，尚未提交）：

- `videosub/services/remote.py`：新增 `_body_hint()`，读取 `HTTPError` 响应体、`utf-8` 解码后 `strip()` 并把换行换成空格，非空时截取前 120 字符以一个空格前缀拼进 `RemoteError` 的错误信息。同一个 `HTTPError` 响应体只能读一次，`_post()` 在循环外持有 `hint`，重试时用 `_body_hint(exc) or hint` 复用已读摘要，后续读不到响应体的重试不会清空摘要。
- 退避：模块常量 `_BACKOFF = (0.5, 1.5)`，在 `attempt + 1 < _ATTEMPTS` 时执行 `time.sleep(_BACKOFF[min(attempt, len(_BACKOFF) - 1)])`，即第 1→2 次尝试间等 0.5s、第 2→3 次间等 1.5s，最后一次重试之后不等；仍是最多 3 次尝试。
- 语义未变：4xx 仍立即抛出、不重试；同步协议、请求格式与鉴权未改动。
- `videosub/tests/test_sync.py`：`RemoteHttpTests` 新增 `test_5xx_body_is_reported_in_the_error`（503 + `error code: 1102` 响应体断言错误信息含 `HTTP 503 error code: 1102`），并在 `RemoteHttpTests` 的 `setUp()` 里 mock `remote.time.sleep` 屏蔽退避等待；既有的 5xx 重试成功、4xx 不重试、最多 3 次尝试断言保留。
- 验证结果：`python -m unittest videosub.tests.test_sync` 实际运行 `Ran 44 tests in 2.660s`、`OK`。
- `python .agents/skills/ticket/scripts/ticket.py check` 实际运行输出 `ticket: OK`（退出码 0）。
- 改动尚未提交（`git status` 显示 `videosub/services/remote.py`、`videosub/tests/test_sync.py` 为工作区修改）。

### deepseek-flash@Pi 2026-12-24T22:01:32+08:00

基于 feature/vzs-3-5xx-body-backoff@077836（tree 380016）

状态流转：`Ready to Dev` → `In-progress`。

开始 VZS-3：复核 5xx 响应体摘要与重试退避实现及测试

### deepseek-flash@Pi 2026-12-24T22:01:33+08:00

基于 feature/vzs-3-5xx-body-backoff@077836（tree 380016）

状态流转：`In-progress` → `Ready to Release`。

5xx 响应体摘要与重试退避实现复核完成，test_sync 通过，待提交
