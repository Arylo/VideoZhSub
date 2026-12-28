#!/usr/bin/env python3
"""手动跑一次完整同步（不分“只拉”“只推”）。

    python cli/sync.py                         # 本机已有翻译模型 + 共享流
    python cli/sync.py --model qwen3          # 只同步这些模型（名称或 model id，可重复）
    python cli/sync.py --all-models            # 所有已启用的翻译模型
    python cli/sync.py --db /tmp/x.db          # 指定记忆库文件

拉取与推送共用主流程的同一套逻辑；没配 ZHSUB_SYNC_URL / TOKEN 时直接退出（码 2）。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from videosub.utils.log import get_logger, run_cli  # noqa: E402

log = get_logger("同步")


def _model_ids(opts, db_path) -> list[str] | None:
    """把 --model / --all-models / 本机已安装列表统一成 model id；不认识的报 None。"""
    from videosub.modelhub import catalog
    from videosub.services import models_db

    if opts.all_models:
        names = catalog.by_role("translate")
    elif opts.models:
        names = []
        for raw in opts.models:
            name = catalog.canonical(raw)
            if name is None:
                name = next((key for key, meta in catalog.MODELS.items()
                             if str(meta.get("id") or "") == str(raw)), None)
            if name is None or not catalog.can_translate(name):
                log.error(f"不认识的翻译模型: {raw}")
                return None
            names.append(name)
    else:
        with models_db.ModelTable(db_path) as table:
            names = table.translate_engines()
    ids = [catalog.model_id(name) for name in names]
    return list(dict.fromkeys(str(mid) for mid in ids if mid))


def main() -> int:
    # 函数内导入：本脚本要先补 sys.path 才能 import 本仓库模块（避免 E402）
    import _args  # noqa: PLC0415

    from videosub.pipelines import best as best_pipeline, sync_remote  # noqa: PLC0415
    from videosub.pipelines.push_remote_reject import RejectRun  # noqa: PLC0415
    from videosub.services import memory, remote  # noqa: PLC0415

    opts = _args.parser_for(__file__).parse_args()

    if not remote.enabled():
        log.error("未配置 ZHSUB_SYNC_URL / ZHSUB_SYNC_TOKEN，跳过同步")
        return 2

    cfg = {"translate": {"memory": {"db": opts.db}}} if opts.db else {}
    mem = memory.open_memory(cfg)
    if mem is None:
        log.error("记忆库没打开，跳过")
        return 1
    try:
        model_ids = _model_ids(opts, mem.path)
        if model_ids is None:
            return 2
        rejects = RejectRun(mem, cfg)
        try:
            with sync_remote.sync_lock(mem):
                since = time.time()
                started = sync_remote.startup(mem, model_ids)
                best_pipeline.repair_local(mem)
                if not started:
                    log.error("启动同步失败；本次不推送（本地无效评分的清理已按启动规则执行）")
                    sync_remote.quota_notice_once(mem)
                    return 1
                sent_lines = sync_remote.push_lines(mem, rejects)
                sent_trs = 0
                for model_id in model_ids:
                    sent_trs += sync_remote.push_trs(mem, model_id, rejects)
                sync_remote.repair_conflicts(mem)
                pulled_best = sync_remote.finish(mem, since, cfg, rejects=rejects)
                failed = bool(mem.push_failed)
        except Exception as exc:  # noqa: BLE001 - 手动同步不把异常抛成 traceback
            log.error(f"手动同步未执行：{type(exc).__name__}: {exc}")
            return 1
    finally:
        mem.close()
    if failed:
        suffix = ("（D1 配额用尽，见上方提示）" if mem.quota_exceeded
                  else "（部分失败，本地待推编号保留为空）")
    else:
        suffix = ""
    summary = f"推送 line {sent_lines} 行、tr {sent_trs} 行；收尾 best 拉取 {pulled_best} 行" + suffix
    (log.error if failed else log.info)(summary)
    sync_remote.quota_notice_once(mem)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
