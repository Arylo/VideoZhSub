"""ffmpeg/ffprobe：探测、抽音频、烧字幕（带进度）。"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

from videosub.utils import env
from videosub.utils.log import get_logger, replace_unencodable
from videosub.utils.util import fmt_dur

log = get_logger("烧字幕")

PROBE_TIMEOUT = 60.0
EXTRACT_TIMEOUT = 1800.0
BURN_STALL_TIMEOUT = 120.0


def run_quiet(cmd: list[str], cwd: str | None = None,
              timeout: float | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout)


def probe(ffprobe: str, src: Path, timeout: float | None = None) -> dict:
    if timeout is None:
        timeout = PROBE_TIMEOUT
    try:
        cp = run_quiet([ffprobe, "-v", "error", "-print_format", "json",
                        "-show_format", "-show_streams", str(src)], timeout=timeout)
    except subprocess.TimeoutExpired:
        raise SystemExit(f"ffprobe 超时（{timeout:g} 秒）:\n{src}") from None
    if cp.returncode != 0:
        raise SystemExit(f"ffprobe 打不开该文件:\n{cp.stdout.strip()[:600]}")
    try:
        data = json.loads(cp.stdout or "{}")
    except ValueError:
        raise SystemExit("ffprobe 返回的不是 JSON：\n"
                         + (cp.stdout or "").strip()[:600]) from None
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and s.get("disposition", {}).get("attached_pic", 0) != 1), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise SystemExit("这个文件里没有视频轨。")
    duration = 0.0
    for value in (data.get("format", {}).get("duration"),
                  video.get("duration"), (audio or {}).get("duration")):
        try:
            duration = float(str(value))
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


def extract_audio(ffmpeg: str, src: Path, dst: Path,
                  timeout: float | None = None) -> None:
    if timeout is None:
        timeout = EXTRACT_TIMEOUT
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-i", str(src),
           "-vn", "-map", "0:a:0", "-ac", "1", "-ar", "16000",
           "-c:a", "pcm_s16le", str(dst)]
    try:
        cp = run_quiet(cmd, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise SystemExit(f"抽取音频超时（{timeout:g} 秒）:\n{src}") from None
    if cp.returncode != 0 or not dst.is_file():
        raise SystemExit(f"抽取音频失败:\n{cp.stdout.strip()[-800:]}")


def run_with_progress(cmd: list[str], cwd: str, total: float, label: str,
                      stall_timeout: float | None = None) -> subprocess.CompletedProcess:
    """跑 ffmpeg 并用 -progress 显示百分比；无输出超时会结束进程并返回非零结果。"""
    if stall_timeout is None:
        stall_timeout = BURN_STALL_TIMEOUT
    started = time.time()
    last = -1.0
    lines: list[str] = []
    proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", bufsize=1)
    assert proc.stdout is not None
    last_output = time.monotonic()
    done = threading.Event()
    stalled = False

    def watch() -> None:
        nonlocal stalled
        while not done.wait(min(1.0, stall_timeout)):
            if time.monotonic() - last_output >= stall_timeout:
                stalled = True
                try:
                    proc.kill()
                except OSError:
                    pass
                return

    watcher = threading.Thread(target=watch, name="ffmpeg-stall-watch", daemon=True)
    watcher.start()
    try:
        for raw in proc.stdout:
            last_output = time.monotonic()
            line = raw.strip()
            if not line:
                continue
            lines.append(line)
            if line.startswith(("out_time_us=", "out_time_ms=")):
                try:
                    done_s = int(line.split("=", 1)[1]) / 1_000_000.0
                except ValueError:
                    continue
                if total > 0:
                    pct = min(100.0, done_s / total * 100.0)
                    if pct - last >= 5.0:
                        last = pct
                        elapsed = time.time() - started
                        eta = elapsed / max(pct, 0.1) * (100 - pct)
                        log.info(f"{label} {pct:5.1f}%  已用 {fmt_dur(elapsed)}  预计剩余 {fmt_dur(eta)}")
        proc.wait()
    finally:
        done.set()
        watcher.join()
        proc.stdout.close()
    if stalled:
        lines.append(f"[超时] 连续 {stall_timeout:g} 秒没有进度，已结束进程")
    return subprocess.CompletedProcess(cmd, proc.returncode, "\n".join(lines), "")


COPYABLE_AUDIO = {"aac", "mp3", "ac3", "eac3", "alac", "opus", "flac"}

# ass=...:fontsdir=... 的属性值要过两层解析，所以转义分两轮、且顺序不能换：
#   第一轮 _GRAPH_SPECIAL：filtergraph 层的特殊字符，各加一层反斜杠；
#   第二轮 _OPTION_SPECIAL：filter 选项层的特殊字符，再加一层（含第一轮刚加的
#   反斜杠），所以 ' 最后是三个反斜杠、\ 是四个——测试 AssFilterEscaping 钉住。
_GRAPH_SPECIAL = "\\':"
_OPTION_SPECIAL = "\\'[],; "

def _filter_escape(path: str) -> str:
    """先转义滤镜选项，再转义 filtergraph；subprocess 不经过 shell。"""
    for special in (_GRAPH_SPECIAL, _OPTION_SPECIAL):
        path = "".join("\\" + ch if ch in special else ch for ch in path)
    return path

def default_encoder() -> str:
    """烧字幕的默认编码器：macOS 用 libx264，保持 H.264 软件编码；

    Windows 保留原来的 AMF 硬编优先、失败回落 libx264。
    """
    return "libx264" if env.IS_MACOS else "h264_amf"


def _ass_filter(ass_name: str, cfg: dict) -> str:
    """`ass=<name>[:fontsdir=<dir>]`。

    字体目录是**显式**要求的（macOS 默认仓库内思源黑体）：缺了就该报错，
    而不是静默回落到系统字体——那样只会渲出一片方框。
    """
    vcfg = cfg.get("video", {})
    # macOS 默认用仓库里的思源黑体；Windows 不配置就完全保持原行为（系统字体）。
    fonts_dir = vcfg.get("fonts_dir") or (str(env.FONT_DIR) if env.IS_MACOS else None)
    out = f"ass={_filter_escape(Path(ass_name).name)}"
    if not fonts_dir:
        return out
    # 配置里可能写的是 ~/.fonts 或 <ZHSUB_HOME>/fonts，先展开了再判存在。
    fonts_dir = env.expand(str(fonts_dir))
    if not Path(fonts_dir).is_dir():
        raise SystemExit(f"字体目录不存在: {fonts_dir}")
    if env.IS_MACOS and not vcfg.get("fonts_dir"):
        font = Path(fonts_dir) / "SourceHanSansSC-Regular.otf"
        if not font.is_file():
            raise SystemExit(f"默认字体不存在: {font}")
    return f"{out}:fontsdir={_filter_escape(fonts_dir)}"


def burn(ffmpeg: str, src: Path, ass_name: str, out: Path, info: dict, cfg: dict) -> None:
    src = Path(src).resolve()
    ass = Path(ass_name).resolve()
    out = Path(out).resolve()
    vcfg = cfg.get("video", {})
    qp = int(vcfg.get("qp", 20))
    crf = int(vcfg.get("crf", 20))
    preset = str(vcfg.get("preset", "medium"))
    encoder = str(vcfg.get("encoder") or default_encoder())
    fallback = str(vcfg.get("fallback_encoder", "libx264"))
    workdir = str(ass.parent)
    sub_filter = _ass_filter(str(ass), cfg)

    def build(enc: str) -> list[str]:
        cmd = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-i", str(src),
               "-map", "0:v:0", "-map", "0:a:0?",
               "-vf", sub_filter]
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
            log.warn(f"{encoder} 失败，改用 {fallback} 重试…")
            tail = "  " + "\n  ".join(cp.stdout.strip().splitlines()[-4:]) + "\n"
            try:
                sys.stdout.write(tail)
            except UnicodeEncodeError:
                sys.stdout.write(replace_unencodable(tail, getattr(sys.stdout, "encoding", None)))
            sys.stdout.flush()
            if out.exists():
                out.unlink()
            cp = run_with_progress(build(fallback), workdir, info["duration"], "烧字幕")
        if cp.returncode != 0 or not out.is_file() or out.stat().st_size == 0:
            raise SystemExit(f"生成成片失败:\n{cp.stdout.strip()[-1200:]}")
    log.info(f"成片完成, 用时 {time.time() - started:.0f}s")
