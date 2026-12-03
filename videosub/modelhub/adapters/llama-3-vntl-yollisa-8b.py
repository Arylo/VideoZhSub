"""Llama-3 VNTL Yollisa 8B（translate）—— yollisa

静态信息（仓库 / 文件名 / 匹配规则 / 状态）在 同名的 ``.json``，
这里只放行为：resolve / fetch / load / call。
"""

from .roles import GGUFAdapter


class Adapter(GGUFAdapter):
    """Llama-3 VNTL Yollisa 8B"""

    # catalog 里标了 disabled：只会输出英文（VNTL 模型以英/越为中心），做中文字幕用不上
    def load(self, cfg, **kw):
        raise SystemExit(f"{self.label} 已标记为不可用：{self.meta.get('note', '')}")
