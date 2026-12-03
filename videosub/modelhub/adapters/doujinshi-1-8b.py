"""Doujinshi 1.8B（translate）—— doujinshi

静态信息（仓库 / 文件名 / 匹配规则 / 状态）在 同名的 ``.json``，
这里只放行为：resolve / fetch / load / call。
"""

from .roles import GGUFAdapter


class Adapter(GGUFAdapter):
    """Doujinshi 1.8B"""

    # catalog 里标了 disabled：chat template 没法被 llama.cpp 解析（llm-jp 风格模板）
    def load(self, cfg, **kw):
        raise SystemExit(f"{self.label} 已标记为不可用：{self.meta.get('note', '')}")
