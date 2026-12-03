"""LFM2.5-8B-A1B abliterated（translate）—— lfm25_heretic

静态信息（仓库 / 文件名 / 匹配规则 / 状态）在 同名的 ``.json``，
这里只放行为：resolve / fetch / load / call。
"""

from .roles import GGUFAdapter


class Adapter(GGUFAdapter):
    """LFM2.5-8B-A1B abliterated"""

    # catalog 里标了 disabled：thinking 模型（先输出 <think> 推理），逐行字幕不划算且拿不到译文
    def load(self, cfg, **kw):
        raise SystemExit(f"{self.label} 已标记为不可用：{self.meta.get('note', '')}")
