"""管线：翻译 + 打分 + 择优（记忆库命中 / 只翻缺的行 / 打分入库 / 复译 / 择优）。

「什么时候打分入库」是策略，见 resident.py / batch.py：
    resident.py  CometKiwi 常驻：翻一批 → 评分 → 入库（崩了不白跑）
    batch.py     不常驻：全部翻完 → 统一评分 → 统一入库

引擎自己的翻译/打分行为在 modelhub/adapters/；这里只编排。
"""

from __future__ import annotations

import os
import statistics
import time

from videosub.modelhub import adapters, catalog
from videosub.modelhub.params import (
    engine_cfg,
    engine_label,
    engine_layers,
    engine_model,
    engine_name,
    engine_prompt,
    translate_cfg,
    translate_model_for,
)
from videosub.services import llm as llm_local
from videosub.services import memory as tmmem
from videosub.utils.util import _percentile, log

from .scoring import polish_targets


def _best_model_id(engine: str, index: int, fresh: dict[str, set[int]],
                   cached: dict | None, actual: dict[str, str] | None = None) -> str | None:
    """这一行最优该记谁的 id：这一轮真翻出来的记当前模型，命中记忆库的沿用库里那条。

    不能一律记当前模型：命中记忆库的行是别的模型（别的 id）当年翻出来的，
    记成当前的会让历史归属被覆盖；库里那条自己都不知道（NULL）就留空，不猜。
    """
    actual = actual or {}
    if index in fresh.get(engine, ()):
        return catalog.model_id(actual.get(engine, engine))
    hit = ((cached or {}).get("engines") or {}).get(engine)
    if hit is not None:
        return hit.get("model_id")
    return catalog.model_id(actual.get(engine, engine))

def translate(texts: list[str], ctx: dict, src_flores: str, tgt_flores: str,
              src_code: str, tgt_code: str,
              variants: dict | None = None, choose=None) -> tuple[list[str], dict]:
    """多引擎翻译 + 记忆库 + 打分择优（脚手架；两条管线的差别见 strategy）。

    共享部分：命中记忆库的行直接复用、每个引擎只翻缺的行、翻完立刻打分写库、
    漏翻的行升温重译一次、最后按分数择优。管线（strategy）只决定
    「翻译引擎的出参怎么收、什么时候 persist」。
    """
    cfg = ctx["cfg"]
    tcfg = translate_cfg(cfg)
    engines = list(dict.fromkeys(engine_name(e) for e in (tcfg.get("engines") or ["nllb"])))
    variants = variants or {}
    n_lines = len(texts)
    llm_engines = set(catalog.llm_engines())

    def source_for(name: str) -> list[str]:
        own = variants.get(name) or variants.get(engine_name(name))
        if not own:
            return list(texts)
        return [own[i] if i < len(own) and own[i] else texts[i] for i in range(n_lines)]

    results: dict[str, list[str | None]] = {}
    misses: dict[str, set[int]] = {}
    scores: dict[str, list[float | None]] = {}
    secs: dict[str, list[float | None]] = {}
    models_used: dict[str, str] = {}                     # 显示用：模型文件名/标签
    actual_model: dict[str, str] = {}                    # 引擎 → 真正干活的模型（有顶替时不是自己）
    fresh: dict[str, set[int]] = {}

    def ok(name: str, index: int) -> bool:
        if index in misses.get(name, ()):
            return False
        row = results.get(name) or [None] * n_lines
        text = row[index] if index < len(row) else None
        return bool((text or "").strip())

    # ── 记忆库 ──────────────────────────────────────────────────────────────
    mem = None if ctx.get("no_memory") else tmmem.open_memory(cfg)
    cached: list[dict | None] = [None] * n_lines
    if mem is not None:
        cached = mem.lookup([(texts[i], src_flores, tgt_flores) for i in range(n_lines)])
        hits = sum(1 for c in cached if c and c.get("engines"))
        if hits:
            log(f"  [记忆] {hits}/{n_lines} 句命中翻译库（{mem.path.name}）")

    # ── CometKiwi：按需加载（第一次要打分时才花那 20 秒）─────────────────────
    comet: dict = {"model": None, "tried": False, "batch": 8}

    comet_adapter = adapters.get("cometkiwi")

    def ensure_comet():
        if comet["tried"]:
            return comet["model"]
        comet["tried"] = True
        opts = engine_cfg(cfg, "cometkiwi", ("batch_size",))
        comet["batch"] = max(1, int(opts.get("batch_size", 8)))
        comet["model"] = comet_adapter.load(cfg)     # 打分模型的适配器自己会加载
        return comet["model"]

    # 两条管线：常驻（翻一批 → 评分 → 入库）/ 不常驻（全部翻完 → 统一评分入库）
    want_resident = bool(engine_cfg(cfg, "cometkiwi", ("resident",)).get("resident", True))
    can_resident = want_resident and mem is not None and ensure_comet() is not None
    if choose is None:                       # 没注入策略：全翻完再统一评分（最保守）
        from videosub.pipelines.batch import BatchPipeline

        strategy = BatchPipeline()
    else:
        strategy = choose(can_resident)
    log("  [管线] " + strategy.describe)

    def score_now(pairs: list[tuple[str, str]]) -> list[float] | None:
        """CometKiwi 原始分 0~1，这里统一放大到 0~100（库里也只存 0~100）。"""
        if not pairs:
            return []
        if ensure_comet() is None:
            return None
        raw = comet_adapter.score(pairs, cfg, comet["batch"])
        if raw is None:
            return None
        return [round(float(v) * 100.0, 4) for v in raw]

    def persist(name: str, idxs: list[int]) -> None:
        """翻完一个引擎：马上打分 + 立刻入库。"""
        idxs = [i for i in idxs if ok(name, i)]
        if not idxs:
            return
        pairs = [(texts[i], results[name][i] or "") for i in idxs]
        got = score_now(pairs)
        if got:
            for i, score in zip(idxs, got, strict=False):
                scores[name][i] = score
        if mem is not None:
            model_id = catalog.model_id(actual_model.get(name, name))   # 入库身份：json 声明的 id
            rows: list[tuple[str, str, str, dict[str, dict], dict | None]] = [
                (texts[i], src_flores, tgt_flores,
                 {name: {"text": results[name][i], "score": scores[name][i],
                         "model_id": model_id,
                         "sec": (secs.get(name) or [None] * n_lines)[i]}}, None)
                for i in idxs]
            written = mem.save_many(rows)
            scored = sum(1 for i in idxs if scores[name][i] is not None)
            log(f"    [记忆] {engine_label(name)} 写入 {written} 条"
                f"（{scored}/{len(idxs)} 条带分）")

    # ── 各引擎翻译 ──────────────────────────────────────────────────────────
    def _translate_one(name: str) -> None:
        """翻一个引擎（含打分+入库）；原来循环体搬进来，continue 改成 return。"""
        if catalog.runner(name) == "nllb":
            # 专用推理（NLLB 这类不是 llama.cpp 会话的）：逐句批翻译，没有增量迭代
            label = engine_label(name)
            own_src = source_for(name)
            got_m: list[str | None] = [None] * n_lines
            misses[name] = set()
            scores[name] = [None] * n_lines
            secs[name] = [None] * n_lines
            fresh[name] = set()
            need: list[int] = []
            for i in range(n_lines):
                hit = (cached[i] or {}).get("engines", {}).get(name)
                if hit and (hit.get("text") or "").strip():
                    got_m[i] = hit["text"]
                    scores[name][i] = hit.get("score")
                    secs[name][i] = hit.get("sec")
                    if hit.get("model"):
                        models_used.setdefault(name, hit["model"])
                else:
                    need.append(i)
            if need:
                log(f"  [{label}] 新译 {len(need)} 句（记忆库已有 {n_lines - len(need)} 句）")
                _t_mt = time.time()
                out_m = adapters.get(name).translate([own_src[i] for i in need], cfg,
                                                     src_flores, tgt_flores)
                _per = round((time.time() - _t_mt) / max(len(need), 1), 3)
                for i in need:
                    secs[name][i] = _per
                for k, i in enumerate(need):
                    text = out_m[k] if k < len(out_m) else None
                    if text and text.strip():
                        got_m[i] = text
                        fresh[name].add(i)
                models_used.setdefault(name, os.path.basename(engine_model(cfg, name) or ""))
            else:
                log(f"  [{label}] 全部命中记忆库，跳过（{n_lines} 句）")
            results[name] = [g if g is not None else own_src[i] for i, g in enumerate(got_m)]
            persist(name, sorted(fresh[name]))
        elif name in llm_engines:
            label = engine_label(name)
            own_src = source_for(name)
            got: list[str | None] = [None] * n_lines
            misses[name] = set()
            scores[name] = [None] * n_lines
            secs[name] = [None] * n_lines
            fresh[name] = set()
            need: list[int] = []
            for i in range(n_lines):
                hit = (cached[i] or {}).get("engines", {}).get(name)
                if hit and (hit.get("text") or "").strip():
                    got[i] = hit["text"]
                    scores[name][i] = hit.get("score")
                    secs[name][i] = hit.get("sec")
                    if hit.get("model"):
                        models_used.setdefault(name, hit["model"])
                else:
                    need.append(i)
            if not need:
                log(f"  [{label}] 全部命中记忆库，跳过（{n_lines} 句）")
                results[name] = [g if g is not None else own_src[i] for i, g in enumerate(got)]
                return
            resolved, used = translate_model_for(cfg, name)
            actual_model[name] = used               # 顶替来的译文，归属算顶替的模型
            if not resolved:
                log(f"  [{label}] 跳过（还没有模型文件："
                    f"{os.path.basename(engine_model(cfg, name) or '?')}）")
                for i in need:
                    misses[name].add(i)
                results[name] = [g if g is not None else own_src[i] for i, g in enumerate(got)]
                return
            llm = adapters.load(name, cfg, log=log, path=resolved, role="翻译",
                                    gpu_layers=engine_layers(cfg, name), label=label,
                                    prompt=engine_prompt(cfg, name))
            if not llm.usable:
                log(f"  [{label}] 跳过（{llm.error or '不可用'}）")
                for i in need:
                    misses[name].add(i)
                results[name] = [g if g is not None else own_src[i] for i, g in enumerate(got)]
                return
            models_used[name] = os.path.basename(llm.path or resolved or "")
            log(f"  [{label}] 新译 {len(need)} 句（记忆库已有 {n_lines - len(need)} 句）")
            secs[name] = [None] * n_lines
            src_list = [own_src[i] for i in need]
            # 先挂上去（同一个 list 对象，不是副本）：策略里调 persist() 时
            # 要能从 results 看到「这一句刚翻出来了」，否则 ok() 判定为没翻、不入库
            results[name] = got
            # 具体怎么翻、什么时候打分入库，由两条管线各自实现
            strategy.translate(name=name, label=label, llm=llm, src_list=src_list,
                               need=need, src_code=src_code, tgt_code=tgt_code,
                               got=got, misses=misses, fresh=fresh, secs=secs,
                               commit=persist)
            results[name] = [g if g is not None else own_src[i] for i, g in enumerate(got)]
            if misses[name]:
                log(f"  [{label}] {len(misses[name])} 句没翻出来，这些行交由其他引擎/原文")
            # 一个引擎用完就释放显存：8~9B 的模型同时驻留，核显装不下
            llm_local.release_llm("翻译")
        else:
            log(f"  [跳过] 未知引擎: {name}")

    timing: dict[str, float] = {}
    for name in engines:
        _t_engine = time.time()
        try:
            _translate_one(name)
        finally:
            timing[name] = time.time() - _t_engine

    if not results:
        raise SystemExit("[错误] 所有翻译引擎都不可用")

    names = list(results)

    # ── 没有合格译文的行：升温重跑一次（只跑主引擎，代价很小）──────────
    primary = next((n for n in engines if n in results and n in llm_engines), None)
    if primary and tcfg.get("retry_missing", True):
        bad = [i for i in range(n_lines) if not any(ok(n, i) for n in names)]
        if bad:
            retry_path, retry_used = translate_model_for(cfg, primary, False)
            actual_model[primary] = retry_used
            llm = adapters.load(primary, cfg, log=log, path=retry_path,
                                    role="翻译", gpu_layers=engine_layers(cfg, primary),
                                    label=engine_label(primary),
                                    prompt=engine_prompt(cfg, primary))
            log(f"  [重译] {len(bad)} 句没有合格译文，升温重试…")
            if llm.usable:
                retry_src = [source_for(primary)[i] for i in bad]
                got2 = adapters.call(primary, llm, retry_src, src_code, tgt_code, temperature=0.35)
                retry_secs = getattr(llm, "last_sec_per_line", []) or []
                fixed = []
                for k, i in enumerate(bad):
                    if got2[k]:
                        results[primary][i] = got2[k]
                        misses.get(primary, set()).discard(i)
                        fresh.setdefault(primary, set()).add(i)
                        if k < len(retry_secs) and secs.get(primary):
                            secs[primary][i] = retry_secs[k]
                        fixed.append(i)
                log(f"  [重译] 补回 {len(fixed)} 句")
                persist(primary, fixed)
            llm_local.release_llm("翻译")

    # ── 兜底：还有候选没分（CometKiwi 晚到/不可用）─────────────
    gaps: dict[str, list[int]] = {}
    for index in range(n_lines):
        cands = [n for n in names if ok(n, index)]
        for n in cands:
            if scores[n][index] is None:
                gaps.setdefault(n, []).append(index)
    if gaps and comet["tried"]:
        pairs, where = [], []
        for name, idxs in gaps.items():
            for i in idxs:
                pairs.append((texts[i], results[name][i]))
                where.append((name, i))
        flat = score_now(pairs)
        if flat:
            for (name, i), score in zip(where, flat, strict=False):
                scores[name][i] = score
            log(f"  [记忆] 补评分 {len(flat)} 条")

    # ── 最差 P<x> 行再复译一次（快速模式的第二路随机）──────────────────────────
    polish = (ctx.get("polish") or {})
    pname = engine_name(polish.get("engine") or "")
    if pname and pname not in results and n_lines:
        pct = max(1.0, float(polish.get("pct") or 10))
        # 每行当前的最高分（None = 还没有合格译文）
        best_scores: list[float | None] = []
        for i in range(n_lines):
            cands = [n for n in names if ok(n, i)]
            sc = [s for s in (scores[n][i] for n in cands) if s is not None]
            best_scores.append(max(sc) if sc else None)
        plan = polish_targets(best_scores, pct)
        targets = plan["targets"]
        if targets:
            label = engine_label(pname)
            detail = (f"最低 P{pct:g} 的 {plan['worst']} 行（阈值 {plan['threshold']:.2f}）"
                      if plan["worst"] else "0 行（本集还没有分数）")
            log(f"  [复译] {label} 处理 {len(targets)} 行 = {detail}"
                + (f" + 尚未翻出的 {plan['empty']} 行" if plan["empty"] else ""))
            resolved_p, used_p = translate_model_for(cfg, pname)
            actual_model[pname] = used_p
            if not resolved_p:
                log(f"  [{label}] 跳过（还没有模型文件）")
            else:
                llm_p = adapters.load(pname, cfg, log=log, path=resolved_p, role="翻译",
                                          gpu_layers=engine_layers(cfg, pname),
                                          label=label, prompt=engine_prompt(cfg, pname))
                if not llm_p.usable:
                    log(f"  [{label}] 跳过（{llm_p.error or '不可用'}）")
                else:
                    results[pname] = [None] * n_lines
                    misses[pname] = set()
                    scores[pname] = [None] * n_lines
                    secs[pname] = [None] * n_lines
                    fresh[pname] = set()
                    models_used[pname] = os.path.basename(llm_p.path or resolved_p or "")
                    src_p = [source_for(pname)[i] for i in targets]
                    got_p = adapters.call(pname, llm_p, src_p, src_code, tgt_code)
                    line_secs = getattr(llm_p, "last_sec_per_line", []) or []
                    for k, i in enumerate(targets):
                        if k < len(line_secs):
                            secs[pname][i] = line_secs[k]
                        if got_p[k]:
                            results[pname][i] = got_p[k]
                            fresh[pname].add(i)
                        else:
                            misses[pname].add(i)
                    llm_local.release_llm("翻译")
                    persist(pname, sorted(fresh[pname]))
                    if pname not in names:
                        names.append(pname)
                    if pname not in engines:
                        engines.append(pname)
                    log(f"  [复译] {label} 补出 {len(fresh[pname])} 行")

    # ── 择优 ────────────────────────────────────────────────────────────────
    select = str(tcfg.get("select", "cometkiwi")).lower()
    stats: dict = {"engine": select, "wins": dict.fromkeys(names, 0)}
    order = {n: engines.index(n) if n in engines else 99 for n in names}
    force = select if select in results else None

    def best_of(index: int) -> tuple[str, float | None] | None:
        if force is not None and ok(force, index):
            return force, scores[force][index]
        cands = [n for n in names if ok(n, index)]
        if not cands:
            return None
        scored = [n for n in cands if scores[n][index] is not None]
        pool = scored or cands
        win = max(pool, key=lambda n: ((scores[n][index] if scores[n][index] is not None else 0.0),
                                       -order[n]))
        return win, scores[win][index]

    chosen: list[str] = []
    chosen_scores: list[float | None] = []
    leftover = 0
    best_rows: list[tuple[str, str, str, dict]] = []
    for index, src in enumerate(texts):
        picked = best_of(index)
        if picked is None:
            chosen.append(src)
            chosen_scores.append(None)
            leftover += 1
            continue
        win, sc = picked
        chosen.append(results[win][index] or src)
        chosen_scores.append(None if sc is None else round(float(sc), 4))
        stats["wins"][win] += 1
        if mem is not None:
            mid = _best_model_id(win, index, fresh, cached[index], actual_model)
            best_rows.append((texts[index], src_flores, tgt_flores,
                              {"engine": win, "text": results[win][index],
                               "score": sc, "model_id": mid}))

    if mem is not None and best_rows:
        n = mem.save_best(best_rows)
        log(f"  [记忆] 更新 best {n} 行")

    scored_all = {n: [s for s in scores[n] if s is not None] for n in names}
    with_text = {n for n in names if any(ok(n, i) for i in range(n_lines))}
    stats["wins"] = {k: v for k, v in stats["wins"].items() if k in with_text}
    if any(scored_all.values()):
        stats["mean"] = {n: round(sum(v) / len(v), 3) for n, v in scored_all.items() if v}
        stats["best_engine"] = max(stats["mean"], key=lambda k: stats["mean"][k])

    # 最终字幕（择优后）的平均分
    final_scored = [s for s in chosen_scores if s is not None]
    if final_scored:
        stats["final_mean"] = round(sum(final_scored) / len(final_scored), 3)
        stats["final_max"] = round(max(final_scored), 3)
        stats["final_min"] = round(min(final_scored), 3)
        stats["final_scored"] = len(final_scored)
    stats["chosen_scores"] = chosen_scores

    # 逐引擎明细（写进缓存并给每集报告用）
    detail = []
    for n in engines:
        valid = sum(1 for i in range(n_lines) if ok(n, i))
        sc = scored_all.get(n) or []
        detail.append({
            "engine": n,
            "label": engine_label(n),
            "model": (models_used.get(n)
                      or os.path.basename(engine_model(cfg, n) or "") or "-"),
            "lines": valid,
            "from_memory": max(0, valid - len(fresh.get(n, ()))),
            "fresh": len(fresh.get(n, ())),
            "failed": len(misses.get(n, ())) if n in results else n_lines,
            "avg_score": round(sum(sc) / len(sc), 3) if sc else None,
            "max_score": round(max(sc), 3) if sc else None,
            "min_score": round(min(sc), 3) if sc else None,
            "stdev": round(statistics.pstdev(sc), 3) if len(sc) > 1 else None,
            "p90": round(_percentile(sc, 90), 3) if sc else None,
            "p95": round(_percentile(sc, 95), 3) if sc else None,
            "wins": stats["wins"].get(n, 0),
            "seconds": round(timing.get(n, 0.0), 1),
        })
    stats["engines"] = detail
    if leftover:
        stats["untranslated"] = leftover
        log(f"  [提示] {leftover} 句没有合格中文译文，保留原文（可 --redo 重跑）")
    return chosen, stats

