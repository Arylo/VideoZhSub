"""Qwen3-8B NSFW-JP（translate）—— qwen3_jp_nsfw

静态信息（仓库 / 文件名 / 匹配规则 / 状态）在 同名的 ``.json``，
这里只放行为：resolve / fetch / load / call。
"""

from .roles import GGUFAdapter


class Adapter(GGUFAdapter):
    """Qwen3-8B NSFW-JP"""
