"""Hy-MT3 1.8B（translate）—— hy_mt

静态信息（仓库 / 文件名 / 匹配规则 / 状态）在 同名的 ``.json``，
这里只放行为：resolve / fetch / load / call。
"""

# 官方只发 safetensors：fetch 会下载 → 转 F16 → 量化

from .roles import ConvertAdapter


class Adapter(ConvertAdapter):
    """Hy-MT3 1.8B"""
