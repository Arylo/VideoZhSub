# VZS-27 VZS-11 验收允许 LLM API 使用 LangChain

- 状态：ToDo
- 目标版本：未排期
- 当前计划：无

## 背景

VZS-11 要让翻译支持线上 LLM，其验收标准目前只描述线上模型可完成翻译、配置与凭据管理、错误提示以及接入保存/打分/择优/同步流程，并未限定 LLM API 的调用方式。需求方提出：VZS-11 的验收允许 LLM API 使用 LangChain 实现。

## 目标

明确 VZS-11 的验收接受以 LangChain 作为线上 LLM API 的调用方式，使 VZS-11 在制定计划与实现时可选择 LangChain，不因采用 LangChain 而被视为不符合验收。

## 预期范围

### 包含

- 在 VZS-11 的计划与验收口径中记录：使用 LangChain 调用线上 LLM API 属于可接受的实现方式。
- 使用 LangChain 的实现仍需满足 VZS-11 原有的全部验收要求，包括凭据不进入日志与同步、失败或未配置时有明确错误、译文进入既有流程。

### 不包含

- 不强制 VZS-11 必须使用 LangChain，其他满足验收的调用方式仍然允许。
- 不改变 VZS-11 的目标与范围，不扩展线上 LLM 的用途。
- 不在本单实现线上 LLM 调用或确定具体服务商与模型。

## 验收标准

- VZS-11 的计划或验收说明中明确写入：LLM API 可以使用 LangChain 实现。
- 验收 VZS-11 时，以 LangChain 实现调用层且满足其原有验收标准的方案可通过。

## 关联

- 前置工单：无
- 关联工单：VZS-11、VZS-24（Python standard check）
- 参考资料：`docs/tickets/VZS-11/TICKET.md`、[LangChain 文档](https://docs.langchain.com/)

## Comments

### deepseek-flash 2026-12-21T14:36:10+08:00

基于 develop@8f7786（tree be2dd9）

按用户 2026-12-21 需求建单：VZS-11 的验收中，LLM API 可以使用 LangChain；只记录验收口径，未修改 VZS-11 正文，未制定计划。
