# 约束索引

本目录按类别分目录，每条约束一个文件。新增、删除、改名或调整类别时同步更新本索引。

## planning

- [确认计划不等于批准执行](planning/plan-confirmation-not-execution.md)：确认计划或回答决策点后仍停在计划阶段，等待明确指令。
- [动手前先说明改法](planning/plan-before-action.md)：先说明改哪些文件、怎么改、怎么验证。
- [分批任务每批停下汇报](planning/batch-stop-and-report.md)：每批结束停下汇报并等确认。
- [计划文档](planning/plan-documents.md)：工单与里程碑计划的位置、结构、验收与更新规则。

## tickets

- [工单位置与命名](tickets/ticket-layout.md)：工单目录、正文和计划目录的固定位置与命名。
- [工单列表](tickets/ticket-list.md)：`docs/tickets/README.md` 的字段、自动刷新与校验。
- [工单正文](tickets/ticket-format.md)：`TICKET.md` 的固定结构与大体验收要求。
- [工单 Comments](tickets/ticket-comments.md)：评论的固定格式、来源与 Git 基线，以及自动追加时机。
- [工单状态](tickets/ticket-status.md)：五态定义、流转条件、提交前流转到 Ready to Release 与评论要求。
- [工单操作使用 ticket skill](tickets/ticket-operations.md)：工单写操作使用 ticket CLI；check 做机械校验。

## milestones

- [里程碑](milestones/milestone-documents.md)：版本三态、由目标版本派生的工单清单，以及 milestone CLI 与校验。
- [SQL 备份旧表必须建单删除](milestones/sql-backup-old-table-ticket.md)：里程碑的 SQL 迁移备份了旧表，就要新增工单跟踪删除。
- [里程碑的更新日志](milestones/changelog.md)：未发布时维护在里程碑目录的 CHANGELOG.md，每完成一个工单更新，不写入工单评论；发布时才写入根目录并冻结。

## docs

- [说明只写职责、行为与限制](docs/docs-describe-behavior.md)：不把修复过程、开发轮次或纠错叙述写进注释和文档。
- [README 只维护稳定索引](docs/readme-index.md)：README 不逐条列举具体工单、里程碑及其计划与状态。

## git

- [commit message 必须先二次确认](git/git-commit-message-confirm.md)：贴文件范围和完整 message 等确认。
- [git add 默认禁止](git/git-add-forbidden.md)：不自行 add，除非明确说可以。
- [git commit 确认后直接执行](git/git-commit-after-confirm.md)：确认后用 `git commit -F` 提交，不再询问。
- [其它改变仓库状态的操作先经同意](git/git-other-state-changes-confirm.md)：`git config user.*`、push、reset 等先确认。
- [git 缺提交身份时由我设置](git/git-missing-identity.md)：只把要执行的命令告诉用户。
- [回退或撤销前先确认](git/git-revert-confirm.md)：先给命令和影响范围，确认后再执行。

## waiting

- [单次等待最多 180 秒](waiting/wait-timeout-max-180.md)：需要更长必须先说明原因。
- [等待时长按日志估算](waiting/wait-duration-estimate.md)：先给预估区间，上限 180 秒。
- [超时后不盲目重试](waiting/wait-timeout-no-blind-retry.md)：先看日志和进度，分清慢与卡死。
- [长任务分步并输出进度](waiting/wait-long-task-progress.md)：不要一条命令跑完整套流程。

## ownership

- [约束与文档按范围归属](ownership/rule-scopes.md)：全局规则/总览的放置；文档与测试约束归子项目。
- [只在子项目生效的约束放在子项目的 rules 下](ownership/subproject-constraint-placement.md)：这类约束不放根规则目录。

## commit

- [按 Conventional Commits 写提交信息](commit/commit-conventional.md)：`type`/`scope` 用英文，正文记录这次做了什么。
- [第一行说清输入、输出或关键特性](commit/commit-subject.md)：≤ 72 字符，不用看不出动作的词。
- [正文分条列实质改动](commit/commit-body.md)：写做了什么、对外可见的行为变化。
- [正文不写架构约定和逐文件清单](commit/commit-body-content.md)：不写目录介绍、检查清单或「哪个文件改了什么」。
- [代码首次提交不写修复类和 BREAKING CHANGE](commit/commit-first-commit.md)：该代码首次提交没有上一版可比。
- [提交前跑验证](commit/commit-validation.md)：`compileall`、各入口 `--help`、相关冒烟。
- [提交前只读检查文件范围](commit/commit-scope-check.md)：确认没带入半成品、`.env`、模型权重、字幕产物。
