"""Unit tests for media-forge engine."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PIL import Image

from media_forge.engine import (
    ConvertOptions,
    build_ffmpeg_command,
    build_output_path,
    compute_target_video_bitrate_kbps,
    convert_file,
    parse_timestamp,
    probe_media,
)


class MediaForgeTests(unittest.TestCase):
    def test_parse_timestamp(self) -> None:
        self.assertEqual(parse_timestamp("12.5"), 12.5)
        self.assertEqual(parse_timestamp("01:30"), 90.0)
        self.assertEqual(parse_timestamp("01:02:03"), 3723.0)
        self.assertIsNone(parse_timestamp(""))
        self.assertIsNone(parse_timestamp("bad"))

    def test_target_bitrate(self) -> None:
        kbps = compute_target_video_bitrate_kbps(60.0, 10.0, 96)
        self.assertGreater(kbps, 1000)
        self.assertLess(kbps, 1400)
        # Never drops below safety floor
        self.assertEqual(compute_target_video_bitrate_kbps(10000.0, 1.0, 96), 120)

    def test_output_path_avoids_collision(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "clip.mp4"
            src.write_bytes(b"data")
            opts = ConvertOptions(preset_id="mp4-h264", output_dir=Path(td))
            first = build_output_path(src, opts)
            self.assertEqual(first.name, "clip_converted.mp4")
            first.write_bytes(b"existing")
            second = build_output_path(src, opts)
            self.assertEqual(second.name, "clip_converted_1.mp4")

    def test_build_ffmpeg_command_trim_and_strip(self) -> None:
        opts = ConvertOptions(
            preset_id="mp4-target-mb",
            target_mb=8.0,
            max_dim=720,
            start_time="00:00:02",
            end_time="00:00:12",
            strip_metadata=True,
            normalize_audio=True,
        )
        cmd = build_ffmpeg_command(Path("/in.mov"), Path("/out.mp4"), opts, duration_sec=30.0)
        self.assertIn("-ss", cmd)
        self.assertIn("-t", cmd)
        self.assertIn("-map_metadata", cmd)
        self.assertIn("-af", cmd)
        self.assertIn("-vf", cmd)

    def test_image_convert_and_resize(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "sample.png"
            Image.new("RGBA", (800, 400), (125, 207, 255, 255)).save(src)
            opts = ConvertOptions(
                preset_id="img-webp",
                output_dir=Path(td),
                max_dim=200,
                quality=80,
                strip_metadata=True,
            )
            dst = convert_file(src, opts)
            self.assertTrue(dst.exists())
            info = probe_media(dst)
            self.assertEqual(info.kind, "image")
            self.assertEqual(info.width, 200)
            self.assertEqual(info.height, 100)

    def test_audio_convert_with_ffmpeg(self) -> None:
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg not installed")
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "tone.wav"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5",
                    "-loglevel", "error", str(src),
                ],
                check=True,
            )
            opts = ConvertOptions(preset_id="mp3-192", output_dir=Path(td))
            dst = convert_file(src, opts)
            self.assertTrue(dst.exists())
            self.assertGreater(dst.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
