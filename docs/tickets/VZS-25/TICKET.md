# VZS-25 Rust 接入 standard check 静态检查

- 状态：ToDo
- 目标版本：未排期
- 当前计划：无

## 背景

Node 与 Python 已有或正在补齐 lint 与类型检查，而仓库尚无 Rust 代码的 standard check。按 VZS-10 的计划，主流程后续将迁移到 Rust，届时应与 Node、Python 一样对代码格式、静态问题和类型进行统一检查，避免 Rust 代码只能依赖人工评审。

## 目标

Rust 代码接入 standard check：格式检查、静态 lint 与类型检查可重复执行，并提供统一入口、接入 CI，违规时失败。

## 预期范围

### 包含

- 为 Rust 工程配置格式检查、lint 与编译/类型检查工具及配置（如 rustfmt、clippy、cargo check 等）。
- 将 Rust standard check 接入项目统一检查入口与 GitHub Actions，违规时使流水线失败。
- 在 Rust 代码落地时修正现有违规，使检查可通过。
- 在开发文档中说明检查入口与修复方式。

### 不包含

- 不在本单实现 VZS-10 的 Rust 主流程或新建 Rust 工程本身。
- 不修改 Node、Python 现有检查规则。
- 不约定 Rust 具体技术栈选型，选型由 VZS-10 决定。

## 验收标准

- 仓库 Rust 工程可通过统一入口运行 standard check，覆盖格式、静态 lint 与类型检查；检查不通过时命令返回失败。
- CI 在存在 Rust 代码时执行该检查并拦截违规改动。
- 工具与配置随仓库维护，并同步文档说明。

## 关联

- 前置工单：无（检查随 VZS-10 的 Rust 工程落地后生效）
- 关联工单：VZS-10、VZS-24（Python standard check）
- 参考资料：`.github/workflows/ci.yml`

## Comments

### deepseek-flash 2026-12-21T14:28:45+08:00

基于 develop@8f7786（tree be2dd9）

按用户 2026-12-21 需求建单：Rust 代码也需要 standard check（格式、静态 lint、类型检查）；当前仓库尚无 Rust 代码，随 VZS-10 的 Rust 主流程落地生效。
