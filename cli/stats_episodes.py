"""统计已跑完的剧集：每个模型的翻译成功率 / 均分 / 标准差。

数据来源（只读，不影响正在跑的任务）：
    %ZHSUB_HOME%\\work\\<名>-<hash>\\transcript.json   —— 每集的原文行 + 最终译文分数
    %ZHSUB_HOME%\\cache\\zhsub.db                     —— 每个模型对每行的译文与 CometKiwi 分

用法：
    python cli/stats_episodes.py                        # 默认统计 *25-sai* 这些集
    python cli/stats_episodes.py --glob "*25-sai*" --csv out.csv
    python cli/stats_episodes.py --glob "*"             # 统计全部已跑完的
"""

from __future__ import annotations

import csv
import json
import sqlite3
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]   # 仓库根（cli/ 的上一级）
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _args  # noqa: E402  （cli/_args.py）

from videosub.services import memory as tmmem  # noqa: E402
from videosub.utils import env  # noqa: E402
from videosub.modelhub.params import engine_label  # noqa: E402
from videosub.utils.text import to_flores  # noqa: E402
from videosub.utils.util import _render_table  # noqa: E402


def work_root() -> Path:
    return env.data_dir("work")


def load_episodes(pattern: str) -> list[dict]:
    eps = []
    for path in sorted(work_root().glob(pattern)):
        cache = path / "transcript.json"
        if not cache.is_file():
            continue
        try:
            payload = json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue                      # 可能正在写，跳过
        segs = payload.get("segments") or []
        if not segs:
            continue
        lang = (payload.get("language") or "ja").split("-")[0].lower()
        eps.append({
            "name": path.name,
            "src_flores": to_flores(lang, "jpn_Jpan"),
            "lines": [s.get("text") or "" for s in segs],
            "cues": len(segs),
            "fp": payload.get("fp"),
            "stats": payload.get("select_stats") or {},
        })
    return eps


def db_overview(conn: sqlite3.Connection) -> tuple[int, list[list[str]]]:
    """整个记忆库的对比（不分集）：适合「想看看所有已翻译内容里谁更强」。"""
    total = int(conn.execute("SELECT COUNT(*) FROM line").fetchone()[0])
    scores: dict[str, list[float]] = {}
    secs: dict[str, list[float]] = {}
    counts: dict[str, int] = {}
    for engine, score, sec in conn.execute("SELECT engine, score, sec FROM tr"):
        counts[engine] = counts.get(engine, 0) + 1
        if score is not None:
            scores.setdefault(engine, []).append(float(score))
        if sec:
            secs.setdefault(engine, []).append(float(sec))
    wins: dict[str, int] = {}
    for engine, n in conn.execute("SELECT engine, COUNT(*) FROM best GROUP BY engine"):
        wins[engine] = int(n)
    total_wins = sum(wins.values()) or 1
    rows = []
    for engine in sorted(counts, key=lambda e: -statistics.mean(scores.get(e) or [0])):
        sc = scores.get(engine) or []
        rows.append([
            engine_label(engine),
            str(counts[engine]),
            f"{counts[engine] / max(total, 1) * 100:.1f}%",
            f"{statistics.mean(sc):.2f}" if sc else "-",
            f"{statistics.pstdev(sc):.2f}" if len(sc) > 1 else "-",
            f"{min(sc):.2f}" if sc else "-",
            f"{max(sc):.2f}" if sc else "-",
            str(wins.get(engine, 0)),
            f"{wins.get(engine, 0) / total_wins * 100:.0f}%",
            (f"{statistics.mean(secs[engine]):.2f}s" if secs.get(engine) else "-"),
        ])
    return total, rows



def main() -> int:
    args = _args.parser_for(__file__).parse_args()

    db_path = args.db or str(tmmem.default_path())
    tgt_flores = "zho_Hans"

    episodes = load_episodes(args.glob)
    if not episodes:
        print(f"没找到已完成的剧集（{work_root()}\\{args.glob}\\transcript.json）")
        return 1

    # 只读打开记忆库（不建表、不改数据）
    conn = tmmem.open_readonly(db_path)
    lines: dict[str, int] = {}
    for key, lid in conn.execute("SELECT key, id FROM line"):
        lines[key] = lid
    tr: dict[int, dict[str, tuple[str, float | None, float | None]]] = {}
    for lid, engine, text, score, sec in conn.execute(
            "SELECT line_id, engine, text, score, sec FROM tr"):
        tr.setdefault(lid, {})[engine] = (text, score, sec)
    best: dict[int, str] = {lid: eng for lid, eng in conn.execute("SELECT line_id, engine FROM best")}
    conn.close()

    # 汇总：按「这一集该模型有没有参战」来确定分母
    per_engine: dict[str, dict] = {}
    per_episode = []
    total_lines = 0
    for ep in episodes:
        texts = [x for x in ep["lines"] if (x or "").strip()]
        ep_total = len(texts)
        total_lines += ep_total

        hit: dict[str, int] = {}
        for text in texts:
            key = tmmem.make_key(text, ep["src_flores"], tgt_flores)
            lid = lines.get(key)
            if lid is None:
                continue
            for engine, (t_text, t_score, t_sec) in tr.get(lid, {}).items():
                if not (t_text or "").strip():
                    continue
                hit[engine] = hit.get(engine, 0) + 1
                slot = per_engine.setdefault(engine, {"hits": 0, "denom": 0, "scores": [],
                                                      "secs": [], "wins": 0})
                slot["hits"] += 1
                if t_score is not None:
                    slot["scores"].append(float(t_score))
                if t_sec:
                    slot.setdefault("secs", []).append(float(t_sec))

        # 这一集有哪些引擎真的参战了：跑了就给它算分母
        participants = set(hit)
        for item in (ep["stats"].get("engines") or []):
            name = item.get("engine")
            if name:
                participants.add(name)
        for engine in participants:
            per_engine.setdefault(engine, {"hits": 0, "denom": 0, "scores": [],
                                           "secs": [], "wins": 0})
            per_engine[engine]["denom"] += ep_total

        # 采用数优先用这一集当时记下的 wins（DB 里的 best 只反映最后一次运行）
        wins = ep["stats"].get("wins") or {}
        for engine, n in wins.items():
            if n:
                per_engine.setdefault(engine, {"hits": 0, "denom": 0, "scores": [],
                                               "secs": [], "wins": 0})
                per_engine[engine]["wins"] += int(n)

        per_episode.append((ep["name"], ep_total, hit, participants))

    rows = []
    total_wins = sum(v["wins"] for v in per_engine.values()) or 1
    for engine, slot in sorted(per_engine.items(),
                               key=lambda kv: -statistics.mean(kv[1]["scores"] or [0])):
        sc = slot["scores"]
        hit_n = slot["hits"]
        denom = slot["denom"] or total_lines
        rows.append([
            engine_label(engine),
            str(hit_n),
            f"{hit_n / max(denom, 1) * 100:.1f}%",
            f"{statistics.mean(sc):.2f}" if sc else "-",
            f"{statistics.pstdev(sc):.2f}" if len(sc) > 1 else "-",
            f"{min(sc):.2f}" if sc else "-",
            f"{max(sc):.2f}" if sc else "-",
            str(slot["wins"]),
            f"{slot['wins'] / total_wins * 100:.0f}%",
            (f"{statistics.mean(slot['secs']):.2f}s"
             if slot.get("secs") else "-"),
        ])

    print(f"\n统计范围：{len(episodes)} 集，共 {total_lines} 行原文（{args.glob}）")
    print("集数明细：")

    for name, ep_total, ep_hit, participants in per_episode:
        short = name.rsplit("-", 1)[0]          # work 目录名去掉末尾的 hash
        detail = "，".join(f"{engine_label(k)} {v}" for k, v in
                          sorted(ep_hit.items(), key=lambda kv: -kv[1])[:4])
        print(f"  {short:22} {ep_total:4} 行  {len(participants):2} 个模型参战   最多命中: {detail}")

    print()
    for line_text in _render_table(
            ["引擎", "翻译行", "成功率", "均分", "标准差", "最低", "最高", "采用", "占比", "秒/行"],
            rows,
            aligns=["<", ">", ">", ">", ">", ">", ">", ">", ">", ">"],
            maxw=[16, 8, 8, 7, 8, 7, 7, 6, 6, 7]):
        print("  " + line_text)
    print("  注：成功率 = 该模型给出合格译文的行数 / 它参战那几集的原文行数；"
          "标准差为总体标准差（σ），越小越稳定")

    if not args.no_db_table:
        conn2 = tmmem.open_readonly(db_path)
        total_db, rows_db = db_overview(conn2)
        conn2.close()
        print(f"\n全库（所有已翻译内容，共 {total_db} 行，含不在上面列表里的剧集）")
        for line_text in _render_table(
                ["引擎", "翻译行", "覆盖", "均分", "标准差", "最低", "最高", "采用", "占比", "秒/行"],
                rows_db,
                aligns=["<", ">", ">", ">", ">", ">", ">", ">", ">", ">"],
                maxw=[16, 8, 7, 7, 8, 7, 7, 6, 6, 7]):
            print("  " + line_text)
        print("  注：这里的「覆盖」= 该模型译过的行数 / 全库行数（不是质量指标），"
              "分数 = CometKiwi ×100；均分/标准差才是可比的质量指标；秒/行 = 该模型每行的平均耗时（同一批模型同一批行一起估的）")

    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8-sig") as fh:
            wr = csv.writer(fh)
            wr.writerow(["engine", "lines", "success_rate", "mean", "stdev", "min", "max",
                         "wins", "win_rate"])
            wr.writerows(rows)
        print(f"  已导出 {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
