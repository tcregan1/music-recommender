# audio_segment.py
from __future__ import annotations
import os, shutil, subprocess, tempfile
from pathlib import Path
from typing import Optional

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError, ExtractorError

# --- Internal: robust YT download -------------------------------------------

def _download_to_temp(query: str) -> Path:
    """
    Return a temp file containing audio for the first good YouTube result for `query`.
    Prefers m4a but falls back gracefully. Raises RuntimeError on failure.
    """
    outtmpl = os.path.join(tempfile.gettempdir(), "%(id)s.%(ext)s")

    primary = {
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "noplaylist": True,
        "default_search": "ytsearch1",
        "quiet": True,
        "no_warnings": True,
        "outtmpl": outtmpl,
        "extractaudio": True,
        "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}],
        "geo_bypass": True,
        "retries": 3,
        "fragment_retries": 3,
        "concurrent_fragment_downloads": 4,
        "http_headers": {"User-Agent": "Mozilla/5.0", "Accept-Language": "en-GB,en;q=0.9"},
        "extractor_args": {"youtube": {"player_client": ["android", "web"]}},
    }
    fallback = {
        "format": "bestaudio/best",
        "noplaylist": True,
        "default_search": "ytsearch1",
        "quiet": True,
        "no_warnings": True,
        "outtmpl": outtmpl,
        "geo_bypass": True,
        "retries": 3,
        "fragment_retries": 3,
        "concurrent_fragment_downloads": 4,
        "http_headers": {"User-Agent": "Mozilla/5.0", "Accept-Language": "en-GB,en;q=0.9"},
        "extractor_args": {"youtube": {"player_client": ["web"]}},
    }

    last_err = None
    for opts in (primary, fallback):
        try:
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(query, download=True)

                # Direct single video
                if "requested_downloads" in info and info["requested_downloads"]:
                    return Path(info["requested_downloads"][0]["filepath"]).resolve()

                # Search result / playlist-like response
                if "entries" in info and info["entries"]:
                    ent = info["entries"][0]
                    if "requested_downloads" in ent and ent["requested_downloads"]:
                        return Path(ent["requested_downloads"][0]["filepath"]).resolve()
                    vid = ent.get("id")
                    ext = ent.get("ext", "m4a")
                    guessed = Path(outtmpl.replace("%(id)s", vid).replace("%(ext)s", ext))
                    if guessed.exists():
                        return guessed.resolve()
        except (DownloadError, ExtractorError) as e:
            last_err = e
            continue

    raise RuntimeError(f"YouTube audio download failed: {last_err or 'unknown'}")

# --- Public API expected by auth_test.py ------------------------------------

def ensure_audio(title_and_artist: str, cache_key: str) -> Path:
    """
    Download (or reuse) a full audio file for the seed.
    Returns a filesystem Path. Keeps a simple cache under /tmp/musicrec-cache/audio.
    """
    root = Path(tempfile.gettempdir()) / "musicrec-cache" / "audio"
    root.mkdir(parents=True, exist_ok=True)
    # we store as .m4a by default; if yt-dlp produced another ext we’ll overwrite below
    target = root / f"{cache_key}.m4a"

    # Fast path: cached
    if target.exists() and target.stat().st_size > 0:
        return target

    tmp = _download_to_temp(title_and_artist)  # may be .m4a/.webm/.mp3
    # Normalize to m4a (keeps pipeline consistent). Requires ffmpeg on PATH.
    if tmp.suffix.lower() != ".m4a":
        normalized = target
        _ffmpeg_convert(tmp, normalized)
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        return normalized

    # Already m4a; move/copy
    shutil.move(str(tmp), str(target))
    return target


def ensure_clip(audio_path: Path | str, cache_key: str, start_s: int = 30, dur_s: int = 45) -> Path:
    """
    Trim a clip from `audio_path` (default: 30s–75s) and cache it.
    Returns Path to the clipped file.
    """
    audio_path = Path(audio_path)
    root = Path(tempfile.gettempdir()) / "musicrec-cache" / "clips"
    root.mkdir(parents=True, exist_ok=True)
    clip_path = root / f"{cache_key}_{start_s}_{dur_s}.m4a"

    if clip_path.exists() and clip_path.stat().st_size > 0:
        return clip_path

    _ffmpeg_trim(input_path=audio_path, output_path=clip_path, start_s=start_s, dur_s=dur_s)
    return clip_path

# --- Optional: preview URL analysis helper (if you use it as fallback) ------

def download_preview_to_temp(preview_url: str) -> Path:
    """
    Download a 30s MP3/M4A preview to temp and return the path.
    Uses curl via python’s urlretrieve to avoid yt-dlp for previews.
    """
    import urllib.request
    dst = Path(tempfile.gettempdir()) / f"spotify_preview_{abs(hash(preview_url))}.mp3"
    if not dst.exists() or dst.stat().st_size == 0:
        urllib.request.urlretrieve(preview_url, dst)  # nosec - trusted spotify CDN
    return dst

# --- ffmpeg helpers ----------------------------------------------------------

def _ffmpeg_convert(src: Path, dst: Path) -> None:
    """
    Convert any input audio to AAC-in-M4A container using ffmpeg.
    """
    dst_tmp = Path(str(dst) + ".tmp.m4a")
    cmd = [
        "ffmpeg", "-y",
        "-i", str(src),
        "-vn",
        "-c:a", "aac",
        "-b:a", "192k",
        str(dst_tmp),
    ]
    _run(cmd)
    dst_tmp.replace(dst)

def _ffmpeg_trim(input_path: Path, output_path: Path, start_s: int, dur_s: int) -> None:
    """
    Trim clip with stream copy where possible; otherwise re-encode to AAC.
    """
    out_tmp = Path(str(output_path) + ".tmp.m4a")
    cmd = [
        "ffmpeg", "-y",
        "-ss", str(start_s),
        "-t", str(dur_s),
        "-i", str(input_path),
        "-vn",
        "-c:a", "aac",
        "-b:a", "192k",
        str(out_tmp),
    ]
    _run(cmd)
    out_tmp.replace(output_path)

def _run(cmd: list[str]) -> None:
    try:
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"ffmpeg failed: {e.stderr.decode(errors='ignore')[:400]}")
