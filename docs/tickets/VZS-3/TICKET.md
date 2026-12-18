# VZS-3 远端同步 5xx 缺少响应体摘要与重试退避

- 状态：ToDo
- 目标版本：未排期
- 当前计划：无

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
