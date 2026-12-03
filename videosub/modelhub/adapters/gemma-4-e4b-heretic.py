"""Gemma-4-E4B Heretic（translate）—— gemma4_e4b

静态信息（仓库 / 文件名 / 匹配规则 / 状态）在 同名的 ``.json``，
这里只放行为：resolve / fetch / load / call。
"""

from .roles import GGUFAdapter


class Adapter(GGUFAdapter):
    """Gemma-4-E4B Heretic"""

    # catalog 里标了 disabled：gemma4 架构这个 llama.cpp 版本还不支持（加载失败）
    def load(self, cfg, **kw):
        raise SystemExit(f"{self.label} 已标记为不可用：{self.meta.get('note', '')}")
