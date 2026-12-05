"""模型清单：**扫 `adapters/*.json`**（每个模型 = 一个适配器 .py + 同名 .json）。

一个模型的全部定义都在一个地方：

    adapters/hy-mt3-1-8b.py     行为：resolve / fetch / load / call
    adapters/hy-mt3-1-8b.json   静态信息：name / id / label / roles / repo / files / pattern / status

JSON 里的 `name` 是代码里用的键（`hy_mt`），`id` 是**入库用的身份**（见 `model_id()`），
文件名是 `label` 转 slug，由 `_load()` 校验（slug(label) 必须等于文件名，否则说明两半配错了）。

本机实际路径由 `resolve.py` 算（并写进 `cache/zhsub.db` 的 `model` 表快照）。
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

ADAPTERS_DIR = Path(__file__).with_name("adapters")
DEFAULT_KIND = "file"
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
DEFAULT_RUNNER = "gguf"
RUNNER_DEFAULT = DEFAULT_RUNNER
VALID_ROLES = ("translate", "clean", "asr", "align", "vad", "score")


def slugify(label: str) -> str:
    """label → 适配器文件名（`Hy-MT3 1.8B` → `hy-mt3-1-8b`）。"""
    return re.sub(r"[^a-z0-9]+", "-", str(label).lower()).strip("-")


def _load() -> dict[str, dict]:
    files = sorted(ADAPTERS_DIR.glob("*.json"))
    if not files:
        raise SystemExit(f"[错误] {ADAPTERS_DIR} 里没有任何模型定义（*.json）")
    models: dict[str, dict] = {}
    for path in files:
        meta = json.loads(io.open(path, encoding="utf-8").read())
        if not isinstance(meta, dict):
            raise SystemExit(f"[错误] {path} 必须是 JSON 对象")
        name = meta.get("name")
        if not name:
            raise SystemExit(f"[错误] {path} 缺 name（代码里用的键，如 hy_mt）")
        if name in models:
            raise SystemExit(f"[错误] {path} 的 name={name} 和别的模型重复")
        for field in ("id", "label", "roles", "files", "pattern"):
            if not meta.get(field):
                raise SystemExit(f"[错误] {path} 缺 {field}")
        mid = meta["id"]
        if not isinstance(mid, str) or not _ID_RE.fullmatch(mid):
            raise SystemExit(f"[错误] {path.name}: id 只能是小写字母数字和 . _ -（现在是 {mid!r}）")
        if any(m["id"] == mid for m in models.values()):
            raise SystemExit(f"[错误] {path.name}: id={mid} 和别的模型重复（id 是入库身份，必须唯一）")
        if isinstance(meta["roles"], str):
            meta["roles"] = [meta["roles"]]
        bad = [r for r in meta["roles"] if r not in VALID_ROLES]
        if bad:
            raise SystemExit(f"[错误] {path}: 未知 role {bad}（可选 {list(VALID_ROLES)}）")
        if slugify(meta["label"]) != path.stem:
            raise SystemExit(f"[错误] {path.name}: 文件名应为 slug(label) = "
                             f"{slugify(meta['label'])}.json")
        if not path.with_suffix(".py").is_file():
            raise SystemExit(f"[错误] {path.name} 旁边缺同名适配器 {path.stem}.py")
        meta.setdefault("kind", DEFAULT_KIND)
        meta.setdefault("status", "ok")
        models[name] = meta
    return models


MODELS = _load()

# 别名 → 规范名（含规范名自己 + label 的 slug）
ALIASES: dict[str, str] = {}
for _name, _meta in MODELS.items():
    ALIASES[_name] = _name
    ALIASES[slugify(_meta["label"])] = _name
    for _alias in _meta.get("aliases", ()):
        ALIASES[str(_alias).lower()] = _name


def canonical(name: str) -> str | None:
    """把别名/大小写/slug 归一成模型名；不认识返回 None。"""
    return ALIASES.get(str(name or "").strip().lower())


def meta(name: str) -> dict | None:
    key = canonical(name)
    return MODELS.get(key) if key else None

def model_id(name: str) -> str | None:
    """入库身份：`tr` / `tr_sec` / `best` 的 `model_id` 存的就是它，对应 `model.id`。

    写在适配器 json 里（固定值），不是从权重文件算的：换名、换路径、重下同一个模型
    都不会让历史译文的归属断掉。id 一经使用不得改；要区分新的模型定义，新增适配器与 id。
    """
    meta_ = meta(name)
    return meta_["id"] if meta_ else None


def options(name: str) -> dict:
    """适配器 json 里声明的运行参数（`options` 段）。

    和 `prompt` 一样：这类「某个引擎自己的参数」跟着模型走，不散落在代码里。
    """
    opts = (meta(name) or {}).get("options")
    return opts if isinstance(opts, dict) else {}


def prompt(name: str) -> dict | None:
    """适配器 json 里声明的专用 prompt（目前只有 CAT-Translate 用）。"""
    spec = (meta(name) or {}).get("prompt")
    return spec if isinstance(spec, dict) else None


def runner(name: str) -> str:
    """用什么东西跑：`gguf`（llama.cpp，默认）/ `nllb` / …

    适配器 json 里不写就是 `gguf`；NLLB 写了 `"runner": "nllb"`。
    """
    return str((meta(name) or {}).get("runner") or RUNNER_DEFAULT)


def fallback(name: str) -> str | None:
    """模型文件缺失时拿哪个顶替（`adapters/*.json` 的 `fallback` 字段）。"""
    alt = (meta(name) or {}).get("fallback")
    return canonical(alt) if alt else None


def is_llm(name: str) -> bool:
    """是否跑在 llama.cpp 上的文本模型（不是 NLLB 那种专用推理）。"""
    key = canonical(name)
    return bool(key) and "translate" in MODELS[key].get("roles", []) and runner(key) == RUNNER_DEFAULT


def can_translate(name: str) -> bool:
    """能不能当翻译引擎用（`--engines` 校验用）：认得 + role 含 translate。"""
    key = canonical(name)
    return bool(key) and "translate" in MODELS[key].get("roles", [])


def llm_engines() -> list[str]:
    """所有能翻译的 llama.cpp 引擎（不筛「本机有没有」，那是模型表的事）。"""
    return [n for n in MODELS if is_llm(n)]


def slug(name: str) -> str | None:
    """该模型的适配器文件名（不带扩展名）。"""
    key = canonical(name)
    return slugify(MODELS[key]["label"]) if key else None


def label(name: str) -> str:
    key = canonical(name)
    return MODELS[key]["label"] if key else str(name)


def enabled() -> list[str]:
    return [k for k, v in MODELS.items() if v.get("status", "ok") == "ok"]


def role_of(name: str) -> str:
    """主角色（数组第一个），给适配器的默认实现用。"""
    key = canonical(name)
    if not key:
        return ""
    meta_ = MODELS[key]
    return meta_.get("roles", ["translate"])[0]


def by_role(role: str, only_enabled: bool = True) -> list[str]:
    return [k for k, v in MODELS.items()
            if role in v.get("roles", []) and (not only_enabled or v.get("status", "ok") == "ok")]


def set_status(name: str, status: str, note: str | None = None) -> Path:
    """改写某个适配器 json 的 status / note（`check_engines --disable-bad` 用）。

    为什么写这里而不写 config：适配器 json 是「这个模型能不能用」的唯一真相，
    模型表只是扫描快照（下次 sync 会跟着 json 一起变）。
    """
    key = canonical(name)
    if key is None:
        raise SystemExit(f"[错误] adapters/*.json 里没有这个模型: {name}")
    path = ADAPTERS_DIR / f"{slugify(MODELS[key]['label'])}.json"
    data = json.loads(io.open(path, encoding="utf-8").read())
    data["status"] = status
    if note:
        data["note"] = note
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    MODELS[key]["status"] = status      # 同步内存，同一次运行里立刻生效
    if note:
        MODELS[key]["note"] = note
    return path


def translate_engines() -> list[str]:
    return by_role("translate")


def clean_engines() -> list[str]:
    """roles 里带 clean 的模型（按 catalog 顺序：gemma3-4b → qwen3 → translategemma）。"""
    return by_role("clean")


def roles() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for name, meta_ in MODELS.items():
        for role in meta_.get("roles", []):
            out.setdefault(role, []).append(name)
    return out
