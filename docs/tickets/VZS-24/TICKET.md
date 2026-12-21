# VZS-24 Python 接入 standard check 静态检查

- 状态：ToDo
- 目标版本：未排期
- 当前计划：无

## 背景

Node 侧已配置 lint 与类型检查（formatter、oxlint、type-check），而 Python 代码在 CI 中只有 `compileall`、工单/里程碑校验和单元测试，缺少对格式、静态问题与类型的统一检查，风格与可维护性只能依赖人工评审。

## 目标

为仓库 Python 代码引入与 Node 侧对等的 standard check：格式检查、静态检查与类型检查，并提供统一入口，在 CI 中执行并在违规时失败。

## 预期范围

### 包含

- 引入 Python 格式、静态 lint 与类型检查的工具及配置，使检查可重复执行。
- 将 Python standard check 接入项目统一检查入口和 GitHub Actions，违规时使流水线失败。
- 修正现有 Python 代码中违反检查的问题，使新增检查在现有代码上通过。
- 在开发文档中说明检查入口与修复方式。

### 不包含

- 不改变现有 CLI 与业务行为，不削弱现有单元测试和工单、里程碑校验。
- 不引入 Rust 检查：仓库当前没有 Rust 代码，后续引入 Rust 主流程时另行建单。

## 验收标准

- Python 代码可通过统一入口运行 standard check，覆盖格式、静态 lint 与类型检查；检查不通过时命令返回失败。
- CI 执行该检查，违规代码会被拦截；现有 Python 代码在合入时全部通过。
- 工具与配置随仓库维护，并在文档中说明使用方式。

## 关联

- 前置工单：无
- 关联工单：VZS-10（Rust 主流程，目前尚无 Rust 代码）
- 参考资料：`.github/workflows/ci.yml`、根 `package.json` 的 lint 脚本

## Comments

### deepseek-flash 2026-12-21T14:18:51+08:00

基于 develop@8f7786（tree be2dd9）

按用户 2026-12-21 需求建单：Python 也需要 standard check；仓库当前没有 Rust 代码，暂不建 Rust 检查工单。
