"""字幕文件：断行、SRT/ASS 读写、现成字幕识别。"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from ..modelhub.params import engine_label, engine_model
from ..utils import env
from ..utils.text import _clean_sub_text, _normalize_tag, split_segment
from ..utils.util import log
from . import files

def geometry(cfg: dict, width: int, height: int) -> dict:
    """根据画面尺寸算字号/边距/一条字幕能放多少字。

    只按高度算字号会让竖屏视频一行容不下几个字（甚至超宽被裁），
    所以字号同时受宽度约束；每条字幕的容量也从实际像素宽度推出来。
    """
    scfg = cfg.get("subtitle", {})
    width = width or 1920
    height = height or 1080
    margin_h = max(16, int(round(width * 0.03)))
    margin_v = max(12, int(round(height * float(scfg.get("margin_v_pct", 4.5)) / 100.0)))
    usable = max(64, width - 2 * margin_h)

    divisor = float(scfg.get("font_size_divisor", 18) or 18)
    # 竖屏时宽度是短边，只按高度算会把字放到超出画面，所以取两者较小值
    size = max(16, min(int(round(height / divisor)), int(width / 12)))
    per_line = max(6, min(int(scfg.get("max_chars_per_line", 18)),
                          int(usable / (size * 1.02))))  # 汉字宽度约等于字号
    lines = max(1, int(scfg.get("max_lines", 2)))
    outline_div = float(scfg.get("outline_divisor", 16) or 16)
    return {
        "size": size,
        "outline": max(1.6, round(size / outline_div, 1)),
        "shadow": max(0.6, round(size / outline_div * 0.4, 1)),
        "margin_h": margin_h,
        "margin_v": margin_v,
        "per_line": per_line,
        "lines": lines,
        "max_chars": per_line * lines,
    }


_BREAK_AFTER = re.compile(r"[，。！？；、,。!?;…：:\)）】》」』]")


def wrap_text(text: str, per_line: int, is_cjk: bool) -> list[str]:
    """手动断行。libass 对无空格的 CJK 不会自动折行，所以字幕条自己切。

    CJK：按字数硬断（优先标点处）；拉丁文：按词断行，字符预算放宽到 2 倍。
    """
    text = (text or "").strip()
    if not text:
        return [""]
    if not is_cjk:
        budget = max(12, int(per_line * 2))
        words = text.split()
        if len(text) <= budget:
            return [text]
        lines: list[str] = []
        cur = ""
        for word in words:
            if not cur:
                cur = word
            elif len(cur) + 1 + len(word) <= budget:
                cur = f"{cur} {word}"
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
        out: list[str] = []
        for line in lines:
            while len(line) > budget:
                out.append(line[:budget])
                line = line[budget:]
            if line:
                out.append(line)
        return out or [text]

    if per_line < 2 or len(text) <= per_line:
        return [text]
    lines: list[str] = []
    rest = text
    while len(rest) > per_line:
        window = rest[:per_line + 1]
        cut = 0
        for match in _BREAK_AFTER.finditer(window):
            cut = match.end()          # 优先在标点后断
        if cut < per_line * 0.5:       # 标点太靠前就硬切
            cut = per_line
        lines.append(rest[:cut])
        rest = rest[cut:]
    if rest:
        lines.append(rest)
    return lines


def build_cues(segments: list[dict], geo: dict, is_cjk: bool) -> list[dict]:
    max_chars = geo["max_chars"]
    cues: list[dict] = []
    for seg in segments:
        for cue in split_segment(seg, max_chars, is_cjk):
            if seg.get("alt"):
                cue["alt"] = seg["alt"]
            cues.append(cue)
    cues.sort(key=lambda c: c["start"])
    cleaned: list[dict] = []
    for cue in cues:
        if cue["end"] - cue["start"] < 0.12:
            cue["end"] = cue["start"] + 0.35
        if cleaned and cue["start"] < cleaned[-1]["end"]:
            # 消重叠：上一句先收尾（不能比它自己还短），收不动就把这一句往后挪——
            # 允许微调时间轴以消除重叠，保留全部文本。
            prev = cleaned[-1]
            prev["end"] = min(prev["end"], max(prev["start"] + 0.02, cue["start"] - 0.02))
            cue["start"] = max(cue["start"], prev["end"] + 0.01)
            if cue["end"] <= cue["start"]:
                cue["end"] = cue["start"] + 0.2
        cleaned.append(cue)
    return cleaned


def render_srt(cues: list[dict], geo: dict, is_cjk: bool) -> str:
    per_line = geo["per_line"]
    lines: list[str] = []
    for index, cue in enumerate(cues, 1):
        def stamp(seconds: float) -> str:
            ms = int(round(max(0.0, seconds) * 1000))
            h, ms = divmod(ms, 3_600_000)
            m, ms = divmod(ms, 60_000)
            s, ms = divmod(ms, 1000)
            return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
        body = [cue["text"]] if cue.get("nowrap") else list(wrap_text(cue["text"], per_line, is_cjk))
        if cue.get("alt"):
            body += wrap_text(cue["alt"], per_line, is_cjk)
        lines.append(str(index))
        lines.append(f"{stamp(cue['start'])} --> {stamp(cue['end'])}")
        lines.extend(body)
        lines.append("")
    return "\n".join(lines)


def write_srt(cues: list[dict], path: Path, geo: dict, is_cjk: bool,
              only_if_changed: bool = False) -> str:
    """写 SRT。only_if_changed=True 时先跟旧文件比，一样就不动它。

    only_if_changed=False（默认）＝无条件重写：内容一样也会覆盖并返回 "updated"。
    返回 "new"（新建）/ "same"（内容相同，未改）/ "updated"（已用新结果覆盖）。
    """
    text = render_srt(cues, geo, is_cjk)
    old = None
    if path.is_file():
        try:
            old = path.read_text(encoding="utf-8-sig")
        except OSError:
            old = None
    if old is not None and only_if_changed and old.replace("\r\n", "\n") == text:
        return "same"
    state = "updated" if old is not None else "new"
    files.atomic_write(path, text, encoding="utf-8-sig")
    return state


def write_ass(cues: list[dict], path: Path, cfg: dict, geo: dict,
               width: int, height: int) -> None:
    scfg = cfg.get("subtitle", {})
    width = width or 1920
    height = height or 1080
    size = geo["size"]
    outline = geo["outline"]
    shadow = geo["shadow"]
    margin_v = geo["margin_v"]
    margin_h = geo["margin_h"]
    font = scfg.get("font") or env.font_family()
    # 显式给了字体目录、却没给族名：ASS 里的 Fontname 仍是 env.font_family() 的值，
    # 目录里没有这个族名时 libass 不报错，只会渲成方框——事先提醒一句。
    if (cfg.get("video") or {}).get("fonts_dir") and not scfg.get("font"):
        log(f"  [提示] 指定了 fonts_dir 但没设 subtitle.font，ASS 仍写 {font}；"
            f"该字体目录里不含这个族名就会渲成方框")

    head = f"""[Script Info]
; 由 video-zh-sub 生成
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.601

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00101010,&H64000000,0,0,0,0,100,100,0.4,0,1,{outline},{shadow},2,{margin_h},{margin_h},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    def stamp(seconds: float) -> str:
        cs = int(round(max(0.0, seconds) * 100))
        h, cs = divmod(cs, 360_000)
        m, cs = divmod(cs, 6_000)
        s, cs = divmod(cs, 100)
        return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"

    rows = []
    for cue in cues:
        body = wrap_text(cue["text"], geo["per_line"], True)
        if cue.get("alt"):
            body += wrap_text(cue["alt"], geo["per_line"], True)
        body = [part.replace("\\", "\\\\").replace("{", "(").replace("}", ")")
                for part in body]
        text = "\\N".join(body)
        rows.append(f"Dialogue: 0,{stamp(cue['start'])},{stamp(cue['end'])},Default,,0,0,0,,{text}")
    files.atomic_write(path, head + "\n".join(rows) + "\n", encoding="utf-8")


def work_dir_for(src: Path, cfg: dict) -> Path:
    root = env.data_dir("work")
    st = src.stat()
    # 非安全用途的目录标识；保留 SHA-1，以免已有 work 缓存失效。
    key = hashlib.sha1(f"{src}|{st.st_size}|{int(st.st_mtime)}".encode(),
                       usedforsecurity=False).hexdigest()[:12]
    stem = re.sub(r"[^\w\-]+", "_", src.stem)[:40]
    return root / f"{stem}-{key}"


def output_paths(src: Path, cfg: dict) -> tuple[Path, Path]:
    suffix = cfg.get("video", {}).get("suffix_same_ext", "_中文字幕")
    if src.suffix.lower() == ".mp4":
        video = src.with_name(f"{src.stem}{suffix}.mp4")
    else:
        video = src.with_suffix(".mp4")
    return src.with_suffix(".zh.srt"), video


def source_srt_path(src: Path, language: str) -> Path:
    """原文字幕：原名.ja.srt / 原名.en.srt（语种未知则 .orig）。"""
    tag = re.sub(r"[^a-zA-Z0-9\-]", "", (language or "").split("-")[0]) or "orig"
    return src.with_name(f"{src.stem}.{tag}.srt")


CLEAN_MARKER_PREFIX = "[清洗]"


def _clean_summary(cfg: dict) -> str:
    """给人看的清洗组合，例如「Gemma3-4B + Qwen3.5-4B（融合 strict）」。"""
    from ..modelhub.params import clean_engines

    ccfg = cfg.get("llm", {}) or {}
    names = clean_engines(cfg)
    models = ccfg.get("clean_models") or {}
    parts = []
    for name in names:
        spec = models.get(name) or engine_model(cfg, name) or ""
        base = os.path.basename(env.expand(spec)).replace(".gguf", "") if spec else ""
        parts.append(base or engine_label(name))
    return " + ".join(parts) + f" (fuse={ccfg.get('clean_fuse', 'strict')})"


def clean_marker_text(cfg: dict, clean_fp: str) -> str:
    """写进原语言字幕第一行的那句元信息。"""
    return f"{CLEAN_MARKER_PREFIX} {_clean_summary(cfg)} | fp={clean_fp}"


def read_clean_marker(path: Path) -> str | None:
    """从原语言字幕里读出清洗指纹（没有标记就是 None）。"""
    # 标记正是这里要找的内容，不能按正文读取时默认的 skip_marker 把它滤掉。
    segs = read_subtitle(path, skip_marker=False)
    for seg in segs[:2]:
        text = (seg.get("text") or "").strip()
        if text.startswith(CLEAN_MARKER_PREFIX):
            joined = re.sub(r"\s+", "", text)
            m = re.search(r"fp=([0-9a-f]{6,})", joined)
            return m.group(1) if m else ""
    return None


def find_clean_marked_srt(src: Path) -> tuple[Path, str] | None:
    """源视频旁边那份「已经清洗过」的原语言字幕（带 fp 标记）。"""
    prefix = src.stem + "."
    try:
        # 用 iterdir 而不是 glob：文件名里的 [] 会被当成通配符
        candidates = sorted(p for p in src.parent.iterdir()
                            if p.is_file() and p.name.startswith(prefix)
                            and p.name.lower().endswith(".srt")
                            and not p.name.lower().endswith(".zh.srt"))
    except OSError:
        return None
    for path in candidates:
        fp = read_clean_marker(path)
        if fp:
            return path, fp
    return None


def write_source_srt(src: Path, segments: list[dict], cfg: dict, info: dict,
                     language: str, log_prefix: str = "  ",
                     marker: str | None = None) -> Path | None:
    """在翻译前把原文（日文/英文…）字幕落盘。源语言就是中文时不需要。"""
    scfg = cfg.get("subtitle", {}) or {}
    if not scfg.get("keep_source_srt", True):
        return None
    if (language or "").startswith(("zh", "yue")):
        log(log_prefix + "[原文] 源语言已是中文，不另存原文 srt")
        return None
    if not segments:
        return None

    w, h = int(info.get("width") or 0), int(info.get("height") or 0)
    if info.get("rotation") in (90, 270):
        w, h = h, w
    geo = geometry(cfg, w, h)
    is_cjk = (language or "").startswith(("ja", "ko"))
    cues = build_cues([{"start": s["start"], "end": s["end"], "text": s["text"]}
                       for s in segments], geo, is_cjk)
    if marker:
        # 0:00 处放一条元信息：记录这版是哪些模型清洗的，重跑时据此跳过清洗
        cues = [{"start": 0.0, "end": 0.001, "text": marker, "nowrap": True}] + cues
    path = source_srt_path(src, language)
    state = write_srt(cues, path, geo, is_cjk, only_if_changed=True)
    tail = {"same": "，没变", "updated": "，已用新结果覆盖"}.get(state, "")
    log(f"{log_prefix}[原文] {_lang_label(language)} 字幕: {path.name}  "
        f"({len(cues)} 条，含清洗标记{tail})")
    return path


def _lang_label(code: str) -> str:
    return {"ja": "日文", "en": "英文", "ko": "韩文", "fr": "法文", "de": "德文",
            "es": "西文", "ru": "俄文"}.get((code or "").split("-")[0], code or "原文")


SUB_EXTS = (".ass", ".ssa", ".srt", ".vtt")


SOURCE_TAGS = ("ja", "jp", "jpn", "japanese", "en", "eng", "english",
               "ko", "kor", "korean", "fr", "de", "es", "ru", "it", "pt")


ZH_TAGS = ("zh", "zho", "chi", "chs", "cht", "sc", "tc", "cn", "gb", "big5",
           "中", "简", "繁", "中字", "中文", "中文字幕")


_TIME_RE = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})")


def _stamp_to_seconds(text: str) -> float | None:
    m = _TIME_RE.search(text or "")
    if not m:
        m = re.search(r"(\d{1,2}):(\d{2}):(\d{2})", text or "")
        if not m:
            return None
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    h, mi, s, ms = m.group(1), m.group(2), m.group(3), m.group(4).ljust(3, "0")
    return int(h) * 3600 + int(mi) * 60 + int(s) + int(ms) / 1000.0


def read_subtitle(path: Path, skip_marker: bool = True) -> list[dict]:
    """读 .srt/.vtt/.ass/.ssa -> [{"start","end","text"}]；读不出就返回 [].

    skip_marker=True 时丢掉 `[清洗] …` 那一条：那是我们写源字幕时放的指纹，
    重跑时被当成正文读回来会把标记拆成几条垃圾字幕。
    """
    try:
        raw = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return []
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    segs: list[dict] = []

    if path.suffix.lower() in (".ass", ".ssa"):
        # Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
        order = ["layer", "start", "end", "style", "name", "ml", "mr", "mv", "effect", "text"]
        for line in raw.splitlines():
            stripped = line.strip()
            if stripped.lower().startswith("format:"):
                order = [c.strip().lower() for c in stripped.split(":", 1)[1].split(",")]
                continue
            if not stripped.lower().startswith("dialogue:"):
                continue
            body = stripped.split(":", 1)[1]
            fields = body.split(",", len(order) - 1)
            if len(fields) < len(order):
                continue
            row = dict(zip(order, fields, strict=False))
            start = _stamp_to_seconds(row.get("start", ""))
            end = _stamp_to_seconds(row.get("end", ""))
            text = _clean_sub_text(row.get("text", ""))
            if start is None or end is None or end <= start or not text:
                continue
            segs.append({"start": round(start, 3), "end": round(end, 3), "text": text})
    else:
        blocks = re.split(r"\n\s*\n", raw.strip())
        for block in blocks:
            lines = [line for line in block.split("\n") if line.strip()]
            if not lines:
                continue
            if lines[0].strip().upper().startswith("WEBVTT") or lines[0].strip().isdigit():
                lines = lines[1:]
            if not lines or "-->" not in lines[0]:
                continue
            left, _, right = lines[0].partition("-->")
            start = _stamp_to_seconds(left)
            end = _stamp_to_seconds(right.split()[0] if right.split() else right)
            text = _clean_sub_text(" ".join(lines[1:]))
            if start is None or end is None or end <= start or not text:
                continue
            segs.append({"start": round(start, 3), "end": round(end, 3), "text": text})

    if skip_marker:
        # 自己写的源字幕第一行是清洗指纹（[清洗] … | fp=…），别当成正文
        segs = [s for s in segs if not (s.get("text") or "").startswith(CLEAN_MARKER_PREFIX)]
    segs.sort(key=lambda s: s["start"])
    return segs


def find_source_subtitle(src: Path, cfg: dict) -> tuple[Path, str] | None:
    """源视频旁边现成的原语言字幕（.ass/.srt/…，我们的 .ja.srt 也算）。

    优先级：<名>.ja.srt 这类带语种标签的 > <名>.srt/.ass > <名>.任意语种标签。
    中文/成品字幕不算（不能拿它当“原文”反推）。
    """
    scfg = cfg.get("source_subtitle", {}) or {}
    if not scfg.get("enabled", True):
        return None
    exts = tuple(e.lower() for e in (scfg.get("exts") or SUB_EXTS))
    tags = tuple(t.lower() for t in (scfg.get("priority") or SOURCE_TAGS))
    folder = src.parent
    stem = src.stem
    try:
        files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in exts]
    except OSError:
        return None

    def tag_of(p: Path) -> str:
        inner = p.name[len(stem) + 1:] if p.name.startswith(stem + ".") else ""
        return inner.rsplit(".", 1)[0].lower() if "." in inner else ""

    ranked: list[tuple[int, Path, str]] = []
    for p in files:
        name = p.name.lower()
        if not (p.stem.lower() == stem.lower() or name.startswith(stem.lower() + ".")):
            continue
        tag = tag_of(p)
        if tag.split("-")[0] in ZH_TAGS or tag in ZH_TAGS:
            continue                      # 中文/成品字幕不能当原文用
        soft = p.suffix.lower() in (".srt", ".vtt")
        if tag in ("", "orig"):
            ranked.append((3 if soft else 4, p, ""))
        elif tag.split("-")[0] in tags or tag in tags:
            ranked.append((1 if soft else 2, p, tag))
    if not ranked:
        return None
    ranked.sort(key=lambda item: (item[0], len(item[1].name)))
    for _rank, path, tag in ranked:
        if read_subtitle(path):
            return path, _normalize_tag(tag)
    return None


_SUB_KEY = re.compile(r"[\s\u3000。、，．！？!?；;：:·…‥\-—―~〜～「」『』（）()\[\]【】《》\"'`]")


def merge_duplicate_segments(segments: list[dict], gap: float = 0.35) -> list[dict]:
    """同一句话被 ASR 切成十几段（「っ！…」×15）：文字相同且时间挨着的合一条。"""
    out: list[dict] = []
    for seg in segments:
        key = _SUB_KEY.sub("", seg.get("text") or "")
        if out and key:
            prev = out[-1]
            if key == _SUB_KEY.sub("", prev.get("text") or "") \
                    and seg["start"] <= prev["end"] + gap:
                prev["end"] = max(prev["end"], seg["end"])
                continue
        out.append(dict(seg))
    return out


def drop_noise_segments(segments: list[dict]) -> list[dict]:
    """原文和译文都没信息量的整行丢掉（っ！… / ん… / 纯标点 / mm）。"""
    from ..utils import text as text_mod

    kept = []
    for seg in segments:
        if text_mod.is_noise_line(seg.get("text") or "") \
                and text_mod.is_noise_line(seg.get("zh") or ""):
            continue
        kept.append(seg)
    return kept
