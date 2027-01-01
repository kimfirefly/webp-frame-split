#!/usr/bin/env python3
"""Split animated WebP, GIF, and APNG images into per-frame image files.

Requires Pillow. Outputs a single JSON object on stdout on success and writes
diagnostic messages to stderr.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from PIL import Image, UnidentifiedImageError

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SUPPORTED_FORMATS = {"png": "png", "jpg": "jpg", "jpeg": "jpg", "webp": "webp"}
PIL_FORMATS = {"png": "PNG", "jpg": "JPEG", "webp": "WEBP"}
DEFAULT_MANIFEST_NAME = "manifest.json"


class WebpFrameSplitError(Exception):
    """User-facing error for invalid input, decode failures, or conflicts."""


def _normalize_quality(quality: int) -> int:
    if isinstance(quality, bool) or not isinstance(quality, int):
        raise WebpFrameSplitError("quality must be an integer between 1 and 100")
    if not 1 <= quality <= 100:
        raise WebpFrameSplitError(f"quality must be between 1 and 100, got {quality}")
    return quality


def _normalize_format(fmt: str) -> str:
    key = (fmt or "").strip().lower()
    if key not in SUPPORTED_FORMATS:
        raise WebpFrameSplitError(
            f"unsupported output format {fmt!r}; choose from png, jpg, webp"
        )
    return SUPPORTED_FORMATS[key]


def _validate_prefix(prefix: str) -> str:
    if not prefix or prefix in (".", ".."):
        raise WebpFrameSplitError("prefix must be a non-empty file-name prefix")
    if any(sep and sep in prefix for sep in ("/", "\\", os.sep, os.altsep)):
        raise WebpFrameSplitError("prefix must not contain path separators")
    if "\x00" in prefix:
        raise WebpFrameSplitError("prefix must not contain NUL characters")
    return prefix


def _normalize_duration(value: Any) -> int:
    if not isinstance(value, (int, float)):
        return 0
    return max(0, int(round(value)))


def _has_alpha(im: Image.Image) -> bool:
    if im.mode in ("RGBA", "LA"):
        return True
    return im.mode == "P" and im.info.get("transparency") is not None


def _prepare_frame(frame: Image.Image, out_fmt: str) -> Image.Image:
    if out_fmt in ("png", "webp"):
        return frame.convert("RGBA" if _has_alpha(frame) else "RGB")
    rgba = frame.convert("RGBA")
    background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    background.alpha_composite(rgba)
    return background.convert("RGB")


def _save_frame(frame: Image.Image, dest: str, out_fmt: str, quality: int) -> None:
    pil_fmt = PIL_FORMATS[out_fmt]
    if out_fmt == "png":
        frame.save(dest, pil_fmt, optimize=True)
    elif out_fmt == "jpg":
        frame.save(dest, pil_fmt, quality=quality, optimize=True)
    else:
        frame.save(dest, pil_fmt, quality=quality)


def _open_checked(path: os.PathLike[str] | str) -> Image.Image:
    path_str = os.fspath(path)
    if not path_str:
        raise WebpFrameSplitError("input path is empty")
    if not os.path.isfile(path_str):
        raise WebpFrameSplitError(f"input file does not exist: {path_str}")
    try:
        im = Image.open(path_str)
        im.verify()
        im.close()
        im = Image.open(path_str)
        im.load()
        return im
    except WebpFrameSplitError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, EOFError) as exc:
        raise WebpFrameSplitError(
            f"cannot decode input (unsupported format or corrupted file): {exc}"
        ) from exc


def _frame_count(im: Image.Image) -> int:
    try:
        return max(1, int(getattr(im, "n_frames", 1)))
    except Exception:
        return 1


def _read_all_durations(im: Image.Image, n_frames: int) -> list[int]:
    durations: list[int] = []
    for index in range(n_frames):
        try:
            im.seek(index)
            im.load()
        except Exception as exc:
            raise WebpFrameSplitError(
                f"failed to decode frame {index}: {exc}"
            ) from exc
        durations.append(_normalize_duration(im.info.get("duration", 0)))
    return durations


def probe_image(path: os.PathLike[str] | str) -> dict[str, Any]:
    """Inspect an image without writing files and return metadata as a dict.

    ``loop`` is the raw loop count reported by the container (0 means loop
    forever for animated WebP/GIF); None means the format has no loop field.
    """
    abs_path = os.path.abspath(os.fspath(path))
    im = _open_checked(abs_path)
    try:
        n_frames = _frame_count(im)
        durations = _read_all_durations(im, n_frames)
        total_duration = sum(durations)
        average = round(total_duration / len(durations)) if durations else 0
        loop = im.info.get("loop")
        is_animated = bool(getattr(im, "is_animated", False)) and n_frames > 1
        return {
            "ok": True,
            "file": os.path.basename(abs_path),
            "path": abs_path,
            "format": im.format,
            "size": list(im.size),
            "mode": im.mode,
            "frames": n_frames,
            "duration": int(durations[0]) if n_frames == 1 else int(average),
            "durations": durations,
            "total_duration": int(total_duration),
            "loop": int(loop) if isinstance(loop, (int, float)) else None,
            "is_animated": is_animated,
            "default_image": bool(im.info.get("default_image", False)),
        }
    finally:
        im.close()


def split_image(
    path: os.PathLike[str] | str,
    out_dir: os.PathLike[str] | str | None = None,
    fmt: str = "png",
    quality: int = 90,
    max_frames: int = 0,
    start: int = 0,
    overwrite: bool = False,
    prefix: str = "frame",
    write_manifest: bool = True,
) -> dict[str, Any]:
    """Extract a range of frames from an image into ``out_dir``.

    Static images (including single-frame animations) export their one frame.
    Existing target files are left untouched unless ``overwrite`` is True; even
    then, only files generated by this run are overwritten and unrelated files
    in ``out_dir`` are never deleted.
    """
    abs_path = os.path.abspath(os.fspath(path))
    out_fmt = _normalize_format(fmt)
    quality = _normalize_quality(quality)
    prefix = _validate_prefix(prefix)
    if isinstance(start, bool) or not isinstance(start, int) or start < 0:
        raise WebpFrameSplitError("start must be a non-negative integer (0-based)")
    if (
        isinstance(max_frames, bool)
        or not isinstance(max_frames, int)
        or max_frames < 0
    ):
        raise WebpFrameSplitError("max_frames must be a non-negative integer (0 = all)")

    if out_dir is None:
        stem = os.path.splitext(os.path.basename(abs_path))[0]
        target_dir = os.path.join(os.path.dirname(abs_path), f"{stem}_frames")
    else:
        target_dir = os.path.abspath(os.fspath(out_dir))
        if not target_dir:
            raise WebpFrameSplitError("output directory path is empty")

    if os.path.exists(target_dir) and not os.path.isdir(target_dir):
        raise WebpFrameSplitError(f"output path exists and is not a directory: {target_dir}")

    im = _open_checked(abs_path)
    try:
        n_frames = _frame_count(im)
        if start >= n_frames:
            raise WebpFrameSplitError(
                f"start index {start} is out of range for {n_frames} frame(s)"
            )
        end = n_frames if max_frames == 0 else min(n_frames, start + max_frames)
        indices = list(range(start, end))

        width = max(3, len(str(max(0, n_frames - 1))))
        ext = "jpg" if out_fmt == "jpg" else out_fmt
        planned: list[tuple[int, str, str]] = []
        for index in indices:
            name = f"{prefix}_{index:0{width}d}.{ext}"
            planned.append((index, name, os.path.join(target_dir, name)))

        manifest_path = (
            os.path.join(target_dir, DEFAULT_MANIFEST_NAME) if write_manifest else None
        )
        if not overwrite:
            conflicts = [dest for _, _, dest in planned if os.path.exists(dest)]
            if manifest_path and os.path.exists(manifest_path):
                conflicts.append(manifest_path)
            if conflicts:
                preview = ", ".join(os.path.basename(p) for p in conflicts[:5])
                raise WebpFrameSplitError(
                    f"{len(conflicts)} output file(s) already exist in {target_dir} "
                    f"({preview}); pass overwrite=True or --overwrite to replace them"
                )

        os.makedirs(target_dir, exist_ok=True)
        records: list[dict[str, Any]] = []
        durations: list[int] = []
        loop = im.info.get("loop")
        is_animated = bool(getattr(im, "is_animated", False)) and n_frames > 1
        source_format = im.format
        canvas_size = list(im.size)

        for index, name, dest in planned:
            try:
                im.seek(index)
                im.load()
            except Exception as exc:
                raise WebpFrameSplitError(
                    f"failed to decode frame {index}: {exc}"
                ) from exc
            duration = _normalize_duration(im.info.get("duration", 0))
            frame = im.copy()
            try:
                out_frame = _prepare_frame(frame, out_fmt)
                _save_frame(out_frame, dest, out_fmt, quality)
                record_mode = out_frame.mode
                record_size = list(out_frame.size)
            finally:
                frame.close()
            durations.append(duration)
            records.append(
                {
                    "index": index,
                    "file": name,
                    "duration_ms": duration,
                    "size": record_size,
                    "mode": record_mode,
                }
            )

        if manifest_path is not None:
            manifest = {
                "source": os.path.basename(abs_path),
                "source_format": source_format,
                "output_format": out_fmt,
                "size": canvas_size,
                "loop": int(loop) if isinstance(loop, (int, float)) else None,
                "source_frames": n_frames,
                "frames": records,
            }
            try:
                with open(
                    manifest_path, "w", encoding="utf-8", newline="\n"
                ) as handle:
                    json.dump(manifest, handle, ensure_ascii=False, indent=2)
                    handle.write("\n")
            except OSError as exc:
                raise WebpFrameSplitError(
                    f"failed to write manifest {manifest_path}: {exc}"
                ) from exc
    except WebpFrameSplitError:
        raise
    except (OSError, ValueError) as exc:
        raise WebpFrameSplitError(f"split failed: {exc}") from exc
    finally:
        im.close()

    total_duration = sum(durations)
    return {
        "ok": True,
        "file": os.path.basename(abs_path),
        "source_format": source_format,
        "format": out_fmt,
        "out_dir": target_dir,
        "frames": len(records),
        "source_frames": n_frames,
        "is_animated": is_animated,
        "loop": int(loop) if isinstance(loop, (int, float)) else None,
        "size": canvas_size,
        "start": start,
        "end": end,
        "duration": int(round(total_duration / len(durations))) if durations else 0,
        "durations": durations,
        "total_duration": int(total_duration),
        "files": [record["file"] for record in records],
        "manifest": DEFAULT_MANIFEST_NAME if write_manifest else None,
        "truncated": end < n_frames,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="webp_frame_split.py",
        description="Probe or split animated WebP, GIF, and APNG frames (also supports static images).",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_probe = sub.add_parser("probe", help="print image metadata and per-frame durations as JSON")
    p_probe.add_argument("path", help="input image path")

    p_split = sub.add_parser("split", help="export frames to an output directory")
    p_split.add_argument("path", help="input image path")
    p_split.add_argument(
        "out_dir",
        nargs="?",
        default=None,
        help="output directory (default: <input_stem>_frames next to the input file)",
    )
    p_split.add_argument(
        "--format",
        default="png",
        choices=["png", "jpg", "jpeg", "webp"],
        help="output image format (default: png)",
    )
    p_split.add_argument(
        "--quality",
        type=int,
        default=90,
        help="JPEG/WebP quality from 1 to 100 (default: 90)",
    )
    p_split.add_argument(
        "--start",
        type=int,
        default=0,
        help="0-based index of the first frame to export (default: 0)",
    )
    p_split.add_argument(
        "--max",
        dest="max_frames",
        type=int,
        default=0,
        help="maximum number of frames to export from --start; 0 means no limit (default: 0)",
    )
    p_split.add_argument(
        "--prefix",
        default="frame",
        help="output file-name prefix (default: frame)",
    )
    p_split.add_argument(
        "--overwrite",
        action="store_true",
        help="overwrite colliding output files instead of failing (unrelated files are kept)",
    )
    p_split.add_argument(
        "--no-manifest",
        action="store_true",
        help="do not write manifest.json with per-frame durations",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.cmd == "probe":
            result = probe_image(args.path)
        else:
            result = split_image(
                args.path,
                out_dir=args.out_dir,
                fmt=args.format,
                quality=args.quality,
                max_frames=args.max_frames,
                start=args.start,
                overwrite=args.overwrite,
                prefix=args.prefix,
                write_manifest=not args.no_manifest,
            )
    except WebpFrameSplitError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    except Exception as exc:
        sys.stderr.write(f"error: unexpected failure: {exc}\n")
        return 1

    sys.stdout.write(json.dumps(result, ensure_ascii=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
