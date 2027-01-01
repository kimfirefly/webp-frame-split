# webp-frame-split

基于 Python + Pillow 把**动态 WebP、GIF、APNG** 拆成逐帧图片，附带**零第三方依赖**的 Node.js 包装器（支持 CLI 透传与 MCP stdio 工具调用）。

English documentation: [README.md](README.md)。

## 功能特性

- `probe` 只读不落盘：报告帧数、画布尺寸、色彩模式、原始循环次数、总时长与逐帧时长（毫秒）。
- `split` 支持导出全部帧或按区间导出（`--start` 起始帧 + `--max` 最多帧数），输出格式支持 PNG、JPG/JPEG、WebP。
- PNG/WebP 输出保留透明通道（RGBA）；JPG 输出把透明区域合成到白色背景上，避免透明像素直接转黑或报错。
- 静态图与单帧动画可直接导出 1 帧（不再像旧脚本那样直接拒绝静态图）。
- 默认写出 `manifest.json`（可用 `--no-manifest` 关闭），记录每个导出文件的源帧索引、文件名、尺寸、模式与帧时长（毫秒）。
- 输出目录与文件名冲突保护：默认遇到同名目标文件直接报错且不写任何半成品；加 `--overwrite` 也只覆盖本次生成的目标文件与清单，**绝不删除目录里的无关文件**。
- 支持中文与带空格的文件名、目录名和文件名前缀。
- Node 包装器支持 `--python` 参数或环境变量指定解释器，并提供 `--mcp` stdio 模式兼容原 `probe_frames` / `split_frames` 工具调用。

## 来源说明与第三方许可

本项目由作者本人的拆帧辅助脚本清洗、修复与通用化而来，**未搬运第三方源代码**。Node 包装器去掉了硬编码解释器绝对路径与本机路径转换表，改为标准进程调用。

图像解码/编码依赖 **Pillow**（MIT-CMU 许可证；Pillow 由 Alex Clark 及贡献者维护，源自 Fredrik Lundh 的 PIL）。Pillow 的版权与许可证致谢已写入 [NOTICE](NOTICE)。若再分发 Pillow 或其链接的 libwebp/libjpeg 等动态库，请同时遵守对应库的许可条款。

## 环境依赖与安装

- Python 3.10+（本地实测 3.12）
- 带 WebP 支持的 Pillow（`pip install pillow`）
- 可选：Node.js 18+（Node 包装器本身零 npm 依赖，测试用内置 `node:test`）

安装 Pillow 并确认 WebP 支持：

```bash
python -m pip install pillow
python -c "from PIL import features; print(features.check('webp'))"
```

项目无需打包安装，直接运行 `webp_frame_split.py`，或在 Python 脚本中把其所在目录加入 `sys.path` 后 import。

## Python CLI 用法

查看信息（不写任何文件）：

```bash
python webp_frame_split.py probe ./input.webp
```

拆帧输出 PNG 到 `./out`：

```bash
python webp_frame_split.py split ./input.webp ./out --format png
```

从第 5 帧（0 起始）开始最多导 10 帧，存 JPG（质量 85）并允许覆盖同名目标文件：

```bash
python webp_frame_split.py split ./input.webp ./out --start 5 --max 10 --format jpg --quality 85 --overwrite
```

省略 `out_dir` 时，默认输出到源文件旁边的 `<文件名去扩展名>_frames` 目录（例如 `./input.webp` -> `./input_frames`）。`jpg` 与 `jpeg` 参数等价，扩展名统一为 `.jpg`。

`split` 参数说明：

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `out_dir`（位置参数，可省略） | 源文件旁的 `<stem>_frames` | 输出目录，不存在则创建 |
| `--format` | `png` | `png` / `jpg` / `jpeg` / `webp` |
| `--quality` | `90` | 1–100 整数，作用于 JPG/WebP |
| `--start` | `0` | 起始源帧索引（0 起始） |
| `--max` | `0` | 从 `--start` 起最多导出多少帧；`0` 表示不限 |
| `--prefix` | `frame` | 输出文件名前缀（不允许路径分隔符） |
| `--overwrite` | 关闭 | 允许覆盖同名目标帧文件与 `manifest.json` |
| `--no-manifest` | 关闭 | 不写 `manifest.json` |

输出文件名使用**源帧真实索引**（如 `--start 1` 得到 `frame_001.png`），编号宽度至少 3 位（大动画自动加宽），保证按文件名排序与帧顺序一致。

成功时 stdout 只输出一行 JSON（错误写 stderr，退出码 1；argparse 参数格式错误退出码 2）。`split` 返回 JSON 关键字段：

- `files`：导出文件名列表（相对 `out_dir`）。
- `durations` / `total_duration` / `duration`：本次导出帧的逐帧时长（毫秒）、总时长、四舍五入平均时长。
- `source_frames`：源容器总帧数；`truncated` 表示是否因 `--start`/`--max` 未导到最后一帧。
- `loop`：容器报告的原始循环计数。**动态 WebP/GIF 的 `0` 表示无限循环（不是 False）**；正整数表示额外循环次数；`null` 表示容器未提供该字段。

## 作为 Python 库调用

```python
from webp_frame_split import probe_image, split_image, WebpFrameSplitError

info = probe_image("./input.webp")
print(info["frames"], info["durations"], info["loop"])

try:
    result = split_image(
        "./input.webp",
        "./out",
        fmt="png",
        start=0,
        max_frames=20,
        overwrite=False,
        write_manifest=True,
    )
    print(result["files"])
except WebpFrameSplitError as exc:
    print("拆帧失败:", exc)
```

## Node 包装器（`webp-frame-split.mjs`）

`webp-frame-split.mjs` 默认调用同目录下的 `webp_frame_split.py`，不包含任何写死的解释器绝对路径。解释器查找顺序：

1. 命令行 `--python <exe>`（或 `--python=<exe>`）
2. 环境变量 `WEBP_FRAME_SPLIT_PYTHON`
3. 环境变量 `PYTHON`
4. Windows 默认 `python`，其他平台默认 `python3`

包装器直接 `spawn` 解释器命令并处理 `error` 事件，因此放在 `PATH` 里的解释器也能正常使用（旧脚本用文件存在性检查判断 PATH 命令会误判找不到）。

CLI 透传示例（stdout 的 JSON、stderr 与退出码直接来自 Python）：

```bash
node webp-frame-split.mjs --python python probe ./input.webp
node webp-frame-split.mjs split ./input.webp ./out --format png --overwrite
WEBP_FRAME_SPLIT_PYTHON=python3 node webp-frame-split.mjs probe ./input.webp
```

### MCP stdio 模式

加 `--mcp` 启动按行分隔的 JSON-RPC 2.0 stdio 服务（默认协议版本 `2024-11-05`，并回显客户端请求的版本号）：

```bash
node webp-frame-split.mjs --mcp
node webp-frame-split.mjs --python /path/to/python --mcp
```

提供两个工具：

- `probe_frames`：参数 `{ "path": "./input.webp" }`，返回内容为 probe JSON 字符串的 text content。
- `split_frames`：参数 `{ "path": "./input.webp", "out_dir": "./out", "format": "png", "quality": 90, "start": 0, "max_frames": 0, "prefix": "frame", "overwrite": false, "no_manifest": false }`，返回 split JSON 字符串；失败时返回 `isError: true` 与错误文本，不会把服务端搞崩。

相比旧 MCP 脚本，工具名与主要参数保持兼容，但有两处有意修正的行为：

1. `overwrite: true` 只覆盖本次生成的目标文件与 `manifest.json`，**不再递归删除整个输出目录**。
2. 不传 `out_dir` 时，默认目录名会正确剥掉 `.gif`、`.png` 等任意真实扩展名（旧脚本只剥小写 `.webp`）。

## 测试命令

所有测试完全离线运行；测试图片均在系统临时目录里由 Pillow 现场合成，测试结束自动清理。

Python 单元测试：

```bash
python -B -m unittest discover -s tests -v
```

若希望连环境变量层面也禁止写字节码，可加 `PYTHONDONTWRITEBYTECODE=1`（POSIX shell 下：`PYTHONDONTWRITEBYTECODE=1 python -B -m unittest discover -s tests -v`）。

Node 包装器测试（零 npm 依赖，需要本机 Python + Pillow）：

```bash
node --test test/*.test.mjs
```

## CI 模板

GitHub Actions 工作流模板放在 `ci/test.yml`（按发布规范故意不放在 `.github/` 目录里），包含 `permissions: contents: read`、Python 3.10–3.12 matrix 的 unittest job，以及 Node 包装器测试 job。启用 CI 时，把它复制为仓库里的 `.github/workflows/test.yml` 即可。

## 测试口径与已知边界

- **测试图全部为本地现场合成图。** 覆盖多帧不同透明度/时长/画面区域尺寸的 WebP、不同源尺寸帧的 GIF、含与不含 `default_image` 封面的 APNG、静态 PNG/WebP、单帧动画、650 帧大帧数 GIF、损坏/截断字节文件，以及中文与空格路径。仓库不附带任何外部图片、参考语料或模型文件，测试也不读取外部文件。
- **格式支持绑定 Pillow 及其编译特性。** WebP 与 APNG 的解码/编码能力取决于安装的 Pillow 版本和 libwebp 编译支持情况（测试会断言环境具备 WebP 支持）。工具使用 Pillow 通用 `Image.open`，其他 Pillow 可打开的格式理论上也能读，但测试只保证 WebP、GIF、APNG/PNG 等已覆盖场景。
- **有损编码不做像素级全等断言。** 有损 WebP / JPG 的输出像素随 libwebp/libjpeg 版本与质量参数变化；测试验证可解码性、色彩模式、透明通道保留与时长元数据，透明断言使用无损或 PNG 输出。
- **帧时长量化与相邻帧合并。** GIF 帧延迟以 10ms 为单位存储，Pillow 的 GIF 编码器还会合并相邻视觉完全相同的帧并累加时长。WebP 帧时长由解码器时间戳差值算出且必须在像素 `load()` 后才写入 `im.info`，因此 `probe` 与 `split` 会加载各帧像素——帧数特别大时探测耗时与帧数成正比（但结果不再像旧脚本那样在 601 帧处截断）。
- **静态图片本身不存动画时间轴。** 拆出的单张 PNG/JPG/WebP 是独立静帧，帧时长保存在同目录 `manifest.json` 和命令的 JSON 输出里，不写进每张图片文件内。
- **画布尺寸与 APNG 封面帧。** 动态 WebP 容器画布尺寸固定（同一画布内不同大小、不同偏移的画面内容可正常拆；编码容器本身要求统一画布）。APNG 以 `default_image=True` 保存时，容器第 0 帧是静态封面帧：probe 会给出 `default_image: true`，其时长按 `0` 计入汇总，并按容器原始索引导出为 `frame_000.png`（只想拿动画帧可传 `--start 1`）。
- **保留 Pillow 默认大图保护。** 不关闭 Pillow 默认的 `MAX_IMAGE_PIXELS` 解压炸弹保护；超大图片超限时会以清晰错误退出。
- **MCP 消息分帧。** `--mcp` 使用按换行符分隔的 JSON-RPC 2.0 消息（与 MCP stdio 传输一致）。
