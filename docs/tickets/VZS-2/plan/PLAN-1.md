# PLAN-1 同步请求自报 UA 与云侧放行配置文档

- 制定时间：2026-12-24T21:50:10+08:00
- Git 基线：feature/vzs-2-sync-ua-doc@077836（tree 380016）
- 工作区：未提交修改 3 项（HEAD tree 不包含）
- 替代计划：无

## 目标与依据

让远端同步请求携带自报身份的 `zhsub/<版本>` UA，不再被 Cloudflare Bot Fight Mode 按 `Python-urllib` 客户端签名拦成 `403 error code: 1010`；并把云侧放行配置写进客户端同步文档，使部署方能照着配出放行规则。

依据：
- `docs/tickets/VZS-2/TICKET.md` 背景与 2026-12-18 联调记录：同一 `ZHSUB_SYNC_URL`、同一 Bearer token，`curl` 请求 `/sync/stat` 返回 200，`urllib` 默认 UA 返回 `403`、`error code: 1010`，鉴权与 URL 均不是原因。
- `TICKET.md` 2026-12-19 评论：`*.workers.dev` 属于 Cloudflare 托管子域，zone 级安全设置无法配置；改用自定义域名后仍需在 zone 上放行。
- 现状（本 worktree 工作区，未提交）：`videosub/services/remote.py` 已新增 `USER_AGENT = f"zhsub/{__version__}"`（版本取自 `videosub/__init__.py`，当前 `0.1.0`）并在 `_post()` 请求头写入 `"user-agent": USER_AGENT`；`videosub/tests/test_sync.py` 已有 `test_request_carries_self_identifying_user_agent`。工作区同时含 VZS-3（`_body_hint`/`_BACKOFF`/错误体摘要）与 VZS-4（`PUSH_CHUNK`/`PUSH_GAP`/`sync_remote.py`）的改动，不属于本工单范围。
- 尚未完成：`videosub/docs/sync.md` 的云侧放行配置文档（现 `## 配置与部署` 只给出 `.env` 示例与部署入口，未说明 UA、自定义域名与 WAF 规则）。

## 详细方案

1. 客户端 UA（已在工作区实现，本计划只做确认与验证，不再改动代码逻辑）：
   - `videosub/services/remote.py` 用 `from .. import __version__` 定义 `USER_AGENT = f"zhsub/{__version__}"`，`_post()` 的 `urllib.request.Request` 头里加 `"user-agent": USER_AGENT`，覆盖 `_post()` 的全部同步请求路径（`stat` / `pull` / `push` 共用）。
   - 版本号只从 `videosub/__init__.py` 取，不在别处重复写死；发版后 UA 自动随 `__version__` 变化。
   - `videosub/tests/test_sync.py` 的 `test_request_carries_self_identifying_user_agent` 断言实际请求头存在 `user-agent` 且以 `zhsub/` 开头。
2. 文档（待实施，唯一剩余改动文件 `videosub/docs/sync.md`）：
   - 在 `## 配置与部署` 下新增小节（标题如 `### Cloudflare 放行自报 UA`），位于现有 `.env` 代码块与 `videosub-cf/README.md` 部署说明之后、`## 代码与测试入口` 之前。
   - 内容要点：
     a. 现象与原因：Cloudflare Bot Fight Mode 按客户端签名拦截 `urllib` 默认的 `Python-urllib/3.x` UA，返回 `403 error code: 1010`；客户端因此统一发送自报 UA `zhsub/<版本>`（版本取 `videosub/__init__.py`）。
     b. 域名：`*.workers.dev` 是 Cloudflare 托管子域，无法为其配置 zone 级安全设置/WAF 自定义规则；需要为 Worker 绑定自定义域名（形如 `<自定义域名>` 占位，不写死具体域名），并把 `.env` 的 `ZHSUB_SYNC_URL` 指向该自定义域名（同时更新 `## 配置与部署` 里的 `.env` 示例为自定义域名占位或注明两种取值）。
     c. zone 级 WAF 自定义规则：表达式 `(http.host eq "<自定义域名>" and starts_with(lower(http.user_agent), "zhsub/"))`，动作选择放行（Skip / Allow，跳过 Bot Fight Mode 等受管安全策略），并说明在 Cloudflare 控制台的 zone → Security → WAF → Custom rules 中创建。
     d. UA 与规则的对应关系：客户端实际发送 `zhsub/<版本>`（如 `zhsub/0.1.0`），规则用 `starts_with(lower(http.user_agent), "zhsub/")` 匹配全部版本，`http.host eq "<自定义域名>"` 限定只对同步域名放行；不要用固定完整 UA 字符串，否则升级版本后规则失效。
     e. 明确不推荐的做法：不关闭整个 zone 的 Bot Fight Mode，不在 Worker 代码里绕过 Cloudflare 安全策略。
   - 只写职责、行为与限制，不写联调过程、修复轮次或具体个人域名。
   - 保持文档中文风格与现有链接格式一致；文档里的表达式用行内代码块，控制台路径与占位符清晰可替换。

## 实施步骤

1. 确认工作区中 `videosub/services/remote.py` 的 `USER_AGENT` 定义与 `_post()` 请求头、`videosub/tests/test_sync.py` 的 `test_request_carries_self_identifying_user_agent` 符合上述方案；如发现缺陷再修，不改动 VZS-3/VZS-4 相关代码。
2. 编辑 `videosub/docs/sync.md`：在 `## 配置与部署` 下新增 `### Cloudflare 放行自报 UA` 小节，按详细方案第 2 点写全 现象/原因、自定义域名与 `ZHSUB_SYNC_URL`、WAF 表达式与放行动作、UA 与表达式对应关系、`*.workers.dev` 限制、不推荐做法。
3. 同步更新 `## 配置与部署` 现有 `.env` 示例：`ZHSUB_SYNC_URL` 由 `https://videosub-cf.<account>.workers.dev` 改为自定义域名占位并保留 `workers.dev` 说明，避免文档自相矛盾。
4. 运行验证：
   - `python -m unittest videosub.tests.test_sync -v`，确认含 `test_request_carries_self_identifying_user_agent` 在内全部通过。
   - `python -m compileall -q videosub cli`，确认无语法问题。
   - 只读检查 `git diff -- videosub/docs/sync.md`，确认没有写死具体域名、没有写联调过程。
5. 提交前按规则用 `ticket.py status VZS-2 --to "Ready to Release"` 写入完成与验证说明（需用户先给提交/流转指令，本计划不自动执行）。

## 详细验收标准

- `videosub/services/remote.py`：存在 `USER_AGENT = f"zhsub/{__version__}"`，版本来源为 `videosub/__init__.py` 的 `__version__`；`_post()` 构造的请求头含 `user-agent: USER_AGENT`。
- `python -m unittest videosub.tests.test_sync -v` 通过；其中 `test_request_carries_self_identifying_user_agent` 断言 `remote.stat` 实际发出的请求头 `user-agent` 以 `zhsub/` 开头。
- `python -m compileall -q videosub cli` 通过。
- `videosub/docs/sync.md` 的 `## 配置与部署` 下存在云侧放行配置小节，且同时包含：
  - Bot Fight Mode 拦截 `Python-urllib` 默认 UA 导致 `403 error code: 1010` 的原因说明；
  - 为 Worker 绑定自定义域名、并把 `ZHSUB_SYNC_URL` 指向该域名的步骤，域名用占位符，不出现写死的具体域名；
  - WAF 自定义规则表达式 `(http.host eq "<自定义域名>" and starts_with(lower(http.user_agent), "zhsub/"))` 与放行动作（跳过受管安全策略/Bot Fight Mode）的配置说明；
  - UA `zhsub/<版本>` 与 `starts_with(lower(http.user_agent), "zhsub/")` 表达式的对应关系，并说明使用前缀匹配以兼容版本升级；
  - `*.workers.dev` 子域无法配置 zone 级规则的限制与换自定义域名的原因。
- 文档只描述行为、配置方式与限制，不含联调轮次、修复过程或私人具体域名。

## 风险与恢复方式

- 风险：文档给出 WAF 表达式写错（如漏 `lower()`、host 写死）导致照着配无法放行。—— 恢复：直接修文档表达式；验收时逐字符比对计划中的表达式。
- 风险：在文档里写死真实自定义域名，泄露个人部署信息并让规则难以复用。—— 恢复：用 `<自定义域名>` 占位，diff 检查时用 `git diff` 逐行确认。
- 风险：为验证而改动的代码混入 VZS-3/VZS-4 的在途改动，导致提交范围失控。—— 恢复：本次计划不修改 `remote.py` / `test_sync.py` / `sync_remote.py`；提交前用 `git diff` 与暂存范围检查确认只提交属于 VZS-2 的 hunk，或按用户指令拆分提交。
- 风险：用户侧实际 zone 若仍只走 `*.workers.dev`，即使客户端带 UA 也仍会被拦。—— 恢复：文档已写明必须绑定自定义域名；如无法绑定，只能在该 zone 关闭 Bot Fight Mode，这属于用户侧部署决策，不在代码内绕过。
- 恢复方式：文档改动可用 `git checkout -- videosub/docs/sync.md`（或在提交后 revert）回退；客户端改动已在工作区未提交，如需回退需用户确认后处理。

## 待确认事项

- 无阻塞性待确认。可选确认：`## 配置与部署` 的 `.env` 示例是否直接改为自定义域名占位（默认按本计划这样做），还是保留 `workers.dev` 示例并在新小节里补充自定义域名写法。
