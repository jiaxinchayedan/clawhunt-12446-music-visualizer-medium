/* 节拍频谱 · 数据与包络模型
 *
 * 读 02-inputs/beat.json（BPM、时长、12 个频段的包络参数），把每个声部的 16 分音符网格
 * 展开成命中时刻，再按包络公式算出任意时刻、任意频段的包络值与节拍闪烁强度。
 * 本文件不写死任何节拍数值：改 beat.json 的 BPM，节拍点与包络都会跟着变。
 *
 * 包络公式（与 tools/gen_inputs.py、04-rubric/check.py 各自独立实现的版本一致）：
 *   形状(dt)   = dt / attack（dt < attack）；exp(-(dt - attack) / decay)（dt >= attack）
 *   包络ᵢ(t)   = floor + (peak - floor) × min(1, Σ 声部权重 × 命中速度 × 形状(t - t命中 + attack))
 *   闪烁(t)    = exp(-(t - t节拍) / flashDecaySec)，取最近一次节拍
 */
(function (global) {
  'use strict';

  function loadJson(url) {
    return fetch(url, { cache: 'no-store' }).then(function (res) {
      if (!res.ok) { throw new Error('HTTP ' + res.status + ' · ' + url); }
      return res.json();
    });
  }

  function loadScript(url) {
    return new Promise(function (resolve, reject) {
      var tag = document.createElement('script');
      tag.src = url;
      tag.onload = function () { resolve(global.__BEAT_DATA__); };
      tag.onerror = function () { reject(new Error('无法加载 ' + url)); };
      document.head.appendChild(tag);
    });
  }

  /* http(s) 下直接读 beat.json；file:// 下浏览器禁止读取本地 JSON，改用脚本标签加载同一份数据的镜像。 */
  function loadBeatData(jsonUrl, mirrorUrl) {
    if (global.location && global.location.protocol !== 'file:') {
      return loadJson(jsonUrl).catch(function () { return loadScript(mirrorUrl); });
    }
    return loadScript(mirrorUrl);
  }

  function shape(dt, attack, decay) {
    if (dt <= 0) { return 0; }
    if (dt < attack) { return dt / attack; }
    return Math.exp(-(dt - attack) / decay);
  }

  function buildModel(data) {
    var bpm = Number(data.bpm);
    var fps = Number(data.fps);
    var durationSec = Number(data.durationSec);
    var beatsPerBar = Number(data.beatsPerBar);
    var stepsPerBeat = Number(data.stepsPerBeat);
    var stepsPerBar = stepsPerBeat * beatsPerBar;
    var flashDecaySec = Number(data.flashDecaySec);
    var velocityMap = data.velocityMap || {};
    var beatSec = 60 / bpm;
    var stepSec = beatSec / stepsPerBeat;
    var totalFrames = Math.round(durationSec * fps);

    var voices = (data.voices || []).map(function (voice) {
      var hits = [];
      (voice.pattern || []).forEach(function (barText, barIndex) {
        for (var step = 0; step < barText.length; step++) {
          var vel = velocityMap[barText.charAt(step)];
          if (!vel) { continue; }
          var t = (barIndex * stepsPerBar + step) * stepSec;
          if (t >= durationSec) { continue; }
          hits.push({ t: t, vel: Number(vel) });
        }
      });
      return { id: voice.id, name: voice.name, hits: hits };
    });

    var voiceById = {};
    voices.forEach(function (voice) { voiceById[voice.id] = voice; });

    var bands = (data.bands || []).map(function (band, index) {
      var sources = [];
      Object.keys(band.mix || {}).forEach(function (voiceId) {
        var voice = voiceById[voiceId];
        if (voice) { sources.push({ weight: Number(band.mix[voiceId]), hits: voice.hits }); }
      });
      return {
        index: index,
        id: band.id,
        label: band.label,
        hzLow: band.hzLow,
        hzHigh: band.hzHigh,
        peak: Number(band.peak),
        floor: Number(band.floor),
        attackSec: Number(band.attackSec),
        decaySec: Number(band.decaySec),
        sources: sources
      };
    });

    var beatTimes = [];
    for (var k = 0; k * beatSec < durationSec - 1e-9; k++) { beatTimes.push(k * beatSec); }
    var beatFrames = beatTimes.map(function (t) { return Math.round(t * fps); });

    function envelopeAt(bandIndex, t) {
      var band = bands[bandIndex];
      var acc = 0;
      for (var i = 0; i < band.sources.length; i++) {
        var source = band.sources[i];
        var best = 0;
        for (var h = 0; h < source.hits.length; h++) {
          var hit = source.hits[h];
          var value = source.weight * hit.vel * shape(t - hit.t + band.attackSec, band.attackSec, band.decaySec);
          if (value > best) { best = value; }
        }
        acc += best;
      }
      var level = acc > 1 ? 1 : acc;
      return band.floor + (band.peak - band.floor) * level;
    }

    function flashAt(t) {
      var best = 0;
      for (var i = 0; i < beatTimes.length; i++) {
        var dt = t - beatTimes[i];
        if (dt < -1e-9) { break; }
        var value = Math.exp(-Math.max(0, dt) / flashDecaySec);
        if (value > best) { best = value; }
      }
      return best;
    }

    function beatIndexAt(t) {
      var index = Math.floor(t / beatSec + 1e-9);
      return index < 0 ? 0 : index;
    }

    return {
      title: data.title,
      scene: data.scene,
      taskType: data.taskType,
      difficulty: data.difficulty,
      bpm: bpm,
      fps: fps,
      durationSec: durationSec,
      beatsPerBar: beatsPerBar,
      stepsPerBeat: stepsPerBeat,
      flashDecaySec: flashDecaySec,
      beatSec: beatSec,
      stepSec: stepSec,
      totalFrames: totalFrames,
      beatTimes: beatTimes,
      beatFrames: beatFrames,
      voices: voices,
      bands: bands,
      envelopeAt: envelopeAt,
      flashAt: flashAt,
      beatIndexAt: beatIndexAt,
      frameToTime: function (frame) { return frame / fps; }
    };
  }

  global.BeatModel = {
    loadBeatData: loadBeatData,
    buildModel: buildModel,
    shape: shape
  };
})(window);
