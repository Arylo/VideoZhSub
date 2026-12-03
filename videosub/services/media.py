"""ffmpeg/ffprobe：探测、抽音频、烧字幕（带进度）。"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from videosub.utils.util import fmt_dur, log

def run_quiet(cmd: list[str], cwd: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace")


def probe(ffprobe: str, src: Path) -> dict:
    cp = run_quiet([ffprobe, "-v", "error", "-print_format", "json",
                    "-show_format", "-show_streams", str(src)])
    if cp.returncode != 0:
        raise SystemExit(f"[错误] ffprobe 打不开该文件:\n{cp.stdout.strip()[:600]}")
    data = json.loads(cp.stdout or "{}")
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and s.get("disposition", {}).get("attached_pic", 0) != 1), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise SystemExit("[错误] 这个文件里没有视频轨。")
    duration = 0.0
    for value in (data.get("format", {}).get("duration"),
                  video.get("duration"), audio.get("duration") if audio else None):
        try:
            duration = float(value)
            if duration > 0:
                break
        except (TypeError, ValueError):
            continue

    # 手机竖拍视频常以横向存储 + rotate 元数据，ffmpeg 解码时会自动转正，
    # 所以写 ASS 时要用“显示尺寸”。
    rotation = 0
    for side in video.get("side_data_list") or []:
        if "rotation" in side:
            try:
                rotation = int(round(float(side["rotation"]))) % 360
            except (TypeError, ValueError):
                pass
    if not rotation:
        try:
            rotation = int(round(float(video.get("tags", {}).get("rotate", 0)))) % 360
        except (TypeError, ValueError):
            rotation = 0

    return {
        "duration": duration,
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "rotation": rotation,
        "video_codec": video.get("codec_name") or "",
        "audio_codec": (audio or {}).get("codec_name") or "",
        "has_audio": audio is not None,
    }


def extract_audio(ffmpeg: str, src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-i", str(src),
           "-vn", "-map", "0:a:0", "-ac", "1", "-ar", "16000",
           "-c:a", "pcm_s16le", str(dst)]
    cp = run_quiet(cmd)
    if cp.returncode != 0 or not dst.is_file():
        raise SystemExit(f"[错误] 抽取音频失败:\n{cp.stdout.strip()[-800:]}")


def run_with_progress(cmd: list[str], cwd: str, total: float, label: str) -> subprocess.CompletedProcess:
    """跑 ffmpeg 并用 -progress 显示百分比。"""
    started = time.time()
    last = -1.0
    lines: list[str] = []
    proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", bufsize=1)
    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.strip()
        if not line:
            continue
        lines.append(line)
        if line.startswith(("out_time_us=", "out_time_ms=")):
            try:
                done = int(line.split("=", 1)[1]) / 1_000_000.0
            except ValueError:
                continue
            if total > 0:
                pct = min(100.0, done / total * 100.0)
                if pct - last >= 5.0:
                    last = pct
                    elapsed = time.time() - started
                    eta = elapsed / max(pct, 0.1) * (100 - pct)
                    log(f"    {label} {pct:5.1f}%  已用 {fmt_dur(elapsed)}  预计剩余 {fmt_dur(eta)}")
    proc.wait()
    return subprocess.CompletedProcess(cmd, proc.returncode, "\n".join(lines), "")


COPYABLE_AUDIO = {"aac", "mp3", "ac3", "eac3", "alac", "opus", "flac"}


def burn(ffmpeg: str, src: Path, ass_name: str, out: Path, info: dict, cfg: dict) -> None:
    vcfg = cfg.get("video", {})
    qp = int(vcfg.get("qp", 20))
    crf = int(vcfg.get("crf", 20))
    preset = str(vcfg.get("preset", "medium"))
    encoder = str(vcfg.get("encoder", "h264_amf"))
    fallback = str(vcfg.get("fallback_encoder", "libx264"))
    workdir = str(Path(ass_name).parent)

    def build(enc: str) -> list[str]:
        cmd = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-i", str(src),
               "-map", "0:v:0", "-map", "0:a:0?",
               "-vf", f"ass={Path(ass_name).name}"]
        if enc == "h264_amf":
            cmd += ["-c:v", "h264_amf", "-quality", "quality", "-rc", "cqp",
                    "-qp_i", str(qp), "-qp_p", str(qp)]
        elif enc == "libx264":
            cmd += ["-c:v", "libx264", "-crf", str(crf), "-preset", preset]
        else:
            cmd += ["-c:v", enc]
        cmd += ["-pix_fmt", "yuv420p"]
        if info["audio_codec"] in COPYABLE_AUDIO:
            cmd += ["-c:a", "copy"]
        else:
            cmd += ["-c:a", "aac", "-b:a", str(vcfg.get("audio_bitrate", "192k"))]
        cmd += ["-movflags", "+faststart", "-progress", "pipe:1", "-nostats",
                "-loglevel", "error", str(out)]
        return cmd

    started = time.time()
    cp = run_with_progress(build(encoder), workdir, info["duration"], "烧字幕")
    if cp.returncode != 0 or not out.is_file() or out.stat().st_size == 0:
        if encoder != fallback:
            log(f"  {encoder} 失败，改用 {fallback} 重试…")
            log("  " + "\n  ".join(cp.stdout.strip().splitlines()[-4:]))
            if out.exists():
                out.unlink()
            cp = run_with_progress(build(fallback), workdir, info["duration"], "烧字幕")
        if cp.returncode != 0 or not out.is_file() or out.stat().st_size == 0:
            raise SystemExit(f"[错误] 生成成片失败:\n{cp.stdout.strip()[-1200:]}")
    log(f"  成片完成, 用时 {time.time() - started:.0f}s")

