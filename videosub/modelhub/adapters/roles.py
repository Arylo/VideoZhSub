"""按「角色」分类的适配器实现（共用逻辑都在这里，各模型文件只挑一个继承）。

    GGUFAdapter    translate / clean：hf 下单个 gguf → services.llm 会话 → call() 翻译
    GGUFProtocol   这类模型的「怎么问 / 怎么解析」（prompt / 批次格式 / 回复解析）
    ManualAdapter  只手动放（fetch 只打印提示）
    ASRAdapter / AlignAdapter / VadAdapter  接口基类（实现写在各自的 adapters/<模型>.py）
    NLLBAdapter    翻译接口（实现在 adapters/nllb-*.py）
    CometAdapter   打分接口（实现在 adapters/cometkiwi-*.py）
"""

from __future__ import annotations

from typing import Any

from ...utils.log import get_logger
from .. import download, resolve
from .base import Adapter


# ── GGUF 文本模型的「怎么问 / 怎么解析」──────────────────────────────────────
# 这些属于模型自己的协议（prompt 写法、批次格式、回复格式），不该放在 services/。
# 模型要定制就在自己的 .json 里写 "chat": {"clean": "...", "translate": "...",
# "strip_think": true, "reply_prefix": "..."}；不写就用下面这份默认（Qwen3/Gemma 通用）。
SYSTEM_CLEAN = """你是字幕清洗器。输入是语音识别得到的若干行字幕，每行格式为「编号|文本」。
任务：删掉没有信息量的东西：语气词、口癖、娇喘/呻吟、拉长音、重复的虚词、无意义拟声、乱码。
必须遵守：
1. 只删不改：不要改写、润色、合并、拆分、翻译、加标点。
2. 输出行数和编号必须与输入完全一致；本来要整行删掉的，就输出「编号|」，后面留空。
3. 不要解释，不要加任何前后缀，直接给结果。

示例输入：
1|あの、えっと、今日はいい天気ですね。
2|んっ…はぁ…はぁ…
3|やめて、そんなことしないで！
示例输出：
1|今日はいい天気ですね。
2|
3|やめて、そんなことしないで！"""

SYSTEM_TRANSLATE = """你是字幕翻译。输入是若干行字幕，每行格式为「编号|文本」，原文语言是{src}。
任务：把每一行翻译成{tgt}，用于视频字幕。
必须遵守：
1. 一行对一行，编号和行数完全不变；不要合并、拆分、省略。
2. 只输出译文本身：不要解释、不要保留原文、不要加编号前缀以外的任何内容。
3. 口语化、简短，符合字幕阅读习惯（一行最好不超过 20 个字）。
4. 人名、称呼、拟声词按语境自然处理，不要逐字直译。

示例输入：
1|おはよう、今日もいい天気だね。
2|ちょっと待って！
示例输出：
1|早上好，今天天气也不错呢。
2|等一下！"""


class GGUFProtocol:
    """GGUF 文本模型的一句话问答协议：prompt 模板 + 批次格式 + 回复解析。

    只依赖 text.py 的正则，不碰会话/显存——那些在 services/llm.py（会话引擎）。
    """

    # CAT-Translate 这类只认「原文直接给它」的模型用的默认单句模板
    DEFAULT_SINGLE_TEMPLATE = """Translate the following {src_en} text into {tgt_en}:
{src_text}"""

    # 模型爱加「**Translation (Chinese):**」这种前缀（CAT 最典型）
    DEFAULT_REPLY_PREFIX = (r"^\s*\**\s*(?:translation|translated text|"
                            r"translate[ds]?[^\n]{0,24}?|译文|翻译结果|翻译)\s*(?:\([^)\n]*\))?\s*[:：]?\s*\**\s*")

    def __init__(self, meta: dict | None = None, prompt: dict | None = None):
        self.meta = meta or {}
        self._prompt_override = prompt or {}   # 调用方显式给的 prompt 覆盖（可选）

    # ── 配置来源（适配器 json，config 写了就盖住） ──────────────────────────
    @property
    def chat(self) -> dict:
        return {**(self.meta.get("chat") or {}), **self._prompt_override.get("chat", {})}

    @property
    def prompt_cfg(self) -> dict:
        return {**(self.meta.get("prompt") or {}), **self._prompt_override}

    def single_mode(self) -> bool:
        return str(self.prompt_cfg.get("mode", "")).lower() == "single"

    def single_template(self) -> str:
        return self.prompt_cfg.get("template") or self.DEFAULT_SINGLE_TEMPLATE

    def strip_think(self) -> bool:
        return bool(self.chat.get("strip_think", True))

    # ── 怎么问 ──────────────────────────────────────────────────────────────
    def system_prompt(self, role: str, src_code: str = "", tgt_code: str = "") -> str:
        """role = "clean" | "translate"。json 的 chat.<role> 优先。"""
        from videosub.utils.text import lang_name

        override = self.chat.get(role)
        if override:
            return str(override).format(src=lang_name(src_code), tgt=lang_name(tgt_code))
        if role == "clean":
            return SYSTEM_CLEAN
        return SYSTEM_TRANSLATE.format(src=lang_name(src_code), tgt=lang_name(tgt_code))

    def payload(self, lines: list[str]) -> str:
        """批次格式：「编号|文本」一行一句。"""
        return "\n".join(f"{i}|{text}" for i, text in enumerate(lines, 1))

    # ── 怎么解析 ────────────────────────────────────────────────────────────
    def clean_reply(self, reply: str) -> str:
        from videosub.utils.text import strip_think

        return strip_think(reply) if self.strip_think() else (reply or "").strip()

    def parse_reply(self, reply: str, n: int) -> dict[int, str]:
        """「编号|文本」→ {编号: 文本}（编号从 1 开始，超范围丢弃）。"""
        import re

        from videosub.utils.text import LINE_RE, sanitize_reply_line

        out: dict[int, str] = {}
        for raw in self.clean_reply(reply).splitlines():
            match = LINE_RE.match(raw)
            if not match:
                continue
            idx = int(match.group(1))
            if 1 <= idx <= n:
                out[idx] = sanitize_reply_line(match.group(2))
        return out

    def parse_single(self, reply: str, original: str) -> str | None:
        """单句模型（CAT）的回复：剥前缀/引号/多余换行，没翻出来就 None。"""
        import re

        from videosub.utils.text import meaningless, sanitize_reply_line

        got = self.clean_reply(reply).replace("\r", "").strip()
        prefix = self.chat.get("reply_prefix") or self.DEFAULT_REPLY_PREFIX
        got = re.sub(prefix, "", got, flags=re.I)
        got = got.strip().strip('"\'“”「」《》* ')
        got = " ".join(line.strip() for line in got.splitlines() if line.strip())
        got = sanitize_reply_line(got)
        if not got or meaningless(got) or got == original:
            return None
        return got


class ManualAdapter(Adapter):
    """json 里有 repo + files 就能自动下；连来源都没写的只能手动放。"""

    def fetch(self, log=None, dry_run: bool = False, force: bool = False) -> bool:
        if log is None:
            log = get_logger("下载")
        repo, files = self.meta.get("repo"), self.meta.get("files") or []
        if repo and files:
            as_dir = self.meta.get("kind") == "dir"
            remote = self.meta.get("remote") or files[0]
            if dry_run:
                log.info(f"{self.label} 下载计划："
                         + (f"{repo} -> {files[0]}" if as_dir else f"{repo}/{remote}"))
                return True
            return (download.hf_snapshot(self.meta, log=log, force=force) if as_dir
                    else download.hf_file(self.meta, log=log, force=force))
        dest = resolve.models_dir() / files[0] if files else resolve.models_dir()
        where = f"（来源 {repo}）" if repo else ""
        log.warn(f"{self.label} 需手动放到 {dest}{where}")
        return False

    def load(self, cfg: dict, **kw) -> Any:
        """默认「加载」就是给出路径，具体服务自己去读。"""
        return self.resolve()


class GGUFAdapter(Adapter):
    """llama.cpp 那类：一个 .gguf 文件，翻译/清洗用。"""

    def fetch(self, log=None, dry_run: bool = False, force: bool = False) -> bool:
        if log is None:
            log = get_logger("下载")
        if dry_run:
            log.info(f"{self.label} 下载计划：{self.meta['repo']}/{self.meta['files'][0]}")
            return True
        if self.meta.get("kind") == "dir":
            return download.hf_snapshot(self.meta, log=log, force=force)
        return download.hf_file(self.meta, log=log, force=force)

    def load(self, cfg: dict, **kw) -> Any:
        """返回一个 llama.cpp 会话（services.llm.LocalLLM 的包装结果）。"""
        from ...services import llm

        opts = dict(kw)
        opts.setdefault("path", str(self.resolve()) if self.resolve() else None)
        opts.setdefault("role", "翻译" if self.has_role("translate") else "清洗")
        opts.setdefault("label", self.label)
        prompt = opts.pop("prompt", None)      # 兼容旧调用：config 里的 prompt 覆盖
        opts.setdefault("protocol", GGUFProtocol(self.meta, prompt))
        return llm.get_llm(cfg, **opts)

    def call(self, obj, texts, src_code: str, tgt_code: str, **kw):
        """用会话翻译一批文本。"""
        return obj.translate(texts, src_code, tgt_code, **kw)


class ASRAdapter(ManualAdapter):
    """语音识别（接口）：实现写在各自的适配器里（如 qwen3-asr-*.py）。"""

    def load(self, cfg: dict, **kw):
        return self.resolve()

    def transcribe(self, pcm, cfg: dict, on_progress=None) -> Any:
        """pcm(16k float32) → (segments, info)。"""
        raise self._missing("transcribe()")


class AlignAdapter(ASRAdapter):
    """强制对齐（接口）：实现写在各自的适配器里（如 qwen3-forcedaligner-*.py）。"""

    def align(self, segments: list[dict], pcm, cfg: dict) -> Any:
        """→ (重建后的 segments, 报告)。"""
        raise self._missing("align()")


class VadAdapter(ASRAdapter):
    """静音检测（接口）：实现写在各自的适配器里（如 silero-vad.py）。"""

    def settings(self, cfg: dict) -> dict:
        raise self._missing("settings()")

    def slices(self, pcm, cfg: dict, n_threads: int = 8) -> Any:
        raise self._missing("slices()")

    def speech_chunks(self, pcm, cfg: dict) -> Any:
        raise self._missing("speech_chunks()")


class NLLBAdapter(ManualAdapter):
    """NLLB（接口）：整个模型目录，实现在 adapters/nllb-*.py。"""

    def translate(self, texts: list[str], cfg: dict, src_flores: str, tgt_flores: str) -> Any:
        raise self._missing("translate()")


class CometAdapter(ManualAdapter):
    """打分模型（接口）：实现在 adapters/cometkiwi-*.py。"""

    def score(self, pairs: list[tuple[str, str]], cfg: dict, batch_size: int = 8) -> Any:
        raise self._missing("score()")
