"""Stage 7+8: Compose final video and export subtitles.

Burns bilingual subtitles directly into the video using an ffmpeg binary
with libass support (bundled via imageio-ffmpeg, since Homebrew's ffmpeg
lacks libass).
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from core.models import Segment

logger = logging.getLogger(__name__)

ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 640
PlayResY: 360
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: ZH,PingFang SC,24,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2,1,2,30,30,25,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _get_ffmpeg_with_libass() -> str:
    """Get an ffmpeg binary path that supports libass subtitles filter.

    Uses the binary bundled with imageio-ffmpeg package, which is compiled
    with --enable-libass. Falls back to system ffmpeg if unavailable.
    """
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:
        pass
    return "ffmpeg"


class VideoComposer:
    """Combines video, dubbed audio, and subtitles into final output."""

    def __init__(self, output_dir: Path):
        self.output_dir = output_dir
        self._ffmpeg = _get_ffmpeg_with_libass()

    def compose(
        self,
        video_path: str,
        audio_track_bytes: bytes,
        task_id: str,
        segments: list[Segment] | None = None,
        keep_original_volume: float = 0.0,
        burn_subtitles: bool = True,
    ) -> str:
        task_dir = Path(video_path).parent
        audio_path = task_dir / "dubbed_audio.wav"
        output_path = self.output_dir / task_id / "dubbed.mp4"
        output_path.parent.mkdir(parents=True, exist_ok=True)

        audio_path.write_bytes(audio_track_bytes)

        ass_path: str | None = None
        if burn_subtitles and segments:
            ass_path = str(self.output_dir / task_id / "burn_sub.ass")
            self._write_ass(ass_path, segments)
            logger.info("Composing with burned-in bilingual subtitles (ffmpeg=%s)",
                        Path(self._ffmpeg).name)

        ffmpeg_cmd = self._build_ffmpeg_cmd(
            video_path, str(audio_path), str(output_path),
            ass_path=ass_path,
            keep_original_volume=keep_original_volume,
        )
        result = subprocess.run(ffmpeg_cmd, capture_output=True, text=True)
        if result.returncode != 0:
            logger.error("ffmpeg failed: %s", result.stderr[-500:])
            raise RuntimeError(f"ffmpeg composition failed: {result.returncode}")

        logger.info("Composition complete: %s", output_path)
        return str(output_path)

    def _build_ffmpeg_cmd(
        self,
        video_path: str,
        audio_path: str,
        output_path: str,
        ass_path: str | None = None,
        keep_original_volume: float = 0.0,
    ) -> list[str]:
        cmd = [self._ffmpeg, "-y", "-i", video_path, "-i", audio_path]

        vf_parts: list[str] = []
        af_parts: list[str] = []

        if ass_path:
            escaped = ass_path.replace(":", "\\:").replace("'", "\\'")
            vf_parts.append(f"subtitles='{escaped}'")

        if keep_original_volume > 0:
            af_parts.append(f"[0:a]volume={keep_original_volume}[orig]")
            af_parts.append("[1:a]volume=1.0[dub]")
            af_parts.append("[orig][dub]amix=inputs=2:duration=first[aout]")

        filter_complex_parts = []
        if vf_parts:
            filter_complex_parts.append(f"[0:v]{','.join(vf_parts)}[v]")
        if af_parts:
            filter_complex_parts.extend(af_parts)

        if filter_complex_parts:
            cmd += ["-filter_complex", ";".join(filter_complex_parts)]

        if vf_parts:
            cmd += ["-map", "[v]"]
        else:
            cmd += ["-map", "0:v"]

        if keep_original_volume > 0:
            cmd += ["-map", "[aout]"]
        else:
            cmd += ["-map", "1:a"]

        if not vf_parts:
            cmd += ["-c:v", "copy"]
        else:
            cmd += ["-c:v", "libx264", "-crf", "23", "-preset", "medium"]

        cmd += ["-c:a", "aac", "-b:a", "192k", "-shortest", output_path]
        return cmd

    @staticmethod
    def _write_ass(ass_path: str, segments: list[Segment]) -> None:
        events: list[str] = []

        for seg in segments:
            if not seg.text_zh:
                continue

            start = VideoComposer._ass_time(seg.start)
            end = VideoComposer._ass_time(seg.end)
            zh_text = VideoComposer._ass_escape(seg.text_zh)

            events.append(f"Dialogue: 0,{start},{end},ZH,,0,0,0,,{zh_text}")

        Path(ass_path).write_text(
            ASS_HEADER + "\n".join(events) + "\n",
            encoding="utf-8",
        )

    @staticmethod
    def _ass_time(seconds: float) -> str:
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = int(seconds % 60)
        cs = int((seconds % 1) * 100)
        return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

    @staticmethod
    def _ass_escape(text: str) -> str:
        max_chars = 22
        if len(text) <= max_chars:
            return text.replace("\n", "\\N").replace("{", "\\{").replace("}", "\\}")

        lines: list[str] = []
        current = ""
        for char in text:
            if char in "，。！？；：、":
                current += char
                if len(current) >= max_chars:
                    lines.append(current)
                    current = ""
            elif len(current) >= max_chars:
                current += char
                lines.append(current)
                current = ""
            else:
                current += char
        if current:
            lines.append(current)

        wrapped = "\\N".join(lines)
        return wrapped.replace("{", "\\{").replace("}", "\\}")

    def export_srt(
        self, segments: list[Segment], task_id: str, bilingual: bool = True
    ) -> str:
        output_path = self.output_dir / task_id / "subtitles.srt"
        output_path.parent.mkdir(parents=True, exist_ok=True)

        lines: list[str] = []
        for i, seg in enumerate(segments, start=1):
            if not seg.text_zh and not seg.text_en:
                continue
            lines.append(str(i))
            lines.append(f"{self._format_time(seg.start)} --> {self._format_time(seg.end)}")
            if bilingual and seg.text_en and seg.text_zh:
                lines.append(seg.text_en)
                lines.append(seg.text_zh)
            elif seg.text_zh:
                lines.append(seg.text_zh)
            else:
                lines.append(seg.text_en)
            lines.append("")

        output_path.write_text("\n".join(lines), encoding="utf-8")
        logger.info("SRT exported: %s (%d entries)", output_path, len(segments))
        return str(output_path)

    @staticmethod
    def _format_time(seconds: float) -> str:
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        millis = int((seconds % 1) * 1000)
        return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"

