"""清洗：多模型结果融合 + 单模型清洗。"""

from __future__ import annotations

from pathlib import Path

from ..modelhub import adapters
from ..modelhub.params import clean_model, engine_label, engine_layers
from ..utils.util import log

def fuse_clean_lines(lines: list[str], details: dict[str, list[list[dict]]],
                     mode: str = "strict") -> list[str | None]:
    """把多个模型的清洗结果**融合**（不是只取一个）。

    已经按标点拆成了小句，所以可以逐小句合并：
      strict   （默认）任一模型把这个小句判为噪音 → 删（取删得最干净的）
      loose    所有模型都判噪音才删
      majority 过半判噪音就删
    保留的小句取「最短的那个版本」（清洗只会删字，最短 = 删得最彻底）。
    """
    mode = (mode or "strict").lower()
    n_lines = len(lines)
    out: list[str | None] = []
    for i in range(n_lines):
        slabs: list[list[dict]] = []
        for pieces in details.values():
            if i < len(pieces) and pieces[i]:
                slabs.append(pieces[i])
        if not slabs:
            out.append(lines[i] or None)
            continue
        n_clause = max(len(s) for s in slabs)
        kept: list[str] = []
        for k in range(n_clause):
            cands: list[str | None] = []
            original = None
            for slab in slabs:
                if k < len(slab):
                    item = slab[k]
                    original = original or item.get("clause")
                    cands.append(item.get("out"))
            if not cands:
                continue
            alive = [bool(c) for c in cands]
            if mode == "loose":
                keep = any(alive)
            elif mode == "majority":
                keep = sum(alive) * 2 >= len(alive)
            else:
                keep = all(alive)
            if not keep:
                continue
            nonempty = [c for c in cands if c]
            if nonempty:
                kept.append(min(nonempty, key=len))
            elif original:
                kept.append(original)
        text = "".join(kept).strip()
        out.append(text or None)
    return out


def run_cleanups(segments: list[dict], cfg: dict) -> tuple[list[dict], dict, dict]:
    """几个模型各清洗一份，然后**按小句融合**（不是二选一）。

    返回 (融合后的 segments, {}, {引擎: 报告})；第三项为 {} 为兼容旧接口，
    因为现在只有一个融合版本供所有翻译引擎共用。
    """
    from ..services import llm as llm_local
    from ..modelhub.params import clean_engines

    ccfg = cfg.get("llm", {}) or cfg.get("cleanup", {}) or {}
    engines = clean_engines(cfg)
    if not ccfg.get("clean", True) or not segments or not engines:
        return segments, {}, {}

    texts = [s["text"] for s in segments]
    details: dict[str, list[list[dict]]] = {}
    reports: dict[str, dict] = {}

    for name in engines:
        llm = adapters.load(name, cfg, log=log, path=clean_model(cfg, name), role="清洗",
                            gpu_layers=engine_layers(cfg, name))
        if not llm.usable:
            log(f"  [{llm.label}] 跳过（{llm.error or '模型不可用'}），这一路不参与融合")
            continue
        cleaned, report, pieces = llm.clean_detailed(texts)
        details[name] = pieces
        reports[name] = report
        log(f"  [{llm.label}] {report['lines']} 行/{report.get('pieces', 0)} 小句 -> "
            f"删掉 {report['dropped']} 行, "
            f"改写 {report['changed']} 行（正则补擦 {report.get('polished', 0)} 行）, "
            f"兜底 {report['fallback']} 句, 用 {report['seconds']:.0f}s")

    keep_clean = bool(ccfg.get("keep_clean_session", False))
    if not keep_clean:
        llm_local.release_clean_llms()      # 清洗会话用完即关，翻译再另开
    if not details:
        return segments, {}, reports

    mode = str(ccfg.get("clean_fuse", "strict"))
    fused = fuse_clean_lines(texts, details, mode)

    kept: list[dict] = []
    for seg, text in zip(segments, fused):
        if not text:
            continue
        item = dict(seg)
        item["text"] = text
        kept.append(item)

    dropped = len(segments) - len(kept)
    log(f"  [清洗] 融合 {len(details)} 个模型（{mode}）：{len(segments)} 行 -> 保留 {len(kept)} 行"
        f"（删掉 {dropped} 行）")
    return kept, {}, reports

