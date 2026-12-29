# loop-review 脚本维护约定

本目录是计划选择脚本的实现。四个独立实现 `select_plan.py`、`select_plan.js`、`select_plan.sh`、`select_plan.ps1` 共享同一契约；`select_plan.bat` 只转发同目录的 `select_plan.ps1` 并透传退出码。

唯一规范是 [SKILL.md](../SKILL.md) 的「1.5 计划选择脚本」。`tests/test_select_plan.py` 只是这套契约的可执行验证，不在这里或测试里复制第二套规则；README 和 SKILL 的调用示例、退出码说明必须与契约一致。

## 同步修改

修改任一 `select_plan.*`（包括等价重构、注释或格式改动）、选择契约、测试，或 README 中的脚本用法时，必须在同一次改动中检查并同步：

- 四份独立实现的行为与输出含义保持一致；不要只改其中一种语言。
- `.bat` 仍只薄转发 `.ps1`，不新增选择逻辑，退出码保持透传。
- `tests/test_select_plan.py` 覆盖变化后的契约；当前可用的 Python、Node.js、Bash 实现全部通过同一套用例。
- `SKILL.md` 的 1.5 契约、计划模式的调用说明，以及 `README.md` 的调用示例和退出码说明。
- 现行交付物（四份实现、`.bat`、测试、`SKILL.md`、`README.md`）不保留已移除的旧评审入口链接或旧触发词；历史计划、工单与评论的原文保留，不计入现行引用。

缺少某运行时（例如没有 PowerShell 或不是 Windows）时，共享测试可以跳过对应实现，但结束汇报必须列出未实机验证的运行时，不能把 skipped 当通过。不要为了省事在一份实现里调用另一份实现：除 `.bat` 外它们是独立入口，方便在对应平台不用额外解释器也能运行。
