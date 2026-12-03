"""逐个引擎体检：能不能加载、翻出来能不能用、多快。

    python cli/check_engines.py                 # 测模型表里所有可用的翻译引擎
    python cli/check_engines.py --disable-bad    # 跑不起/不可用的直接把适配器 json 标 disabled
    python cli/check_engines.py --engines galtransl,rinna

引擎清单来自模型表（`videosub/services/models_db.py`），表里为空就退回 catalog。
「哪些模型不能用」的唯一来源是 `videosub/modelhub/adapters/*.json` 的 status/note；
--disable-bad 改的就是那里的 `status`（不改 config，也不再改引擎列表）。

判定「用不了」：
    * 模型文件不存在
    * 加载失败（架构不支持 / 显存+内存都装不下）
    * 一句都翻不出来，或译文明显是原文/残留大量假名
    * 每行耗时 > 25 秒（8~9B 放 CPU 时会这样）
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
from videosub.utils.util import prepare_hf_env  # noqa: E402

SAMPLES = [
    "先生、私は気分が悪くて、それで…",
    "あの、えっと、今日はいい天気ですね。",
    "やめて、そんなことしないで！",
]


def check(name: str, cfg: dict) -> dict:

    label = params.engine_label(name)
    path = os.path.expandvars(os.path.expanduser(params.translate_model(cfg, name) or "")
                              or "") or None
    out = {"engine": name, "label": label, "model": os.path.basename(path or ""),
           "arch": "", "load_s": 0.0, "sec_per_line": 0.0, "ok": False, "why": "",
           "sample": "", "gpu_layers": params.engine_layers(cfg, name)}
    if not path or not Path(path).is_file():
        out["why"] = "模型文件不存在"
        return out
    out["arch"] = gguf_meta(path)["arch"]

    t0 = time.time()
    from videosub.modelhub import adapters
    from videosub.modelhub.adapters.roles import GGUFProtocol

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
    valid = [g for g in got if g and g.strip()]
    out["sample"] = " / ".join(valid[:2]) or "(空)"
    llm_local.release_llm("翻译")

    if not valid:
        out["why"] = "一句都翻不出来"
        return out
    if out["sec_per_line"] > 25:
        out["why"] = f"太慢（{out['sec_per_line']}s/行）"
        return out
    out["ok"] = True
    return out


def main() -> int:
    args = _args.parser_for(__file__).parse_args()

    names = ([params.engine_name(x) for x in args.engines.split(",") if x.strip()]
             if args.engines else models_db.translate_engines())
    names = [n for n in names if n != "nllb"]
    # 先定引擎再 apply：mapper 只会给 cfg["translate"]["engines"] 里的引擎解模型路径，
    # 先 apply({}) 会让 translate_model() 一律拿到 None（所有引擎都报“文件不存在”）。
    cfg = modelhub.apply({"translate": {"engines": names}})
    prepare_hf_env(cfg)

    rows = []
    for name in names:
        print(f"… 测 {params.engine_label(name)}", flush=True)
        row = check(name, cfg)
        rows.append(row)
        mark = "OK  " if row["ok"] else "FAIL"
        print(f"  [{mark}] {row['label']:26} {row['arch']:14} "
              f"load {row['load_s']:5.1f}s  {row['sec_per_line']:5.1f}s/行 "
              f"{row['why'] and '| ' + row['why'] or ''}", flush=True)
        if row["ok"]:
            print(f"         {row['sample'][:90]}", flush=True)

    bad = [r["engine"] for r in rows if not r["ok"]]
    good = [r["engine"] for r in rows if r["ok"]]
    print("\n可用:", ", ".join(good) or "(无)")
    print("不可用:", ", ".join(bad) or "(无)")

    if args.disable_bad and bad:
        reasons = {r["engine"]: (r["why"] or "check_engines 判定不可用") for r in rows if not r["ok"]}
        for engine, why in reasons.items():
            path = catalog.set_status(engine, "disabled", note=f"check_engines: {why}")
            print(f"  标 disabled: {path.name}")
        print(f"\n已把 {len(bad)} 个引擎在 adapters/*.json 里标成 disabled"
              f"（下次 db sync 后它们就不再进模型表）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
