# VZS-2 远端同步请求被 Cloudflare 按客户端签名拦成 403

- 状态：ToDo
- 目标版本：未排期
- 当前计划：无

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
