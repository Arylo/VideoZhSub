"""模型目录（modelhub）：支持哪些模型、对应哪个 gguf、现在能不能用。

对外 API：
    catalog.MODELS / catalog.canonical(name) / catalog.meta(name)
    resolve.resolve(name, override=None) -> Path | None      单个解析
    resolve.resolve_all() -> dict[str, Path | None]          全量解析
    apply(cfg) -> cfg                                        把解析结果写回配置（老形状）
    table() -> list[dict]                                    给日志/命令行用的表格
    fetch.fetch(names) / convert.convert(name)               下载 / 转换

命令行：
    python -m videosub.modelhub list [--json] [--missing]
    python -m videosub.modelhub resolve <engine>
    python -m videosub.modelhub verify
    python -m videosub.modelhub fetch [engine ...] [--all] [--dry-run]
"""

from __future__ import annotations

from . import catalog, convert, fetch, resolve

DISABLED_NOTE = "catalog 里标了 disabled，见 catalog.py 的 note"


def table(names: list[str] | None = None) -> list[dict]:
    """每个模型一行：名字 / 显示名 / 角色 / 状态 / 解析到的路径。"""
    rows = []
    for name in (names or list(catalog.MODELS)):
        key = catalog.canonical(name) or name
        meta = catalog.MODELS.get(key, {})
        path = resolve.resolve(key)
        rows.append({
            "engine": key,
            "label": meta.get("label", key),
            "role": ",".join(meta.get("roles", ["?"])),
            "status": meta.get("status", "ok"),
            "file": meta.get("files", [""])[0],
            "path": str(path) if path else None,
            "note": meta.get("note", ""),
        })
    return rows


def missing(names: list[str] | None = None) -> list[str]:
    return [r["engine"] for r in table(names) if r["path"] is None]


def need(name: str, label: str) -> str:
    """解析模型路径；缺了就 SystemExit（用户级错误，消息里带期望的文件名）。

    到“真的要用这个模型”的时候才调，不要一启动就把可选模型都查一遍。
    """
    found = resolve.resolve(name)
    if found is None:
        meta = catalog.MODELS.get(catalog.canonical(name) or "") or {}
        expected = (meta.get("files") or [name])[0]
        raise SystemExit(f"[错误] 找不到 {label}（{expected}），请放进 {resolve.models_dir()}")
    return str(found)


def apply(cfg: dict, log=None) -> dict:
    """把解析结果写回 cfg（只在内存里），保持老的键形状，消费方代码不用改：

        cfg["asr_model"] / cfg["asr_aligner"] / cfg["nllb_model"] / cfg["hf_home"]
        cfg["asr"]["vad_model"]
        cfg["llm"]["model"] / cfg["llm"]["clean_models"]
        cfg["translate"]["models"][<engine>]
        cfg["translate"]["cometkiwi"]["ckpt"]

    配置里如果还写着这些键（老配置 / 想指定某个文件），它会作为 override 优先。
    """
    tcfg = cfg.setdefault("translate", {})
    lcfg = cfg.setdefault("llm", {})
    acfg = cfg.setdefault("asr", {})

    def put(key: str, spec):
        path = resolve.resolve(key, spec)
        return str(path) if path else (spec or None)

    # 识别 / 校对 / VAD
    old_asr = cfg.get("asr_model")
    cfg["asr_model"] = put("asr", old_asr)
    old_aligner = cfg.get("asr_aligner")
    cfg["asr_aligner"] = put("aligner", old_aligner)
    acfg["vad_model"] = put("vad", acfg.get("vad_model")) or ""

    # NLLB / HF 缓存
    old_nllb = cfg.get("nllb_model")
    cfg["nllb_model"] = put("nllb", old_nllb)
    cfg["hf_home"] = str(resolve.models_dir() / "hf")

    # 翻译引擎
    old_models = tcfg.get("models") or {}
    picked = {}
    for engine in (tcfg.get("engines") or []):
        path = resolve.resolve(engine, old_models.get(engine))
        if path:
            picked[engine] = str(path)
    tcfg["models"] = picked

    # 清洗：参与融合的引擎由模型表决定（role 含 clean ∩ 当前翻译引擎）；
    # TranslateGemma 那一位用 gemma3_4b 的文件（同一个家族，prompt 兼容）。
    # 按**文件路径去重**：gemma3_4b 自己也参与清洗时，两个 key 指向同一个 gguf，只洗一遍。
    from ..modelhub.params import clean_engines

    old_clean = lcfg.get("clean_models") or {}
    clean = {}
    for engine in clean_engines(cfg):
        key = str(engine).lower()
        if key in ("translategemma", "gemma", "gemma3"):
            path = resolve.resolve("gemma3_4b", old_clean.get(key) or lcfg.get("model"))
            clean[key] = str(path) if path else None
        else:
            clean[key] = tcfg["models"].get(key) or str(resolve.resolve(key) or "") or None
    seen: dict[str, str] = {}
    for key, path in clean.items():          # 同一个文件只留先出现的那一路
        if not path or path in seen.values():
            continue
        seen[key] = path
    clean = seen
    lcfg.pop("clean_models", None)
    if clean:
        lcfg["clean_models"] = clean
    main_clean = resolve.resolve("gemma3_4b", lcfg.get("model"))
    lcfg["model"] = str(main_clean) if main_clean else None

    # 打分模型
    ck = tcfg.setdefault("cometkiwi", {})
    comet = resolve.resolve("cometkiwi", ck.get("ckpt"))
    if comet:
        local = catalog.MODELS["cometkiwi"].get("local_file", "")
        ck["ckpt"] = str(comet / local) if local else str(comet)
    else:
        ck["ckpt"] = ck.get("ckpt") or ""

    if log:
        for row in table():
            state = "OK  " if row["path"] else "缺失"
            log(f"  {state} {row['label']:26} {row['path'] or row['file']}")
    return cfg


__all__ = ["catalog", "resolve", "fetch", "convert", "table", "missing", "need", "apply"]
