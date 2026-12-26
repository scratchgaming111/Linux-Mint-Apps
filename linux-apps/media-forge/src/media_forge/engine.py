"""Offline media probing and conversion engine (ffmpeg + Pillow)."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import shutil
import subprocess
from typing import Callable, Optional

from PIL import Image, ImageOps

VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".flv", ".wmv", ".ts"}
AUDIO_EXTS = {".mp3", ".flac", ".wav", ".m4a", ".aac", ".ogg", ".opus", ".wma"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".tif", ".gif"}
ALL_MEDIA_EXTS = VIDEO_EXTS | AUDIO_EXTS | IMAGE_EXTS


@dataclass(frozen=True)
class Preset:
    id: str
    label: str
    kind: str  # "video" | "audio" | "image" | "gif"
    ext: str
    description: str


PRESETS: dict[str, Preset] = {
    "mp4-h264": Preset(
        "mp4-h264", "MP4 (H.264 Balanced)", "video", ".mp4",
        "Broad compatibility, CRF 23, AAC 128k",
    ),
    "mp4-small": Preset(
        "mp4-small", "MP4 (H.264 Compact)", "video", ".mp4",
        "Smaller file size, CRF 28, AAC 96k",
    ),
    "mp4-h265": Preset(
        "mp4-h265", "MP4 (H.265 / HEVC)", "video", ".mp4",
        "High efficiency compression, CRF 28, AAC 128k",
    ),
    "webm-vp9": Preset(
        "webm-vp9", "WebM (VP9 + Opus)", "video", ".webm",
        "Open web-friendly video format, CRF 33",
    ),
    "mp4-target-mb": Preset(
        "mp4-target-mb", "MP4 (Target File Size)", "video", ".mp4",
        "Fits video inside a chosen MB limit",
    ),
    "gif": Preset(
        "gif", "Animated GIF (Palette)", "gif", ".gif",
        "High-quality palette GIF (480px wide, 12 fps)",
    ),
    "mp3-320": Preset(
        "mp3-320", "MP3 (320 kbps)", "audio", ".mp3",
        "High-bitrate universal audio",
    ),
    "mp3-192": Preset(
        "mp3-192", "MP3 (192 kbps)", "audio", ".mp3",
        "Balanced audio size & quality",
    ),
    "flac": Preset(
        "flac", "FLAC (Lossless)", "audio", ".flac",
        "Bit-exact lossless compression",
    ),
    "aac-m4a": Preset(
        "aac-m4a", "M4A (AAC 192k)", "audio", ".m4a",
        "Efficient modern audio container",
    ),
    "ogg": Preset(
        "ogg", "OGG (Vorbis)", "audio", ".ogg",
        "Open compressed audio format",
    ),
    "wav": Preset(
        "wav", "WAV (PCM 16-bit)", "audio", ".wav",
        "Uncompressed studio audio",
    ),
    "img-webp": Preset(
        "img-webp", "WebP (Modern)", "image", ".webp",
        "Compact web image format",
    ),
    "img-jpg": Preset(
        "img-jpg", "JPEG", "image", ".jpg",
        "Universal photo format",
    ),
    "img-png": Preset(
        "img-png", "PNG (Lossless)", "image", ".png",
        "Crisp graphics & transparency",
    ),
    "img-bmp": Preset(
        "img-bmp", "BMP", "image", ".bmp",
        "Uncompressed bitmap",
    ),
    "img-tiff": Preset(
        "img-tiff", "TIFF", "image", ".tiff",
        "Archival image format",
    ),
}


@dataclass
class MediaInfo:
    path: Path
    kind: str  # "video" | "audio" | "image" | "unknown"
    size_bytes: int
    duration_sec: float = 0.0
    width: int = 0
    height: int = 0
    codec: str = ""
    bitrate_kbps: int = 0
    extra: dict[str, str] = field(default_factory=dict)

    @property
    def resolution(self) -> str:
        if self.width and self.height:
            return f"{self.width}x{self.height}"
        return "—"

    @property
    def duration_text(self) -> str:
        if self.duration_sec <= 0:
            return "—"
        total = int(round(self.duration_sec))
        h, rem = divmod(total, 3600)
        m, s = divmod(rem, 60)
        return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:d}:{s:02d}"


@dataclass
class ConvertOptions:
    preset_id: str = "mp4-h264"
    output_dir: Optional[Path] = None
    target_mb: float = 10.0
    quality: int = 85
    max_dim: int = 0  # 0 = keep original
    strip_metadata: bool = False
    normalize_audio: bool = False
    start_time: str = ""  # e.g. "00:00:05" or "5"
    end_time: str = ""  # e.g. "00:00:25" or "25"
    gif_fps: int = 12
    gif_width: int = 480
    suffix: str = "_converted"
    overwrite: bool = False


def human_size(num_bytes: int) -> str:
    value = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} TB"


def detect_kind(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in IMAGE_EXTS:
        return "image"
    return "unknown"


def parse_timestamp(value: str) -> Optional[float]:
    text = value.strip()
    if not text:
        return None
    parts = text.split(":")
    try:
        if len(parts) == 1:
            return max(0.0, float(parts[0]))
        if len(parts) == 2:
            return max(0.0, int(parts[0]) * 60 + float(parts[1]))
        if len(parts) == 3:
            return max(0.0, int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2]))
    except ValueError:
        return None
    return None


def probe_media(path: Path) -> MediaInfo:
    path = Path(path)
    kind = detect_kind(path)
    size_bytes = path.stat().st_size if path.exists() else 0
    info = MediaInfo(path=path, kind=kind, size_bytes=size_bytes)
    if not path.exists():
        return info

    if kind == "image":
        try:
            with Image.open(path) as img:
                info.width, info.height = img.size
                info.codec = img.format or path.suffix.lstrip(".").upper()
                info.extra["mode"] = img.mode
            return info
        except Exception:
            return info

    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return info

    cmd = [
        ffprobe, "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if proc.returncode != 0:
            return info
        data = json.loads(proc.stdout)
        fmt = data.get("format", {})
        if "duration" in fmt:
            info.duration_sec = float(fmt["duration"])
        if "bit_rate" in fmt:
            info.bitrate_kbps = int(int(fmt["bit_rate"]) / 1000)
        for stream in data.get("streams", []):
            stype = stream.get("codec_type")
            if stype == "video" and info.width == 0:
                info.width = int(stream.get("width") or 0)
                info.height = int(stream.get("height") or 0)
                info.codec = stream.get("codec_name", "")
            elif stype == "audio" and not info.codec:
                info.codec = stream.get("codec_name", "")
    except Exception:
        pass
    return info


def build_output_path(src: Path, opts: ConvertOptions) -> Path:
    preset = PRESETS[opts.preset_id]
    out_dir = Path(opts.output_dir) if opts.output_dir else src.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = src.stem
    candidate = out_dir / f"{stem}{opts.suffix}{preset.ext}"
    if candidate.resolve() == src.resolve():
        candidate = out_dir / f"{stem}_out{preset.ext}"
    if opts.overwrite or not candidate.exists():
        return candidate
    idx = 1
    while True:
        numbered = out_dir / f"{stem}{opts.suffix}_{idx}{preset.ext}"
        if not numbered.exists():
            return numbered
        idx += 1


def compute_target_video_bitrate_kbps(
    duration_sec: float, target_mb: float, audio_kbps: int = 96
) -> int:
    dur = max(1.0, duration_sec)
    total_kbits = max(0.25, target_mb) * 8192.0 * 0.94  # 6% container overhead margin
    video_kbps = int(total_kbits / dur) - audio_kbps
    return max(120, video_kbps)


def build_ffmpeg_command(
    src: Path, dst: Path, opts: ConvertOptions, duration_sec: float = 0.0
) -> list[str]:
    preset = PRESETS[opts.preset_id]
    cmd = ["ffmpeg", "-hide_banner", "-y" if opts.overwrite else "-n"]

    start_sec = parse_timestamp(opts.start_time)
    end_sec = parse_timestamp(opts.end_time)
    if start_sec is not None:
        cmd += ["-ss", f"{start_sec:.3f}"]

    cmd += ["-i", str(src)]

    if end_sec is not None:
        if start_sec is not None and end_sec > start_sec:
            cmd += ["-t", f"{end_sec - start_sec:.3f}"]
        elif start_sec is None:
            cmd += ["-to", f"{end_sec:.3f}"]

    if opts.strip_metadata:
        cmd += ["-map_metadata", "-1"]

    effective_dur = duration_sec
    if start_sec is not None or end_sec is not None:
        s = start_sec or 0.0
        e = end_sec if end_sec is not None else duration_sec
        if e > s:
            effective_dur = e - s

    scale_filters: list[str] = []
    if opts.max_dim > 0 and preset.kind == "video":
        d = opts.max_dim
        scale_filters.append(
            f"scale='if(gt(iw,ih),min({d},iw),-2)':'if(gt(iw,ih),-2,min({d},ih))'"
        )

    audio_filters: list[str] = []
    if opts.normalize_audio:
        audio_filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")

    if opts.preset_id == "mp4-h264":
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "23", "-pix_fmt", "yuv420p"]
        if scale_filters:
            cmd += ["-vf", ",".join(scale_filters)]
        cmd += ["-c:a", "aac", "-b:a", "128k"]
        if audio_filters:
            cmd += ["-af", ",".join(audio_filters)]
        cmd += ["-movflags", "+faststart"]
    elif opts.preset_id == "mp4-small":
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "28", "-pix_fmt", "yuv420p"]
        if scale_filters:
            cmd += ["-vf", ",".join(scale_filters)]
        cmd += ["-c:a", "aac", "-b:a", "96k"]
        if audio_filters:
            cmd += ["-af", ",".join(audio_filters)]
        cmd += ["-movflags", "+faststart"]
    elif opts.preset_id == "mp4-h265":
        cmd += ["-c:v", "libx265", "-preset", "medium", "-crf", "28", "-pix_fmt", "yuv420p"]
        if scale_filters:
            cmd += ["-vf", ",".join(scale_filters)]
        cmd += ["-c:a", "aac", "-b:a", "128k", "-tag:v", "hvc1"]
        if audio_filters:
            cmd += ["-af", ",".join(audio_filters)]
        cmd += ["-movflags", "+faststart"]
    elif opts.preset_id == "webm-vp9":
        cmd += ["-c:v", "libvpx-vp9", "-crf", "33", "-b:v", "0", "-row-mt", "1"]
        if scale_filters:
            cmd += ["-vf", ",".join(scale_filters)]
        cmd += ["-c:a", "libopus", "-b:a", "96k"]
        if audio_filters:
            cmd += ["-af", ",".join(audio_filters)]
    elif opts.preset_id == "mp4-target-mb":
        audio_kbps = 96
        v_kbps = compute_target_video_bitrate_kbps(effective_dur, opts.target_mb, audio_kbps)
        cmd += [
            "-c:v", "libx264", "-preset", "medium",
            "-b:v", f"{v_kbps}k", "-maxrate", f"{int(v_kbps * 1.25)}k",
            "-bufsize", f"{v_kbps * 2}k", "-pix_fmt", "yuv420p",
        ]
        if scale_filters:
            cmd += ["-vf", ",".join(scale_filters)]
        cmd += ["-c:a", "aac", "-b:a", f"{audio_kbps}k"]
        if audio_filters:
            cmd += ["-af", ",".join(audio_filters)]
        cmd += ["-movflags", "+faststart"]
    elif opts.preset_id == "gif":
        fps = max(1, min(30, opts.gif_fps))
        width = max(120, min(1920, opts.gif_width))
        vf = (
            f"fps={fps},scale={width}:-1:flags=lanczos,"
            "split[s0][s1];[s0]palettegen=max_colors=128[p];[s1][p]paletteuse=dither=bayer"
        )
        cmd += ["-vf", vf, "-loop", "0"]
    elif opts.preset_id == "mp3-320":
        cmd += ["-vn", "-c:a", "libmp3lame", "-b:a", "320k"]
        if audio_filters:
            cmd += ["-af", ",".join(audio_filters)]
    elif opts.preset_id == "mp3-192":
        cmd += ["-vn", "-c:a", "libmp3lame", "-b:a", "192k"]
        if audio_filters:
            cmd += ["-af", ",".join(audio_filters)]
    elif opts.preset_id == "flac":
        cmd += ["-vn", "-c:a", "flac"]
        if audio_filters:
            cmd += ["-af", ",".join(audio_filters)]
    elif opts.preset_id == "aac-m4a":
        cmd += ["-vn", "-c:a", "aac", "-b:a", "192k"]
        if audio_filters:
            cmd += ["-af", ",".join(audio_filters)]
    elif opts.preset_id == "ogg":
        cmd += ["-vn", "-c:a", "libvorbis", "-q:a", "5"]
        if audio_filters:
            cmd += ["-af", ",".join(audio_filters)]
    elif opts.preset_id == "wav":
        cmd += ["-vn", "-c:a", "pcm_s16le"]
        if audio_filters:
            cmd += ["-af", ",".join(audio_filters)]
    else:
        raise ValueError(f"Unsupported ffmpeg preset: {opts.preset_id}")

    cmd += ["-progress", "pipe:1", "-nostats", str(dst)]
    return cmd


def convert_image(src: Path, dst: Path, opts: ConvertOptions) -> Path:
    preset = PRESETS[opts.preset_id]
    with Image.open(src) as raw:
        img = ImageOps.exif_transpose(raw)
        if opts.max_dim > 0:
            w, h = img.size
            if max(w, h) > opts.max_dim:
                img.thumbnail((opts.max_dim, opts.max_dim), Image.Resampling.LANCZOS)

        fmt_map = {
            ".jpg": "JPEG",
            ".webp": "WEBP",
            ".png": "PNG",
            ".bmp": "BMP",
            ".tiff": "TIFF",
        }
        fmt = fmt_map[preset.ext]
        save_kwargs: dict[str, object] = {}

        if fmt == "JPEG":
            if img.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", img.size, (18, 20, 28))
                rgba = img.convert("RGBA")
                bg.paste(rgba, mask=rgba.split()[-1])
                img = bg
            else:
                img = img.convert("RGB")
            save_kwargs["quality"] = max(1, min(100, opts.quality))
            save_kwargs["optimize"] = True
        elif fmt == "WEBP":
            save_kwargs["quality"] = max(1, min(100, opts.quality))
            save_kwargs["method"] = 4
        elif fmt == "PNG":
            save_kwargs["optimize"] = True

        if not opts.strip_metadata and "exif" in raw.info and fmt in ("JPEG", "WEBP", "TIFF"):
            save_kwargs["exif"] = raw.info["exif"]

        if opts.strip_metadata:
            clean = Image.frombytes(img.mode, img.size, img.tobytes())
            img = clean

        img.save(dst, format=fmt, **save_kwargs)
    return dst


def convert_file(
    src: Path,
    opts: ConvertOptions,
    progress_cb: Optional[Callable[[float], None]] = None,
    log_cb: Optional[Callable[[str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Path:
    src = Path(src)
    if not src.exists():
        raise FileNotFoundError(f"Source file not found: {src}")
    preset = PRESETS[opts.preset_id]
    dst = build_output_path(src, opts)

    if preset.kind == "image":
        if log_cb:
            log_cb(f"Image convert: {src.name} -> {dst.name}")
        convert_image(src, dst, opts)
        if progress_cb:
            progress_cb(100.0)
        return dst

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is not installed. Install it via: sudo apt install ffmpeg")

    info = probe_media(src)
    start_sec = parse_timestamp(opts.start_time) or 0.0
    end_sec = parse_timestamp(opts.end_time)
    total_sec = info.duration_sec
    if end_sec is not None and end_sec > start_sec:
        total_sec = end_sec - start_sec
    elif start_sec > 0 and total_sec > start_sec:
        total_sec = total_sec - start_sec

    cmd = build_ffmpeg_command(src, dst, opts, duration_sec=info.duration_sec)
    if log_cb:
        log_cb("Running: " + " ".join(cmd))

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            if cancel_check and cancel_check():
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                if dst.exists():
                    try:
                        dst.unlink()
                    except OSError:
                        pass
                raise RuntimeError("Cancelled by user")
            stripped = line.strip()
            if stripped.startswith("out_time_ms=") or stripped.startswith("out_time_us="):
                raw_val = stripped.split("=", 1)[1]
                if raw_val.isdigit() and total_sec > 0:
                    cur_sec = int(raw_val) / 1_000_000.0
                    pct = max(0.0, min(99.5, (cur_sec / total_sec) * 100.0))
                    if progress_cb:
                        progress_cb(pct)
            elif stripped.startswith("progress=end"):
                if progress_cb:
                    progress_cb(100.0)
            elif log_cb and stripped and not any(
                stripped.startswith(p)
                for p in ("frame=", "fps=", "stream_", "bitrate=", "total_size=", "dup_frames=", "drop_frames=", "speed=", "progress=", "out_time=")
            ):
                log_cb(stripped)
        code = proc.wait()
        if code != 0:
            if dst.exists() and dst.stat().st_size == 0:
                dst.unlink(missing_ok=True)
            raise RuntimeError(f"ffmpeg exited with code {code}")
        if progress_cb:
            progress_cb(100.0)
        return dst
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
