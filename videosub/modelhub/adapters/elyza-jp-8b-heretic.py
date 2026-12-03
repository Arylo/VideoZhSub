"""ELYZA-JP-8B Heretic（translate）—— elyza_heretic

静态信息（仓库 / 文件名 / 匹配规则 / 状态）在 同名的 ``.json``，
这里只放行为：resolve / fetch / load / call。
"""

from .roles import GGUFAdapter


class Adapter(GGUFAdapter):
    """ELYZA-JP-8B Heretic"""
