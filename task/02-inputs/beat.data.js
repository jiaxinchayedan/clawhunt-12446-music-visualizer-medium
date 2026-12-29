/* 由 tools/gen_inputs.py 生成：beat.json 的 file:// 传输镜像（同一份数据），请勿手改。 */
window.__BEAT_DATA__ = {
  "schema": "beat-spectrum/1",
  "title": "节拍频谱",
  "scene": "音乐可视化",
  "taskType": "Visual Coding 代码生成视频",
  "difficulty": "中等",
  "bpm": 120,
  "durationSec": 8.0,
  "fps": 30,
  "beatsPerBar": 4,
  "stepsPerBeat": 4,
  "flashDecaySec": 0.11,
  "noiseSeed": 12446,
  "velocityMap": {
    "X": 1.0,
    "x": 0.72,
    "o": 0.42
  },
  "voices": [
    {
      "id": "kick",
      "name": "底鼓",
      "wave": "sweep",
      "gain": 0.95,
      "freqStart": 150.0,
      "freqEnd": 46.0,
      "pitchDecaySec": 0.03,
      "decaySec": 0.2,
      "noiseMix": 0.1,
      "harmonics": 1,
      "pattern": [
        "X---x---x---x---",
        "X---x---x---x---",
        "X---x---x---x---",
        "X---x---x---x---"
      ]
    },
    {
      "id": "snare",
      "name": "军鼓",
      "wave": "tone-noise",
      "gain": 0.62,
      "freqStart": 185.0,
      "freqEnd": 185.0,
      "pitchDecaySec": 0.0,
      "decaySec": 0.12,
      "noiseMix": 0.7,
      "harmonics": 1,
      "pattern": [
        "----x-------x---",
        "----x-------x---",
        "----x-------x---",
        "----x-------x-o-"
      ]
    },
    {
      "id": "hat",
      "name": "踩镲",
      "wave": "noise",
      "gain": 0.3,
      "freqStart": 0.0,
      "freqEnd": 0.0,
      "pitchDecaySec": 0.0,
      "decaySec": 0.035,
      "noiseMix": 1.0,
      "harmonics": 1,
      "pattern": [
        "X-x-X-x-X-x-X-x-",
        "X-x-X-x-X-x-X-x-",
        "X-x-X-x-X-x-X-x-",
        "X-x-X-x-X-x-X-x-"
      ]
    },
    {
      "id": "bass",
      "name": "贝斯",
      "wave": "harmonics",
      "gain": 0.5,
      "freqStart": 55.0,
      "freqEnd": 55.0,
      "pitchDecaySec": 0.0,
      "decaySec": 0.22,
      "noiseMix": 0.0,
      "harmonics": 4,
      "pattern": [
        "--x---x---x---x-",
        "--x---x---x---x-",
        "--x---x---x---x-",
        "--x---x---x---x-"
      ]
    }
  ],
  "bands": [
    {
      "id": "b01",
      "label": "50",
      "hzLow": 40,
      "hzHigh": 63,
      "peak": 0.92,
      "floor": 0.04,
      "attackSec": 0.05,
      "decaySec": 0.24,
      "mix": {
        "kick": 1.0
      }
    },
    {
      "id": "b02",
      "label": "80",
      "hzLow": 63,
      "hzHigh": 100,
      "peak": 0.96,
      "floor": 0.04,
      "attackSec": 0.05,
      "decaySec": 0.22,
      "mix": {
        "kick": 0.9,
        "bass": 0.3
      }
    },
    {
      "id": "b03",
      "label": "125",
      "hzLow": 100,
      "hzHigh": 160,
      "peak": 0.88,
      "floor": 0.04,
      "attackSec": 0.045,
      "decaySec": 0.21,
      "mix": {
        "kick": 0.65,
        "bass": 0.55
      }
    },
    {
      "id": "b04",
      "label": "200",
      "hzLow": 160,
      "hzHigh": 250,
      "peak": 0.8,
      "floor": 0.04,
      "attackSec": 0.045,
      "decaySec": 0.2,
      "mix": {
        "bass": 0.3,
        "kick": 0.3
      }
    },
    {
      "id": "b05",
      "label": "315",
      "hzLow": 250,
      "hzHigh": 400,
      "peak": 0.72,
      "floor": 0.04,
      "attackSec": 0.04,
      "decaySec": 0.19,
      "mix": {
        "bass": 0.2,
        "snare": 0.35
      }
    },
    {
      "id": "b06",
      "label": "500",
      "hzLow": 400,
      "hzHigh": 630,
      "peak": 0.78,
      "floor": 0.04,
      "attackSec": 0.04,
      "decaySec": 0.18,
      "mix": {
        "snare": 0.85,
        "bass": 0.2
      }
    },
    {
      "id": "b07",
      "label": "800",
      "hzLow": 630,
      "hzHigh": 1000,
      "peak": 0.7,
      "floor": 0.04,
      "attackSec": 0.035,
      "decaySec": 0.16,
      "mix": {
        "snare": 0.7
      }
    },
    {
      "id": "b08",
      "label": "1.25k",
      "hzLow": 1000,
      "hzHigh": 1600,
      "peak": 0.62,
      "floor": 0.04,
      "attackSec": 0.035,
      "decaySec": 0.15,
      "mix": {
        "snare": 0.5,
        "hat": 0.3
      }
    },
    {
      "id": "b09",
      "label": "2k",
      "hzLow": 1600,
      "hzHigh": 2500,
      "peak": 0.58,
      "floor": 0.04,
      "attackSec": 0.03,
      "decaySec": 0.13,
      "mix": {
        "hat": 0.6,
        "snare": 0.25
      }
    },
    {
      "id": "b10",
      "label": "3.2k",
      "hzLow": 2500,
      "hzHigh": 4000,
      "peak": 0.66,
      "floor": 0.04,
      "attackSec": 0.03,
      "decaySec": 0.12,
      "mix": {
        "hat": 0.8
      }
    },
    {
      "id": "b11",
      "label": "5k",
      "hzLow": 4000,
      "hzHigh": 6300,
      "peak": 0.74,
      "floor": 0.04,
      "attackSec": 0.025,
      "decaySec": 0.11,
      "mix": {
        "hat": 0.95
      }
    },
    {
      "id": "b12",
      "label": "8k",
      "hzLow": 6300,
      "hzHigh": 10000,
      "peak": 0.6,
      "floor": 0.04,
      "attackSec": 0.025,
      "decaySec": 0.1,
      "mix": {
        "hat": 0.75
      }
    }
  ]
};
