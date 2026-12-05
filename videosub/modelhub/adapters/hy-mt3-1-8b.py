"""Hy-MT3 1.8B（translate）—— hy_mt

静态信息（仓库 / 文件名 / 匹配规则 / 状态）在 同名的 ``.json``，
这里只放行为：resolve / fetch / load / call。
"""

# 官方已发 GGUF（tencent/Hy-MT3-1.8B-GGUF），不需要再在本机转换/量化

from .roles import GGUFAdapter


class Adapter(GGUFAdapter):
    """Hy-MT3 1.8B"""
