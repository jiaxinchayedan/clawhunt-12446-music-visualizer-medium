#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从页面逐帧导出带音轨的 MP4。

用法（在 task/ 目录下）：
    python 03-reference/export.py                        # 写入 03-reference/out/beat_visualizer_8s.mp4
    python 03-reference/export.py --out D:/tmp/x.mp4     # 写入指定路径，不覆盖仓库成片
    python 03-reference/export.py --work-dir D:/tmp/w --keep-temp

流程：
  1. 读 02-inputs/beat.json（BPM、时长、帧率、声部网格、频段包络参数）；
  2. 起一个只监听 127.0.0.1 的静态服务，用 Playwright 打开 03-reference/index.html?export=1；
  3. 逐帧调用 window.renderFrame(n) 并截画布，共 durationSec × fps 帧；
  4. 用标准库 wave 合成节拍音轨（底鼓 / 军鼓 / 踩镲 / 贝斯，全部自造，不含第三方音乐或采样）；
  5. 用 imageio-ffmpeg 把帧与音轨编成 H.264 + AAC 的 MP4。

BPM、时长与包络参数全部来自 beat.json，本文件不写死任何节拍数值：
把 beat.json 的 bpm 改大再导出，音轨与画面时长不变，节拍点与柱高分布跟着变。
"""
from __future__ import annotations

import argparse
import array
import functools
import json
import math
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import wave
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASK_DIR = HERE.parent
BEAT_JSON = TASK_DIR / "02-inputs" / "beat.json"
DEFAULT_OUT = HERE / "out" / "beat_visualizer_8s.mp4"
SAMPLE_RATE = 44100


def load_beat(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def parse_hits(beat: dict) -> dict:
    """把每个声部的 16 分音符网格展开成 [(命中时刻秒, 速度)]，规则与 src/beat.js 一致。"""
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


def render_voice(buf: list, voice: dict, start: int, amp: float, rng: random.Random) -> None:
    kind = voice["wave"]
    decay = float(voice["decaySec"])
    f0 = float(voice.get("freqStart", 0.0))
    f1 = float(voice.get("freqEnd", f0))
    pitch_decay = float(voice.get("pitchDecaySec", 0.0) or 0.0)
    noise_mix = float(voice.get("noiseMix", 0.0))
    harmonics = int(voice.get("harmonics", 1) or 1)
    length = min(int(SAMPLE_RATE * decay * 6), len(buf) - start)
    attack_samples = max(1, int(0.002 * SAMPLE_RATE))
    phase = 0.0
    prev_noise = 0.0
    for i in range(length):
        t = i / SAMPLE_RATE
        env = math.exp(-t / decay)
        freq = f1 + (f0 - f1) * math.exp(-t / pitch_decay) if pitch_decay > 0 else f0
        tone = 0.0
        if kind in ("sweep", "tone-noise"):
            phase += 2.0 * math.pi * freq / SAMPLE_RATE
            tone = math.sin(phase)
        elif kind == "harmonics":
            phase += 2.0 * math.pi * freq / SAMPLE_RATE
            tone = sum(math.sin(phase * k) / k for k in range(1, harmonics + 1)) * 0.6
        noise = 0.0
        if noise_mix > 0:
            raw = rng.uniform(-1.0, 1.0)
            noise = (raw - prev_noise) * 0.6
            prev_noise = raw
        ramp = 1.0 if i >= attack_samples else i / attack_samples
        buf[start + i] += amp * env * ramp * ((1.0 - noise_mix) * tone + noise_mix * noise)


def synth_audio(beat: dict, hits: dict) -> list:
    """按 beat.json 的声部网格合成整条音轨，返回 [-1, 1] 的采样列表。"""
    total = int(round(beat["durationSec"] * SAMPLE_RATE))
    buf = [0.0] * total
    rng = random.Random(int(beat["noiseSeed"]))
    for voice in beat["voices"]:
        gain = float(voice["gain"])
        for t, vel in hits[voice["id"]]:
            start = int(round(t * SAMPLE_RATE))
            if start >= total:
                continue
            render_voice(buf, voice, start, gain * vel, rng)
    peak = max(abs(x) for x in buf) or 1.0
    drive = 1.2
    norm = math.tanh(drive)
    out = [math.tanh(drive * x / peak) / norm * 0.89 for x in buf]
    fade = min(int(0.004 * SAMPLE_RATE), total)
    for i in range(fade):
        out[total - 1 - i] *= i / fade
    return out


def write_wav(path: Path, samples: list) -> None:
    data = array.array("h", [int(max(-1.0, min(1.0, x)) * 32767.0) for x in samples])
    if sys.byteorder == "big":
        data.byteswap()
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(data.tobytes())


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - 与标准库签名一致
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def start_server(root: Path) -> ThreadingHTTPServer:
    handler = functools.partial(_QuietHandler, directory=str(root))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def render_frames(url: str, frames_dir: Path, total_frames: int) -> tuple[int, int]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--force-color-profile=srgb", "--hide-scrollbars"])
        context = browser.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1)
        page = context.new_page()
        page.goto(url, wait_until="load")
        page.wait_for_function("window.__BEAT_READY__ === true", timeout=30000)
        snap = page.evaluate("() => window.beatSnapshot()")
        width, height = int(snap["canvasWidth"]), int(snap["canvasHeight"])
        page.set_viewport_size({"width": width, "height": height})
        for index in range(total_frames):
            page.evaluate(
                "n => { window.renderFrame(n); return new Promise(r => requestAnimationFrame(() => r(n))); }",
                index,
            )
            png = page.screenshot(clip={"x": 0, "y": 0, "width": width, "height": height}, type="png")
            got_w, got_h = struct.unpack(">II", png[16:24])
            if (got_w, got_h) != (width, height):
                raise RuntimeError(f"第 {index} 帧截图尺寸 {got_w}x{got_h} 不是 {width}x{height}")
            (frames_dir / f"f{index:04d}.png").write_bytes(png)
        browser.close()
    return width, height


def encode(frames_dir: Path, wav_path: Path, out_path: Path, fps: int, duration: float) -> None:
    import imageio_ffmpeg

    out_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
        "-framerate", str(fps), "-start_number", "0", "-i", str(frames_dir / "f%04d.png"),
        "-i", str(wav_path),
        "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
        "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-r", str(fps), "-g", str(fps),
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
        "-c:a", "aac", "-b:a", "160k", "-ar", str(SAMPLE_RATE),
        "-t", f"{duration:.6f}",
        "-movflags", "+faststart",
        str(out_path),
    ]
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        raise RuntimeError("ffmpeg 编码失败：\n" + result.stderr.decode("utf-8", "replace").strip())


def main() -> int:
    parser = argparse.ArgumentParser(description="从页面逐帧导出带音轨的 MP4")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="输出 MP4 路径")
    parser.add_argument("--work-dir", type=Path, default=None, help="临时目录（帧与音轨），默认用系统临时目录")
    parser.add_argument("--keep-temp", action="store_true", help="保留临时目录")
    args = parser.parse_args()

    beat = load_beat(BEAT_JSON)
    fps = int(beat["fps"])
    duration = float(beat["durationSec"])
    total_frames = int(round(duration * fps))
    hits = parse_hits(beat)
    out_path = args.out if args.out.is_absolute() else args.out.resolve()

    temp_root = args.work_dir if args.work_dir else Path(tempfile.mkdtemp(prefix="beat-export-"))
    frames_dir = temp_root / "frames"
    wav_path = temp_root / "beat_track.wav"
    width = height = 0
    samples: list = []
    try:
        frames_dir.mkdir(parents=True, exist_ok=True)
        httpd = start_server(TASK_DIR)
        try:
            port = httpd.server_address[1]
            url = f"http://127.0.0.1:{port}/03-reference/index.html?export=1"
            width, height = render_frames(url, frames_dir, total_frames)
        finally:
            httpd.shutdown()
        samples = synth_audio(beat, hits)
        write_wav(wav_path, samples)
        encode(frames_dir, wav_path, out_path, fps, duration)
    except Exception as exc:  # noqa: BLE001 - 导出失败时给出可读原因
        print(f"导出失败：{exc}", file=sys.stderr)
        return 1
    finally:
        if not args.keep_temp:
            shutil.rmtree(frames_dir, ignore_errors=True)
            if wav_path.exists():
                wav_path.unlink()
            if args.work_dir:
                try:
                    temp_root.rmdir()
                except OSError:
                    pass
            else:
                shutil.rmtree(temp_root, ignore_errors=True)

    print(f"已导出 {out_path}")
    print(f"帧 {total_frames} 张（{width}×{height}，{fps} fps）· "
          f"音轨 {len(samples)} 采样（{SAMPLE_RATE} Hz，{beat['bpm']} BPM）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
