"""Rinna 3.6B（translate）—— rinna

静态信息（仓库 / 文件名 / 匹配规则 / 状态）在 同名的 ``.json``，
这里只放行为：resolve / fetch / load / call。
"""

from .roles import GGUFAdapter


class Adapter(GGUFAdapter):
    """Rinna 3.6B"""

    # catalog 里标了 disabled：gpt-neox 架构加载失败（llama_model_load_from_file）
    def load(self, cfg, **kw):
        raise SystemExit(f"{self.label} 已标记为不可用：{self.meta.get('note', '')}")
