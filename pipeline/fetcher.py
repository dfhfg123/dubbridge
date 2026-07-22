"""Stage 1: Download video from URL and extract audio.

Uses yt-dlp for YouTube download and ffmpeg for audio extraction.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import yt_dlp

logger = logging.getLogger(__name__)


class VideoFetcher:
    """Downloads video from a URL and extracts a 16kHz mono WAV for ASR."""

    def __init__(self, output_dir: Path):
        self.output_dir = output_dir

    async def fetch(self, url: str, task_id: str) -> tuple[str, str]:
        """Download video and extract audio.

        Args:
            url: YouTube or other supported URL.
            task_id: Unique task identifier for file naming.

        Returns:
            Tuple of (video_path, audio_wav_path).
        """
        task_dir = self.output_dir / task_id
        task_dir.mkdir(parents=True, exist_ok=True)

        video_path = task_dir / "source.mp4"
        audio_path = task_dir / "audio_16k.wav"

        ydl_opts = {
            "format": "best[ext=mp4]/best",
            "outtmpl": str(video_path),
            "quiet": True,
            "no_warnings": True,
            "retries": 10,
            "fragment_retries": 10,
            "extractor_retries": 5,
            "http_chunk_size": 10485760,
            "legacy_server_connect": True,
            "no_check_certificates": True,
            "socket_timeout": 30,
        }

        logger.info("Fetching video from %s", url)
        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            try:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    ydl.download([url])
                break
            except Exception as e:
                if attempt < max_attempts:
                    logger.warning("Download attempt %d/%d failed: %s. Retrying...",
                                   attempt, max_attempts, e)
                    import time
                    time.sleep(3 * attempt)
                else:
                    raise

        # yt-dlp may produce a different extension if mp4 not available
        # Find the actual downloaded file
        if not video_path.exists():
            candidates = list(task_dir.glob("source.*"))
            if candidates:
                video_path = candidates[0]
            else:
                raise FileNotFoundError(f"Downloaded video not found in {task_dir}")

        # Extract 16kHz mono WAV using ffmpeg
        logger.info("Extracting audio to %s", audio_path)
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-i", str(video_path),
                "-vn",           # no video
                "-ac", "1",       # mono
                "-ar", "16000",   # 16kHz
                "-f", "wav",
                str(audio_path),
            ],
            capture_output=True,
            check=True,
        )

        logger.info("Fetch complete: video=%s, audio=%s", video_path, audio_path)
        return str(video_path), str(audio_path)

    async def get_duration(self, video_path: str) -> float:
        """Get video duration in seconds using ffprobe."""
        result = subprocess.run(
            [
                "ffprobe",
                "-v", "quiet",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                video_path,
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return float(result.stdout.strip())
