#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自动判定 04-rubric/rubric.md 的每条判据，并核对交付结构。

用法（在 repo/ 下）：    python task/04-rubric/check.py
     （在 task/ 下）：    python 04-rubric/check.py
可选：
    --work-dir DIR   临时文件目录（解码帧、改 BPM 的导出副本）；默认用系统临时目录，结束后删除
    --keep-temp      保留临时目录

退出码：0 全部通过；1 有结构项或判据未通过；2 缺少必需依赖（Playwright / Chromium / imageio-ffmpeg / Pillow）。
ffprobe 是可选的：有它时额外交叉核对成片参数，没有时只用内置 MP4 解析器与解码帧数判定，并在输出里标明未做交叉核对。

输出为 UTF-8、LF 换行，只含仓库相对路径与实测值，不含时间戳、耗时与绝对路径，
因此在仓库与干净副本里各跑一次，输出逐字节相同。判据阈值从 rubric.md 的「阈值」行读取。
"""
from __future__ import annotations

import argparse
import base64
import datetime
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import wave
from array import array
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RUBRIC_DIR = Path(__file__).resolve().parent
TASK_DIR = RUBRIC_DIR.parent
REPO_DIR = TASK_DIR.parent
PAGE_PATH = TASK_DIR / "03-reference" / "index.html"
BEAT_JSON = TASK_DIR / "02-inputs" / "beat.json"
MIRROR_PATH = TASK_DIR / "02-inputs" / "beat.data.js"
SVG_NAME = "参考图-音乐可视化分镜.svg"
SVG_PATH = TASK_DIR / "02-inputs" / SVG_NAME
MP4_PATH = TASK_DIR / "03-reference" / "out" / "beat_visualizer_8s.mp4"
BRIEF_PATH = TASK_DIR / "01-brief" / "需求原文.md"
RUBRIC_PATH = RUBRIC_DIR / "rubric.md"
LICENSE_PATH = TASK_DIR / "05-licenses" / "来源与授权.md"
README_PATH = TASK_DIR / "03-reference" / "README.md"
EXPORT_PATH = TASK_DIR / "03-reference" / "export.py"
GEN_INPUTS = TASK_DIR / "tools" / "gen_inputs.py"

CHROMA_MIN = 45
LUMA_MIN = 50
MIN_COL_PIXELS = 3

# 顶部 BPM 标注的样式（与 index.html 画标注时用的字体栈、字号、颜色、锚点一致），用来画参考标注做内容比对
LABEL_FONT = ('700 52px "Segoe UI", "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", '
              '"Helvetica Neue", Arial, sans-serif')
LABEL_INK = "#EEF3F7"
LABEL_BG = "#1E1E1E"
LABEL_BASELINE_Y = 80
LABEL_ROW_HEIGHT = 100
LABEL_CANDIDATES = range(100, 201)
LABEL_REF_JS = """(args) => {
  const canvas = document.createElement('canvas');
  canvas.width = args.width;
  canvas.height = args.rowHeight * args.texts.length;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = args.bg;
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = args.ink;
  ctx.font = args.font;
  ctx.textAlign = 'right';
  ctx.textBaseline = 'alphabetic';
  args.texts.forEach((text, index) => {
    ctx.save();
    ctx.translate(args.anchorX, args.baselineY + index * args.rowHeight);
    ctx.scale(args.pulse, args.pulse);
    ctx.fillText(text, 0, 0);
    ctx.restore();
  });
  return canvas.toDataURL('image/png');
}"""

ITEM_ORDER = ["V1", "V2", "V3", "F1", "F2", "F3", "F4", "Q1", "Q2", "Q3"]
GROUP_NAMES = ["视觉", "功能", "定量"]
GROUP_EXPECTED = {"视觉": 3, "功能": 4, "定量": 3}
REQUIRED_KEYS = {
    "V1": ["bars", "width_tol_px", "pitch_tol_px", "baseline_tol_px", "top_margin_px", "peak_frame"],
    "V2": ["flash_luma_delta"],
    "V3": ["label_max_y", "label_pixels_min", "label_match_tol_px"],
    "F1": ["viewport_width", "viewport_height", "canvas_width", "canvas_height",
           "canvas_min_width", "canvas_min_height"],
    "F2": ["play_ms", "play_frames_min", "play_frames_max", "pause_ms", "pixel_diff_max"],
    "F3": ["pixel_diff_max"],
    "F4": ["bpm_to", "duration_tol_sec", "frames", "changed_ratio_min", "height_diff_px", "tempo_tol_sec",
           "label_diff_px"],
    "Q1": ["duration_sec", "duration_tol_sec", "width", "height", "fps", "frames",
           "beat_ratio_min", "beat_bars_min", "mp4_height_tol_px"],
    "Q2": ["max_residual_px", "min_r"],
    "Q3": ["audio_duration_sec", "duration_tol_sec", "rms_min", "tempo_tol_sec"],
}
AUTH_SENTENCE = ("本单样本许可：授权委托方将本仓库的全部内容用于 AI 模型训练与评测，允许改写加工；"
                 "样本仅供委托方评测与训练，不转售、不再分发。")
AUDIO_SUFFIXES = {".mp3", ".wav", ".ogg", ".flac", ".aac", ".m4a", ".opus", ".mid", ".midi"}
MEDIA_SUFFIXES = AUDIO_SUFFIXES | {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp",
                                   ".mp4", ".mov", ".webm", ".avi", ".mkv"}
STRAY_NAMES = {"__pycache__", ".DS_Store", "Thumbs.db", "desktop.ini", ".git", ".idea", ".vscode", ".pytest_cache"}
STRAY_SUFFIXES = {".pyc", ".pyo", ".bak", ".swp", ".swo", ".tmp", ".orig", ".rej"}


class DependencyError(Exception):
    """缺少工具链依赖，无法判定（以退出码 2 收场）。"""


class Result:
    def __init__(self, key: str, title: str, ok: bool, detail: str):
        self.key = key
        self.title = title
        self.ok = ok
        self.detail = detail


# --------------------------------------------------------------------------- 通用工具


def rel(path: Path) -> str:
    try:
        return path.relative_to(REPO_DIR).as_posix()
    except ValueError:
        return path.as_posix()


def is_stray(path: Path) -> bool:
    for part in path.parts:
        if part in STRAY_NAMES:
            return True
    name = path.name
    if name.startswith("~") or name.endswith("~") or name.startswith(".#") or name.startswith("#"):
        return True
    return path.suffix.lower() in STRAY_SUFFIXES


def list_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file() and not is_stray(p.relative_to(root)))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def sha256_of(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_ffprobe() -> str | None:
    env = os.environ.get("FFPROBE")
    if env and Path(env).exists():
        return env
    found = shutil.which("ffprobe")
    return found


def run_process(command: list[str], child_utf8: bool = False) -> tuple[int, str, str]:
    """跑子进程并按 UTF-8 解码输出（Windows 默认代码页会把中文输出解坏）。"""
    env = None
    if child_utf8:
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    return (result.returncode,
            result.stdout.decode("utf-8", "replace"),
            result.stderr.decode("utf-8", "replace"))


def ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # noqa: BLE001
        raise DependencyError(f"imageio-ffmpeg 不可用：{exc}") from exc


def require_dependencies() -> str | None:
    """检查必需依赖；ffprobe 是可选的（合同工具链只有 Playwright / imageio-ffmpeg / Pillow）。"""
    missing = []
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except Exception:  # noqa: BLE001
        missing.append("Playwright（pip install playwright && playwright install chromium）")
    try:
        import imageio_ffmpeg  # noqa: F401
    except Exception:  # noqa: BLE001
        missing.append("imageio-ffmpeg（pip install imageio-ffmpeg）")
    try:
        import PIL  # noqa: F401
    except Exception:  # noqa: BLE001
        missing.append("Pillow（pip install pillow）")
    if missing:
        print("缺少依赖，无法判定：")
        for name in missing:
            print("  - " + name)
        raise DependencyError("依赖缺失")
    return find_ffprobe()


# --------------------------------------------------------------------------- beat.json 模型（独立实现）


def load_beat() -> dict:
    return json.loads(read_text(BEAT_JSON))


def parse_hits(beat: dict) -> dict:
    step_sec = 60.0 / beat["bpm"] / beat["stepsPerBeat"]
    steps_per_bar = beat["stepsPerBeat"] * beat["beatsPerBar"]
    hits: dict = {}
    for voice in beat["voices"]:
        items = []
        for bar_index, bar_text in enumerate(voice["pattern"]):
            for step, ch in enumerate(bar_text):
                vel = beat["velocityMap"].get(ch)
                if not vel:
                    continue
                t = (bar_index * steps_per_bar + step) * step_sec
                if t >= beat["durationSec"]:
                    continue
                items.append((t, float(vel)))
        hits[voice["id"]] = items
    return hits


def shape(dt: float, attack: float, decay: float) -> float:
    if dt <= 0:
        return 0.0
    if dt < attack:
        return dt / attack
    return math.exp(-(dt - attack) / decay)


def envelope_at(beat: dict, hits: dict, band_index: int, t: float) -> float:
    band = beat["bands"][band_index]
    attack, decay = band["attackSec"], band["decaySec"]
    acc = 0.0
    for voice_id, weight in band["mix"].items():
        best = 0.0
        for hit_t, vel in hits[voice_id]:
            value = weight * vel * shape(t - hit_t + attack, attack, decay)
            if value > best:
                best = value
        acc += best
    level = 1.0 if acc > 1.0 else acc
    return band["floor"] + (band["peak"] - band["floor"]) * level


def beat_frame_list(beat: dict) -> list[int]:
    beat_sec = 60.0 / beat["bpm"]
    fps = beat["fps"]
    frames = []
    k = 0
    while k * beat_sec < beat["durationSec"] - 1e-9:
        frames.append(int(round(k * beat_sec * fps)))
        k += 1
    return frames


# --------------------------------------------------------------------------- rubric.md 解析


ITEM_RE = re.compile(r"^###\s+([VFQ]\d+)\s+\[(R\d+(?:\s*,\s*R\d+)*)\]\s+(.+?)\s*$")
GROUP_RE = re.compile(r"^##\s+(视觉|功能|定量)（(\d+)\s*条）\s*$")


def parse_rubric() -> dict:
    items: list[dict] = []
    groups: dict = {}
    current = None
    current_group = None
    for raw in read_text(RUBRIC_PATH).splitlines():
        line = raw.rstrip()
        match = GROUP_RE.match(line)
        if match:
            current_group = match.group(1)
            groups[current_group] = {"declared": int(match.group(2)), "items": []}
            current = None
            continue
        match = ITEM_RE.match(line)
        if match:
            current = {
                "id": match.group(1),
                "reqs": [part.strip() for part in match.group(2).split(",")],
                "title": match.group(3),
                "group": current_group,
                "method": None,
                "thresholds": {},
                "criterion": None,
            }
            items.append(current)
            if current_group is not None:
                groups[current_group]["items"].append(current["id"])
            continue
        if current is None:
            continue
        if line.startswith("- 判定办法："):
            current["method"] = line[len("- 判定办法："):].strip()
        elif line.startswith("- 阈值："):
            for pair in line[len("- 阈值："):].split(","):
                pair = pair.strip()
                if not pair:
                    continue
                key, _, value = pair.partition("=")
                current["thresholds"][key.strip()] = value.strip()
        elif line.startswith("- 达标条件："):
            current["criterion"] = line[len("- 达标条件："):].strip()
    return {"items": items, "groups": groups, "by_id": {item["id"]: item for item in items}}


def threshold(item: dict, key: str, caster=float):
    raw = item["thresholds"].get(key)
    if raw is None:
        raise KeyError(f"{item['id']} 缺少阈值 {key}")
    return caster(raw)


def threshold_or(item: dict, key: str, caster, default):
    try:
        return threshold(item, key, caster)
    except (KeyError, ValueError):
        return default


# --------------------------------------------------------------------------- 像素测量


def bar_mask(img):
    from PIL import ImageChops

    r, g, b = img.split()
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mn = ImageChops.darker(ImageChops.darker(r, g), b)
    chroma = ImageChops.subtract(mx, mn)
    luma = img.convert("L")
    return ImageChops.darker(chroma.point(lambda v: 255 if v >= CHROMA_MIN else 0),
                             luma.point(lambda v: 255 if v >= LUMA_MIN else 0))


def measure_bars(img) -> dict:
    """按柱色像素找出每根柱子，量出宽度、柱心、柱顶行、柱底行与柱高。"""
    from PIL import Image

    img = img.convert("RGB")
    width, height = img.size
    mask = bar_mask(img)
    column_means = list(mask.resize((width, 1), Image.BOX).tobytes())
    counts = [int(round(value * height / 255.0)) for value in column_means]
    runs = []
    x = 0
    while x < width:
        if counts[x] >= MIN_COL_PIXELS:
            x0 = x
            while x < width and counts[x] >= MIN_COL_PIXELS:
                x += 1
            bbox = mask.crop((x0, 0, x, height)).getbbox()
            if bbox is not None:
                runs.append({"x0": x0, "x1": x - 1, "width": x - x0,
                             "top": bbox[1], "bottom": bbox[3] - 1})
        else:
            x += 1
    return {
        "runs": len(runs),
        "widths": [run["width"] for run in runs],
        "centers": [(run["x0"] + run["x1"]) / 2.0 for run in runs],
        "tops": [run["top"] for run in runs],
        "bottoms": [run["bottom"] for run in runs],
        "heights": [run["bottom"] - run["top"] + 1 for run in runs],
    }


def region_luma(img, top_y: int, baseline_y: int) -> float:
    """无柱区域（绘图区上下之外）的平均亮度。"""
    from PIL import ImageStat

    gray = img.convert("L")
    width, height = gray.size
    upper = gray.crop((0, 0, width, top_y))
    lower = gray.crop((0, baseline_y, width, height))
    total = ImageStat.Stat(upper).sum[0] + ImageStat.Stat(lower).sum[0]
    area = width * (top_y + (height - baseline_y))
    return total / area


def diff_pixels(a, b) -> int:
    from PIL import ImageChops

    diff = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
    mask = diff.convert("L").point(lambda v: 255 if v else 0)
    return mask.histogram()[255]


# --------------------------------------------------------------------------- MP4 解析与解码


def _u32(data: bytes, pos: int) -> int:
    return int.from_bytes(data[pos:pos + 4], "big")


def _u64(data: bytes, pos: int) -> int:
    return int.from_bytes(data[pos:pos + 8], "big")


def parse_mp4(path: Path) -> dict:
    """用标准库解析 MP4 容器：时长、视频轨（宽高、帧数、帧率）与音频轨。"""
    data = path.read_bytes()

    def boxes(start: int, end: int):
        pos = start
        while pos + 8 <= end:
            size = _u32(data, pos)
            kind = data[pos + 4:pos + 8].decode("latin-1")
            header = 8
            if size == 1:
                size = _u64(data, pos + 8)
                header = 16
            elif size == 0:
                size = end - pos
            if size < header or pos + size > end:
                break
            yield kind, pos + header, pos + size
            pos += size

    def walk(start: int, end: int, prefix: str = ""):
        for kind, body, box_end in boxes(start, end):
            full = prefix + "/" + kind
            yield full, body, box_end
            if kind in ("moov", "trak", "mdia", "minf", "stbl"):
                yield from walk(body, box_end, full)

    found: dict = {}
    traks: list[dict] = []
    current: dict | None = None
    for full, body, box_end in walk(0, len(data)):
        if full == "/moov/mvhd":
            if data[body] == 1:
                found["mvhd"] = (_u32(data, body + 20), _u64(data, body + 24))
            else:
                found["mvhd"] = (_u32(data, body + 12), _u32(data, body + 16))
        elif full == "/moov/trak":
            current = {"body": body, "end": box_end, "parts": {}}
            traks.append(current)
        elif current is not None:
            current["parts"][full.split("/")[-1]] = (body, box_end)

    if "mvhd" not in found:
        raise ValueError("没有 moov/mvhd")
    timescale, duration = found["mvhd"]
    info: dict = {"duration": duration / timescale if timescale else 0.0, "video": None, "audio": None}
    for trak in traks:
        parts = trak["parts"]
        if "hdlr" not in parts or "mdhd" not in parts or "stsz" not in parts:
            continue
        body, _ = parts["hdlr"]
        handler = data[body + 8:body + 12].decode("latin-1")
        body, _ = parts["mdhd"]
        if data[body] == 1:
            media_timescale, media_duration = _u32(data, body + 20), _u64(data, body + 24)
        else:
            media_timescale, media_duration = _u32(data, body + 12), _u32(data, body + 16)
        body, _ = parts["stsz"]
        samples = _u32(data, body + 8)
        codec = ""
        if "stsd" in parts:
            body, _ = parts["stsd"]
            codec = data[body + 12:body + 16].decode("latin-1")
        track = {"codec": codec, "samples": samples,
                 "duration": media_duration / media_timescale if media_timescale else 0.0}
        if handler == "vide":
            if "tkhd" in parts:
                body, _ = parts["tkhd"]
                offset = 96 if data[body] == 1 else 76
                track["width"] = _u32(data, body + offset) // 65536
                track["height"] = _u32(data, body + offset + 4) // 65536
            track["fps"] = samples / track["duration"] if track["duration"] else 0.0
            info["video"] = track
        elif handler == "soun":
            info["audio"] = track
    return info


def ffprobe_info(path: Path, ffprobe: str) -> dict:
    command = [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams",
               "-count_frames", str(path)]
    code, out, err = run_process(command)
    if code != 0:
        raise RuntimeError("ffprobe 失败：" + err.strip()[:200])
    payload = json.loads(out)
    info: dict = {"duration": float(payload["format"]["duration"]), "video": None, "audio": None}
    for stream in payload["streams"]:
        if stream["codec_type"] == "video" and info["video"] is None:
            num, _, den = stream["r_frame_rate"].partition("/")
            frames = int(stream.get("nb_read_frames") or stream.get("nb_frames") or 0)
            info["video"] = {
                "codec": stream["codec_name"], "width": int(stream["width"]), "height": int(stream["height"]),
                "fps": float(num) / float(den) if float(den) else 0.0, "samples": frames,
                "duration": float(stream.get("duration") or 0.0),
            }
        elif stream["codec_type"] == "audio" and info["audio"] is None:
            info["audio"] = {"codec": stream["codec_name"],
                             "duration": float(stream.get("duration") or 0.0),
                             "sample_rate": int(stream.get("sample_rate") or 0),
                             "channels": int(stream.get("channels") or 0)}
    return info


def decode_frames(mp4: Path, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    command = [ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-i", str(mp4),
               "-vf", "scale=in_color_matrix=bt709:in_range=tv,format=rgb24",
               "-fps_mode", "passthrough", "-start_number", "0", str(out_dir / "f%04d.png")]
    code, _, err = run_process(command)
    if code != 0:
        raise RuntimeError("解码失败：" + err.strip()[:200])
    return sorted(out_dir.glob("f*.png"))


def decode_audio(mp4: Path, wav_path: Path) -> dict:
    command = [ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-i", str(mp4), "-vn",
               "-ac", "1", "-ar", "44100", "-c:a", "pcm_s16le", str(wav_path)]
    code, _, err = run_process(command)
    if code != 0:
        raise RuntimeError("音轨解码失败：" + err.strip()[:200])
    with wave.open(str(wav_path), "rb") as handle:
        rate = handle.getframerate()
        total = handle.getnframes()
        raw = handle.readframes(total)
    samples = array("h")
    samples.frombytes(raw)
    if not samples:
        raise RuntimeError("音轨为空")
    peak = max(abs(x) for x in samples) / 32768.0
    rms = math.sqrt(sum(x * x for x in samples) / len(samples)) / 32768.0
    hop = 220
    envelope = []
    for start in range(0, len(samples) - hop, hop):
        chunk = samples[start:start + hop]
        envelope.append(sum(x * x for x in chunk) / hop)
    mean = sum(envelope) / len(envelope)
    envelope = [value - mean for value in envelope]
    best_lag, best_value = 0, float("-inf")
    for lag in range(60, 141):
        value = sum(envelope[i] * envelope[i + lag] for i in range(len(envelope) - lag))
        if value > best_value:
            best_value, best_lag = value, lag
    return {"rate": rate, "samples": total, "duration": total / rate, "peak": peak, "rms": rms,
            "period": best_lag * hop / rate}


# --------------------------------------------------------------------------- 页面探测


class PageSession:
    def __init__(self, browser, viewport: dict):
        self.context = browser.new_context(viewport=viewport, device_scale_factor=1)
        self.page = self.context.new_page()
        self.errors: list[str] = []
        self.requests: list[str] = []
        self.page.on("console", self._on_console)
        self.page.on("pageerror", lambda exc: self.errors.append("pageerror: " + str(exc)))
        self.page.on("request", lambda req: self.requests.append(req.url))

    def _on_console(self, message):
        if message.type == "error":
            self.errors.append("console.error: " + message.text)

    def open(self, url: str):
        self.page.goto(url, wait_until="load")
        self.page.wait_for_function("window.__BEAT_READY__ === true", timeout=30000)

    def snapshot(self) -> dict:
        return self.page.evaluate("() => window.beatSnapshot()")

    def render(self, frame: int) -> int:
        return self.page.evaluate("n => window.renderFrame(n)", frame)

    def canvas_image(self):
        from PIL import Image

        data = self.page.evaluate("() => document.getElementById('stage').toDataURL('image/png')")
        return Image.open(io.BytesIO(base64.b64decode(data.split(",", 1)[1]))).convert("RGB")

    def close(self):
        self.context.close()


RECT_JS = """() => {
  const box = (id) => { const r = document.getElementById(id).getBoundingClientRect();
    return [r.left, r.top, r.right, r.bottom]; };
  return {
    canvas: box('stage'), button: box('btn-play'), slider: box('timeline'), readout: box('readout'),
    inner: [window.innerWidth, window.innerHeight],
    scroll: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
    readoutText: document.getElementById('readout').textContent,
    sliderValue: document.getElementById('timeline').value,
    sliderMax: document.getElementById('timeline').max,
    title: document.title,
    heading: document.querySelector('h1').textContent
  };
}"""


def external_requests(urls: list[str], allowed_prefixes: list[str]) -> list[str]:
    bad = []
    for url in urls:
        if url.startswith(("data:", "blob:", "about:")):
            continue
        if any(url.startswith(prefix) for prefix in allowed_prefixes):
            continue
        bad.append(url)
    return bad


def start_server(root: Path) -> ThreadingHTTPServer:
    class QuietHandler(SimpleHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A002
            pass

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(root)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def sample_frames(beat: dict) -> dict:
    fps = beat["fps"]
    total = int(round(beat["durationSec"] * fps))
    last = total - 1
    beats = beat_frame_list(beat)
    non_beats = [frame + 7 for frame in beats]
    q2 = [0, 3, 7, 11, 15, 19, 22, 26, 30, 45, 60, 75, 90, 105, 120, 135, 150, 165, 180, 195, 210, 225, 232, last]
    q2 = [frame for frame in q2 if frame <= last]
    compare = [0, 7, 15, 120, last]
    needed = sorted(set(beats + non_beats + q2 + compare + [30, 200, last]))
    return {"total": total, "last": last, "beats": beats, "non_beats": non_beats,
            "q2": q2, "compare": compare, "needed": needed}


def probe_render_page(browser, beat: dict, label_max_y: int, peak_frame: int) -> dict:
    """渲染探测：打开页面、量各帧柱子与亮度、比对同一帧两次渲染。"""
    from PIL import Image

    frames = sample_frames(beat)
    needed = sorted(set(frames["needed"] + [peak_frame]))
    session = PageSession(browser, {"width": 1280, "height": 720})
    try:
        session.open(PAGE_PATH.as_uri())
        snap0 = session.snapshot()
        rects = session.page.evaluate(RECT_JS)
        measured = {}
        half = int(snap0["canvasWidth"]) // 2
        for frame in needed:
            session.render(frame)
            img = session.canvas_image()
            entry = measure_bars(img)
            entry["no_bar_luma"] = region_luma(img, int(snap0["plotTopY"]), int(snap0["baselineY"]))
            if frame == frames["last"]:
                snap_last = session.snapshot()
                entry["label"] = bright_label_stats(img, snap0, label_max_y)
                entry["label"]["gray"] = img.convert("L").crop(
                    (half, 0, int(snap0["canvasWidth"]), LABEL_ROW_HEIGHT))
                entry["label"]["refs"] = label_reference_rows(
                    session.page, snap0, float(snap_last["flash"]), half)
            measured[frame] = entry

        # 确定性：30 → 200 → 30 的两次第 30 帧画布像素；第 30 帧的两次视口截图
        session.render(30)
        first = session.canvas_image()
        session.render(200)
        session.render(30)
        second = session.canvas_image()
        canvas_diff = diff_pixels(first, second)
        clip = {"x": rects["canvas"][0], "y": rects["canvas"][1],
                "width": rects["canvas"][2] - rects["canvas"][0],
                "height": rects["canvas"][3] - rects["canvas"][1]}
        shot_a = session.page.screenshot(clip=clip, type="png")
        session.render(200)
        session.render(30)
        shot_b = session.page.screenshot(clip=clip, type="png")
        shot_diff = diff_pixels(Image.open(io.BytesIO(shot_a)), Image.open(io.BytesIO(shot_b)))

        return {
            "errors": list(session.errors),
            "requests": list(session.requests),
            "rects": rects,
            "snap0": snap0,
            "measured": measured,
            "canvas_diff": canvas_diff,
            "shot_diff": shot_diff,
        }
    finally:
        session.close()


def probe_input_page(browser, beat: dict) -> dict:
    """交互探测：真实鼠标与键盘操作播放、暂停与时间轴。"""
    total = sample_frames(beat)["total"]
    session = PageSession(browser, {"width": 1280, "height": 720})
    try:
        session.open(PAGE_PATH.as_uri())
        session.render(0)
        session.page.click("#btn-play")
        session.page.wait_for_function("() => window.beatSnapshot().frameIndex >= 20", timeout=8000)
        played = session.snapshot()
        session.page.click("#btn-play")
        paused = session.snapshot()
        session.page.wait_for_timeout(400)
        after_wait = session.snapshot()
        session.page.focus("#timeline")
        session.page.keyboard.press("End")
        end_frame = session.snapshot()["frameIndex"]
        session.page.keyboard.press("Home")
        home_frame = session.snapshot()["frameIndex"]
        box = session.page.locator("#timeline").bounding_box()
        session.page.mouse.click(box["x"] + box["width"] * 0.5, box["y"] + box["height"] / 2)
        clicked = session.snapshot()
        clicked_rects = session.page.evaluate(RECT_JS)
        scrubbed_img = session.canvas_image()
        session.render(clicked["frameIndex"])
        fresh_img = session.canvas_image()
        return {
            "played_frame": played["frameIndex"], "playing_while_playing": played["playing"],
            "paused_frame": paused["frameIndex"], "playing_after_pause": paused["playing"],
            "after_wait_frame": after_wait["frameIndex"],
            "end_frame": end_frame, "home_frame": home_frame,
            "click_frame": clicked["frameIndex"],
            "slider_value": int(clicked_rects["sliderValue"]),
            "readout_text": clicked_rects["readoutText"],
            "scrub_diff": diff_pixels(scrubbed_img, fresh_img),
            "expected_end": total - 1,
        }
    finally:
        session.close()


def label_reference_rows(page, snap: dict, flash: float, half: int) -> dict:
    """用与页面相同的样式画出 BPM 100–200 的参考标注，返回 {bpm: 灰度图}。"""
    from PIL import Image

    width = int(snap["canvasWidth"])
    anchor = int(snap["bars"][-1]["x"] + snap["bars"][-1]["width"])
    texts = [f"BPM {value}" for value in LABEL_CANDIDATES]
    data = page.evaluate(LABEL_REF_JS, {
        "width": width - half, "rowHeight": LABEL_ROW_HEIGHT, "texts": texts,
        "font": LABEL_FONT, "ink": LABEL_INK, "bg": LABEL_BG,
        "anchorX": anchor - half, "baselineY": LABEL_BASELINE_Y, "pulse": 1 + 0.05 * flash,
    })
    sheet = Image.open(io.BytesIO(base64.b64decode(data.split(",", 1)[1]))).convert("L")
    rows = {}
    for index, value in enumerate(LABEL_CANDIDATES):
        rows[value] = sheet.crop((0, index * LABEL_ROW_HEIGHT, width - half, (index + 1) * LABEL_ROW_HEIGHT))
    return rows


def bright_label_stats(img, snap: dict, max_y: int) -> dict:
    width = int(snap["canvasWidth"])
    half = width // 2
    region = img.convert("L").crop((half, 0, width, 300))
    mask = region.point(lambda v: 255 if v >= 200 else 0)
    bbox = mask.getbbox()
    upper = mask.crop((0, 0, region.size[0], max_y))
    return {
        "pixels": upper.histogram()[255],
        "bbox": [bbox[0] + half, bbox[1], bbox[2] + half, bbox[3]] if bbox else None,
        "bpm_text": snap["bpmText"],
        "bpm": snap["bpm"],
    }


def label_signature(img) -> dict:
    """顶部右半幅标注区（y < 150）的亮字掩膜，用来比较两次导出的 BPM 标注是否不同。"""
    gray = img.convert("L")
    width, _ = gray.size
    region = gray.crop((width // 2, 0, width, 150))
    mask = region.point(lambda v: 255 if v >= 200 else 0)
    bbox = mask.getbbox()
    return {"pixels": mask.histogram()[255], "bbox": list(bbox) if bbox else None,
            "size": [region.size[0], region.size[1]], "mask": mask.tobytes()}


def label_diff_pixels(a: dict, b: dict) -> int:
    from PIL import Image, ImageChops

    if a["size"] != b["size"]:
        return 10 ** 6
    left = Image.frombytes("L", tuple(a["size"]), a["mask"])
    right = Image.frombytes("L", tuple(b["size"]), b["mask"])
    return ImageChops.difference(left, right).histogram()[255]


def probe_http_page(browser, viewport: dict) -> dict:
    httpd = start_server(TASK_DIR)
    try:
        port = httpd.server_address[1]
        url = f"http://127.0.0.1:{port}/03-reference/index.html"
        session = PageSession(browser, viewport)
        try:
            session.open(url)
            return {"errors": list(session.errors), "requests": list(session.requests),
                    "rects": session.page.evaluate(RECT_JS), "snap0": session.snapshot(),
                    "allowed": [f"http://127.0.0.1:{port}/"]}
        finally:
            session.close()
    finally:
        httpd.shutdown()


def probe_clock_page(browser, beat: dict, play_ms: int, pause_ms: int) -> dict:
    context = browser.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1)
    page = context.new_page()
    try:
        page.clock.install(time=datetime.datetime(2026, 1, 1, 0, 0, 0))
        page.goto(PAGE_PATH.as_uri(), wait_until="load")
        page.wait_for_function("window.__BEAT_READY__ === true", timeout=30000)
        page.clock.pause_at(datetime.datetime(2026, 1, 1, 0, 0, 10))
        page.evaluate("() => window.renderFrame(0)")
        try:
            page.click("#btn-play", force=True, timeout=5000)
            clicked = True
        except Exception:  # noqa: BLE001 - 冻结时钟下点击不稳定时退回 DOM 点击
            page.evaluate("() => document.getElementById('btn-play').click()")
            clicked = False
        page.clock.run_for(play_ms)
        after_play = page.evaluate("() => window.beatSnapshot()")
        page.evaluate("() => document.getElementById('btn-play').click()")
        page.clock.run_for(pause_ms)
        after_pause = page.evaluate("() => window.beatSnapshot()")
        return {"clicked": clicked, "start_frame": 0,
                "play_frame": after_play["frameIndex"], "playing_after_play": after_play["playing"],
                "pause_frame": after_pause["frameIndex"], "playing_after_pause": after_pause["playing"]}
    finally:
        context.close()


def mp4_view(data: dict) -> dict:
    """成片参数视图：有 ffprobe 时用 ffprobe 的结果，否则用内置 MP4 解析器的结果（字段名统一）。"""
    if data.get("probe"):
        return data["probe"]
    parsed = data["parsed"]
    video = parsed.get("video") or {}
    audio = parsed.get("audio")
    codec_names = {"mp4a": "aac", "avc1": "h264"}
    return {
        "duration": parsed["duration"],
        "video": {"codec": codec_names.get(video.get("codec", ""), video.get("codec", "")),
                  "width": video.get("width"), "height": video.get("height"),
                  "fps": video.get("fps", 0.0), "samples": video.get("samples", 0),
                  "duration": video.get("duration", 0.0)},
        "audio": None if audio is None else {
            "codec": codec_names.get(audio.get("codec", ""), audio.get("codec", "")),
            "duration": audio.get("duration", 0.0), "sample_rate": 0, "channels": 0},
    }


def probe_mp4(beat: dict, run_dir: Path, ffprobe: str | None) -> dict:
    from PIL import Image

    frames = sample_frames(beat)
    probe = ffprobe_info(MP4_PATH, ffprobe) if ffprobe else None
    parsed = parse_mp4(MP4_PATH)
    files = decode_frames(MP4_PATH, run_dir / "mp4-frames")
    heights = []
    runs = []
    label = None
    for index, path in enumerate(files):
        with Image.open(path) as img:
            measured = measure_bars(img)
            if index == 0:
                label = label_signature(img)
        heights.append(measured["heights"])
        runs.append(measured["runs"])
    audio = decode_audio(MP4_PATH, run_dir / "mp4-audio.wav")
    return {"probe": probe, "parsed": parsed, "decoded": len(files), "heights": heights, "runs": runs,
            "audio": audio, "label": label, "sha256": sha256_of(MP4_PATH), "frames": frames}


def probe_bpm_export(beat: dict, run_dir: Path, ffprobe: str | None, bpm_to: int) -> dict:
    from PIL import Image

    copy_root = run_dir / "bpm-run"
    if copy_root.exists():
        shutil.rmtree(copy_root)
    target = copy_root / "task"
    shutil.copytree(TASK_DIR, target, ignore=shutil.ignore_patterns("out", "__pycache__", "*.pyc",
                                                                   ".DS_Store", "Thumbs.db"))
    beat_copy = target / "02-inputs" / "beat.json"
    payload = json.loads(read_text(beat_copy))
    payload["bpm"] = bpm_to
    with open(beat_copy, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    out_path = run_dir / "bpm150.mp4"
    if out_path.exists():
        out_path.unlink()
    before = sha256_of(MP4_PATH)
    code, _, err = run_process([sys.executable, str(target / "03-reference" / "export.py"), "--out", str(out_path)],
                               child_utf8=True)
    if code != 0:
        raise RuntimeError("改 BPM 导出失败：" + err.strip()[:200])
    probe = ffprobe_info(out_path, ffprobe) if ffprobe else None
    parsed = parse_mp4(out_path)
    files = decode_frames(out_path, run_dir / "bpm-frames")
    heights = []
    label = None
    for index, path in enumerate(files):
        with Image.open(path) as img:
            measured = measure_bars(img)
            if index == 0:
                label = label_signature(img)
        heights.append(measured["heights"])
    audio = decode_audio(out_path, run_dir / "bpm-audio.wav")
    after = sha256_of(MP4_PATH)
    return {"probe": probe, "parsed": parsed, "decoded": len(files), "heights": heights, "audio": audio,
            "label": label, "sha_before": before, "sha_after": after, "out_name": out_path.name}


class Probe:
    def __init__(self):
        self.data: dict = {}
        self.errors: dict = {}

    def run(self, key: str, fn):
        try:
            self.data[key] = fn()
        except DependencyError:
            raise
        except Exception as exc:  # noqa: BLE001 - 记为探测失败，由对应判据报 FAIL
            self.errors[key] = f"{type(exc).__name__}: {exc}"

    def require(self, key: str) -> dict:
        if key not in self.data:
            raise ProbeError(self.errors.get(key, "未取得数据"))
        return self.data[key]


class ProbeError(Exception):
    pass


def gather(probe: Probe, beat: dict, run_dir: Path, ffprobe: str | None, rubric: dict) -> None:
    from playwright.sync_api import sync_playwright

    try:
        stack = sync_playwright().start()
    except Exception as exc:  # noqa: BLE001
        raise DependencyError(f"Playwright 启动失败：{exc}") from exc
    try:
        try:
            browser = stack.chromium.launch(headless=True,
                                            args=["--force-color-profile=srgb", "--hide-scrollbars"])
        except Exception as exc:  # noqa: BLE001
            raise DependencyError(f"Chromium 启动失败：{exc}（先跑 playwright install chromium）") from exc
        try:
            v3_item = rubric["by_id"].get("V3", {"thresholds": {}})
            label_max_y = threshold_or(v3_item, "label_max_y", int, 150)
            v1_item = rubric["by_id"].get("V1", {"thresholds": {}})
            peak_frame = threshold_or(v1_item, "peak_frame", int, 60)
            probe.run("page_render", lambda: probe_render_page(browser, beat, label_max_y, peak_frame))
            probe.run("page_input", lambda: probe_input_page(browser, beat))
            f1_item = rubric["by_id"].get("F1", {"thresholds": {}})
            viewport = {"width": threshold_or(f1_item, "viewport_width", int, 1280),
                        "height": threshold_or(f1_item, "viewport_height", int, 720)}
            probe.run("page_http", lambda: probe_http_page(browser, viewport))
            f2_item = rubric["by_id"].get("F2", {"thresholds": {}})
            play_ms = threshold_or(f2_item, "play_ms", int, 1000)
            pause_ms = threshold_or(f2_item, "pause_ms", int, 500)
            probe.run("page_clock", lambda: probe_clock_page(browser, beat, play_ms, pause_ms))
        finally:
            browser.close()
    finally:
        stack.stop()
    probe.run("mp4", lambda: probe_mp4(beat, run_dir, ffprobe))
    f4_item = rubric["by_id"].get("F4", {"thresholds": {}})
    bpm_to = threshold_or(f4_item, "bpm_to", int, 150)
    probe.run("bpm", lambda: probe_bpm_export(beat, run_dir, ffprobe, bpm_to))


# --------------------------------------------------------------------------- 结构检查


def structure_checks(beat: dict, rubric: dict, run_dir: Path) -> list[Result]:
    results: list[Result] = []

    required_dirs = ["01-brief", "02-inputs", "03-reference", "04-rubric", "05-licenses", "tools"]
    missing_dirs = [name for name in required_dirs if not (TASK_DIR / name).is_dir()]
    results.append(Result("S01", "四个部分与附加目录齐全", not missing_dirs,
                          "实测：" + ("、".join(required_dirs) + " 都在" if not missing_dirs
                                     else "缺少 " + "、".join(missing_dirs))))

    required_files = [
        "01-brief/需求原文.md", "02-inputs/beat.json", f"02-inputs/{SVG_NAME}",
        "03-reference/index.html", "03-reference/src/beat.js", "03-reference/src/timeline.js",
        "03-reference/export.py", "03-reference/out/beat_visualizer_8s.mp4", "03-reference/README.md",
        "04-rubric/rubric.md", "04-rubric/check.py", "05-licenses/来源与授权.md", "tools/gen_inputs.py",
    ]
    missing_files = [name for name in required_files if not (TASK_DIR / name).is_file()]
    results.append(Result("S02", "合同点名的文件齐全", not missing_files,
                          f"实测：{len(required_files) - len(missing_files)}/{len(required_files)} 个文件在"
                          + ("" if not missing_files else "；缺少 " + "、".join(missing_files))))

    brief = read_text(BRIEF_PATH) if BRIEF_PATH.is_file() else ""
    brief_ids = sorted(set(re.findall(r"\*\*(R[1-7])\*\*", brief)))
    expected_ids = [f"R{index}" for index in range(1, 8)]
    results.append(Result("S03", "需求原文把要求编成 R1–R7", brief_ids == expected_ids,
                          "实测：需求原文出现 " + ("、".join(brief_ids) if brief_ids else "0 个编号")))

    group_ok = True
    group_detail = []
    for name in GROUP_NAMES:
        group = rubric["groups"].get(name)
        if not group:
            group_ok = False
            group_detail.append(f"{name} 缺组")
            continue
        actual = len(group["items"])
        if group["declared"] != GROUP_EXPECTED[name] or actual != GROUP_EXPECTED[name]:
            group_ok = False
        group_detail.append(f"{name} {actual} 条")
    items_ok = True
    for item in rubric["items"]:
        has_lines = bool(item["method"]) and bool(item["criterion"]) and \
            ("是" in (item["criterion"] or "")) and ("否" in (item["criterion"] or ""))
        missing_keys = [key for key in REQUIRED_KEYS.get(item["id"], []) if key not in item["thresholds"]]
        if not has_lines or missing_keys or not item["thresholds"]:
            items_ok = False
    results.append(Result("S04", "rubric 分视觉 3 条 / 功能 4 条 / 定量 3 条，每条有判定办法、阈值与是或否的达标条件",
                          group_ok and items_ok and len(rubric["items"]) == 10,
                          "实测：" + "、".join(group_detail) + f"；共 {len(rubric['items'])} 条"
                          + ("；每条都有判定办法、阈值与是/否达标条件" if items_ok else "；有条目缺判定办法、阈值或达标条件")))

    covered = set()
    bad_refs = []
    for item in rubric["items"]:
        if not item["reqs"]:
            bad_refs.append(item["id"])
        for req in item["reqs"]:
            covered.add(req)
            if req not in expected_ids:
                bad_refs.append(f"{item['id']}→{req}")
    uncovered = [req for req in expected_ids if req not in covered]
    results.append(Result("S05", "R1–R7 与 rubric 条目双向覆盖", not uncovered and not bad_refs,
                          "实测：判据覆盖 " + ("、".join(sorted(covered)) if covered else "无")
                          + ("" if not uncovered else "；未被覆盖 " + "、".join(uncovered))
                          + ("" if not bad_refs else "；引用异常 " + "、".join(bad_refs))))

    rubric_ids = set(rubric["by_id"])
    implemented = set(ITEM_ORDER)
    results.append(Result("S06", "每条判据都落到 check.py 的断言上", rubric_ids == implemented,
                          f"实测：rubric {len(rubric_ids)} 条，check.py 断言 {len(implemented)} 条"
                          + ("" if rubric_ids == implemented else
                             "；差集 " + "、".join(sorted(rubric_ids ^ implemented)))))

    scene = re.search(r"^-\s*场景：(.+?)\s*$", brief, re.M)
    task_type = re.search(r"^-\s*题型：(.+?)\s*$", brief, re.M)
    difficulty = re.search(r"^-\s*难度：(.+?)\s*$", brief, re.M)
    page = read_text(PAGE_PATH) if PAGE_PATH.is_file() else ""
    title = re.search(r"<title>(.*?)</title>", page, re.S)
    heading = re.search(r"<h1>(.*?)</h1>", page, re.S)
    title_text = title.group(1).strip() if title else ""
    heading_text = heading.group(1).strip() if heading else ""
    values = [scene.group(1) if scene else "", task_type.group(1) if task_type else "",
              difficulty.group(1) if difficulty else ""]
    title_ok = all(values) and all(value in title_text for value in values) and \
        all(value in heading_text for value in values)
    results.append(Result("S07", "需求原文选题段与页面标题的场景、题型、难度一致", title_ok,
                          "实测：选题段 " + " / ".join(values) + f"；页面标题「{title_text}」"))

    license_text = read_text(LICENSE_PATH) if LICENSE_PATH.is_file() else ""
    tracked = list_files(TASK_DIR / "02-inputs") + list_files(TASK_DIR / "03-reference")
    missing_entries = [path.name for path in tracked if path.name not in license_text]
    dep_ok = True
    dep_missing = []
    for dep, license_name in (("Playwright", "Apache-2.0"), ("imageio-ffmpeg", "BSD-2-Clause"), ("Pillow", "MIT-CMU")):
        if not re.search(re.escape(dep) + r"[^0-9\n]{0,20}\d+\.\d+", license_text) or license_name not in license_text:
            dep_ok = False
            dep_missing.append(dep)
    auth_ok = AUTH_SENTENCE in license_text and "自拟委托，不是真实委托脱敏" in license_text and "wave" in license_text
    results.append(Result("S08", "来源与授权逐件有条目，第三方依赖写了名称、版本与许可证名",
                          not missing_entries and dep_ok and auth_ok,
                          f"实测：02-inputs 与 03-reference 共 {len(tracked)} 个文件，"
                          f"缺条目 {len(missing_entries)} 个；第三方依赖"
                          + ("齐全" if dep_ok else "缺 " + "、".join(dep_missing))
                          + ("；授权段与自拟委托声明齐全" if auth_ok else "；授权段或自拟委托声明缺失")))

    link_hits = []
    for path in [PAGE_PATH, TASK_DIR / "03-reference" / "src" / "beat.js",
                 TASK_DIR / "03-reference" / "src" / "timeline.js"]:
        if not path.is_file():
            continue
        text = read_text(path)
        for pattern in (r"https?://", r"@import", r"url\(\s*['\"]?(?:https?:)?//", r"\.woff", r"fonts\.googleapis"):
            if re.search(pattern, text):
                link_hits.append(path.name)
                break
    svg_text = read_text(SVG_PATH) if SVG_PATH.is_file() else ""
    svg_urls = [url for url in re.findall(r"https?://[^\s\"'<>]+", svg_text)
                if url != "http://www.w3.org/2000/svg"]
    icon_ok = '<link rel="icon" href="data:,">' in page
    results.append(Result("S09", "零构建、零外链，head 里带 data: 图标", not link_hits and not svg_urls and icon_ok,
                          "实测：页面与脚本外链 " + str(len(link_hits)) + " 处，分镜图外链 " + str(len(svg_urls))
                          + " 处，data: 图标" + ("在" if icon_ok else "缺")))

    bands = beat.get("bands", [])
    band_fields_ok = all(all(key in band for key in ("peak", "floor", "attackSec", "decaySec", "mix"))
                         for band in bands)
    mirror_ok = False
    if MIRROR_PATH.is_file():
        mirror_text = read_text(MIRROR_PATH)
        start = mirror_text.find("{")
        end = mirror_text.rfind("}")
        try:
            mirror_ok = json.loads(mirror_text[start:end + 1]) == beat
        except Exception:  # noqa: BLE001
            mirror_ok = False
    beat_ok = (beat.get("bpm") == 120 and beat.get("durationSec") == 8.0 and beat.get("fps") == 30
               and len(bands) == 12 and band_fields_ok and mirror_ok)
    results.append(Result("S10", "beat.json 口径：BPM 120、8.0 秒、30 fps、12 个频段，镜像与之一致", beat_ok,
                          f"实测：bpm {beat.get('bpm')}、时长 {beat.get('durationSec')} s、fps {beat.get('fps')}、"
                          f"频段 {len(bands)} 个、包络字段{'齐' if band_fields_ok else '缺'}、"
                          f"镜像{'一致' if mirror_ok else '不一致'}"))

    gen_dir = run_dir / "gen"
    gen_code, _, _ = run_process([sys.executable, str(GEN_INPUTS), "--out-dir", str(gen_dir)], child_utf8=True)
    same = []
    if gen_code == 0:
        for name in ("beat.json", "beat.data.js", SVG_NAME):
            source = TASK_DIR / "02-inputs" / name
            target = gen_dir / name
            same.append(source.is_file() and target.is_file() and source.read_bytes() == target.read_bytes())
    anchors = ("#FF7A59", "#B57BFF", "#3DD6C6")
    palette_ok = all(anchor in svg_text for anchor in anchors) and all(anchor in page for anchor in anchors)
    results.append(Result("S11", "02-inputs 由 tools/gen_inputs.py 生成且可复跑，配色锚点与页面一致",
                          gen_code == 0 and len(same) == 3 and all(same) and palette_ok,
                          f"实测：重跑产物逐字节相同 {sum(1 for flag in same if flag)}/3 个文件；配色锚点"
                          + ("一致" if palette_ok else "不一致")))

    media = [rel(path) for path in list_files(TASK_DIR)
             if path.suffix.lower() in MEDIA_SUFFIXES and rel(path) != "task/03-reference/out/beat_visualizer_8s.mp4"]
    vendor = (TASK_DIR / "03-reference" / "vendor").exists()
    results.append(Result("S12", "素材全部自造：仓库内除成片外没有音频、位图或视频素材，没有第三方库", not media and not vendor,
                          f"实测：多余素材 {len(media)} 个" + ("" if not media else "（" + "、".join(media) + "）")
                          + ("；无 vendor 目录" if not vendor else "；存在 vendor 目录")))

    attributes = REPO_DIR / ".gitattributes"
    attributes_ok = attributes.is_file() and attributes.read_text(encoding="utf-8").strip() == "* text=auto eol=lf"
    results.append(Result("S13", "repo/.gitattributes 为 * text=auto eol=lf", attributes_ok,
                          "实测：" + (attributes.read_text(encoding="utf-8").strip() if attributes.is_file() else "文件缺失")))

    readme = read_text(README_PATH) if README_PATH.is_file() else ""
    commands = ["03-reference/index.html", "python 03-reference/export.py", "python 04-rubric/check.py"]
    missing_commands = [command for command in commands if command not in readme]
    results.append(Result("S14", "README 写清打开、导出、判定三条指令", not missing_commands,
                          f"实测：{len(commands) - len(missing_commands)}/{len(commands)} 条指令在 README 里"))
    return results


# --------------------------------------------------------------------------- 判据断言


def assert_v1(item, probe, beat, hits):
    data = probe.require("page_render")
    frames = sample_frames(beat)
    bars = threshold(item, "bars", int)
    width_tol = threshold(item, "width_tol_px", int)
    pitch_tol = threshold(item, "pitch_tol_px", int)
    base_tol = threshold(item, "baseline_tol_px", int)
    top_margin = threshold(item, "top_margin_px", int)
    peak_frame = threshold(item, "peak_frame", int)
    targets = [("末帧", frames["last"]), (f"峰值帧 {peak_frame}", peak_frame)]
    ok = True
    parts = []
    for name, frame in targets:
        if frame not in data["measured"]:
            ok = False
            parts.append(f"{name}：没有测到")
            continue
        measured = data["measured"][frame]
        runs = measured["runs"]
        if runs == 0:
            ok = False
            parts.append(f"{name}：没有检出柱色像素")
            continue
        widths, centers = measured["widths"], measured["centers"]
        tops, bottoms = measured["tops"], measured["bottoms"]
        pitches = [centers[i + 1] - centers[i] for i in range(len(centers) - 1)]
        frame_ok = (runs == bars
                    and max(widths) - min(widths) <= width_tol
                    and pitches and max(pitches) - min(pitches) <= pitch_tol
                    and max(bottoms) - min(bottoms) <= base_tol
                    and min(tops) >= top_margin)
        ok = ok and frame_ok
        parts.append(f"{name}：柱数 {runs}、柱宽 {min(widths)}–{max(widths)} px、"
                     f"柱心间距 {min(pitches):.1f}–{max(pitches):.1f} px、基线行 {min(bottoms)}–{max(bottoms)}、"
                     f"最高柱顶行 {min(tops)}（要求 ≥ {top_margin}）")
    detail = "实测：" + "；".join(parts)
    return ok, detail


def assert_v2(item, probe, beat, hits):
    data = probe.require("page_render")
    frames = sample_frames(beat)
    measured = data["measured"]
    delta_min = threshold(item, "flash_luma_delta")
    beat_luma = [measured[frame]["no_bar_luma"] for frame in frames["beats"]]
    non_beat_luma = [measured[frame]["no_bar_luma"] for frame in frames["non_beats"]]
    beat_mean = sum(beat_luma) / len(beat_luma)
    non_beat_mean = sum(non_beat_luma) / len(non_beat_luma)
    delta = beat_mean - non_beat_mean
    ok = delta >= delta_min
    detail = (f"实测：无柱区域平均亮度 节拍点帧 {beat_mean:.2f}、非节拍点帧 {non_beat_mean:.2f}、"
              f"差值 {delta:.2f}（要求 ≥ {delta_min:g}）")
    return ok, detail


def assert_v3(item, probe, beat, hits):
    from PIL import ImageChops

    data = probe.require("page_render")
    frames = sample_frames(beat)
    label = data["measured"][frames["last"]]["label"]
    max_y = threshold(item, "label_max_y", int)
    pixels_min = threshold(item, "label_pixels_min", int)
    tol = threshold(item, "label_match_tol_px", int)
    expected_bpm = beat["bpm"]
    expected_text = "BPM " + str(expected_bpm)
    bbox = label["bbox"]
    page_gray = label["gray"]
    diffs = {value: ImageChops.difference(page_gray, ref).point(lambda v: 255 if v > 60 else 0).histogram()[255]
             for value, ref in label["refs"].items()}
    best = min(diffs, key=diffs.get)
    others = sorted((value for value in diffs if value != best), key=lambda value: diffs[value])
    runner_up = others[0] if others else best
    ok = (label["bpm_text"] == expected_text and label["bpm"] == expected_bpm
          and label["pixels"] >= pixels_min and bbox is not None and bbox[3] <= max_y
          and best == expected_bpm and diffs[expected_bpm] <= tol)
    detail = (f"实测：标注文本「{label['bpm_text']}」（beat.json 的 bpm 为 {expected_bpm}），"
              f"顶部右半幅文字像素 {label['pixels']} 个（要求 ≥ {pixels_min}），"
              f"外接框下边缘 y={bbox[3] if bbox else '无'}（要求 ≤ {max_y}）；"
              f"与「BPM {expected_bpm}」参考标注灰度差 > 60 的像素 {diffs[expected_bpm]} 个（要求 ≤ {tol}），"
              f"{len(diffs)} 个候选里差异最小的是 BPM {best}（次小 BPM {runner_up} 为 {diffs[runner_up]} 个）")
    return ok, detail


def _mode_summary(label: str, errors: list[str], bad_requests: list[str], rects: dict,
                  snap: dict, viewport: dict, canvas_size: tuple[int, int], canvas_min: tuple[int, int]) -> tuple[bool, str]:
    vw, vh = viewport["width"], viewport["height"]
    inside = all(0 <= rects[key][0] and rects[key][2] <= vw and 0 <= rects[key][1] and rects[key][3] <= vh
                 for key in ("canvas", "button", "slider", "readout"))
    canvas_w = rects["canvas"][2] - rects["canvas"][0]
    canvas_h = rects["canvas"][3] - rects["canvas"][1]
    ok = (not errors and not bad_requests and inside
          and snap["canvasWidth"] == canvas_size[0] and snap["canvasHeight"] == canvas_size[1]
          and canvas_w >= canvas_min[0] and canvas_h >= canvas_min[1]
          and rects["scroll"][0] <= vw and rects["scroll"][1] <= vh)
    text = (f"{label} 错误 {len(errors)}、外部请求 {len(bad_requests)}、画布显示 {canvas_w:.1f}×{canvas_h:.1f}、"
            f"控件{'在' if inside else '不在'}视口内")
    return ok, text


def assert_f1(item, probe, beat, hits):
    file_data = probe.require("page_render")
    http_data = probe.require("page_http")
    viewport = {"width": threshold(item, "viewport_width", int), "height": threshold(item, "viewport_height", int)}
    canvas_size = (threshold(item, "canvas_width", int), threshold(item, "canvas_height", int))
    canvas_min = (threshold(item, "canvas_min_width", int), threshold(item, "canvas_min_height", int))
    file_bad = external_requests(file_data["requests"], ["file://"])
    http_bad = external_requests(http_data["requests"], http_data["allowed"])
    file_ok, file_text = _mode_summary("file://", file_data["errors"], file_bad, file_data["rects"],
                                       file_data["snap0"], viewport, canvas_size, canvas_min)
    http_ok, http_text = _mode_summary("本地服务", http_data["errors"], http_bad, http_data["rects"],
                                       http_data["snap0"], viewport, canvas_size, canvas_min)
    return file_ok and http_ok, "实测：" + file_text + "；" + http_text


def assert_f2(item, probe, beat, hits):
    play = probe.require("page_input")
    clock = probe.require("page_clock")
    frames_min = threshold(item, "play_frames_min", int)
    frames_max = threshold(item, "play_frames_max", int)
    diff_max = threshold(item, "pixel_diff_max", int)
    advanced = clock["play_frame"] - clock["start_frame"]
    ok = (play["played_frame"] >= 20 and play["playing_while_playing"]
          and not play["playing_after_pause"] and play["paused_frame"] == play["after_wait_frame"]
          and play["end_frame"] == play["expected_end"] and play["home_frame"] == 0
          and play["click_frame"] == play["slider_value"]
          and str(play["click_frame"]) in play["readout_text"]
          and play["scrub_diff"] <= diff_max
          and frames_min <= advanced <= frames_max
          and clock["playing_after_play"] and not clock["playing_after_pause"]
          and clock["pause_frame"] == clock["play_frame"])
    detail = (f"实测：真实输入 播放后帧号前进（≥ 20）并可暂停，暂停 0.4 秒帧号不变，"
              f"End→{play['end_frame']}、Home→{play['home_frame']}、"
              f"点击→帧 {play['click_frame']}（滑块 {play['slider_value']}、读数「{play['readout_text']}」）、"
              f"画面差 {play['scrub_diff']} 像素；假时钟 播放 1000 ms 前进 {advanced} 帧"
              f"（要求 {frames_min}–{frames_max}）、暂停 500 ms 帧号不变")
    return ok, detail


def assert_f3(item, probe, beat, hits):
    data = probe.require("page_render")
    diff_max = threshold(item, "pixel_diff_max", int)
    ok = data["canvas_diff"] <= diff_max and data["shot_diff"] <= diff_max
    detail = (f"实测：第 30 帧两次画布像素差 {data['canvas_diff']} 像素，"
              f"两次视口截图差 {data['shot_diff']} 像素（要求 ≤ {diff_max}）")
    return ok, detail


def assert_f4(item, probe, beat, hits):
    repo = probe.require("mp4")
    temp = probe.require("bpm")
    duration_tol = threshold(item, "duration_tol_sec")
    frames_expected = threshold(item, "frames", int)
    ratio_min = threshold(item, "changed_ratio_min")
    diff_px = threshold(item, "height_diff_px")
    tempo_tol = threshold(item, "tempo_tol_sec")
    bpm_to = threshold(item, "bpm_to", int)
    view = mp4_view(temp)
    duration = view["duration"]
    video = view["video"] or {}
    has_audio = view["audio"] is not None
    changed = 0
    compared = 0
    for repo_heights, temp_heights in zip(repo["heights"], temp["heights"]):
        if len(repo_heights) != len(temp_heights) or not repo_heights:
            continue
        compared += 1
        mean_diff = sum(abs(a - b) for a, b in zip(repo_heights, temp_heights)) / len(repo_heights)
        if mean_diff >= diff_px:
            changed += 1
    ratio = changed / compared if compared else 0.0
    target_period = 60.0 / bpm_to
    label_diff = label_diff_pixels(repo["label"], temp["label"])
    label_min = threshold(item, "label_diff_px", int)
    ok = (abs(duration - beat["durationSec"]) <= duration_tol
          and video.get("samples") == frames_expected and has_audio
          and compared == frames_expected and ratio >= ratio_min
          and abs(temp["audio"]["period"] - target_period) <= tempo_tol
          and label_diff >= label_min
          and temp["sha_before"] == temp["sha_after"])
    detail = (f"实测：临时成片 {temp['out_name']} 时长 {duration:.3f} s、{video.get('samples')} 帧、"
              f"{'含音轨' if has_audio else '无音轨'}；{compared} 帧里 {changed} 帧的柱高向量平均差 ≥ {diff_px:g} px"
              f"（占比 {ratio:.3f}，要求 ≥ {ratio_min:g}）；临时成片音轨周期 {temp['audio']['period']:.4f} s"
              f"（目标 {target_period:.4f} s）；顶部标注区亮字像素相差 {label_diff} 个"
              f"（要求 ≥ {label_min}）；仓库成片 sha256 前后"
              f"{'一致' if temp['sha_before'] == temp['sha_after'] else '不一致'}")
    return ok, detail


def assert_q1(item, probe, beat, hits):
    mp4 = probe.require("mp4")
    page = probe.require("page_render")
    frames = sample_frames(beat)
    duration_expected = threshold(item, "duration_sec")
    duration_tol = threshold(item, "duration_tol_sec")
    width = threshold(item, "width", int)
    height = threshold(item, "height", int)
    fps_expected = threshold(item, "fps")
    frames_expected = threshold(item, "frames", int)
    ratio_min = threshold(item, "beat_ratio_min")
    bars_min = threshold(item, "beat_bars_min", int)
    tol_px = threshold(item, "mp4_height_tol_px", int)
    probe_video = mp4_view(mp4)["video"] or {}
    parsed_video = mp4["parsed"]["video"] or {}
    has_audio = mp4_view(mp4)["audio"] is not None and mp4["parsed"]["audio"] is not None
    duration = mp4_view(mp4)["duration"]
    if mp4["probe"]:
        cross_ok = (probe_video.get("width") == parsed_video.get("width")
                    and probe_video.get("height") == parsed_video.get("height")
                    and probe_video.get("samples") == parsed_video.get("samples")
                    and abs(mp4["probe"]["duration"] - mp4["parsed"]["duration"]) <= duration_tol)
    else:
        cross_ok = True
    spec_ok = (abs(duration - duration_expected) <= duration_tol
               and probe_video.get("width") == width and probe_video.get("height") == height
               and abs(probe_video.get("fps", 0.0) - fps_expected) <= 0.01
               and probe_video.get("samples") == frames_expected and mp4["decoded"] == frames_expected
               and has_audio and cross_ok)
    heights = mp4["heights"]
    beat_totals = [sum(heights[frame]) for frame in frames["beats"] if frame < len(heights)]
    non_beat_totals = [sum(heights[frame]) for frame in frames["non_beats"] if frame < len(heights)]
    beat_mean = sum(beat_totals) / len(beat_totals) if beat_totals else 0.0
    non_beat_mean = sum(non_beat_totals) / len(non_beat_totals) if non_beat_totals else 0.0
    ratio = beat_mean / non_beat_mean if non_beat_mean else 0.0
    bars_ok = 0
    bar_count = len(beat.get("bands", []))
    for index in range(bar_count):
        beat_bar = [heights[frame][index] for frame in frames["beats"] if frame < len(heights)]
        non_beat_bar = [heights[frame][index] for frame in frames["non_beats"] if frame < len(heights)]
        if beat_bar and non_beat_bar and sum(beat_bar) / len(beat_bar) > sum(non_beat_bar) / len(non_beat_bar):
            bars_ok += 1
    max_gap = 0
    for frame in frames["compare"]:
        page_heights = page["measured"][frame]["heights"]
        mp4_heights = heights[frame] if frame < len(heights) else []
        if len(page_heights) != len(mp4_heights):
            max_gap = 999
            continue
        if page_heights:
            max_gap = max(max_gap, max(abs(a - b) for a, b in zip(page_heights, mp4_heights)))
    ok = (spec_ok and ratio >= ratio_min and bars_ok >= bars_min and max_gap <= tol_px)
    note = "" if mp4["probe"] else "；未做 ffprobe 交叉核对"
    detail = (f"实测：时长 {duration:.3f} s、{probe_video.get('width')}×{probe_video.get('height')}、"
              f"{probe_video.get('fps', 0.0):.3f} fps、{probe_video.get('samples')} 帧"
              f"（解码 {mp4['decoded']} 帧）、{'含音频流' if has_audio else '无音频流'}；"
              f"节拍点帧柱高和均值 {beat_mean:.1f}、非节拍点帧 {non_beat_mean:.1f}、比值 {ratio:.3f}"
              f"（要求 ≥ {ratio_min:g}）；节拍点更高的柱子 {bars_ok} 根（要求 ≥ {bars_min}）；"
              f"成片与页面同帧柱高最大差 {max_gap} px（要求 ≤ {tol_px}）{note}")
    return ok, detail


def assert_q2(item, probe, beat, hits):
    data = probe.require("page_render")
    frames = sample_frames(beat)
    measured = data["measured"]
    max_residual = threshold(item, "max_residual_px")
    min_r = threshold(item, "min_r")
    xs: list[float] = []
    ys: list[float] = []
    for frame in frames["q2"]:
        entry = measured[frame]
        if entry["runs"] != len(beat["bands"]):
            return False, f"实测：第 {frame} 帧检出 {entry['runs']} 根柱，与 {len(beat['bands'])} 个频段不符"
        t = frame / beat["fps"]
        for index in range(len(beat["bands"])):
            xs.append(envelope_at(beat, hits, index, t))
            ys.append(float(entry["heights"][index]))
    sxx = sum(x * x for x in xs)
    slope = sum(x * y for x, y in zip(xs, ys)) / sxx if sxx else 0.0
    residuals = [abs(y - slope * x) for x, y in zip(xs, ys)]
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    cov = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    var_x = sum((x - mean_x) ** 2 for x in xs)
    var_y = sum((y - mean_y) ** 2 for y in ys)
    r = cov / math.sqrt(var_x * var_y) if var_x and var_y else 0.0
    ok = slope > 0 and r >= min_r and max(residuals) <= max_residual
    detail = (f"实测：{len(xs)} 组（包络值, 柱高）拟合斜率 {slope:.2f} px/包络单位、相关系数 {r:.5f}"
              f"（要求 ≥ {min_r:g}）、最大残差 {max(residuals):.2f} px（要求 ≤ {max_residual:g}）")
    return ok, detail


def assert_q3(item, probe, beat, hits):
    mp4 = probe.require("mp4")
    duration_expected = threshold(item, "audio_duration_sec")
    duration_tol = threshold(item, "duration_tol_sec")
    rms_min = threshold(item, "rms_min")
    tempo_tol = threshold(item, "tempo_tol_sec")
    audio = mp4_view(mp4)["audio"]
    audio_files = [rel(path) for path in list_files(TASK_DIR) if path.suffix.lower() in AUDIO_SUFFIXES]
    export_text = read_text(EXPORT_PATH) if EXPORT_PATH.is_file() else ""
    uses_wave = bool(re.search(r"^\s*import wave\b", export_text, re.M))
    if audio is None:
        return False, "实测：成片没有音频流"
    period = mp4["audio"]["period"]
    target = 60.0 / beat["bpm"]
    ok = (abs(audio["duration"] - duration_expected) <= duration_tol
          and mp4["audio"]["rms"] >= rms_min
          and abs(period - target) <= tempo_tol
          and not audio_files and uses_wave)
    note = "" if mp4["probe"] else "；未做 ffprobe 交叉核对"
    detail = (f"实测：音频流 {audio['codec']}、时长 {audio['duration']:.3f} s、RMS {mp4['audio']['rms']:.4f}"
              f"（要求 ≥ {rms_min:g}）、自相关周期 {period:.4f} s（目标 {target:.4f} s）；"
              f"仓库内音频素材 {len(audio_files)} 个；export.py "
              f"{'引用了' if uses_wave else '没有引用'} wave{note}")
    return ok, detail


ASSERTIONS = {
    "V1": assert_v1, "V2": assert_v2, "V3": assert_v3,
    "F1": assert_f1, "F2": assert_f2, "F3": assert_f3, "F4": assert_f4,
    "Q1": assert_q1, "Q2": assert_q2, "Q3": assert_q3,
}


# --------------------------------------------------------------------------- 主流程


def evaluate_item(item: dict, probe: Probe, beat: dict, hits: dict) -> Result:
    fn = ASSERTIONS.get(item["id"])
    if fn is None:
        return Result(item["id"], item["title"], False, "实测：check.py 没有对应断言")
    try:
        ok, detail = fn(item, probe, beat, hits)
    except ProbeError as exc:
        return Result(item["id"], item["title"], False, f"实测：探测失败（{exc}）")
    except KeyError as exc:
        return Result(item["id"], item["title"], False, f"实测：阈值缺失（{exc}）")
    except Exception as exc:  # noqa: BLE001 - 判定出错按 FAIL 报出，不假装通过
        return Result(item["id"], item["title"], False, f"实测：判定出错（{type(exc).__name__}: {exc}）")
    return Result(item["id"], item["title"], ok, detail)


def run_all(run_dir: Path, ffprobe: str) -> tuple[list[Result], list[Result]]:
    beat = load_beat()
    hits = parse_hits(beat)
    rubric = parse_rubric()
    structure = structure_checks(beat, rubric, run_dir)
    probe = Probe()
    gather(probe, beat, run_dir, ffprobe, rubric)
    rubric_results: list[Result] = []
    for key in ITEM_ORDER:
        item = rubric["by_id"].get(key)
        if item is None:
            rubric_results.append(Result(key, "（rubric.md 缺少该判据）", False, "实测：rubric.md 里没有这一条"))
            continue
        rubric_results.append(evaluate_item(item, probe, beat, hits))
    for item in rubric["items"]:
        if item["id"] not in ITEM_ORDER:
            rubric_results.append(Result(item["id"], item["title"], False, "实测：check.py 没有对应断言"))
    return structure, rubric_results


def print_results(structure: list[Result], rubric_results: list[Result]) -> bool:
    print("== 结构 ==")
    for result in structure:
        print(f"[{result.key}] {'PASS' if result.ok else 'FAIL'} {result.title} — {result.detail}")
    print("== 判据 ==")
    for result in rubric_results:
        print(f"[{result.key}] {'PASS' if result.ok else 'FAIL'} {result.title} — {result.detail}")
    structure_pass = sum(1 for result in structure if result.ok)
    rubric_pass = sum(1 for result in rubric_results if result.ok)
    total = len(structure) + len(rubric_results)
    print("== 汇总 ==")
    print(f"结构 {structure_pass}/{len(structure)} PASS；判据 {rubric_pass}/{len(rubric_results)} PASS；"
          f"合计 {structure_pass + rubric_pass}/{total} PASS")
    return structure_pass == len(structure) and rubric_pass == len(rubric_results)


def main() -> int:
    parser = argparse.ArgumentParser(description="自动判定 rubric.md 的每条判据并核对交付结构")
    parser.add_argument("--work-dir", type=Path, default=None, help="临时文件目录，默认用系统临时目录")
    parser.add_argument("--keep-temp", action="store_true", help="保留临时目录")
    args = parser.parse_args()

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", newline="\n")
        except Exception:  # noqa: BLE001
            pass

    try:
        ffprobe = require_dependencies()
    except DependencyError:
        return 2

    work_root = args.work_dir if args.work_dir else Path(tempfile.mkdtemp(prefix="p12446-check-"))
    run_dir = work_root / "run"
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    try:
        structure, rubric_results = run_all(run_dir, ffprobe)
    except DependencyError as exc:
        print(f"缺少依赖，无法判定：{exc}")
        return 2
    finally:
        if not args.keep_temp:
            shutil.rmtree(run_dir, ignore_errors=True)
            if not args.work_dir:
                shutil.rmtree(work_root, ignore_errors=True)
    return 0 if print_results(structure, rubric_results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
