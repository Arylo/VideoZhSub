"""环境变量、路径与联动常量 —— 全项目唯一入口。

别的文件**不要再**写 ``os.environ.get("ZHSUB_...")``：变量名、默认值、
``.env`` 的读取，以及 ``ZHSUB_HOME`` 下 models/cache/work 怎么拼，都只在这里定义。

取值顺序：
    已存在的系统环境变量  >  仓库根的 ``.env``  >  这里的默认值

导入本模块即生效（``load_env_file()`` → ``apply_defaults()``），
路径统一用 ``env.expand()``，跨平台支持 ``%VAR%`` / ``${VAR}`` / ``~``。

没有配置层：行为开关就是代码里的默认值；跟模型有关的参数在 ``adapters/*.json`` 的
``options`` / ``prompt`` 里，这里只管**本机差异**（数据目录、ffmpeg 位置）。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

# 本文件在 videosub/ 里，仓库根是上一级
ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = ROOT / ".env"

# 平台判定只在此处（Windows 用 Vulkan/AMF，macOS 用 Metal/libx264）。
IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"

# 随仓库字体（macOS 默认用思源黑体，Windows 仍用系统雅黑）
FONT_DIR = ROOT / "assets" / "fonts"

_PERCENT_VAR = re.compile(r"%([A-Za-z_][A-Za-z0-9_]*)%")

# ── 变量名 ───────────────────────────────────────────────────────────────────
# 数据根目录为 ZHSUB_HOME；models / cache / work 均为其固定子目录。
HOME = "ZHSUB_HOME"

FFMPEG = "ZHSUB_FFMPEG"
FFPROBE = "ZHSUB_FFPROBE"
FFMPEG_DIR = "ZHSUB_FFMPEG_DIR"

HF_HOME = "HF_HOME"
HF_ENDPOINT = "HF_ENDPOINT"
HF_HUB_ENABLE_HF_TRANSFER = "HF_HUB_ENABLE_HF_TRANSFER"
HF_HUB_ENABLE_XET = "HF_HUB_ENABLE_XET"
HF_HUB_DISABLE_XET = "HF_HUB_DISABLE_XET"
HF_HUB_OFFLINE = "HF_HUB_OFFLINE"
TRANSFORMERS_OFFLINE = "TRANSFORMERS_OFFLINE"
TRANSFORMERS_VERBOSITY = "TRANSFORMERS_VERBOSITY"
GGML_VK_DISABLE_COOPMAT = "GGML_VK_DISABLE_COOPMAT"

SYNC_CHUNK = "ZHSUB_SYNC_CHUNK"
SYNC_PUSH_CHUNK = "ZHSUB_SYNC_PUSH_CHUNK"

# ZHSUB_HOME 下的固定子目录名
SUBDIRS = ("models", "cache", "work")

# 兼容常见的通用写法（别的工具也这么叫）
FFMPEG_ALIASES = (FFMPEG, "FFMPEG_PATH")
FFPROBE_ALIASES = (FFPROBE, "FFPROBE_PATH")
FFMPEG_DIR_ALIASES = (FFMPEG_DIR,)


def load_env_file(path: Path | str = ENV_PATH) -> None:
    """把 .env 读进 os.environ（**不覆盖**已存在的变量，临时 export 可以顶掉 .env）。

    装了 python-dotenv 就用它（支持 ``${VAR}`` / ``${VAR:-默认值}`` 插值）；没装就用内置的
    极简解析，这样把本目录拷到别的机器上不会因为少一个包装不起来。
    """
    path = Path(path)
    if not path.is_file():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        load_dotenv = None
    if load_dotenv is not None:
        load_dotenv(path, override=False, encoding="utf-8")
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line[0] in "#;" or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.split(" #")[0].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, os.path.expandvars(value))


def default_home() -> Path:
    """数据根目录默认值。

    Windows: ``%LOCALAPPDATA%/VideoZhSub``（没有就退到 ~）；
    macOS:   ``~/Library/Application Support/VideoZhSub``；
    其它:    ``$XDG_DATA_HOME/VideoZhSub`` 或 ``~/VideoZhSub``。
    """
    if IS_MACOS:
        base = Path.home() / "Library" / "Application Support"
    else:
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME") or Path.home()
    return Path(base) / "VideoZhSub"

def _expand_percent(text: str) -> str:
    """展开 ``%VAR%``。

    Windows 的 ``expandvars`` 原生认 ``%VAR%``；POSIX 只认 ``$VAR``/``${VAR}``，
    而 SPEC 的默认值统一写成 ``%ZHSUB_HOME%/models``，所以这里自己补一遍。
    """
    if IS_WINDOWS:
        return text
    return _PERCENT_VAR.sub(lambda m: os.environ.get(m.group(1), m.group(0)), text)


def _raw(value: str) -> str:
    """展开 ``${VAR}`` / ``%VAR%`` / ``~``（不碰斜杠）。"""
    return os.path.expanduser(os.path.expandvars(_expand_percent(str(value))))


def expand(value: str) -> str:
    """展开环境变量（先保证 ``ZHSUB_HOME`` 已就位，否则 ``%ZHSUB_HOME%`` 展不开）。"""
    apply_defaults()
    return _raw(value)


def normalize(value: str) -> str:
    """展开 + 统一斜杠（路径用这个，URL 用 ``expand``）。"""
    return os.path.normpath(expand(value))


# ── 读写 ─────────────────────────────────────────────────────────────────────
def get(key: str, default: str | None = None) -> str | None:
    """读环境变量（没设就返回 default，不展开）。"""
    return os.environ.get(key, default)


def set_default(key: str, value: str) -> str:
    """只在该变量**没设**时写入（已存在的系统环境变量 / .env 优先）。"""
    return os.environ.setdefault(key, str(value))


def snapshot() -> dict[str, str]:
    """当前环境的独立副本，供子进程继承与覆盖。"""
    return dict(os.environ)


def apply_defaults() -> None:
    """ZHSUB_HOME 没配就补默认值，配了的也统一成绝对路径和当前平台的斜杠。"""
    os.environ[HOME] = os.path.abspath(
        os.path.normpath(_raw(os.environ.get(HOME) or str(default_home()))))


def data_dir(kind: str = "") -> Path:
    """``ZHSUB_HOME`` 或 ``ZHSUB_HOME/<kind>``（models/cache/work）。"""
    apply_defaults()
    kind = kind.strip().lower().strip("\\/")
    if not kind:
        return Path(os.environ[HOME])
    return Path(os.environ[HOME]) / kind


def aliases(tool: str) -> tuple[str, ...]:
    """某个可执行文件的环境变量候选名（含隔壁工具留下的老名字）。"""
    name = tool.strip().lower()
    if name == "ffmpeg":
        return FFMPEG_ALIASES
    if name == "ffprobe":
        return FFPROBE_ALIASES
    return ("ZHSUB_" + name.upper(), name.upper() + "_PATH")


def tool_dir_patterns() -> list[str]:
    """找不到可执行文件时去这些目录翻（glob 写法）。"""
    hint = expand(os.environ.get(FFMPEG_DIR, ""))
    if not hint:
        return []
    # .env 里只给目录（ZHSUB_FFMPEG_DIR）时自动认 ffbin-* 子目录；
    # win32/ 是 Windows 便携包的老布局，别的平台不去找。
    patterns = [os.path.join(hint, "ffbin-*")]
    if IS_WINDOWS:
        patterns.append(os.path.join(hint, "win32"))
    patterns.append(hint)
    return patterns

def font_family() -> str:
    """烧字幕用的默认字体族名（随仓库字体只带思源黑体；Windows 保持系统雅黑）。"""
    return "Source Han Sans SC" if IS_MACOS else "Microsoft YaHei"


# ── 文档 / .env.example 的唯一来源 ────────────────────────────────────────────
# group 决定 .env.example 分几节；default/note 同时喂给 videosub/docs/config.md 的环境变量表。
SPEC: tuple[dict, ...] = (
    {"group": "数据目录", "key": HOME, "sample": "~/VideoZhSub",
     "default": "Windows: %LOCALAPPDATA%\\VideoZhSub；macOS: ~/Library/Application Support/VideoZhSub",
     "note": "数据根目录；不写就用上面的平台默认值，models / cache / work 是它下面的固定子目录，不单独设变量"},

    {"group": "ffmpeg / ffprobe", "key": FFMPEG, "sample": "/opt/homebrew/bin/ffmpeg",
     "default": "PATH 自动找（Windows 常见 C:\\ffmpeg\\bin\\ffmpeg.exe）",
     "note": "ffmpeg 可执行文件；不写就按 ZHSUB_FFMPEG_DIR / 仓库内 bin / PATH 顺序找，也认 FFMPEG_PATH"},
    {"group": "ffmpeg / ffprobe", "key": FFPROBE, "sample": "/opt/homebrew/bin/ffprobe",
     "default": "ffmpeg 同目录 → PATH", "note": "ffprobe 可执行文件；也认 FFPROBE_PATH"},
    {"group": "ffmpeg / ffprobe", "key": FFMPEG_DIR, "sample": "/opt/homebrew/bin",
     "default": "无", "note": "只给目录也行：自动找 ffbin-*（Windows 还认 win32）"},

    {"group": "HuggingFace / 运行期", "key": HF_HOME, "sample": "%ZHSUB_HOME%/models/hf",
     "default": "ZHSUB_HOME/models/hf", "note": "HuggingFace 缓存（CometKiwi / NLLB 用）"},
    {"group": "HuggingFace / 运行期", "key": HF_ENDPOINT, "sample": "https://hf-mirror.com",
     "default": "官方地址", "note": "下载镜像（cli/fetch_models.py 默认用镜像）"},
    {"group": "HuggingFace / 运行期", "key": HF_HUB_ENABLE_HF_TRANSFER, "sample": "1",
     "default": "1（fetch_models 设）", "note": "多线程下载，需要 hf_transfer；出问题就设 0"},
    {"group": "HuggingFace / 运行期", "key": HF_HUB_ENABLE_XET, "sample": "0",
     "default": "0", "note": "下载器 Xet 开关；1/true/yes 允许使用，镜像下载建议保持关闭"},
    {"group": "HuggingFace / 运行期", "key": HF_HUB_DISABLE_XET, "sample": "1",
     "default": "1（未启用 Xet 时）", "note": "HuggingFace Hub 禁用 Xet；显式设置优先于下载器默认值"},
    {"group": "HuggingFace / 运行期", "key": HF_HUB_OFFLINE, "sample": "1",
     "default": "1（prepare_hf_env 设）", "note": "断网也不去问 HuggingFace"},
    {"group": "HuggingFace / 运行期", "key": TRANSFORMERS_OFFLINE, "sample": "1",
     "default": "1（同上）", "note": "同上"},
    {"group": "HuggingFace / 运行期", "key": TRANSFORMERS_VERBOSITY, "sample": "warning",
     "default": "critical", "note": "压掉 transformers 的噪声日志"},
    {"group": "HuggingFace / 运行期", "key": GGML_VK_DISABLE_COOPMAT, "sample": "1",
     "default": "1（走 Vulkan 时）",
     "note": "部分 AMD 核显（RDNA3）开 coopmat 会崩，别设成 0；Metal 不读这个"},
    {"group": "远端同步", "key": "ZHSUB_SYNC_URL",
     "sample": "https://videosub-cf.<account>.workers.dev", "default": "",
     "note": "videosub-cf 地址；与 ZHSUB_SYNC_TOKEN 同时非空才启用远端同步"},
    {"group": "远端同步", "key": "ZHSUB_SYNC_TOKEN",
     "sample": "与 Cloudflare KV 里 token 一致", "default": "",
     "note": "拉取远端记忆库 / 回推新数据的鉴权 token"},
    {"group": "远端同步", "key": SYNC_CHUNK, "sample": "1000", "default": "1000",
     "note": "拉取每页行数；未设、空、非整数或非正数时回退默认值"},
    {"group": "远端同步", "key": SYNC_PUSH_CHUNK, "sample": "250", "default": "250",
     "note": "推送每页行数；未设、空、非整数或非正数时回退默认值"},
)


def _disp_width(text: str) -> int:
    """终端/编辑器显示宽度：全角/日文/中文按 2 格算。"""
    import unicodedata

    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F", "A") else 1 for ch in text)


def render_env_example() -> str:
    """按 SPEC 生成 ``.env.example`` 全文。"""
    out = [
        "# .env 模板 —— 复制成 .env 后再改（copy .env.example .env；.env 不进 git）",
        "#",
        "# ⚠ 本文件由 `python cli/gen_env_example.py` 从 videosub/utils/env.py 的 SPEC 生成，别手改。",
        "# 优先级：已存在的系统环境变量 > .env > 代码默认值；默认值够用就保持注释（#）不动。",
    ]
    group = None
    for row in SPEC:
        if row["group"] != group:
            group = row["group"]
            out += ["", f"# ── {group} " + "─" * max(8, 60 - _disp_width(group))]
        if row.get("required"):
            out.append(f"# 必填：{row['note']}")
            out.append(f"{row['key']}=<{row['sample']}>")
        else:
            out.append(f"#{row['key']}={row['sample'] or row['default']}   # {row['note']}")
    return "\n".join(out).rstrip() + "\n"


def render_doc_table() -> str:
    """按 SPEC 生成 videosub/docs/config.md 里的 markdown 表。"""
    rows = ["| 变量 | 默认 | 作用 |", "|---|---|---|"]
    for row in SPEC:
        rows.append(f"| `{row['key']}` | {row['default']} | {row['note']} |")
    return "\n".join(rows)


# 导入即生效：先把 .env 读进来，再补默认值。
load_env_file()
apply_defaults()
