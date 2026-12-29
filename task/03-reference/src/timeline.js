/* 节拍频谱 · 时间轴与播放控制
 *
 * 负责播放 / 暂停按钮、时间轴滑块与帧号读数；画面重画交给页面提供的 render 函数。
 * 播放时用 requestAnimationFrame 按真实流逝的时间推进帧号，帧号只由时间算出，
 * 因此拖动时间轴或调用 window.renderFrame(n) 定位到第 n 帧后，画面与帧号始终一致。
 */
(function (global) {
  'use strict';

  function createTimeline(options) {
    var model = options.model;
    var render = options.render;
    var button = options.button;
    var slider = options.slider;
    var readout = options.readout;
    var totalFrames = model.totalFrames;
    var lastFrame = totalFrames - 1;
    var current = 0;
    var playing = false;
    var rafId = 0;
    var started = false;
    var startWall = 0;
    var startFrame = 0;

    slider.min = '0';
    slider.max = String(lastFrame);
    slider.step = '1';

    function formatReadout(frame) {
      var t = frame / model.fps;
      return '帧 ' + frame + ' / ' + totalFrames + ' · ' + t.toFixed(2) + ' s / ' + model.durationSec.toFixed(2) + ' s';
    }

    function show(frame) {
      current = frame;
      render(frame);
      slider.value = String(frame);
      readout.textContent = formatReadout(frame);
    }

    function setPlaying(next) {
      playing = next;
      button.textContent = playing ? '暂停' : '播放';
      button.setAttribute('aria-pressed', playing ? 'true' : 'false');
      if (playing) {
        started = false;
        startFrame = current;
        rafId = global.requestAnimationFrame(tick);
      } else if (rafId) {
        global.cancelAnimationFrame(rafId);
        rafId = 0;
      }
    }

    function tick(now) {
      if (!playing) { return; }
      if (!started) { started = true; startWall = now; }
      var elapsed = (now - startWall) / 1000;
      var frame = startFrame + Math.floor(elapsed * model.fps + 1e-6);
      if (frame >= lastFrame) {
        show(lastFrame);
        setPlaying(false);
        return;
      }
      if (frame !== current) { show(frame); }
      rafId = global.requestAnimationFrame(tick);
    }

    button.addEventListener('click', function () {
      if (!playing && current >= lastFrame) { show(0); }
      setPlaying(!playing);
    });

    slider.addEventListener('input', function () {
      var frame = Math.max(0, Math.min(lastFrame, Math.round(Number(slider.value))));
      if (playing) { setPlaying(false); }
      show(frame);
    });

    show(0);

    return {
      show: show,
      seek: function (frame) {
        if (playing) { setPlaying(false); }
        show(Math.max(0, Math.min(lastFrame, Math.round(Number(frame)))));
      },
      play: function () {
        if (playing) { return; }
        if (current >= lastFrame) { show(0); }
        setPlaying(true);
      },
      pause: function () {
        if (playing) { setPlaying(false); }
      },
      isPlaying: function () { return playing; },
      frameIndex: function () { return current; }
    };
  }

  global.BeatTimeline = { createTimeline: createTimeline };
})(window);
