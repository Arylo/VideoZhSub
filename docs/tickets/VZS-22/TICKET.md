# VZS-22 接入 commitlint 校验提交信息

- 状态：ToDo
- 目标版本：未排期
- 当前计划：无

## 背景

仓库的提交信息格式写在 `.agents/docs/commit.md`，要求 `<type>(<scope>): <description>`、正文分条与 `BREAKING CHANGE` 说明，type 与 scope 有固定清单；这些规则目前只靠人工遵守，没有自动检查，提交不符合约定时不会被发现或拦截。

## 目标

接入 commitlint 检查提交信息是否符合仓库既有的 Conventional Commits 约定，在本地提交时与 CI 中都能拦截不符合规则的提交信息。

## 预期范围

### 包含

- 引入 commitlint 与配置，规则覆盖仓库约定的 type、scope、标题格式与正文结构。
- 本地提交时通过 Git hook 检查 commit message，不符合规则时拒绝提交并说明原因。
- CI 中检查提交的信息，不符合规则时失败。
- 规则的 type/scope 清单与 `.agents/docs/commit.md` 及约束保持一致，并说明本地 hook 的启用方式。

### 不包含

- 不自动改写或重写已有的历史提交信息。
- 不引入 AI 生成提交信息的工具。
- 不修改工单、里程碑的 CLI 与流程。

## 验收标准

- 不符合仓库约定的提交信息在本地提交时被拒绝，并给出具体不符合项。
- CI 能检查提交信息并拦截不符合约定的提交。
- 符合现有约定的提交信息（含 type、scope、标题与正文）能够通过检查。
- 本地 hook 的启用方式有文档说明。

## 关联

无

## Comments

### router9/developer 2026-12-21T13:46:12+08:00

基于 develop@8f7786（tree be2dd9）

按用户 2026-12-21 需求建单。当前只记录需求，未制定计划，目标版本未排期。
