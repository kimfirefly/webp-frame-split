import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, features

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from webp_frame_split import (  # noqa: E402
    DEFAULT_MANIFEST_NAME,
    WebpFrameSplitError,
    probe_image,
    split_image,
)

SCRIPT_PATH = REPO_ROOT / "webp_frame_split.py"


class WebpFrameSplitTestCase(unittest.TestCase):
    def setUp(self):
        self.assertTrue(features.check("webp"), "Pillow must be built with WebP support")
        self.tmp = tempfile.TemporaryDirectory(prefix="wfs synth ")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def make_rgba_frames(self):
        colors = [
            (255, 0, 0, 255),
            (0, 200, 0, 128),
            (0, 0, 255, 64),
        ]
        frames = []
        for idx, color in enumerate(colors):
            img = Image.new("RGBA", (48, 36), (0, 0, 0, 0))
            for y in range(4 + idx * 3, 24):
                for x in range(6 + idx * 4, 34):
                    img.putpixel((x, y), color)
            frames.append(img)
        return frames

    def make_webp(self, name="anim.webp", durations=(100, 200, 350), loop=0):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        frames = self.make_rgba_frames()
        frames[0].save(
            path,
            "WEBP",
            save_all=True,
            append_images=frames[1:],
            duration=list(durations),
            loop=loop,
            lossless=True,
        )
        return path

    def make_gif(self, name="anim.gif"):
        path = self.root / name
        f1 = Image.new("RGBA", (32, 24), (255, 0, 0, 255))
        f2 = Image.new("RGBA", (60, 40), (0, 255, 0, 255))
        f3 = Image.new("RGBA", (40, 50), (0, 0, 255, 255))
        f1.save(
            path,
            "GIF",
            save_all=True,
            append_images=[f2, f3],
            duration=[120, 240, 360],
            loop=1,
        )
        return path

    def make_apng(self, name="anim_apng.png"):
        path = self.root / name
        frames = self.make_rgba_frames()
        frames[0].save(
            path,
            "PNG",
            save_all=True,
            append_images=frames[1:],
            duration=[110, 220, 330],
            loop=2,
        )
        return path

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT_PATH), *map(str, args)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=self.root,
            timeout=60,
        )

    def test_probe_webp_durations_loop_and_alpha(self):
        path = self.make_webp(durations=(100, 200, 350), loop=0)
        info = probe_image(path)
        self.assertTrue(info["ok"])
        self.assertEqual(info["format"], "WEBP")
        self.assertEqual(info["frames"], 3)
        self.assertTrue(info["is_animated"])
        self.assertEqual(info["durations"], [100, 200, 350])
        self.assertEqual(info["total_duration"], 650)
        self.assertEqual(info["duration"], round(650 / 3))
        self.assertEqual(info["loop"], 0, "loop=0 means infinite and must stay 0")
        self.assertEqual(info["size"], [48, 36])

    def test_split_webp_png_preserves_alpha_and_durations(self):
        path = self.make_webp(durations=(100, 200, 350))
        out_dir = self.root / "png out"
        result = split_image(path, out_dir, fmt="png")
        self.assertEqual(result["frames"], 3)
        self.assertEqual(result["durations"], [100, 200, 350])
        self.assertEqual(result["total_duration"], 650)
        self.assertEqual(result["loop"], 0)
        self.assertFalse(result["truncated"])
        self.assertEqual(
            result["files"], ["frame_000.png", "frame_001.png", "frame_002.png"]
        )

        with Image.open(out_dir / "frame_001.png") as saved:
            self.assertEqual(saved.mode, "RGBA")
            self.assertLess(min(saved.getchannel("A").getdata()), 255)

        manifest_path = out_dir / DEFAULT_MANIFEST_NAME
        self.assertTrue(manifest_path.is_file())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual([f["duration_ms"] for f in manifest["frames"]], [100, 200, 350])
        self.assertEqual(manifest["loop"], 0)

    def test_split_webp_to_jpg_composites_alpha(self):
        path = self.make_webp()
        result = split_image(path, self.root / "jpgs", fmt="jpeg", quality=80)
        self.assertEqual(result["format"], "jpg")
        self.assertTrue(result["files"][0].endswith(".jpg"))
        with Image.open(Path(result["out_dir"]) / result["files"][0]) as saved:
            self.assertEqual(saved.format, "JPEG")
            self.assertEqual(saved.mode, "RGB")

    def test_split_webp_to_webp_keeps_alpha(self):
        path = self.make_webp()
        result = split_image(path, self.root / "webps", fmt="webp", quality=95)
        self.assertEqual(result["frames"], 3)
        with Image.open(Path(result["out_dir"]) / result["files"][1]) as saved:
            self.assertIn(saved.mode, ("RGBA", "RGB"))
            if saved.mode == "RGBA":
                alpha = saved.getchannel("A")
                self.assertLess(min(alpha.getdata()), 255)

    def test_gif_durations_and_loop_count(self):
        path = self.make_gif()
        info = probe_image(path)
        self.assertTrue(info["is_animated"])
        self.assertEqual(info["frames"], 3)
        self.assertEqual(info["durations"], [120, 240, 360])
        self.assertEqual(info["total_duration"], 720)
        self.assertEqual(info["loop"], 1)

        result = split_image(path, self.root / "gif_out")
        self.assertEqual(result["durations"], [120, 240, 360])

    def test_apng_durations_and_split(self):
        path = self.make_apng()
        info = probe_image(path)
        self.assertEqual(info["format"], "PNG")
        self.assertTrue(info["is_animated"])
        self.assertEqual(info["frames"], 3)
        self.assertEqual(info["durations"], [110, 220, 330])
        self.assertEqual(info["loop"], 2)

        result = split_image(path, self.root / "apng_out", fmt="png")
        self.assertEqual(result["durations"], [110, 220, 330])

    def test_static_images_export_single_frame(self):
        png_path = self.root / "still image.png"
        Image.new("RGBA", (20, 14), (10, 20, 30, 128)).save(png_path, "PNG")
        webp_path = self.root / "still.webp"
        Image.new("RGB", (18, 12), (1, 2, 3)).save(webp_path, "WEBP")

        for path in (png_path, webp_path):
            with self.subTest(path=path.name):
                info = probe_image(path)
                self.assertFalse(info["is_animated"])
                self.assertEqual(info["frames"], 1)
                result = split_image(path)
                self.assertEqual(result["frames"], 1)
                self.assertFalse(result["is_animated"])
                expected_dir = path.parent / f"{path.stem}_frames"
                self.assertEqual(Path(result["out_dir"]), expected_dir)
                self.assertTrue((expected_dir / "frame_000.png").is_file())
                if path.suffix == ".png":
                    with Image.open(expected_dir / "frame_000.png") as out_im:
                        self.assertEqual(out_im.mode, "RGBA")

    def test_single_frame_saved_with_save_all(self):
        path = self.root / "single.webp"
        frames = self.make_rgba_frames()
        frames[0].save(path, "WEBP", save_all=True, append_images=[], duration=[150])
        result = split_image(path, self.root / "single_out")
        self.assertEqual(result["frames"], 1)
        self.assertFalse(result["is_animated"])

    def test_frame_range_start_and_max(self):
        path = self.make_webp(durations=(100, 200, 350))
        result = split_image(path, self.root / "range", start=1, max_frames=1)
        self.assertEqual(result["frames"], 1)
        self.assertEqual(result["start"], 1)
        self.assertEqual(result["end"], 2)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["files"], ["frame_001.png"])
        self.assertEqual(result["durations"], [200])
        self.assertTrue((Path(result["out_dir"]) / "frame_001.png").is_file())
        self.assertFalse((Path(result["out_dir"]) / "frame_000.png").exists())

    def test_max_larger_than_total_and_no_manifest(self):
        path = self.make_webp()
        result = split_image(
            path, self.root / "all", start=2, max_frames=99, write_manifest=False
        )
        self.assertEqual(result["frames"], 1)
        self.assertFalse(result["truncated"])
        self.assertIsNone(result["manifest"])
        self.assertFalse((Path(result["out_dir"]) / DEFAULT_MANIFEST_NAME).exists())

    def test_existing_conflicts_do_not_partially_write(self):
        path = self.make_webp()
        out_dir = self.root / "existing"
        out_dir.mkdir()
        keep = out_dir / "keep me.txt"
        keep.write_text("keep me", encoding="utf-8")
        existing_frame = out_dir / "frame_002.png"
        existing_frame.write_bytes(b"original sentinel")

        with self.assertRaises(WebpFrameSplitError):
            split_image(path, out_dir)

        self.assertEqual(existing_frame.read_bytes(), b"original sentinel")
        self.assertFalse((out_dir / "frame_000.png").exists())
        self.assertFalse((out_dir / DEFAULT_MANIFEST_NAME).exists())
        self.assertEqual(keep.read_text(encoding="utf-8"), "keep me")

    def test_overwrite_replaces_only_targets_and_keeps_unrelated(self):
        path = self.make_webp()
        out_dir = self.root / "overwrite"
        first = split_image(path, out_dir)
        self.assertEqual(first["frames"], 3)

        unrelated = out_dir / "notes.txt"
        unrelated.write_text("do not delete", encoding="utf-8")
        target = out_dir / "frame_000.png"
        target.write_bytes(b"stale")

        with self.assertRaises(WebpFrameSplitError):
            split_image(path, out_dir, overwrite=False)

        result = split_image(path, out_dir, overwrite=True)
        self.assertEqual(result["frames"], 3)
        with Image.open(target) as im:
            im.verify()
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "do not delete")
        self.assertTrue((out_dir / DEFAULT_MANIFEST_NAME).is_file())

    def test_out_dir_path_is_existing_file(self):
        path = self.make_webp()
        blocker = self.root / "not_a_dir"
        blocker.write_text("file", encoding="utf-8")
        with self.assertRaises(WebpFrameSplitError):
            split_image(path, blocker)

    def test_custom_prefix_and_validation(self):
        path = self.make_webp()
        result = split_image(path, self.root / "p", prefix="帧 pic", fmt="png")
        self.assertEqual(result["files"][0], "帧 pic_000.png")
        for bad_prefix in ("", "..", "a/b", "a\\b"):
            with self.subTest(prefix=bad_prefix):
                with self.assertRaises(WebpFrameSplitError):
                    split_image(path, self.root / "bad", prefix=bad_prefix)

    def test_invalid_arguments_rejected(self):
        path = self.make_webp()
        for bad_quality in (0, 101, -5):
            with self.assertRaises(WebpFrameSplitError):
                split_image(path, self.root / "q", quality=bad_quality)
        with self.assertRaises(WebpFrameSplitError):
            split_image(path, self.root / "f", fmt="bmp")
        with self.assertRaises(WebpFrameSplitError):
            split_image(path, self.root / "s", start=-1)
        with self.assertRaises(WebpFrameSplitError):
            split_image(path, self.root / "s", start=3)
        with self.assertRaises(WebpFrameSplitError):
            split_image(path, self.root / "m", max_frames=-2)

    def test_corrupted_and_missing_files_raise_clean_error(self):
        corrupt = self.root / "corrupt.webp"
        corrupt.write_bytes(bytes(range(256)) * 4)
        truncated = self.root / "truncated.gif"
        good_gif = self.make_gif("good.gif")
        truncated.write_bytes(good_gif.read_bytes()[:40])

        for bad in (corrupt, truncated, self.root / "missing.webp"):
            with self.subTest(name=bad.name):
                with self.assertRaises(WebpFrameSplitError):
                    probe_image(bad)
                with self.assertRaises(WebpFrameSplitError):
                    split_image(bad, self.root / "bad_out")
        self.assertFalse((self.root / "bad_out").exists())

        proc = self.run_cli("probe", corrupt)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, "")
        self.assertIn("error:", proc.stderr)

    def test_unicode_and_space_paths_via_cli(self):
        folder = self.root / "中文 目录 with spaces"
        path = self.make_webp(name="中文 目录 with spaces/动图 测试.webp")
        self.assertTrue(path.is_relative_to(folder))
        out_dir = folder / "输出 目录"

        probe_proc = self.run_cli("probe", path)
        self.assertEqual(probe_proc.returncode, 0, probe_proc.stderr)
        info = json.loads(probe_proc.stdout)
        self.assertEqual(info["frames"], 3)
        self.assertEqual(info["file"], "动图 测试.webp")

        split_proc = self.run_cli(
            "split",
            path,
            out_dir,
            "--format",
            "png",
            "--start",
            1,
            "--max",
            2,
            "--prefix",
            "画面",
        )
        self.assertEqual(split_proc.returncode, 0, split_proc.stderr)
        result = json.loads(split_proc.stdout)
        self.assertEqual(result["files"], ["画面_001.png", "画面_002.png"])
        self.assertEqual(result["durations"], [200, 350])
        for name in result["files"]:
            self.assertTrue((out_dir / name).is_file())
        manifest = json.loads((out_dir / DEFAULT_MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual(manifest["source"], "动图 测试.webp")

    def test_cli_default_output_dir_and_overwrite_flag(self):
        path = self.make_gif("clip.gif")
        first = self.run_cli("split", path, "--no-manifest")
        self.assertEqual(first.returncode, 0, first.stderr)
        data = json.loads(first.stdout)
        self.assertEqual(data["frames"], 3)
        self.assertEqual(Path(data["out_dir"]).name, "clip_frames")

        second = self.run_cli("split", path)
        self.assertNotEqual(second.returncode, 0)
        self.assertIn("error:", second.stderr)

        third = self.run_cli("split", path, "--overwrite")
        self.assertEqual(third.returncode, 0, third.stderr)

    def test_probe_loop_zero_is_infinite(self):
        path = self.make_webp(loop=0)
        info = probe_image(path)
        self.assertEqual(info["loop"], 0)
        self.assertEqual(info["total_duration"], 650)

    def test_probe_more_than_600_frames_not_truncated(self):
        f1 = Image.new("RGB", (8, 8), (255, 0, 0))
        f2 = Image.new("RGB", (8, 8), (0, 255, 0))
        path = self.root / "many_frames.gif"
        f1.save(
            path,
            "GIF",
            save_all=True,
            append_images=[f2, f1] * 324 + [f2],
            duration=50,
            loop=0,
        )
        info = probe_image(path)
        self.assertEqual(info["frames"], 650)
        self.assertEqual(len(info["durations"]), 650)
        self.assertEqual(info["total_duration"], 650 * 50)

    def test_apng_default_image_poster_reported_and_kept_by_index(self):
        path = self.root / "poster_apng.png"
        frames = [
            Image.new("RGBA", (16, 16), (255, 0, 0, 255)),
            Image.new("RGBA", (16, 16), (0, 255, 0, 255)),
            Image.new("RGBA", (16, 16), (0, 0, 255, 255)),
        ]
        frames[0].save(
            path,
            "PNG",
            save_all=True,
            append_images=frames[1:],
            default_image=True,
            duration=[100, 200],
            loop=0,
        )
        info = probe_image(path)
        self.assertTrue(info["default_image"])
        self.assertEqual(info["frames"], 3)
        self.assertEqual(info["durations"], [0, 100, 200])

        result = split_image(path, self.root / "poster_out")
        self.assertEqual(result["frames"], 3)
        self.assertEqual(result["files"][0], "frame_000.png")


if __name__ == "__main__":
    unittest.main()
