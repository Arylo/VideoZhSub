"""单视频流程的各阶段，供 standard / fast 两条管线共用。

一条管线 = 按顺序调这些阶段；只有「用哪些引擎 / 要不要复译」由各管线自己决定。

    prepare()        探测 → 找现成字幕 → work/锁 → 决定能否复用缓存
    load_segments()  四条路：清洗标记命中 / 缓存 / 现成字幕 / 抽音频+ASR
    clean()          多模型清洗 + 丢纯噪音
    translate()      落原文 srt → 翻译（pipelines.core）→ 简繁/标点 → 写缓存
    write_outputs()  断行 → .zh.srt → (可选) 烧字幕 → 报告
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from videosub import modelhub
from videosub.modelhub.fingerprint import clean_fingerprint, translate_fingerprint
from videosub.modelhub.params import engine_label, translate_cfg
from videosub.services import files
from videosub.services.media import burn, extract_audio, probe
from videosub.services.subtitles import (
    build_cues,
    clean_marker_text,
    drop_noise_segments,
    find_clean_marked_srt,
    find_source_subtitle,
    geometry,
    merge_duplicate_segments,
    output_paths,
    read_subtitle,
    source_srt_path,
    work_dir_for,
    write_ass,
    write_source_srt,
    write_srt,
)
from videosub.utils.text import (
    clean_zh,
    guess_language,
    lang_code,
    strip_lead_latin,
    to_flores,
)
from videosub.services.work_lock import acquire as _acquire_work_lock
from videosub.services.work_lock import release as _release_work_lock
from videosub.utils.log import get_logger
from videosub.utils.util import (
    fmt_dur,
    output_mode,
)

from .asr import run as transcribe
from .clean import run_cleanups

log = get_logger("视频")


class VideoRun:
    """一个视频在流程里的全部状态（阶段之间传递，代替一长串局部变量）。"""

    def __init__(self, src: Path, ctx: dict, opts):
        self.src = src
        self.ctx = ctx
        self.opts = opts
        self.cfg = ctx["cfg"]
        self.t_begin = time.time()
        self.phase = {"asr": 0.0, "clean": 0.0, "translate": 0.0}
        # prepare()
        self.info: dict = {}
        self.found: tuple[Path, str] | None = None
        self.work: Path | None = None
        self.cache: Path | None = None
        self.out_srt: Path | None = None
        self.out_video: Path | None = None
        self.fp = ""
        self.clean_fp = ""
        self.payload: dict | None = None
        self.cached_payload: dict | None = None
        self.reuse_clean = False
        # load_segments()
        self.segments: list[dict] = []
        self.detected = ""
        self.is_cjk = False
        self.clean_variants: dict = {}
        self.clean_reports: dict = {}
        # translate()
        self.payload_stats: dict | None = None
        # write_outputs()
        self.cues: list[dict] = []


def prepare(run: VideoRun) -> bool:
    """探测 + 找现成字幕 + 建 work 目录/加锁 + 判断缓存能不能用。False = 跳过这个视频。"""
    src, cfg = run.src, run.cfg
    log.info(src.name)
    run.out_srt, run.out_video = output_paths(src, cfg)

    info = probe(run.ctx["ffprobe"], src)
    run.info = info
    log.info(f"时长 {fmt_dur(info['duration'])}  {info['width']}x{info['height']}  "
             f"视频={info['video_codec']} 音频={info['audio_codec'] or '无'}")
    found = find_source_subtitle(src, cfg)
    run.found = found
    if not info["has_audio"] and found is None:
        log.warn("跳过：没有音轨，也没找到现成字幕。")
        return False

    work = work_dir_for(src, cfg)
    work.mkdir(parents=True, exist_ok=True)
    run.work = work
    run.cache = work / "transcript.json"
    if not _acquire_work_lock(work):
        holder = ""
        try:
            raw = (work / ".run.lock").read_text(encoding="utf-8", errors="replace").strip()
            if raw.isdigit():
                holder = f"，PID {raw}"
        except OSError:
            pass
        log.warn(f"跳过：另一个进程{holder}正在处理这个视频（{work.name}）；"
                 f"确认没在跑就删掉 {work / '.run.lock'}")
        return False

    run.fp = translate_fingerprint(cfg)
    run.clean_fp = clean_fingerprint(cfg)
    cache = run.cache
    if cache.is_file():
        try:
            old_payload = files.read_json(cache)
        except (OSError, ValueError):
            old_payload = None
        if old_payload and old_payload.get("fp") == run.fp \
                and old_payload.get("clean_fp") == run.clean_fp:
            log.info("复用上次的识别/翻译结果")
            run.payload = old_payload
        elif old_payload and old_payload.get("segments"):
            run.reuse_clean = old_payload.get("clean_fp") == run.clean_fp
            log.info("引擎/模型有变化：用缓存的识别结果重新"
                     + ("翻译（清洗结果照旧）" if run.reuse_clean else "清洗+翻译")
                     + "，不重跑 ASR")
            run.cached_payload = old_payload
    return True


def load_segments(run: VideoRun) -> bool:
    """拿到带时间轴的分段：清洗标记命中 / 缓存 / 现成字幕 / 抽音频 + ASR。False = 跳过。"""
    src, cfg = run.src, run.cfg
    info = run.info
    asr_log = get_logger("识别")
    _t = time.time()
    assert run.work is not None, "prepare() 没设 work"
    if run.payload is None:
        wav = run.work / "audio.wav"
        # 原语言字幕里带着「上一轮是哪些模型清洗的」标记：指纹一致就直接跳过清洗
        marked = find_clean_marked_srt(src)
        if marked and marked[1] == run.clean_fp:
            run.reuse_clean = True
            asr_log.info(f"1/3 已有原语言字幕且清洗指纹一致（{marked[1]}）："
                         f"无需识别与清洗，直接翻译")
            segments = merge_duplicate_segments(read_subtitle(marked[0]))
            detected = (guess_language(" ".join(x["text"] for x in segments)) or "ja").lower()
            asr = {"language": detected, "segments": segments, "info": {}}
        elif run.cached_payload is not None:
            segments = [dict(s) for s in run.cached_payload["segments"]]
            detected = (run.cached_payload.get("language") or "").lower()
            asr = {"language": detected, "segments": segments, "info": {}}
        elif run.found is not None:
            # 已经有原文（日文）字幕：不必再从声音里译一遍，也更准
            asr_log.info(f"1/3 发现现成原语言字幕: {run.found[0].name}，无需识别与校对")
            segments = merge_duplicate_segments(read_subtitle(run.found[0]))
            detected = (run.found[1]
                        or guess_language(" ".join(s["text"] for s in segments))).lower()
            if not segments:
                asr_log.warn("跳过：字幕文件是空的。")
                return False
            asr_log.info(f"读入 {len(segments)} 行，语种判定: {detected or '未知'}")
            asr = {"language": detected, "segments": segments, "info": {}}
        else:
            if not run.ctx.get("asr_model"):
                # 到这一步才真的需要模型；有现成原语言字幕的视频根本走不到这里
                run.ctx["asr_model"] = modelhub.need("asr", "ASR 模型")
            asr_log.info("1/3 抽音频…")
            extract_audio(run.ctx["ffmpeg"], src, wav)

            asr_log.info("2/3 语音识别 (Qwen3-ASR / CrispASR)…")
            try:
                asr = transcribe(run.ctx["asr_model"], wav, cfg, info["duration"])
            finally:
                # 16k 单声道 wav 一小时就 110 MB，识别完就没用了
                if not (cfg.get("asr", {}) or {}).get("keep_audio", False):
                    try:
                        if wav.is_file():
                            size = wav.stat().st_size
                            wav.unlink()
                            asr_log.info(f"已删除临时音频 {wav.name} "
                                         f"({size / 1024 / 1024:.0f} MB)")
                    except OSError as exc:
                        asr_log.warn(f"删不掉 {wav.name}: {exc}")
            segments = merge_duplicate_segments(asr["segments"])
            detected = (asr["language"] or "").lower()
        if not segments:
            asr_log.warn("跳过：没识别出任何语音。")
            return False
        run.segments = segments
        run.detected = detected
        run.is_cjk = detected.startswith(("zh", "yue", "ja"))
        run.phase["asr"] = time.time() - _t      # 这一段（识别/读字幕）的耗时
        return True

    # 走缓存：后面的阶段直接吃 payload
    return True


def clean(run: VideoRun) -> bool:
    """多模型清洗（可跳过）+ 丢掉纯噪音行。False = 清洗后没内容。"""
    cfg = run.cfg
    clean_log = get_logger("清洗")
    _t = time.time()
    if run.reuse_clean and run.payload is None:
        clean_log.info("清洗模型/策略没变，沿用已有融合结果")
        run.clean_variants = {}
        run.clean_reports = (run.cached_payload or {}).get("clean") or {}
    elif run.payload is None:
        run.segments, run.clean_variants, run.clean_reports = run_cleanups(run.segments, cfg)
    if run.payload is None and run.segments:
        # 清洗后仍然只剩「っ！…」这种纯噪音的行，直接丢；顺手把各引擎的版本对齐
        from videosub.utils import text as text_mod

        keep_idx = [i for i, seg in enumerate(run.segments)
                    if not text_mod.is_noise_line(seg.get("text") or "")]
        if len(keep_idx) != len(run.segments):
            clean_log.info(f"再丢 {len(run.segments) - len(keep_idx)} 行纯噪音")
            run.segments = [run.segments[i] for i in keep_idx]
            run.clean_variants = {k: ([v[i] for i in keep_idx] if v else None)
                                  for k, v in run.clean_variants.items()}
    run.phase["clean"] = time.time() - _t
    if run.payload is None and not run.segments:
        clean_log.warn("跳过：清洗后没有有效字幕。")
        return False
    return True


def process(src: Path, ctx: dict, opts) -> bool:
    """一条视频走完五个阶段（standard / fast 共用；两条管线只决定用哪些引擎）。"""
    run = VideoRun(src, ctx, opts)
    for step in (prepare, load_segments, clean, translate, write_outputs):
        if not step(run):
            return False
    return True


def tidy_output(segments: list[dict], *, translated: bool, src_is_zh: bool,
                want_hans: bool) -> None:
    """字幕文本收尾：只有「模型真的翻出来的中文」才擦假名 / 转简繁。

    没翻译时 ``seg["zh"]`` 就是原文（--no-translate / 源已是中文 / 翻译关闭），
    这时跑 ``clean_zh`` 会把日文假名当残留擦掉（お兄さん -> お兄），所以分开处理。
    源本来就是中文时整理的是原文本身（简繁 + 标点），并同步到 zh。
    """
    for seg in segments:
        if translated and want_hans:
            seg["zh"] = clean_zh(seg.get("zh") or "")
        if src_is_zh:
            text = clean_zh(seg["text"]) if want_hans else strip_lead_latin(seg["text"])
            seg["text"] = text
            if not translated:
                seg["zh"] = text


def translate(run: VideoRun) -> bool:
    """落原文 srt → 多引擎翻译 → 简繁/标点整理 → 写缓存。"""
    cfg, opts = run.cfg, run.opts
    tr_log = get_logger("翻译")
    pick_log = get_logger("择优")
    info = run.info
    if run.payload is not None:
        run.segments = drop_noise_segments(run.payload["segments"])
        run.segments = merge_duplicate_segments(run.segments)
        run.detected = (run.payload.get("language") or "").lower()
        run.is_cjk = run.detected.startswith(("zh", "yue", "ja"))
        # 走缓存时（上次可能在写原文 srt 之前就退出了）补写一份
        if not source_srt_path(run.src, run.detected).exists():
            write_source_srt(run.src, run.segments, cfg, info, run.detected,
                             marker=clean_marker_text(cfg, run.clean_fp))
        return True

    write_source_srt(run.src, run.segments, cfg, info, run.detected,
                     marker=clean_marker_text(cfg, run.clean_fp))
    tcfg = translate_cfg(cfg)
    detected = run.detected
    want = str(tcfg.get("target_flores")
               or ("zho_Hant" if tcfg.get("target_lang") in ("zh-TW", "zh-Hant")
                   else "zho_Hans"))
    src_flores = to_flores(detected, "eng_Latn")
    tgt_code = lang_code(tcfg.get("target_lang") or "zh")
    src_code = lang_code(detected or "en")
    engines = [str(e).lower() for e in (tcfg.get("engines") or ["nllb"])]

    src_is_zh = detected.startswith(("zh", "yue"))
    skip_translate = (bool(opts.no_translate) or not tcfg.get("enabled", True)
                      or src_flores == want or src_is_zh)
    if skip_translate:
        tr_log.info(f"语言 {detected} 无需翻译（或已关闭翻译），直接做字幕。")
        for seg in run.segments:
            seg["zh"] = seg["text"]
    else:
        tr_log.info(f"3/3 翻译成中文：{' + '.join(engine_label(e) for e in engines)}（本地模型）…")
        texts_in = [s["text"] for s in run.segments]
        _t_tr = time.time()
        from videosub import pipelines as _pipelines

        zh, stats = _pipelines.translate_texts(texts_in, run.ctx, src_flores, want, src_code, tgt_code,
                                    variants=run.clean_variants)
        run.phase["translate"] = time.time() - _t_tr
        for seg, text in zip(run.segments, zh):
            seg["zh"] = text or seg["text"]
        if stats:
            wins = "、".join(f"{k}:{v}" for k, v in stats.get("wins", {}).items())
            mean = stats.get("mean")
            if mean:
                pick_log.info("选中句数 " + wins
                              + "；CometKiwi 均分 " + "、".join(f"{k}={v:.3f}" for k, v in mean.items()))
            else:
                pick_log.info((stats.get("engine") or "") + "  选中句数 " + wins)
            run.payload_stats = stats

    tidy_output(run.segments, translated=not skip_translate, src_is_zh=src_is_zh,
                want_hans=want.endswith("Hans"))

    for seg, score in zip(run.segments, (run.payload_stats or {}).get("chosen_scores") or []):
        if score is not None:
            seg["zh_score"] = score
    run.payload = {"language": detected, "segments": run.segments,
                   "duration": info["duration"], "translated": True,
                   "select_stats": run.payload_stats, "clean": run.clean_reports,
                   "fp": run.fp, "clean_fp": run.clean_fp,
                   "phases": {**run.phase, "total": time.time() - run.t_begin}}
    assert run.cache is not None, "prepare() 没设 cache"
    files.write_json(run.cache, run.payload)  # 原子写：中途被杀不会留半个缓存
    run.segments = drop_noise_segments(run.payload["segments"])
    run.segments = merge_duplicate_segments(run.segments)
    return True


def write_outputs(run: VideoRun) -> bool:
    """断行 → 写 .zh.srt →（成片模式）烧字幕 → 打印报告。"""
    from .report import print_report

    cfg, opts = run.cfg, run.opts
    sub_log = get_logger("字幕")
    burn_log = get_logger("烧字幕")
    info = run.info
    # prepare()/translate() 一定已经设过这几个；断言只为让类型收窄
    assert run.payload is not None and run.work is not None
    assert run.out_srt is not None and run.out_video is not None
    ass_w, ass_h = info["width"], info["height"]
    if info.get("rotation") in (90, 270):
        ass_w, ass_h = ass_h, ass_w
    geo = geometry(cfg, ass_w, ass_h)

    want_bilingual = bool(cfg.get("subtitle", {}).get("bilingual"))
    cues = build_cues([{"start": s["start"], "end": s["end"],
                        "text": s.get("zh") or s["text"],
                        "alt": (s["text"] if want_bilingual and (s.get("zh") or "") != s["text"]
                                else None)}
                       for s in run.segments], geo, True)
    run.cues = cues

    mode = output_mode(cfg, opts)
    if mode != "video":
        state = write_srt(cues, run.out_srt, geo, True, only_if_changed=True)
        note = {"same": "（内容与旧文件一致，未改动）",
                "updated": "（已用新结果覆盖旧字幕）"}.get(state, "")
        sub_log.info(f"字幕: {run.out_srt}{note}")

    report = run.payload.get("select_stats") or {}
    segs = run.payload.get("segments") or []
    if mode == "srt":
        print_report(run.src, report, len(segs), len(cues),
                     run.payload.get("clean"), run.payload.get("phases"), segs)
        try:
            if not cfg.get("keep_work", True):
                shutil.rmtree(run.work, ignore_errors=True)
        finally:
            _release_work_lock(run.work)
        return True

    if run.out_video.is_file():
        burn_log.info(f"成片已存在，无需重烧: {run.out_video.name}")
        _release_work_lock(run.work)
        print_report(run.src, report, len(segs), len(cues),
                     run.payload.get("clean"), run.payload.get("phases"), segs)
        return True

    ass_path = run.work / "sub.ass"
    write_ass(cues, ass_path, cfg, geo, ass_w, ass_h)
    burn_log.info(f"{cues[0]['text'][:24]}…  共 {len(cues)} 条")
    burn(run.ctx["ffmpeg"], run.src, str(ass_path), run.out_video, info, cfg)
    burn_log.info(f"成片: {run.out_video}  ({run.out_video.stat().st_size / 1024 / 1024:.1f} MB)")
    print_report(run.src, report, len(segs), len(cues),
                 run.payload.get("clean"), run.payload.get("phases"), segs)

    try:
        if not cfg.get("keep_work", True):
            shutil.rmtree(run.work, ignore_errors=True)
    finally:
        _release_work_lock(run.work)
    return True
