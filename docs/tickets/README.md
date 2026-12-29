# 工单列表

## 未发布里程碑

### v0.2.0

| 工单 | 状态 | 目标版本 | 当前计划 | 标题 |
| --- | --- | --- | --- | --- |
| [VZS-1](VZS-1/TICKET.md) | Ready to Release | v0.2.0 | [PLAN-3](VZS-1/plan/PLAN-3.md) | 清理 0004 迁移保留的旧备份表 |
| [VZS-2](VZS-2/TICKET.md) | Ready to Release | v0.2.0 | [PLAN-1](VZS-2/plan/PLAN-1.md) | 远端同步请求被 Cloudflare 按客户端签名拦成 403 |
| [VZS-3](VZS-3/TICKET.md) | Ready to Release | v0.2.0 | [PLAN-1](VZS-3/plan/PLAN-1.md) | 远端同步 5xx 缺少响应体摘要与重试退避 |
| [VZS-4](VZS-4/TICKET.md) | Ready to Release | v0.2.0 | [PLAN-3](VZS-4/plan/PLAN-3.md) | 推送分页过大触发 D1 单次调用语句上限 |
| [VZS-14](VZS-14/TICKET.md) | Ready to Release | v0.2.0 | [PLAN-5](VZS-14/plan/PLAN-5.md) | 统一命令行日志格式 |
| [VZS-23](VZS-23/TICKET.md) | Ready to Release | v0.2.0 | [PLAN-3](VZS-23/plan/PLAN-3.md) | 工单评论同时记录 Agent 名与模型名 |

## 未分类

| 工单 | 状态 | 目标版本 | 当前计划 | 标题 |
| --- | --- | --- | --- | --- |
| [VZS-5](VZS-5/TICKET.md) | Ready to Dev | 未排期 | [PLAN-7](VZS-5/plan/PLAN-7.md) | D1 写入配额耗尽时的错误语义与客户端停手 |
| [VZS-6](VZS-6/TICKET.md) | ToDo | 未排期 | [PLAN-3](VZS-6/plan/PLAN-3.md) | 远端数据缺少按行清理的删除途径 |
| [VZS-7](VZS-7/TICKET.md) | ToDo | 未排期 | 无 | 拆分翻译打分模块以支持多种打分方式 |
| [VZS-8](VZS-8/TICKET.md) | ToDo | 未排期 | 无 | 支持更多 ASR 模型 |
| [VZS-9](VZS-9/TICKET.md) | ToDo | 未排期 | 无 | 增加基于 Tauri 的 PC 图形客户端 |
| [VZS-10](VZS-10/TICKET.md) | ToDo | 未排期 | 无 | 主流程改用 Rust，模型调用子流程保持 Python |
| [VZS-11](VZS-11/TICKET.md) | ToDo | 未排期 | 无 | 翻译支持线上 LLM |
| [VZS-12](VZS-12/TICKET.md) | ToDo | 未排期 | 无 | 区分通用翻译模型与语言专长翻译模型 |
| [VZS-13](VZS-13/TICKET.md) | ToDo | 未排期 | 无 | line 标识改为原文 md5 并将目标语言移入 tr 表 |
| [VZS-15](VZS-15/TICKET.md) | ToDo | 未排期 | 无 | 为同步流程补充日志 |
| [VZS-16](VZS-16/TICKET.md) | ToDo | 未排期 | 无 | 客户端数据库访问使用 ORM |
| [VZS-17](VZS-17/TICKET.md) | ToDo | 未排期 | 无 | 云端增加翻译数据查看页面与模型跳转 |
| [VZS-18](VZS-18/TICKET.md) | ToDo | 未排期 | 无 | Rust 主流程下使用 Python 库下载模型 |
| [VZS-19](VZS-19/TICKET.md) | ToDo | 未排期 | 无 | 支持本地客户端独立打包 |
| [VZS-20](VZS-20/TICKET.md) | ToDo | 未排期 | 无 | CI/CD 支持打包 Windows 本地客户端 |
| [VZS-21](VZS-21/TICKET.md) | ToDo | 未排期 | 无 | 增加 CometKiwi XL 与 CometKiwi XXL 打分模型 |
| [VZS-22](VZS-22/TICKET.md) | ToDo | 未排期 | 无 | 接入 commitlint 校验提交信息 |
| [VZS-24](VZS-24/TICKET.md) | ToDo | 未排期 | 无 | Python 接入 standard check 静态检查 |
| [VZS-25](VZS-25/TICKET.md) | ToDo | 未排期 | 无 | Rust 接入 standard check 静态检查 |
| [VZS-26](VZS-26/TICKET.md) | ToDo | 未排期 | 无 | 评估 Python 模型调用使用 NobodyWho |
| [VZS-27](VZS-27/TICKET.md) | ToDo | 未排期 | 无 | VZS-11 验收允许 LLM API 使用 LangChain |
| [VZS-28](VZS-28/TICKET.md) | ToDo | 未排期 | 无 | 增加术语表并支持固定名词译法 |
| [VZS-29](VZS-29/TICKET.md) | ToDo | 未排期 | 无 | 工单与里程碑工具改用 Rust 二进制 |
| [VZS-30](VZS-30/TICKET.md) | ToDo | 未排期 | 无 | 快速模式后序翻译模型只翻译前一模型70分以下句 |
| [VZS-31](VZS-31/TICKET.md) | ToDo | 未排期 | 无 | 本地数据库支持空译文作快速过滤且不上传云端 |
| [VZS-32](VZS-32/TICKET.md) | ToDo | 未排期 | 无 | 拖曳多文件启动时在日志中列出本次包含的全部文件 |
| [VZS-33](VZS-33/TICKET.md) | ToDo | 未排期 | 无 | 翻译程序单实例运行，重复启动自动排队 |
| [VZS-34](VZS-34/TICKET.md) | ToDo | 未排期 | 无 | 支持外置翻译机以加快翻译并多机并发翻译 |
| [VZS-35](VZS-35/TICKET.md) | ToDo | 未排期 | 无 | 本地端从云端获取同步常量（如推送分页） |
| [VZS-36](VZS-36/TICKET.md) | Ready to Release | 未排期 | [PLAN-21](VZS-36/plan/PLAN-21.md) | 循环评审技能支持计划与代码 |

## 已发布里程碑

### v0.1.0

无。
