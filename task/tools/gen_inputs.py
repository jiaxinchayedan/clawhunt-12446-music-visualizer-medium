#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 02-inputs/ 下的输入素材：beat.json、beat.data.js、参考图-音乐可视化分镜.svg。

用法（任意目录下）：
    python tools/gen_inputs.py                  # 写入 <task>/02-inputs/
    python tools/gen_inputs.py --out-dir DIR    # 写入指定目录（判定脚本用它做可复跑比对）
    python tools/gen_inputs.py --mirror-only    # 手改 beat.json 之后，只把 beat.json 同步成 beat.data.js

全部参数写在本文件里，随机种子固定（SEED），重复运行产物逐字节相同。
页面与 export.py 只读 beat.json / beat.data.js，不读本文件。

三个产物的关系：
- beat.json        节拍参数表：BPM、时长、帧率、4 个声部的 16 分音符网格、12 个频段的包络参数。
- beat.data.js     同一份数据的脚本镜像。file:// 下浏览器禁止 fetch 本地 JSON，
                   页面改用 <script> 标签加载它；http(s) 下页面直接读 beat.json。
- 参考图-音乐可视化分镜.svg   自绘分镜参考图：4 个关键帧、节拍网格、频段表与包络公式。
"""
from __future__ import annotations

import argparse
import json
import math
import random
from pathlib import Path

SEED = 12446

TITLE = "节拍频谱"
SCENE = "音乐可视化"
TASK_TYPE = "Visual Coding 代码生成视频"
DIFFICULTY = "中等"

BPM = 120
DURATION_SEC = 8.0
FPS = 30
BEATS_PER_BAR = 4
STEPS_PER_BEAT = 4
FLASH_DECAY_SEC = 0.11
VELOCITY_MAP = {"X": 1.0, "x": 0.72, "o": 0.42}

# 12 个对数频段的边界（Hz），40 Hz–10 kHz
BAND_EDGES = [40, 63, 100, 160, 250, 400, 630, 1000, 1600, 2500, 4000, 6300, 10000]
BAND_LABELS = ["50", "80", "125", "200", "315", "500", "800", "1.25k", "2k", "3.2k", "5k", "8k"]
FLOOR = 0.04

# 四个声部：pattern 为 4 小节 × 16 步（16 分音符），X 重音 / x 普通 / o 弱 / - 休止
VOICES = [
    {
        "id": "kick", "name": "底鼓", "wave": "sweep",
        "gain": 0.95, "freqStart": 150.0, "freqEnd": 46.0, "pitchDecaySec": 0.030,
        "decaySec": 0.20, "noiseMix": 0.10, "harmonics": 1,
        "pattern": ["X---x---x---x---", "X---x---x---x---", "X---x---x---x---", "X---x---x---x---"],
    },
    {
        "id": "snare", "name": "军鼓", "wave": "tone-noise",
        "gain": 0.62, "freqStart": 185.0, "freqEnd": 185.0, "pitchDecaySec": 0.0,
        "decaySec": 0.12, "noiseMix": 0.70, "harmonics": 1,
        "pattern": ["----x-------x---", "----x-------x---", "----x-------x---", "----x-------x-o-"],
    },
    {
        "id": "hat", "name": "踩镲", "wave": "noise",
        "gain": 0.30, "freqStart": 0.0, "freqEnd": 0.0, "pitchDecaySec": 0.0,
        "decaySec": 0.035, "noiseMix": 1.0, "harmonics": 1,
        "pattern": ["X-x-X-x-X-x-X-x-", "X-x-X-x-X-x-X-x-", "X-x-X-x-X-x-X-x-", "X-x-X-x-X-x-X-x-"],
    },
    {
        "id": "bass", "name": "贝斯", "wave": "harmonics",
        "gain": 0.50, "freqStart": 55.0, "freqEnd": 55.0, "pitchDecaySec": 0.0,
        "decaySec": 0.22, "noiseMix": 0.0, "harmonics": 4,
        "pattern": ["--x---x---x---x-", "--x---x---x---x-", "--x---x---x---x-", "--x---x---x---x-"],
    },
]

# 12 个频段的包络参数：peak 峰值、attackSec 上升、decaySec 回落、mix 声部权重、floor 包络下限
BANDS = [
    ("b01", 0.92, 0.050, 0.24, {"kick": 1.00}),
    ("b02", 0.96, 0.050, 0.22, {"kick": 0.90, "bass": 0.30}),
    ("b03", 0.88, 0.045, 0.21, {"kick": 0.65, "bass": 0.55}),
    ("b04", 0.80, 0.045, 0.20, {"bass": 0.30, "kick": 0.30}),
    ("b05", 0.72, 0.040, 0.19, {"bass": 0.20, "snare": 0.35}),
    ("b06", 0.78, 0.040, 0.18, {"snare": 0.85, "bass": 0.20}),
    ("b07", 0.70, 0.035, 0.16, {"snare": 0.70}),
    ("b08", 0.62, 0.035, 0.15, {"snare": 0.50, "hat": 0.30}),
    ("b09", 0.58, 0.030, 0.13, {"hat": 0.60, "snare": 0.25}),
    ("b10", 0.66, 0.030, 0.12, {"hat": 0.80}),
    ("b11", 0.74, 0.025, 0.11, {"hat": 0.95}),
    ("b12", 0.60, 0.025, 0.10, {"hat": 0.75}),
]

PALETTE = {
    "low": "#FF7A59",
    "mid": "#B57BFF",
    "high": "#3DD6C6",
    "bgTop": "#16202A",
    "bgBottom": "#0E151C",
    "ink": "#EEF3F7",
    "ink2": "#9FB0BD",
    "ink3": "#6F8090",
}
VOICE_COLORS = {"kick": "low", "bass": "mid", "snare": "mid", "hat": "high"}


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def round_half_up(value: float) -> int:
    return int(math.floor(value + 0.5))


def lerp_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(round_half_up(a[i] + (b[i] - a[i]) * t) for i in range(3))


def band_rgb(index: int, total: int) -> tuple[int, int, int]:
    t = index / (total - 1) if total > 1 else 0.0
    low, mid, high = (hex_to_rgb(PALETTE[key]) for key in ("low", "mid", "high"))
    if t <= 0.5:
        return lerp_rgb(low, mid, t / 0.5)
    return lerp_rgb(mid, high, (t - 0.5) / 0.5)


def rgb_hex(rgb: tuple[int, int, int]) -> str:
    return "#%02X%02X%02X" % rgb


def build_beat() -> tuple[dict, dict]:
    bands = []
    for index, (band_id, peak, attack, decay, mix) in enumerate(BANDS):
        bands.append({
            "id": band_id,
            "label": BAND_LABELS[index],
            "hzLow": BAND_EDGES[index],
            "hzHigh": BAND_EDGES[index + 1],
            "peak": peak,
            "floor": FLOOR,
            "attackSec": attack,
            "decaySec": decay,
            "mix": dict(mix),
        })
    beat = {
        "schema": "beat-spectrum/1",
        "title": TITLE,
        "scene": SCENE,
        "taskType": TASK_TYPE,
        "difficulty": DIFFICULTY,
        "bpm": BPM,
        "durationSec": DURATION_SEC,
        "fps": FPS,
        "beatsPerBar": BEATS_PER_BAR,
        "stepsPerBeat": STEPS_PER_BEAT,
        "flashDecaySec": FLASH_DECAY_SEC,
        "noiseSeed": SEED,
        "velocityMap": dict(VELOCITY_MAP),
        "voices": [dict(voice) for voice in VOICES],
        "bands": bands,
    }
    hits = parse_hits(beat)
    return beat, hits


def parse_hits(beat: dict) -> dict:
    """把 pattern 展开成 {声部 id: [(命中时刻秒, 速度)]}，与 src/beat.js 的规则一致。"""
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


def flash_at(beat: dict, t: float) -> float:
    beat_sec = 60.0 / beat["bpm"]
    best = 0.0
    k = 0
    while k * beat_sec < beat["durationSec"] - 1e-9:
        dt = t - k * beat_sec
        if dt >= -1e-9:
            value = math.exp(-max(0.0, dt) / beat["flashDecaySec"])
            if value > best:
                best = value
        k += 1
    return best


def esc(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def build_svg(beat: dict, hits: dict) -> str:
    width, height = 1600, 960
    rng = random.Random(SEED)
    out: list[str] = []
    add = out.append
    add('<?xml version="1.0" encoding="UTF-8"?>')
    add(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'font-family="system-ui, \'Segoe UI\', \'Microsoft YaHei\', \'PingFang SC\', sans-serif">')
    add("<defs>")
    add(f'<linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0" stop-color="{PALETTE["bgTop"]}"/>'
        f'<stop offset="1" stop-color="{PALETTE["bgBottom"]}"/></linearGradient>')
    add("</defs>")
    add(f'<rect x="0" y="0" width="{width}" height="{height}" fill="url(#bg)"/>')

    # 固定种子生成的背景点阵（纯装饰）
    for _ in range(90):
        cx = rng.randrange(20, width - 20)
        cy = rng.randrange(20, height - 20)
        r = rng.choice([1, 1, 2, 2, 3])
        alpha = rng.choice(["0.04", "0.06", "0.08", "0.10"])
        add(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#FFFFFF" fill-opacity="{alpha}"/>')

    total_frames = round(beat["durationSec"] * beat["fps"])
    band_total = len(beat["bands"])
    add(f'<text x="48" y="70" font-size="30" font-weight="700" fill="{PALETTE["ink"]}">'
        f'{esc(TITLE)} · {esc(SCENE)}分镜（自绘参考图）</text>')
    add(f'<text x="48" y="102" font-size="16" fill="{PALETTE["ink2"]}">'
        f'{beat["bpm"]} BPM · {beat["beatsPerBar"]}/4 · {beat["durationSec"]:.1f} s · {beat["fps"]} fps · '
        f'{total_frames} 帧 · {band_total} 频段 {beat["bands"][0]["hzLow"]} Hz–{beat["bands"][-1]["hzHigh"]} Hz · 包络驱动</text>')

    # ---- 4 个关键帧分镜 ----
    panels = [
        (0, "帧 0 · 0.00 s · 第 1 拍", "节拍点：整屏闪烁，12 根柱到峰值"),
        (7, "帧 7 · 0.23 s · 拍间", "非节拍点：闪烁退去，柱子回落"),
        (15, "帧 15 · 0.50 s · 第 2 拍", "第 2 拍：军鼓频段抬起，低频重新到峰"),
        (120, "帧 120 · 4.00 s · 第 9 拍", "第 3 小节起点：四小节循环，柱高分布随声部变化"),
    ]
    panel_w, panel_h = 352, 198
    plot_top, baseline, plot_h = 50, 150, 100
    bar_w, bar_gap = 18, 6
    bar_total_w = band_total * bar_w + (band_total - 1) * bar_gap
    for index, (frame, caption_a, caption_b) in enumerate(panels):
        px = 48 + index * 376
        py = 132
        t = frame / beat["fps"]
        flash = flash_at(beat, t)
        add(f'<rect x="{px}" y="{py}" width="{panel_w}" height="{panel_h}" rx="8" fill="#111A22" '
            f'stroke="#FFFFFF" stroke-opacity="0.14"/>')
        left = px + (panel_w - bar_total_w) // 2
        for band_index in range(band_total):
            env = envelope_at(beat, hits, band_index, t)
            bar_h = max(2, round_half_up(env * plot_h))
            x = left + band_index * (bar_w + bar_gap)
            y = py + baseline - bar_h
            color = rgb_hex(band_rgb(band_index, band_total))
            add(f'<rect x="{x}" y="{y}" width="{bar_w}" height="{bar_h}" fill="{color}"/>')
            add(f'<rect x="{x}" y="{y}" width="{bar_w}" height="2" fill="#FFFFFF" fill-opacity="0.35"/>')
        add(f'<rect x="{px + 8}" y="{py + baseline}" width="{panel_w - 16}" height="2" fill="#FFFFFF" fill-opacity="0.35"/>')
        add(f'<text x="{px + 14}" y="{py + 26}" font-size="14" font-weight="700" fill="{PALETTE["ink"]}">'
            f'BPM {beat["bpm"]}</text>')
        add(f'<text x="{px + panel_w - 14}" y="{py + 26}" font-size="13" text-anchor="end" fill="{PALETTE["ink2"]}">'
            f'帧 {frame} / {total_frames}</text>')
        if flash > 0.02:
            add(f'<rect x="{px}" y="{py}" width="{panel_w}" height="{panel_h}" rx="8" fill="#FFFFFF" '
                f'fill-opacity="{0.09 * flash:.3f}"/>')
        add(f'<text x="{px}" y="{py + panel_h + 26}" font-size="15" font-weight="600" fill="{PALETTE["ink"]}">'
            f'{esc(caption_a)}</text>')
        add(f'<text x="{px}" y="{py + panel_h + 50}" font-size="14" fill="{PALETTE["ink2"]}">{esc(caption_b)}</text>')

    # ---- 节拍参数表 ----
    add(f'<text x="48" y="440" font-size="18" font-weight="700" fill="{PALETTE["ink"]}">'
        f'节拍参数表 · 4 小节 × 16 步（16 分音符网格）</text>')
    grid_x, grid_y = 150, 470
    step_w, row_h = 22, 28
    steps_per_bar = beat["stepsPerBeat"] * beat["beatsPerBar"]
    total_steps = steps_per_bar * len(beat["voices"][0]["pattern"])
    for step in range(total_steps):
        if step % beat["stepsPerBeat"] == 0:
            add(f'<rect x="{grid_x + step * step_w}" y="{grid_y}" width="{step_w}" height="{row_h * 4}" '
                f'fill="#FFFFFF" fill-opacity="0.05"/>')
    for row, voice in enumerate(beat["voices"]):
        y = grid_y + row * row_h
        add(f'<text x="48" y="{y + 19}" font-size="15" fill="{PALETTE["ink2"]}">{esc(voice["name"])}</text>')
        color = PALETTE[VOICE_COLORS[voice["id"]]]
        for step in range(total_steps):
            ch = voice["pattern"][step // steps_per_bar][step % steps_per_bar]
            vel = beat["velocityMap"].get(ch, 0.0)
            x = grid_x + step * step_w
            if vel:
                add(f'<rect x="{x + 1}" y="{y + 2}" width="{step_w - 2}" height="{row_h - 4}" rx="3" '
                    f'fill="{color}" fill-opacity="{0.30 + 0.65 * vel:.2f}"/>')
            else:
                add(f'<rect x="{x + 1}" y="{y + 2}" width="{step_w - 2}" height="{row_h - 4}" rx="3" '
                    f'fill="#FFFFFF" fill-opacity="0.05"/>')
    for step in range(0, total_steps + 1, steps_per_bar):
        x = grid_x + step * step_w
        add(f'<line x1="{x}" y1="{grid_y - 6}" x2="{x}" y2="{grid_y + row_h * 4 + 6}" stroke="#FFFFFF" '
            f'stroke-opacity="0.20" stroke-width="1"/>')
    for beat_index in range(total_steps // beat["stepsPerBeat"]):
        x = grid_x + beat_index * beat["stepsPerBeat"] * step_w + step_w / 2
        add(f'<text x="{x:.1f}" y="{grid_y - 12}" font-size="12" text-anchor="middle" fill="{PALETTE["ink3"]}">'
            f'{beat_index + 1}</text>')
    beat_sec = 60.0 / beat["bpm"]
    for bar_index in range(len(beat["voices"][0]["pattern"]) + 1):
        x = grid_x + bar_index * steps_per_bar * step_w
        label = f"{bar_index * steps_per_bar * beat_sec / beat['stepsPerBeat']:.1f} s"
        anchor = "start" if bar_index < len(beat["voices"][0]["pattern"]) else "end"
        add(f'<text x="{x}" y="{grid_y + row_h * 4 + 26}" font-size="13" text-anchor="{anchor}" '
            f'fill="{PALETTE["ink3"]}">{label}</text>')
    add(f'<text x="48" y="{grid_y + row_h * 4 + 56}" font-size="13" fill="{PALETTE["ink3"]}">'
        f'X 重音 {beat["velocityMap"]["X"]:.2f} · x 普通 {beat["velocityMap"]["x"]:.2f} · '
        f'o 弱 {beat["velocityMap"]["o"]:.2f} · - 休止；浅色列为节拍点（每 4 步）</text>')

    # ---- 频段表 ----
    add(f'<text x="48" y="662" font-size="18" font-weight="700" fill="{PALETTE["ink"]}">'
        f'12 个频段（对数划分）</text>')
    for band_index, band in enumerate(beat["bands"]):
        column = band_index // 6
        row = band_index % 6
        x = 48 + column * 440
        y = 694 + row * 26
        color = rgb_hex(band_rgb(band_index, band_total))
        mix_text = " ".join(f'{name}×{weight:.2f}' for name, weight in band["mix"].items())
        add(f'<rect x="{x}" y="{y - 11}" width="12" height="12" fill="{color}"/>')
        add(f'<text x="{x + 20}" y="{y}" font-size="13" fill="{PALETTE["ink2"]}">'
            f'{band["id"]} {band["hzLow"]}–{band["hzHigh"]} Hz  峰 {band["peak"]:.2f}  '
            f'起 {band["attackSec"]:.3f}  落 {band["decaySec"]:.2f}  {esc(mix_text)}</text>')

    # ---- 包络与画面规则 ----
    add(f'<text x="920" y="662" font-size="18" font-weight="700" fill="{PALETTE["ink"]}">包络与画面规则</text>')
    rules = [
        "包络ᵢ(t) = floor + (peak − floor) × min(1, Σ 声部权重 × 命中速度 × 形状(t − t命中 + attack))",
        "形状(dt) = dt / attack（上升段）；exp(−(dt − attack) / decay)（回落段）",
        "柱高 = 包络 × 绘图区高度（450 px），包络峰值落在命中时刻那一帧",
        f'节拍点 = 每拍（每 {beat["stepsPerBeat"]} 步）；闪烁 = exp(−(t − t节拍) / {beat["flashDecaySec"]})',
        f'配色：低频 {PALETTE["low"]} → 中频 {PALETTE["mid"]} → 高频 {PALETTE["high"]}',
        f'成片：{beat["durationSec"]:.1f} s · 1280×720 · {beat["fps"]} fps · {total_frames} 帧 · 带音轨（脚本合成）',
    ]
    for index, line in enumerate(rules):
        add(f'<text x="920" y="{694 + index * 26}" font-size="14" fill="{PALETTE["ink2"]}">{esc(line)}</text>')

    add(f'<text x="48" y="{height - 24}" font-size="12" fill="{PALETTE["ink3"]}">'
        f'自绘参考图 · 由 tools/gen_inputs.py 生成（随机种子 {SEED}）· 数值与 beat.json 一致</text>')
    add("</svg>")
    return "\n".join(out) + "\n"


def build_mirror(beat: dict) -> str:
    text = json.dumps(beat, ensure_ascii=False, indent=2)
    header = "/* 由 tools/gen_inputs.py 生成：beat.json 的 file:// 传输镜像（同一份数据），请勿手改。 */\n"
    return header + "window.__BEAT_DATA__ = " + text + ";\n"


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 02-inputs 下的输入素材")
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent.parent / "02-inputs")
    parser.add_argument("--mirror-only", action="store_true",
                        help="只把 out-dir 里已有的 beat.json 同步成 beat.data.js（手改 beat.json 之后用）")
    args = parser.parse_args()

    out_dir = args.out_dir
    if args.mirror_only:
        beat = json.loads((out_dir / "beat.json").read_text(encoding="utf-8"))
        write_text(out_dir / "beat.data.js", build_mirror(beat))
        print(f"已同步 {out_dir / 'beat.data.js'}")
        return 0

    beat, hits = build_beat()
    write_text(out_dir / "beat.json", json.dumps(beat, ensure_ascii=False, indent=2) + "\n")
    write_text(out_dir / "beat.data.js", build_mirror(beat))
    write_text(out_dir / "参考图-音乐可视化分镜.svg", build_svg(beat, hits))
    print(f"已写入 {out_dir}：beat.json、beat.data.js、参考图-音乐可视化分镜.svg")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
