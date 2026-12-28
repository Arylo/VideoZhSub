"""模型目录（modelhub）：支持哪些模型、对应哪个 gguf、现在能不能用。

对外 API：
    catalog.MODELS / catalog.canonical(name) / catalog.meta(name)
    resolve.resolve(name, override=None) -> Path | None      单个解析
    resolve.resolve_all() -> dict[str, Path | None]          全量解析
    apply(cfg) -> cfg                                        把解析结果写入运行时上下文
    table() -> list[dict]                                    给日志/命令行用的表格
    fetch.fetch(names, dry_run=False, force=False)            下载（默认跳过已有；force 覆盖）

命令行：
    python -m videosub.modelhub list [--json] [--missing]
    python -m videosub.modelhub resolve <engine>
    python -m videosub.modelhub verify
    python -m videosub.modelhub fetch [engine ...] [--all] [--dry-run] [--force]
"""

from __future__ import annotations

import importlib

DISABLED_NOTE = "catalog 里标了 disabled，见 catalog.py 的 note"


def __getattr__(name: str):
    """按需加载子模块：导入包本身不应触发 catalog 的启动期校验。"""
    if name in ("catalog", "fetch", "resolve"):
        return importlib.import_module(f"{__name__}.{name}")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def table(names: list[str] | None = None) -> list[dict]:
    """每个模型一行：名字 / 显示名 / 角色 / 状态 / 解析到的路径。"""
    from . import catalog, resolve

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
    from . import catalog, resolve

    found = resolve.resolve(name)
    if found is None:
        meta = catalog.MODELS.get(catalog.canonical(name) or "") or {}
        expected = (meta.get("files") or [name])[0]
        raise SystemExit(f"找不到 {label}（{expected}），请放进 {resolve.models_dir()}")
    return str(found)


def apply(cfg: dict, log=None, extra_engines=None) -> dict:
    """把解析结果写入运行时 cfg：

        cfg["asr_model"] / cfg["asr_aligner"] / cfg["nllb_model"] / cfg["hf_home"]
        cfg["asr"]["vad_model"]
        cfg["llm"]["model"] / cfg["llm"]["clean_models"]
        cfg["translate"]["models"][<engine>]
        cfg["translate"]["cometkiwi"]["ckpt"]

    cfg 中已有的路径值作为 override 优先参与解析。
    `extra_engines` 只额外解析路径（例如 --polish 的引擎），不把它加入主翻译引擎。
    """
    from . import catalog, resolve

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
    engines = list(tcfg.get("engines") or [])
    for extra in (extra_engines or ()):
        if extra and extra not in engines:
            engines.append(extra)
    for engine in engines:
        path = resolve.resolve(engine, old_models.get(engine))
        if path:
            picked[engine] = str(path)
    tcfg["models"] = picked

    # 清洗：参与融合的引擎由模型表决定（role 含 clean ∩ 当前翻译引擎）。
    # 每个引擎只用自己的文件；不同模型解析到同一路径时只留排在前的一路。
    from ..modelhub.params import clean_engines

    old_clean = lcfg.get("clean_models") or {}
    clean = {}
    for engine in clean_engines(cfg):
        key = str(engine).lower()
        path = tcfg["models"].get(key)
        if key in old_clean:
            found = resolve.resolve(key, old_clean[key])
            path = str(found) if found else None
        elif not path:
            found = resolve.resolve(key)
            path = str(found) if found else None
        clean[key] = path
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
            log.info(f"{state} {row['label']:26} {row['path'] or row['file']}")
    return cfg


# 主管线跑之前必须各至少有一个可用模型的角色（角色名 → 给用户看的称呼）
REQUIRED_ROLES = (
    ("vad", "VAD"),
    ("asr", "ASR"),
    ("align", "对齐器"),
    ("clean", "清洗"),
    ("translate", "翻译"),
    ("score", "评分"),
)

def role_status() -> dict[str, list[str]]:
    """角色 → 本机**真的解析得到文件**的模型名（空列表 = 这个角色一个都没有）。

    禁用（json 里 status 不是 ok）和文件缺失都不算；和真正加载时用同一套解析。
    """
    from . import catalog, resolve

    return {role: [n for n in catalog.by_role(role) if resolve.resolve(n)]
            for role, _ in REQUIRED_ROLES}

def require_roles() -> dict[str, list[str]]:
    """六类模型各至少一个；缺哪类就 SystemExit（主管线启动前调）。"""
    from . import resolve

    states = role_status()
    missing = [f"{label}（role {role}）"
               for role, label in REQUIRED_ROLES if not states[role]]
    if missing:
        raise SystemExit("这几类模型一个都没找到：" + "、".join(missing)
                         + f"\n把模型放进 {resolve.models_dir()}，文件名按 adapters/*.json 的 pattern；"
                         "\npython -m videosub.modelhub verify 可以逐类看缺什么。")
    return states

__all__ = ["catalog", "resolve", "fetch", "table", "missing", "need", "apply",
           "REQUIRED_ROLES", "role_status", "require_roles"]
