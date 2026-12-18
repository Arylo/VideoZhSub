# 加引擎的方式

加引擎 = 在 `modelhub/adapters/` 放一对 `.json` + `.py`（`roles` 决定它参与哪些环节，`options`/`prompt`/`aliases`/`status` 都写在 json 里），然后 `python -m videosub.modelhub db sync`；**没有引擎清单文件**，模型表扫出来就是清单。
