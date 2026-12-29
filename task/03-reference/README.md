# 节拍频谱 · 参考成品

8 秒音乐可视化视频的参考成品：Canvas 2D 逐帧动画页面（可播放、可拖时间轴），以及从页面逐帧导出带音轨 MP4 的脚本。

## 打开

- 双击 `03-reference/index.html`。零构建、不联网，字体走系统字体栈。
- 或在 `task/` 目录下起本地服务：`python -m http.server 8000`，再访问 `http://127.0.0.1:8000/03-reference/index.html`。

两种方式下页面都从 `02-inputs/beat.json` 读 BPM、时长与 12 个频段的包络参数。`file://` 下浏览器禁止读取本地 JSON，
页面改用同一份数据的脚本镜像 `02-inputs/beat.data.js`。

## 页面接口

- `window.renderFrame(n)`：按帧号（0–239）确定地重画整帧，返回实际帧号；同一帧号两次出图像素一致。
- `window.beatSnapshot()`：只读快照，返回当前帧号、BPM 文本、每根柱的位置与高度、包络值与闪烁强度。
- 播放 / 暂停按钮与时间轴：播放按真实流逝的时间推进帧号；拖动时间轴或按 Home / End 定位到任意帧。

## 导出

在 `task/` 目录下：

    python 03-reference/export.py                      # 写入 03-reference/out/beat_visualizer_8s.mp4
    python 03-reference/export.py --out D:/tmp/x.mp4   # 写入指定路径，不覆盖仓库成片

`export.py` 用 Playwright 逐帧调用 `window.renderFrame(n)` 并截 1280×720 的画布，用 Python 标准库 `wave` 合成节拍音轨
（底鼓 / 军鼓 / 踩镲 / 贝斯，不含第三方音乐或采样），再交给 imageio-ffmpeg 编成 H.264 + AAC 的 MP4。
BPM 与时长全部取自 `02-inputs/beat.json`：把 BPM 改大再导出，音轨与画面时长不变，节拍点与柱高分布跟着变。

成片规格：8.0 秒、1280×720、30 fps、240 帧、带音轨。

## 判定

在 `repo/` 目录下跑 `python task/04-rubric/check.py`，或在 `task/` 目录下跑 `python 04-rubric/check.py`。
脚本逐条输出结构项与判据的 pass/fail 与实测值；全部通过时退出码为 0，有未通过项时为 1，缺少依赖时为 2 并写明原因。
输出为 UTF-8、LF 换行，只含仓库相对路径与实测值。

## 依赖

- Python 3
- Playwright（Apache-2.0）：`pip install playwright && playwright install chromium`
- imageio-ffmpeg（BSD-2-Clause）：`pip install imageio-ffmpeg`
- Pillow（MIT-CMU）：`pip install pillow`
- ffprobe（随 ffmpeg 安装，可选）：有它时判定脚本额外交叉核对成片参数；没有也能判定（只用内置 MP4 解析器与解码帧数），
  可用环境变量 `FFPROBE` 指向可执行文件

以上都是工具链依赖，不进仓库。

## 已知限制

- 页面本身不出声：音轨只存在于导出的成片里。
- 手改 `02-inputs/beat.json` 之后，导出直接跑 `export.py` 即可（它走本地服务，读 `beat.json`）；
  双击打开的页面读的是镜像，需要先跑 `python tools/gen_inputs.py --mirror-only` 把 `beat.json` 同步到 `beat.data.js`。
- 改 BPM 的实验请在副本里做（`check.py` 的 F4 就是这么做的）：就地改 `beat.json` 会让结构项 S10 / S11 报 FAIL，
  `--mirror-only` 可恢复 S10，S11 仍要求 `beat.json` 与生成脚本一致。
- 不做移动端适配。
