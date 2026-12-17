"""逐个 GGUF 翻译引擎体检：加载、翻译与测速。

    python cli/check_engines.py
    python cli/check_engines.py --engines galtransl,rinna

先同步本机模型表；体检结果写入 model_file 的 ok / error / missing。
disabled 须先恢复 pending；首个失败写入状态后立即停止。
NLLB 与非翻译角色尚不支持体检。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]   # 仓库根（cli/ 的上一级）
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _args  # noqa: E402  （cli/_args.py）

from videosub import modelhub  # noqa: E402
from videosub.modelhub import params  # noqa: E402
from videosub.modelhub import catalog  # noqa: E402
from videosub.services import llm as llm_local  # noqa: E402
from videosub.services import models_db  # noqa: E402
from videosub.utils.gguf import gguf_meta  # noqa: E402
from videosub.utils import env  # noqa: E402
from videosub.utils.text import valid_translation  # noqa: E402
from videosub.utils.util import prepare_hf_env  # noqa: E402

SAMPLES = [
    "先生、私は気分が悪くて、それで…",
    "あの、えっと、今日はいい天気ですね。",
    "やめて、そんなことしないで！",
]


def check(name: str, cfg: dict) -> dict:
    label = params.engine_label(name)
    path = env.expand(params.translate_model(cfg, name) or "") or None
    out = {"engine": name, "label": label, "model": os.path.basename(path or ""),
           "arch": "", "load_s": 0.0, "sec_per_line": 0.0, "ok": False, "why": "",
           "sample": "", "gpu_layers": params.engine_layers(cfg, name), "status": "error"}
    if not path or not Path(path).is_file():
        out["why"] = "模型文件不存在"
        out["status"] = "missing"
        return out
    out["arch"] = gguf_meta(path)["arch"]

    t0 = time.time()
    from videosub.modelhub import adapters
    from videosub.modelhub.adapters.roles import GGUFProtocol

    try:
        llm = llm_local.get_llm(cfg, log=lambda *_: None, path=path, role="翻译",
                                gpu_layers=params.engine_layers(cfg, name), label=label,
                                protocol=GGUFProtocol(adapters.get(name).meta,
                                                      params.engine_prompt(cfg, name)))
        out["load_s"] = round(time.time() - t0, 1)
        if not llm.usable:
            out["why"] = llm.error or "加载失败"
            return out

        t0 = time.time()
        got = llm.translate(list(SAMPLES), "ja", "zh")
        elapsed = time.time() - t0
        out["sec_per_line"] = round(elapsed / len(SAMPLES), 1)
        valid = [g for g in got if valid_translation(g)]
        out["sample"] = " / ".join(valid[:2]) or "(空)"
    finally:
        llm_local.release_llm("翻译")

    if not valid:
        out["why"] = "一句都翻不出来"
        return out
    if out["sec_per_line"] > 25:
        out["why"] = f"太慢（{out['sec_per_line']}s/行）"
        return out
    out["ok"] = True
    out["status"] = "ok"
    return out


def main() -> int:
    args = _args.parser_for(__file__).parse_args()
    models_db.sync()
    candidates = models_db.check_engines()
    names = ([params.engine_name(x) for x in args.engines.split(",") if x.strip()]
             if args.engines else candidates)
    print("仅支持 GGUF 翻译体检；NLLB 与非翻译角色暂不支持，未体检状态保持不变。")
    for name in names:
        if not catalog.can_translate(name):
            print(f"[错误] {name}: 不是支持的翻译模型", file=sys.stderr)
            return 1
        if name not in candidates:
            print(f"[错误] {name}: 已禁用，须先恢复 pending 后再体检", file=sys.stderr)
            return 1
    skipped = [n for n in names if not catalog.is_llm(n)]
    if skipped:
        print("  跳过不支持的翻译模型: " + ", ".join(skipped))
    names = [n for n in names if n not in skipped]
    if not names:
        print("没有可体检的 GGUF 翻译模型。")
        return 1

    good = []
    for name in names:
        print(f"… 测 {params.engine_label(name)} ({name})", flush=True)
        try:
            snapshot = next(r for r in models_db.rows() if r["name"] == name)
            expected_updated_at = snapshot["updated_at"]
            expected_bytes = snapshot["bytes"]
            if expected_updated_at is None:
                raise ValueError("缺少 updated_at 快照，请重新同步模型表")
            if snapshot["status"] == "disabled":
                raise ValueError("模型已禁用，须先恢复 pending 后再体检")
        except (Exception, SystemExit) as exc:
            print(f"[错误] {name}: 无法取得体检前状态快照: {exc}", file=sys.stderr)
            return 1
        expected_path = None
        try:
            # 每个模型单独准备；解析或环境准备失败也须记录并停止。
            cfg = modelhub.apply({"translate": {"engines": [name]}})
            expected_path = params.engine_model(cfg, name)
            prepare_hf_env(cfg)
            row = check(name, cfg)
        except (Exception, SystemExit) as exc:
            row = {"engine": name, "label": params.engine_label(name), "arch": "",
                   "load_s": 0.0, "sec_per_line": 0.0, "ok": False,
                   "status": "error", "why": f"体检异常: {exc}"}
        try:
            models_db.record_check(name, row["status"], expected_path=expected_path,
                                   expected_updated_at=expected_updated_at,
                                   expected_bytes=expected_bytes)
        except (Exception, SystemExit) as exc:
            print(f"[错误] {name}: {row['why'] or row['status']}；状态写入失败: {exc}",
                  file=sys.stderr)
            return 1
        mark = "OK  " if row["ok"] else "FAIL"
        print(f"  [{mark}] {row['label']:26} {row['arch']:14} "
              f"load {row['load_s']:5.1f}s  {row['sec_per_line']:5.1f}s/行 "
              f"{row['why'] and '| ' + row['why'] or ''}", flush=True)
        if not row["ok"]:
            print(f"[错误] {name}: {row['why']}", file=sys.stderr)
            return 1
        good.append(name)
        print(f"         {row['sample'][:90]}", flush=True)

    print("\n体检通过:", ", ".join(good))
    return 0


if __name__ == "__main__":
    sys.exit(main())
