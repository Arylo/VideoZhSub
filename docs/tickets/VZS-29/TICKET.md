# VZS-29 工单与里程碑工具改用 Rust 二进制

- 状态：ToDo
- 目标版本：未排期
- 当前计划：无

## 背景

当前工单与里程碑文件的创建和修改由 Python 实现：`.agents/skills/ticket/scripts/ticket.py`、`.agents/skills/milestone/scripts/milestone.py` 及共享的 `.agents/skills/ticket_core.py`；`ticket`、`milestone` skill 要求使用项目的 Python 环境运行，并依赖 `filelock`。需求方要求工单文件和里程碑文件的增改不再使用 Python，改用 Rust 实现，并由 skill 直接调用编译出的二进制文件。

## 目标

用 Rust 实现工单与里程碑工具，以编译后的二进制文件提供现有 CLI 能力；skill 直接调用该二进制完成工单、里程碑及其列表的创建、修改与校验，不再经过 Python。

## 预期范围

### 包含

- 将 `ticket` 与 `milestone` 两套 CLI 的工单、计划、评论、状态、版本、正文修订、列表刷新与校验等操作改用 Rust 实现，覆盖现有全部子命令。
- skill 直接调用 Rust 二进制文件，说明二进制的位置与获取或构建方式，不再要求 Python 运行环境。
- 保持现有工单、计划、里程碑、工单列表的格式与规则不变：编号、模板、元数据、评论、Git 基线、状态流转、校验、锁、原子写入、失败回滚与工单列表自动刷新。
- 同步迁移或补齐 Rust 测试，更新 skill、协作规则与 CI 中的入口引用。

### 不包含

- 不改变工单、计划、里程碑的格式、命名、编号、状态机与业务规则。
- 不改动现有工单与里程碑的记录内容（校验或刷新所需、由 CLI 生成的变更除外）。
- 不涉及主流程、模型调用等业务代码的 Rust 迁移（VZS-10）。
- 不要求移除项目其他部分的 Python 运行时或依赖。

## 验收标准

- `ticket` 与 `milestone` skill 中的命令直接调用编译后的二进制文件，不再通过 Python（含 `python`、`python -m` 或 Python 包装脚本）创建或修改工单、计划和里程碑文件。
- 在没有 Python 的环境中，该二进制可完成工单新建、计划、评论、状态流转、目标版本变更、正文修订、列表同步与刷新、校验，以及里程碑新建、计划、状态流转、发布联动、工单清单同步与校验；生成结果符合现有格式与规则。
- 关键行为保持一致：评论与 Git 基线、编号分配、状态流转限制、并发锁、原子写入与失败回滚、工单列表刷新与校验退出码。
- 自动化测试与 CI 覆盖 Rust 实现并通过；skill、规则文档与 CI 不再引用 Python 版工单与里程碑脚本。

## 关联

- 关联工单：VZS-10（主流程改用 Rust）、VZS-23（工单评论记录 Agent 名与模型名）、VZS-25（Rust 接入 standard check）
- 参考资料：`.agents/skills/ticket/scripts/ticket.py`、`.agents/skills/milestone/scripts/milestone.py`、`.agents/skills/ticket_core.py`、`.github/workflows/ci.yml`

## Comments

### deepseek-flash 2026-12-22T23:35:48+08:00

基于 develop@0cef31（tree 51f8f5）

按用户 2026-12-22 需求建单：工单文件、里程碑文件的增改不用 Python，改用 Rust，skill 直接调用其二进制文件。当前只记录需求，未制定计划，目标版本未排期。
