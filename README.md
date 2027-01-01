# webp-frame-split

Split animated **WebP**, **GIF**, and **APNG** files into per-frame images using Python and Pillow. A zero-dependency Node.js wrapper is included for CLI piping and MCP stdio tool calls.

Chinese documentation: [README.zh.md](README.zh.md).

## Features

- Probes frame count, canvas size, color mode, raw loop count, total duration, and per-frame durations in milliseconds without writing files.
- Exports all frames or a sub-range (`--start` plus `--max`) to PNG, JPEG, or WebP.
- Preserves alpha transparency in PNG and WebP outputs. For JPEG output, alpha is composited onto a white background.
- Exports static images (and single-frame animations) as one frame instead of rejecting them.
- Writes `manifest.json` (optional) recording each exported file name, source frame index, dimensions, color mode, and duration in milliseconds.
- Protects existing files: refuses to overwrite colliding output files unless `--overwrite` is given. Even with `--overwrite`, unrelated files in the output directory are never deleted.
- Handles non-ASCII and space-containing input paths, output directories, and file prefixes.
- Optional zero-dependency Node wrapper supporting both direct CLI forwarding and an MCP stdio JSON-RPC server (`probe_frames`, `split_frames`).

## Origin and third-party code

This tool was cleaned and generalized from a personal animation-splitting helper written by the author. No third-party source code was copied into this repository.

It relies on **Pillow** (MIT-CMU License, derived from PIL by Fredrik Lundh and Pillow contributors by Alex Clark) for image decoding and encoding. Pillow's copyright and license terms are acknowledged in [NOTICE](NOTICE). Output frames are produced by your own Pillow installation and its linked libwebp/libjpeg libraries; check their licenses when redistributing those libraries.

## Requirements and installation

- Python 3.10+ (tested locally on 3.12)
- Pillow with WebP support (`pip install pillow`)
- Optional: Node.js 18+ (zero npm packages required; Node's built-in test runner is used)

Install Pillow into your active Python environment:

```bash
python -m pip install pillow
```

Check that WebP is available:

```bash
python -c "from PIL import features; print(features.check('webp'))"
```

There is no `pip install .` package build step: run `webp_frame_split.py` directly or import it from your script's directory.

## CLI usage (Python)

Inspect a file without writing anything:

```bash
python webp_frame_split.py probe ./input.webp
```

Split all frames into `./out` as PNG:

```bash
python webp_frame_split.py split ./input.webp ./out --format png
```

Split only 10 frames starting at 0-based frame 5, overwrite colliding target files, and use JPEG quality 85:

```bash
python webp_frame_split.py split ./input.webp ./out --start 5 --max 10 --format jpg --quality 85 --overwrite
```

If `out_dir` is omitted, the default output directory is `<input_stem>_frames` next to the input file (for example `./input.webp` -> `./input_frames`). Both `jpg` and `jpeg` are accepted and produce `.jpg` files.

Options for `split`:

| Option | Default | Description |
| --- | --- | --- |
| `out_dir` (positional, optional) | `<stem>_frames` beside input | Output directory; created if missing |
| `--format` | `png` | One of `png`, `jpg`, `jpeg`, `webp` |
| `--quality` | `90` | Integer 1–100 for JPEG/WebP |
| `--start` | `0` | 0-based first frame index to export |
| `--max` | `0` | Maximum frames to export from `--start`; `0` means unlimited |
| `--prefix` | `frame` | Output file-name prefix (no path separators) |
| `--overwrite` | off | Replace colliding target files and `manifest.json` |
| `--no-manifest` | off | Do not write `manifest.json` |

Output file names use the **source frame index** (`frame_001.png` for `--start 1`), zero-padded to at least 3 digits (wider automatically for large animations) so lexicographic order matches frame order.

On success the CLI prints one JSON object to stdout (diagnostics go to stderr). Errors exit with code 1 and write `error: ...` to stderr; invalid CLI flag values exit with code 2 via argparse. Key JSON fields for `split`:

- `files`: list of exported file names relative to `out_dir`.
- `durations`, `total_duration`, `duration`: per-frame durations in ms for the exported frames, their sum, and their rounded average.
- `source_frames`: total frame count of the source container; `truncated` is true when `--start`/`--max` stopped before the last frame.
- `loop`: raw loop count from the container. For animated WebP/GIF, `0` means **loop forever** (it is not a boolean), positive integers mean additional loop counts per the container spec, and `null` means absent.

## Library usage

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
    print("split failed:", exc)
```

## Node wrapper (`webp-frame-split.mjs`)

`webp-frame-split.mjs` is a zero-dependency wrapper around `webp_frame_split.py` in the same directory. It never hardcodes an interpreter path.

Interpreter lookup order:

1. `--python <exe>` (or `--python=<exe>`) on the command line
2. Environment variable `WEBP_FRAME_SPLIT_PYTHON`
3. Environment variable `PYTHON`
4. `python` on Windows, `python3` on other platforms

Unlike a naive file-existence check, it spawns the interpreter command directly, so an interpreter on `PATH` works as expected. All paths are resolved natively by Python and the OS.

CLI forwarding (stdout JSON, stderr diagnostics, and exit codes come straight from Python):

```bash
node webp-frame-split.mjs --python python probe ./input.webp
node webp-frame-split.mjs split ./input.webp ./out --format png --overwrite
WEBP_FRAME_SPLIT_PYTHON=python3 node webp-frame-split.mjs probe ./input.webp
```

### MCP stdio mode

Pass `--mcp` to run a newline-delimited JSON-RPC 2.0 stdio server (protocol version `2024-11-05` by default, echoing the client's requested version):

```bash
node webp-frame-split.mjs --mcp
# with a specific interpreter:
node webp-frame-split.mjs --python /path/to/python --mcp
```

Exposed tools:

- `probe_frames`: `{ "path": "./input.webp" }` — returns a text content block containing the probe JSON.
- `split_frames`: `{ "path": "./input.webp", "out_dir": "./out", "format": "png", "quality": 90, "start": 0, "max_frames": 0, "prefix": "frame", "overwrite": false, "no_manifest": false }` — returns a text content block containing the split JSON. On failure it returns `isError: true` with the error message instead of crashing the server.

This mode replaces the older MCP wrapper's `probe_frames` and `split_frames` tools with compatible arguments. Note two intentional behavior changes from that wrapper: `overwrite: true` overwrites only generated target files (it never recursively deletes the output directory), and omitting `out_dir` now strips the real extension of `.gif` or `.png` inputs too.

## Running tests

All tests are offline. Test images are synthesized on the fly with Pillow inside system temporary directories and deleted afterwards.

Python unit tests:

```bash
python -B -m unittest discover -s tests -v
```

To also prevent any stray bytecode files regardless of environment, set `PYTHONDONTWRITEBYTECODE=1` (for example `PYTHONDONTWRITEBYTECODE=1 python -B -m unittest discover -s tests -v` in a POSIX shell).

Node wrapper tests (zero external npm dependencies; require Python + Pillow):

```bash
node --test test/*.test.mjs
```

## Continuous integration template

The workflow template lives at `ci/test.yml` (intentionally not inside `.github/`). It defines a `permissions: contents: read` workflow with a Python 3.10–3.12 unittest matrix job and a Node wrapper test job. To enable GitHub Actions CI, copy it to `.github/workflows/test.yml` in your repository (or commit `.github/workflows/` yourself after cloning this layout).

## Testing scope & limitations

- **Synthetic test images only.** Every test image (animated WebP with alpha and non-uniform durations, GIF, APNG with and without a poster frame, static PNG/WebP, single-frame animations, a 650-frame GIF, and corrupted/truncated byte files, plus Chinese and space-containing paths) is generated at test runtime with Pillow in a fresh temporary directory. No external images, reference corpora, or model weights are bundled, and no external files are read by tests.
- **Format support is tied to Pillow and its build features.** Decoding and encoding capabilities (especially WebP and APNG) depend on the Pillow version and whether libwebp support was compiled in. Tests assert WebP support is present in the test environment. Other Pillow-supported formats may open, but only WebP, GIF, APNG/PNG, and static inputs are covered by the test suite.
- **Lossy encoders are not pixel-exact.** Lossy WebP or JPEG output quality and exact RGB values vary across libwebp/libjpeg versions and quality settings; tests verify decodability, modes, and alpha behavior rather than exact compressed pixel values (alpha-specific tests use lossless or PNG output).
- **Container timing quantization and frame merging.** GIF frame delays are stored in 10 ms units, and Pillow's GIF encoder merges adjacent visually identical frames (adding their durations together). WebP durations are read from decoder timestamps after pixel loading, so `probe` and `split` load pixels for every frame — probing very long animations takes time proportional to frame count.
- **Still images do not carry animation timing.** Per-frame durations of exported still images are preserved in `manifest.json` and in the JSON stdout result, not embedded into each PNG/JPEG file. Individual WebP stills may carry their own metadata depending on Pillow options, which this tool does not re-inject.
- **Fixed canvas size and APNG poster frames.** Animated WebP requires a single container canvas size (varying artwork sizes and offsets inside that canvas work fine). For APNG saved with `default_image=True`, container frame 0 is the static poster image: it is reported via `default_image: true`, assigned duration `0` in summaries, and exported as `frame_000.png` unless excluded with `--start 1`.
- **Pillow decompression-bomb guard stays on.** Pillow's default `MAX_IMAGE_PIXELS` safety limit is kept; huge images exceeding that limit raise a clean error instead of disabling the guard.
- **MCP framing.** The `--mcp` server speaks newline-delimited JSON-RPC 2.0 messages, matching MCP stdio transport framing.
