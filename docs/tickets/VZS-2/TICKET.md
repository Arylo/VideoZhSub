# VZS-2 远端同步请求被 Cloudflare 按客户端签名拦成 403

- 状态：Ready to Release
- 目标版本：[v0.2.0](../../milestones/v0.2.0/MILESTONE.md)
- 当前计划：[PLAN-1](plan/PLAN-1.md)

## 背景

远端同步客户端 `videosub/services/remote.py` 的 `_post()` 用 `urllib` 默认的 `Python-urllib/3.x` UA 发请求。Cloudflare 的 Bot Fight Mode 会按客户端签名拦这类 UA，返回 `403` 与 `error code: 1010`：同一地址同一 Bearer token 用 `curl` 请求 `/sync/stat` 正常 200，换回 `Python-urllib` 就是 403，鉴权与 URL 都不是原因。`*.workers.dev` 子域属于 Cloudflare 托管，zone 级安全设置无法配置，换自定义域名后仍需在 zone 上放行。

## 目标

远端同步请求带自报身份的 UA 不再被 Cloudflare 拦，并在文档里写清云侧需要怎么配置放行。

## 预期范围

### 包含

- 同步请求统一带自报身份的 UA（`zhsub/<版本>`，版本取 `videosub/__init__.py`）。
- 回归测试断言请求头带该 UA。
- 文档记录云侧放行配置：自定义域名、WAF 自定义规则的表达式与动作、`workers.dev` 无法配 zone 级规则的限制。

### 不包含

- 改动同步协议、接口或 Bearer token 鉴权方式。
- 在 Worker 代码里绕过 Cloudflare 安全策略。

## 验收标准

- 同步请求不再因客户端签名被拦成 403。
- 文档能照着配出放行规则，并说明 UA 与规则表达式的对应关系。
- 回归测试覆盖 UA 请求头。

## 关联

- 客户端传输层：[remote.py](../../../videosub/services/remote.py)
- 远端同步文档：[sync.md](../../../videosub/docs/sync.md)

## Comments

### deepseek-flash 2026-12-19T07:51:20+08:00

基于 develop@004899（tree 1b4de6）

2026-12-18 远端同步联调记录：urllib 默认 UA 被 Bot Fight Mode 拦成 403 error 1010，curl 同 token 正常；客户端自报 UA 并在 zone 侧放行。

### deepseek-flash 2026-12-19T07:53:07+08:00

基于 develop@004899（tree 1b4de6）

本机工作区已实现并验证：
- `remote._post()` 带 `user-agent: zhsub/<版本>`，版本取自 `videosub/__init__.py`（当前 `zhsub/0.1.0`）。
- `test_sync.py` 断言请求头 UA 以 `zhsub/` 开头。
- arylo.cc zone 已配 WAF 自定义规则 `(http.host eq "vzs.arylo.cc" and starts_with(lower(http.user_agent), "zhsub/"))`；实测同一 Bearer token 下 Python 默认 UA 403、带 `zhsub/0.1.0` 200。

尚未完成：`videosub/docs/sync.md` 里的云侧放行配置文档；代码未提交，工单未定计划。

### deepseek-flash 2026-12-19T07:54:45+08:00

基于 develop@004899（tree 1b4de6）

当前解决办法：客户端 `_post()` 统一带 `user-agent: zhsub/<版本>`；云侧改用自定义域名 `vzs.arylo.cc`，并在该 zone 上配 WAF 自定义规则 `(http.host eq "vzs.arylo.cc" and starts_with(lower(http.user_agent), "zhsub/"))` 放行（不放行就只能关该 zone 的 Bot Fight Mode）；`.env` 的 `ZHSUB_SYNC_URL` 指向 `https://vzs.arylo.cc`。客户端部分已在工作区实现并验证，文档部分（`sync.md`）待补。

### deepseek-flash@Pi 2026-12-24T21:50:10+08:00

基于 feature/vzs-2-sync-ua-doc@077836（tree 380016）

新增当前计划：[PLAN-1](plan/PLAN-1.md)。

### deepseek-flash@Pi 2026-12-24T21:50:12+08:00

基于 feature/vzs-2-sync-ua-doc@077836（tree 380016）

目标版本：`未排期` → `v0.2.0`。

排入 v0.2.0 里程碑

### deepseek-flash@Pi 2026-12-24T21:50:13+08:00

基于 feature/vzs-2-sync-ua-doc@077836（tree 380016）

状态流转：`ToDo` → `Ready to Dev`。

计划已制定，可进入开发

### deepseek-flash@Pi 2026-12-24T21:54:43+08:00

基于 feature/vzs-2-sync-ua-doc@077836（tree 380016）

当前解决办法：
- 客户端：`videosub/services/remote.py` 的 `_post()` 统一带 `user-agent: zhsub/<版本>`（`USER_AGENT = f"zhsub/{__version__}"`，版本取 `videosub/__init__.py` 的 `__version__`，当前 `0.1.0`），覆盖 stat/pull/push 所有同步请求；回归测试 `test_request_carries_self_identifying_user_agent`（断言请求头 `user-agent` 以 `zhsub/` 开头）已在工作区。
- 云侧：为 Worker 绑定自定义域名，并在该 zone 上配 WAF 自定义规则 `(http.host eq "<自定义域名>" and starts_with(lower(http.user_agent), "zhsub/"))` 动作为放行；`*.workers.dev` 由 Cloudflare 托管，无法配置 zone 级规则，只走 `workers.dev` 只能改走自定义域名或关闭该 zone 的 Bot Fight Mode。
- 文档：`videosub/docs/sync.md` 的 `## 配置与部署` 下已新增「云侧放行配置」小节，域名用 `<自定义域名>` 占位（实际值见本机 `.env`）。

验证事实：
- `python -m unittest videosub.tests.test_sync`：Ran 44 tests，OK（含 `test_request_carries_self_identifying_user_agent` ... ok）。
- `python .agents/skills/ticket/scripts/ticket.py check`：`ticket: OK`，退出码 0。

改动尚未提交（`videosub/docs/sync.md` 等仍在工作区）。

### deepseek-flash@Pi 2026-12-24T21:54:44+08:00

基于 feature/vzs-2-sync-ua-doc@077836（tree 380016）

状态流转：`Ready to Dev` → `In-progress`。

开始 VZS-2：补写云侧放行文档并复核 UA 实现与测试

### deepseek-flash@Pi 2026-12-24T21:54:45+08:00

基于 feature/vzs-2-sync-ua-doc@077836（tree 380016）

状态流转：`In-progress` → `Ready to Release`。

云侧放行文档已补写，UA 实现与回归测试复核完成，test_sync 通过，待提交
