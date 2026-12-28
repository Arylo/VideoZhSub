"""语言与文本：FLORES 码、简繁、标点全角、假名擦除、分句。"""

from __future__ import annotations

import math
import re

from .log import get_logger

_ZHCONV = None


def valid_translation(value: object) -> bool:
    """至少含一个 Unicode 文字或数字，不限英文。

    文字包括汉字、日文假名及各语种字母；纯数字也有效。
    只有空白、标点、符号或表情而不含文字或数字的字符串无效。
    """
    return isinstance(value, str) and any(char.isalnum() for char in value)


def valid_language(value: object) -> bool:
    """短语种码（2–3 个小写字母）或 FLORES 码（xxx_Xxxx）；整串匹配。"""
    return isinstance(value, str) and re.fullmatch(
        r"(?:[a-z]{2,3}|[a-z]{3}_[A-Z][a-z]{3})", value, re.ASCII) is not None


FLORES_COMMON = {
    "en": "eng_Latn", "zh": "zho_Hans", "zh-cn": "zho_Hans", "zh-hans": "zho_Hans",
    "zh-tw": "zho_Hant", "zh-hant": "zho_Hant", "yue": "yue_Hant",
    "ja": "jpn_Jpan", "ko": "kor_Hang", "fr": "fra_Latn", "de": "deu_Latn",
    "es": "spa_Latn", "ru": "rus_Cyrl", "it": "ita_Latn", "pt": "por_Latn",
    "nl": "nld_Latn", "pl": "pol_Latn", "tr": "tur_Latn", "ar": "arb_Arab",
    "hi": "hin_Deva", "th": "tha_Thai", "vi": "vie_Latn", "id": "ind_Latn",
    "ms": "zsm_Latn", "uk": "ukr_Cyrl", "sv": "swe_Latn", "da": "dan_Latn",
    "nb": "nob_Latn", "no": "nob_Latn", "fi": "fin_Latn", "cs": "ces_Latn",
    "sk": "slk_Latn", "hu": "hun_Latn", "ro": "ron_Latn", "bg": "bul_Cyrl",
    "el": "ell_Grek", "he": "heb_Hebr", "fa": "pes_Arab", "ur": "urd_Arab",
    "ta": "tam_Taml", "te": "tel_Telu", "bn": "ben_Beng", "ml": "mal_Mlym",
    "tl": "tgl_Latn", "fil": "tgl_Latn", "my": "mya_Mymr", "km": "khm_Khmr",
    "lo": "lao_Laoo", "ka": "kat_Geor", "hy": "hye_Armn", "az": "azj_Latn",
    "kk": "kaz_Cyrl", "uz": "uzn_Latn", "sr": "srp_Cyrl", "hr": "hrv_Latn",
    "sl": "slv_Latn", "lt": "lit_Latn", "lv": "lvs_Latn", "et": "est_Latn",
    "ca": "cat_Latn", "af": "afr_Latn", "sw": "swh_Latn", "ne": "npi_Deva",
    "si": "sin_Sinh", "am": "amh_Ethi", "be": "bel_Cyrl", "mk": "mkd_Cyrl",
    "sq": "als_Latn", "is": "isl_Latn", "ga": "gle_Latn", "cy": "cym_Latn",
    "mn": "khk_Cyrl", "kmr": "kmr_Latn", "so": "som_Latn", "ps": "pbt_Arab",
    "sd": "snd_Arab", "as": "asm_Beng", "or": "ory_Orya", "gu": "guj_Gujr",
    "mr": "mar_Deva", "pa": "pan_Guru", "kn": "kan_Knda", "jv": "jav_Latn",
    "su": "sun_Latn", "la": "lat_Latn", "eo": "epo_Latn",
}


CJK_LANGS = {"zh", "yue", "ja"}


def to_flores(code: str | None, default: str) -> str:
    if not code:
        return default
    raw = str(code).strip()
    if "_" in raw:                       # 已经是 FLORES 码
        return raw
    key = raw.replace("_", "-").lower()
    if key in FLORES_COMMON:
        return FLORES_COMMON[key]
    try:
        from transformers.models.nllb.tokenization_nllb import FAIRSEQ_LANGUAGE_CODES
    except Exception:
        return default
    matches = [c for c in FAIRSEQ_LANGUAGE_CODES if c.split("_")[0] == key]
    return matches[0] if matches else default


def guess_language(text: str) -> str:
    """从识别文本猜语种（qwen3 后端不出 LID，用字符分布足够稳）。"""
    if not text:
        return ""
    kana = len(re.findall(r"[\u3040-\u30ff]", text))
    hangul = len(re.findall(r"[\uac00-\ud7af]", text))
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    total = max(1, kana + hangul + cjk + latin)
    if kana / total > 0.05:
        return "ja"
    if hangul / total > 0.05:
        return "ko"
    if cjk / total > 0.2:
        return "zh"
    return "en" if latin else ""


_SPLIT_RE = re.compile(r"(?<=[。！？；!?;…])|(?<=[，,、](?=.{8,}))")


_TIDY_RE = re.compile(r"\s+")


CJK_RE = re.compile(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]")


def simplify(text: str) -> str:
    """繁体 -> 简体。qwen3-asr 对粤语/中文常输出繁体，这里统一成简体。"""
    global _ZHCONV
    if not text:
        return text
    if _ZHCONV is None:
        try:
            import zhconv  # type: ignore
            _ZHCONV = zhconv
        except Exception:
            get_logger("环境").warn("未找到 zhconv，保留原始字形（繁/简不转换）")
            _ZHCONV = False
    if not _ZHCONV:
        return text
    return _ZHCONV.convert(text, "zh-cn")


_PUNCT_MAP = {",": "，", ".": "。", "?": "？", "!": "！", ";": "；", ":": "："}


def normalize_punct(text: str) -> str:
    """中文里夹杂的半角标点换成全角（只在挨着汉字时换）。"""
    if not text:
        return text
    out = []
    for index, char in enumerate(text):
        repl = _PUNCT_MAP.get(char)
        if repl:
            prev_cjk = index > 0 and bool(CJK_RE.match(text[index - 1]))
            next_cjk = index + 1 < len(text) and bool(CJK_RE.match(text[index + 1]))
            if prev_cjk or next_cjk:
                out.append(repl)
                continue
        out.append(char)
    return "".join(out)


_LEAD_LATIN = re.compile(r"^[A-Za-z]{1,5}(?=[\u3040-\u30ff\u4e00-\u9fff])")


def strip_lead_latin(text: str) -> str:
    """去掉中文句子前误吐的短拉丁片段（qwen3-asr 偶尔会出）。"""
    return _LEAD_LATIN.sub("", text or "")


_HONORIFIC = re.compile(r"(?:くん|さん|ちゃん|さま|どの|君|様)")


_TAIL_KANA = re.compile(r"(?<=[\u4e00-\u9fff])[\u3040-\u309f\u30a0-\u30fa\u30fc]{1,2}"
                        r"(?=[，。！？、；：\s]|$)")


def scrub_kana(text: str) -> str:
    """中文译文里残留的日文假名：敬称（くん/さん）和句尾语尾，删掉。

    模型经常只把汉字换成简体、留着「くん」「の」不管，这是最显眼的半翻译。
    """
    out = _HONORIFIC.sub("", text or "")
    return _TAIL_KANA.sub("", out)


def clean_zh(text: str) -> str:
    return normalize_punct(simplify(scrub_kana(strip_lead_latin(text))))


def tidy(text: str, is_cjk: bool) -> str:
    text = _TIDY_RE.sub(" ", text).strip()
    if is_cjk:
        # Qwen3-ASR 偶尔在中文句子前吐一小段拉丁字母（如 "ese同一班人"）
        text = strip_lead_latin(text)
        text = re.sub(r"\s+([，。！？；：、）」』】》])", r"\1", text)
        text = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", text)
    return text


def split_segment(seg: dict, max_chars: int, is_cjk: bool) -> list[dict]:
    """把一句识别结果切成适合屏幕的字幕条；时间按字数比例分配。"""
    text = tidy(seg["text"], is_cjk)
    start, end = seg["start"], seg["end"]
    if not text:
        return []
    # 超过一条字幕的容量就切（播放器还会自动折行，所以不必太短）
    soft = max_chars
    if len(text) <= soft or end <= start:
        return [{"start": start, "end": end, "text": text}]

    pieces = [p for p in _SPLIT_RE.split(text) if p and p.strip()]
    chunks: list[str] = []
    for piece in pieces:
        if len(piece) <= soft:
            chunks.append(piece)
            continue
        parts = math.ceil(len(piece) / max_chars)
        size = math.ceil(len(piece) / parts)
        chunks.extend(piece[i:i + size] for i in range(0, len(piece), size))

    merged: list[str] = []
    for chunk in chunks:
        if merged and len(merged[-1]) + len(chunk) <= soft:
            merged[-1] += chunk
        else:
            merged.append(chunk)

    total_chars = sum(len(c) for c in merged) or 1
    span = end - start
    cues, cursor = [], start
    for chunk in merged:
        share = span * len(chunk) / total_chars
        cues.append({"start": cursor, "end": min(end, cursor + share), "text": chunk})
        cursor += share
    return cues


def _clean_sub_text(text: str) -> str:
    out = re.sub(r"\{[^}]*\}", "", text or "")        # ASS 覆盖标签
    out = out.replace("\\N", " ").replace("\\n", " ").replace("\\h", " ")
    out = re.sub(r"<[^>]+>", "", out)                    # SRT/VTT 内联标签
    out = re.sub(r"\s+", " ", out)
    return out.strip()


def _normalize_tag(tag: str) -> str:
    tag = (tag or "").split("-")[0].lower()
    return {"jp": "ja", "jpn": "ja", "eng": "en", "kor": "ko",
            "chi": "zh", "zho": "zh", "chs": "zh", "cht": "zh"}.get(tag, tag)


# 语言码归一化，供 prompt 语言名解析使用
_LANG_CODES = {
    "en": "en", "zh": "zh", "cmn": "zh", "zho": "zh", "zh-cn": "zh", "zh-tw": "zt",
    "ja": "ja", "jpn": "ja", "ko": "ko", "kor": "ko", "fr": "fr", "de": "de",
    "es": "es", "ru": "ru", "it": "it", "pt": "pt", "nl": "nl", "pl": "pl",
    "tr": "tr", "ar": "ar", "hi": "hi", "th": "th", "vi": "vi", "id": "id",
    "uk": "uk", "sv": "sv", "cs": "cs", "hu": "hu", "ro": "ro", "fa": "fa",
    "he": "he", "fi": "fi", "da": "da", "nb": "nb", "el": "el", "bg": "bg",
}


def lang_code(code: str | None) -> str:
    """把 ja / jpn / ja-JP / ja_JP 之类的写法统一成两位码。"""
    raw = str(code or "").replace("_", "-").lower()
    if raw in _LANG_CODES:
        return _LANG_CODES[raw]
    return _LANG_CODES.get(raw.split("-")[0], raw.split("-")[0])

# ─────────────────────────────────────────────────────────────────────────────
# 模型输出的文本判定（清洗、翻译校验、字幕过滤共用）
# ─────────────────────────────────────────────────────────────────────────────
THINK_RE = re.compile(r"<think(?:ing)?>.*?</think(?:ing)?>", re.S | re.I)
LINE_RE = re.compile(r"^\s*(\d+)\s*[|｜]\s*(.*?)\s*$")
CJK_RANGE = re.compile(r"[㐀-鿿぀-ヿ가-힯]")
KANA_ONLY = re.compile(r"[぀-ゟ゠-ヺー]")

# 没有 LLM（或 LLM 漏删）时的兜底：只删跟标点/空格相邻的语气词，
# 避免把「あの人」「那个孩子」这类有意义的用法误删。
FILLER_RES = [
    re.compile(
        r"(?:^|(?<=[、。，！？!?…\s]))"
        r"(?:あのー?|あのう|えっとー?|えーと|うーん|うん|んー|んっ|あっ|えっ|はっ|ふっ|ねぇ|ねえ|ふぅ+|はぁ+|あぁ+|うぁ+)"
        r"(?=[、,，。…！？!?\s]|$)"),
    re.compile(
        r"(?:^|(?<=[、。，！？!?…\s]))"
        r"(?:嗯+|呃+|啊+|呀|哦+|唉|诶+|欸+|那个|就是|这个)"
        r"(?=[、，。！？!?…\s]|$)"),
    re.compile(
        r"(?:^|(?<=[、。，！？!?…\s]))(?:um+|uh+|erm?|ah+|oh)"
        r"(?=[,.!?\s]|$)", re.I),
    re.compile(r"[ぁ-んァ-ヶー]{1,3}(?:…|、|\.){2,}"),
]
PUNCT_ONLY = re.compile(r"^[\s，。、！？!?…・,.:;；：\-—~～「」『』()（）\[\]【】\"'`]*$")

_BARE_PUNCT = re.compile(r"[\s　。、，．！？!?；;：:·…‥\-—―~〜～「」『』（）()\[\]【】《》\"'`、,.]+")
_NOISE_ALL = re.compile(
    r"^[\s　。、，．！？!?；;：:·…‥\-—―~〜～「」『』（）()\[\]【】《》\"'`、,.]+$")
# 只由这些字符组成的短句 = 喘息/拟声（故意不包括 は/い，免得误杀「はい」）
_KANA_NOISE = set("っッんンぁぃぅぇぉゃゅょゎァィゥェォャュョヮー〜～・…‥あいうえおアイウエオ")
_ASCII_NOISE = re.compile(r"^(?:m+|h*m+|a+h*|u+h*|e+r*m?|o+h*|n+|ah+|eh+|oh+)[!！.。…?？]*$", re.I)


def _core_text(text: str) -> str:
    return _BARE_PUNCT.sub("", (text or "").strip())


def is_noise_line(text: str) -> bool:
    """整行毫无信息量：空行、纯标点、``っ！…`` 这类短喘息、单个字符重复。"""
    raw = (text or "").strip()
    if not raw or _NOISE_ALL.match(raw):
        return True
    core = _core_text(raw)
    if not core:
        return True
    if len(core) <= 6 and all(ch in _KANA_NOISE for ch in core):
        return True
    if len(core) >= 3 and len(set(core)) == 1:
        return True
    return bool(_ASCII_NOISE.match(core))


_CLAUSE_RE = re.compile(r"[^。！？!?…，,、；;：:]+[。！？!?…，,、；;：:]*")


def clause_split(text: str) -> list[str]:
    """按标点把小句拆开（标点跟着前半句走），清洗时逐小句判断噪音。"""
    raw = (text or "").strip()
    if not raw:
        return []
    parts = [p.strip() for p in _CLAUSE_RE.findall(raw) if p and p.strip()]
    if not parts:
        return [raw]
    merged: list[str] = []
    for part in parts:
        if merged and len(_core_text(merged[-1])) <= 1:
            merged[-1] += part          # 「あ、」这种碎开头并到下一句
        else:
            merged.append(part)
    return merged


_ARROW = re.compile(r"\s*(?:->|→|=>|⇒|—>|➜)\s*")


def sanitize_reply_line(text: str) -> str:
    """模型爱把「输入 -> 输出」整串拄回来：只取箭头后面那半，再剁掉残留的「编号|」。"""
    out = (text or "").strip()
    if _ARROW.search(out):
        out = _ARROW.split(out)[-1].strip()
    out = re.sub(r"^\d+\s*[|｜]\s*", "", out)
    out = re.sub(r"^\s*[|｜]\s*", "", out)
    return out.strip()


LANG_NAMES = {
    "ja": "日语", "en": "英语", "zh": "中文", "ko": "韩语", "fr": "法语", "de": "德语",
    "es": "西班牙语", "ru": "俄语", "it": "意大利语", "pt": "葡萄牙语", "th": "泰语",
    "vi": "越南语", "id": "印尼语", "ar": "阿拉伯语", "hi": "印地语", "yue": "粤语",
}

# 有些专用翻译模型（CAT-Translate 等）只认「英文语言名 + 单句」的原始 prompt
LANG_NAMES_EN = {
    "ja": "Japanese", "en": "English", "zh": "Chinese", "ko": "Korean",
    "yue": "Cantonese", "fr": "French", "de": "German", "es": "Spanish",
    "ru": "Russian", "it": "Italian", "pt": "Portuguese", "th": "Thai",
    "vi": "Vietnamese", "id": "Indonesian", "ar": "Arabic", "hi": "Hindi",
}


def lang_name_en(code: str) -> str:
    base = (code or "").split("-")[0].lower()
    return LANG_NAMES_EN.get(base, base or "English")


def lang_name(code: str) -> str:
    base = (code or "").split("-")[0].lower()
    return LANG_NAMES.get(base, code or "原文")


def strip_think(text: str) -> str:
    return THINK_RE.sub("", text or "").strip()


def regex_clean(text: str) -> str:
    out = text or ""
    for pattern in FILLER_RES:
        out = pattern.sub("", out)
    # 删掉语气词后常留下孤立的逗号：“, , this is a test.”
    out = re.sub(r"(?:\s*[,，、]\s*){2,}", ",", out)
    out = re.sub(r"^[\s,，、。.!！?？;；:：…]+", "", out)
    out = re.sub(r"[\s,，、;；:：]+$", "", out)
    return out.strip()


def meaningless(text: str) -> bool:
    return not text or bool(PUNCT_ONLY.match(text))


def uniquify(lines: list[str]) -> tuple[list[str], list[int]]:
    """同样的台词只送一次（模型会把重复行合并，导致行数对不上）。"""
    index: dict[str, int] = {}
    uniq: list[str] = []
    mapping: list[int] = []
    for text in lines:
        if text not in index:
            index[text] = len(uniq)
            uniq.append(text)
        mapping.append(index[text])
    return uniq, mapping


def plausible_clean(original: str, text: str) -> bool:
    """清洗结果是否可信：挡掉整段改写 / 把原文抄回来 / 跑飞了的长输出。"""
    if not text:
        return True
    if text == original:
        return True
    if len(text) > max(10, len(original) * 3):
        return False
    # 模型把「编号|」或箭头也吐回来 = 格式跑飞，交给正则兜底
    if "|" in text or _ARROW.search(text):
        return False
    orig_chars = set(original)
    keep = sum(1 for ch in text if ch in orig_chars)
    return keep / max(len(text), 1) >= 0.15


def plausible_translation(original: str, text: str, tgt_is_cjk: bool,
                          tgt_code: str = "zh") -> bool:
    """翻译结果是否可信：源和目标不同语种，不能拿字符重叠率判断。"""
    if not text or text == original:
        return False
    if len(text) > max(12, len(original) * 6):
        return False
    if "|" in text:
        return False
    if tgt_is_cjk:
        cjk = sum(1 for ch in text if CJK_RANGE.match(ch))
        if cjk == 0 and not re.fullmatch(r"[\d\W]+", text):
            return False
        # 目标是中文/粤语却还带着成片假名 = 根本没翻（或只换了几个汉字）
        want_zh = (tgt_code or "").lower().startswith(("zh", "yue"))
        if want_zh:
            kana = sum(1 for ch in text if KANA_ONLY.match(ch))
            if kana >= 2 and kana / max(len(text), 1) > 0.2:
                return False
    return True
