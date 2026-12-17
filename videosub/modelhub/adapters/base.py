"""适配器基类：一个模型一个适配器，静态信息来自同名 .json，这里只管**行为**。

四个方法（子类按需覆写，默认抛 NotImplementedError，谁缺了立刻能看出来）：
    resolve()                    本机路径（委托 modelhub.resolve）
    fetch(log, dry_run, force)   下载（force 时覆盖已有模型）
    load(cfg, **kw)              加载（llama.cpp 会话 / 模型目录 / 评分模型 …）
    call(obj, ...)               用它干活（翻译、打分 …）
"""

from __future__ import annotations

from typing import Any

from .. import catalog, resolve


class Adapter:
    """所有适配器的基类。子类只需要覆写自己关心的那几个方法。"""

    def __init__(self, name: str):
        self.name = catalog.canonical(name) or str(name)
        self.meta = catalog.meta(self.name) or {}

    # ── 静态信息（都来自同名 .json，代码里不重复写） ────────────────────────
    @property
    def label(self) -> str:
        return self.meta.get("label", self.name)

    @property
    def roles(self) -> list[str]:
        return list(self.meta.get("roles", ["translate"]))

    @property
    def role(self) -> str:
        """主角色（数组第一个）。"""
        return self.roles[0]

    def has_role(self, role: str) -> bool:
        return role in self.roles

    @property
    def status(self) -> str:
        return self.meta.get("status", "ok")

    def __repr__(self) -> str:
        return f"<Adapter {self.name} ({','.join(self.roles)})>"

    # ── 四个行为 ───────────────────────────────────────────────────────────
    def resolve(self):
        """本机真实路径（None = 缺失）。"""
        return resolve.resolve(self.name)

    def fetch(self, log=print, dry_run: bool = False, force: bool = False) -> bool:
        raise NotImplementedError(f"{self.name}: 这个模型不支持自动下载（fetch）")

    def load(self, cfg: dict, **kw) -> Any:
        raise NotImplementedError(f"{self.name}: 不知道怎么加载（load）")

    def call(self, obj, *args, **kw) -> Any:
        raise NotImplementedError(f"{self.name}: 不知道怎么调用（call）")

    # ── 各角色的入口（子类覆写；基类一律 强调未实现）──
    # 返回值类型各家不同（pcm/段/分数…），基类只声明接口存在。
    def transcribe(self, *args, **kw) -> Any:
        raise self._missing("transcribe")

    def align(self, *args, **kw) -> Any:
        raise self._missing("align")

    def slices(self, *args, **kw) -> Any:
        raise self._missing("slices")

    def speech_chunks(self, *args, **kw) -> Any:
        raise self._missing("speech_chunks")

    def translate(self, *args, **kw) -> Any:
        raise self._missing("translate")

    def score(self, *args, **kw) -> Any:
        raise self._missing("score")

    def _missing(self, what: str) -> SystemExit:
        """基类接口被直接调用：说明这个模型自己没写适配器文件。"""
        return SystemExit(
            f"[错误] {self.label} 没有实现 {what}：它的行为应写在 "
            f"videosub/modelhub/adapters/{catalog.slug(self.name) or self.name}.py")
