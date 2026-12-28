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
    translate_model,
)
from videosub.services import llm as llm_local
from videosub.services import memory as tmmem
from videosub.utils.text import valid_language, valid_translation
from videosub.utils.log import get_logger
from videosub.utils.util import _percentile

from .scoring import polish_targets

log = get_logger("翻译")


def _best_model_id(engine: str, index: int, fresh: dict[str, set[int]],
                   cached: dict | None) -> str | None:
    """这一行最优该记谁的 id：这一轮真翻出来的记当前模型，命中记忆库的沿用库里那条。

    不能一律记当前模型：命中记忆库的行是别的模型（别的 id）当年翻出来的，
    记成当前的会让历史归属被覆盖；库里那条自己都不知道（NULL）就留空，不猜。
    """
    model_id = catalog.model_id(engine)
    if index in fresh.get(engine, ()):
        return model_id
    hit = ((cached or {}).get("models") or {}).get(model_id) if model_id else None
    if hit is not None:
        return hit.get("model_id")
    return model_id

def translate(texts: list[str], ctx: dict, src_flores: str, tgt_flores: str,
              src_code: str, tgt_code: str,
              variants: dict | None = None, choose=None,
              since: float | None = None) -> tuple[list[str], dict]:
    """多引擎翻译、记忆库复用与打分择优；评分入库时机由 strategy 决定。

    共享部分：命中记忆库的行直接复用、每个引擎只翻缺的行、翻完立刻打分写库、
    各引擎的无效译文在原会话重译一次、最后按分数择优。管线（strategy）只决定
    「翻译引擎的出参怎么收、什么时候 persist」。
    """
    cfg = ctx["cfg"]
    started = since if since is not None else time.time()
    tcfg = translate_cfg(cfg)
    engines = list(dict.fromkeys(engine_name(e) for e in (tcfg.get("engines") or ["nllb"])))
    variants = variants or {}
    n_lines = len(texts)
    llm_engines = set(catalog.llm_engines())
    allowed = [valid_language(src_flores) and valid_language(tgt_flores)
               and valid_translation(text) for text in texts]
    valid_indices = [i for i, value in enumerate(allowed) if value]
    valid_n = len(valid_indices)
    if valid_n != n_lines:
        log.warn(f"跳过：{n_lines - valid_n} 句原文或语种代码无效，不翻译、不评分、不入库")
    if not valid_indices:
        stats: dict = {"engine": str(tcfg.get("select", "cometkiwi")).lower(),
                       "wins": {}, "engines": [], "chosen_scores": [None] * n_lines}
        if n_lines:
            stats["untranslated"] = n_lines
        return list(texts), stats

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
    fresh: dict[str, set[int]] = {}

    def ok(name: str, index: int) -> bool:
        if not allowed[index] or index in misses.get(name, ()):
            return False
        row = results.get(name) or [None] * n_lines
        text = row[index] if index < len(row) else None
        return valid_translation(text)

    # ── 记忆库 ──────────────────────────────────────────────────────────────
    mem = None if ctx.get("no_memory") else tmmem.open_memory(cfg)
    cached: list[dict | None] = [None] * n_lines
    if mem is not None:
        found = mem.lookup([(texts[i], src_flores, tgt_flores) for i in valid_indices])
        for i, hit in zip(valid_indices, found):
            cached[i] = hit
        hits = sum(1 for c in cached if c and c.get("models"))
        if hits:
            log.info(f"{hits}/{valid_n} 句命中翻译库（{mem.path.name}）")

    # ── CometKiwi：按需加载（第一次要打分时才花那 20 秒）─────────────────────
    comet: dict = {"model": None, "tried": False, "batch": 8}

    comet_adapter = adapters.get("cometkiwi")

    def cache_hit(name: str, index: int) -> dict | None:
        """按实际模型 id 命中：请求引擎名只负责展示，不决定复用哪一条译文。"""
        model_id = catalog.model_id(name)
        if not model_id:
            return None
        return ((cached[index] or {}).get("models") or {}).get(model_id)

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
    log.info("管线: " + strategy.describe)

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
            model_id = catalog.model_id(name)   # 入库身份：json 声明的 id
            rows: list[tuple[str, str, str, dict[str, dict], dict | None]] = [
                (texts[i], src_flores, tgt_flores,
                 {name: {"text": results[name][i], "score": scores[name][i],
                         "model_id": model_id,
                         "sec": (secs.get(name) or [None] * n_lines)[i]}}, None)
                for i in idxs]
            written = mem.save_many(rows)
            scored = sum(1 for i in idxs if scores[name][i] is not None)
            log.info(f"{engine_label(name)} 写入 {written} 条"
                     f"（{scored}/{len(idxs)} 条带分）")

    def retry_invalid(name, idxs, got, retry, llm=None) -> list[int]:
        """本路无效结果最多重试一次；原文兜底不参与候选择优。"""
        bad = []
        for i in idxs:
            if valid_translation(got[i]):
                continue
            got[i] = None
            fresh[name].discard(i)
            misses[name].add(i)
            bad.append(i)
        if not bad or not tcfg.get("retry_missing", True):
            return []
        log.info(f"{engine_label(name)} 重译 {len(bad)} 句无效译文，原会话重试一次…")
        started_retry = time.time()
        try:
            out = retry(bad) or []
        except (Exception, SystemExit) as exc:
            log.warn(f"{engine_label(name)} 重译失败，交由其他引擎/原文：{exc}")
            return []
        line_secs = (getattr(llm, "last_sec_per_line", []) or []
                     if llm is not None else
                     [round((time.time() - started_retry) / len(bad), 3)] * len(bad))
        fixed = []
        for k, i in enumerate(bad):
            text = out[k] if k < len(out) else None
            if k < len(line_secs):
                secs[name][i] = line_secs[k]
            if valid_translation(text):
                got[i] = text
                misses[name].discard(i)
                fresh[name].add(i)
                fixed.append(i)
        log.info(f"{engine_label(name)} 重译补回 {len(fixed)} 句")
        return fixed

    # ── 各引擎翻译 ──────────────────────────────────────────────────────────
    def _translate_one(name: str) -> None:
        """翻译单个引擎，并完成打分与入库。"""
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
                if not allowed[i]:
                    continue
                hit = cache_hit(name, i)
                if hit and valid_translation(hit.get("text")):
                    got_m[i] = hit["text"]
                    scores[name][i] = hit.get("score")
                    secs[name][i] = hit.get("sec")
                    if hit.get("model"):
                        models_used.setdefault(name, hit["model"])
                else:
                    need.append(i)
            if need:
                log.info(f"{label} 新译 {len(need)} 句（记忆库已有 {valid_n - len(need)} 句）")
                _t_mt = time.time()
                adapter = adapters.get(name)
                results[name] = got_m
                out_m = adapter.translate([own_src[i] for i in need], cfg,
                                          src_flores, tgt_flores)
                _per = round((time.time() - _t_mt) / max(len(need), 1), 3)
                for i in need:
                    secs[name][i] = _per
                for k, i in enumerate(need):
                    text = out_m[k] if k < len(out_m) else None
                    if valid_translation(text):
                        got_m[i] = text
                        fresh[name].add(i)
                    else:
                        misses[name].add(i)
                retry_invalid(name, need, got_m, lambda bad: adapter.translate(
                    [own_src[i] for i in bad], cfg, src_flores, tgt_flores))
                models_used.setdefault(name, os.path.basename(engine_model(cfg, name) or ""))
            else:
                log.info(f"{label} 全部命中记忆库（{valid_n} 句）")
            results[name] = [g if g is not None else own_src[i] for i, g in enumerate(got_m)]
            persist(name, sorted(fresh[name]))
        elif name in llm_engines:
            label = engine_label(name)
            own_src = source_for(name)
            got: list[str | None] = [None] * n_lines
            results[name] = got
            misses[name] = set()
            scores[name] = [None] * n_lines
            secs[name] = [None] * n_lines
            fresh[name] = set()
            need: list[int] = []
            for i in range(n_lines):
                if not allowed[i]:
                    continue
                hit = cache_hit(name, i)
                if hit and valid_translation(hit.get("text")):
                    got[i] = hit["text"]
                    scores[name][i] = hit.get("score")
                    secs[name][i] = hit.get("sec")
                    if hit.get("model"):
                        models_used.setdefault(name, hit["model"])
                else:
                    need.append(i)
            if not need:
                log.info(f"{label} 全部命中记忆库（{valid_n} 句）")
                results[name] = [g if g is not None else own_src[i] for i, g in enumerate(got)]
                return
            resolved = translate_model(cfg, name)
            if not resolved:
                log.warn(f"{label} 跳过（还没有模型文件："
                         f"{os.path.basename(engine_model(cfg, name) or '?')}）")
                for i in need:
                    misses[name].add(i)
                results[name] = [g if g is not None else own_src[i] for i, g in enumerate(got)]
                return
            llm = adapters.load(name, cfg, log=get_logger("翻译"), path=resolved, role="翻译",
                                    gpu_layers=engine_layers(cfg, name), label=label,
                                    prompt=engine_prompt(cfg, name))
            if not llm.usable:
                log.warn(f"{label} 跳过（{llm.error or '不可用'}）")
                for i in need:
                    misses[name].add(i)
                results[name] = [g if g is not None else own_src[i] for i, g in enumerate(got)]
                return
            models_used[name] = os.path.basename(llm.path or resolved or "")
            log.info(f"{label} 新译 {len(need)} 句（记忆库已有 {valid_n - len(need)} 句）")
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
            fixed = retry_invalid(name, need, got, lambda bad: adapters.call(
                name, llm, [own_src[i] for i in bad], src_code, tgt_code, temperature=0.35), llm)
            persist(name, fixed)
            results[name] = [g if g is not None else own_src[i] for i, g in enumerate(got)]
            if misses[name]:
                log.warn(f"{label} {len(misses[name])} 句没翻出来，这些行交由其他引擎/原文")
        else:
            log.warn(f"跳过：未知引擎: {name}")

    timing: dict[str, float] = {}
    for name in engines:
        _t_engine = time.time()
        try:
            _translate_one(name)
        except (Exception, SystemExit) as exc:
            log.warn(f"{engine_label(name)} 翻译失败，交由其他引擎/原文：{exc}")
            row = results.setdefault(name, [None] * n_lines)
            scores.setdefault(name, [None] * n_lines)
            secs.setdefault(name, [None] * n_lines)
            fresh.setdefault(name, set())
            misses.setdefault(name, set())
            for i in valid_indices:
                if not valid_translation(row[i]):
                    row[i] = None
                    fresh[name].discard(i)
                    misses[name].add(i)
        finally:
            if name in llm_engines:
                # 同一会话重试完再释放，不重复加载。
                llm_local.release_llm("翻译")
            timing[name] = time.time() - _t_engine

    if not results:
        raise SystemExit("所有翻译引擎都不可用")

    names = list(results)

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
            log.info(f"补评分 {len(flat)} 条")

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
        targets = [i for i in plan["targets"] if allowed[i]]
        plan = {**plan, "targets": targets,
                "empty": sum(1 for i in targets if best_scores[i] is None)}
        if targets:
            label = engine_label(pname)
            detail = (f"最低 P{pct:g} 的 {plan['worst']} 行（阈值 {plan['threshold']:.2f}）"
                      if plan["worst"] else "0 行（本集还没有分数）")
            log.info(f"复译 {label} 处理 {len(targets)} 行 = {detail}"
                     + (f" + 尚未翻出的 {plan['empty']} 行" if plan["empty"] else ""))
            resolved_p = translate_model(cfg, pname)
            if not resolved_p:
                log.warn(f"{label} 跳过（还没有模型文件）")
            else:
                try:
                    llm_p = adapters.load(pname, cfg, log=get_logger("翻译"), path=resolved_p, role="翻译",
                                         gpu_layers=engine_layers(cfg, pname),
                                         label=label, prompt=engine_prompt(cfg, pname))
                    if not llm_p.usable:
                        log.warn(f"{label} 跳过（{llm_p.error or '不可用'}）")
                    else:
                        results[pname] = [None] * n_lines
                        misses[pname] = set(targets)
                        scores[pname] = [None] * n_lines
                        secs[pname] = [None] * n_lines
                        fresh[pname] = set()
                        models_used[pname] = os.path.basename(llm_p.path or resolved_p or "")
                        names.append(pname)
                        if pname not in engines:
                            engines.append(pname)
                        own_src = source_for(pname)
                        src_p = [own_src[i] for i in targets]
                        got_p = adapters.call(pname, llm_p, src_p, src_code, tgt_code)
                        line_secs = getattr(llm_p, "last_sec_per_line", []) or []
                        for k, i in enumerate(targets):
                            if k < len(line_secs):
                                secs[pname][i] = line_secs[k]
                            text = got_p[k] if k < len(got_p) else None
                            if valid_translation(text):
                                results[pname][i] = text
                                misses[pname].discard(i)
                                fresh[pname].add(i)
                        retry_invalid(pname, targets, results[pname], lambda bad: adapters.call(
                            pname, llm_p, [own_src[i] for i in bad], src_code, tgt_code,
                            temperature=0.35), llm_p)
                        persist(pname, sorted(fresh[pname]))
                        log.info(f"复译 {label} 补出 {len(fresh[pname])} 行")
                except (Exception, SystemExit) as exc:
                    log.warn(f"复译 {label} 失败，保留其他引擎/原文：{exc}")
                finally:
                    llm_local.release_llm("翻译")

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
            mid = _best_model_id(win, index, fresh, cached[index])
            best_rows.append((src, src_flores, tgt_flores,
                              {"engine": win, "text": results[win][index],
                               "score": sc, "model_id": mid}))

    if mem is not None and best_rows:
        n = mem.save_best(best_rows)
        log.info(f"更新 best {n} 行")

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
            "failed": len(misses.get(n, ())) if n in results else valid_n,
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
        log.warn(f"{leftover} 句没有合格中文译文，保留原文")
    return chosen, stats
