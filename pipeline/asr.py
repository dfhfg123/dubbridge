"""Stage 2: Speech-to-text transcription via SiliconFlow SenseVoiceSmall API.

Splits audio into segments using silence detection, then calls the ASR
API for each segment individually. This guarantees correct text-to-timing
alignment since each segment's text comes from the audio in that exact
time range.
"""

from __future__ import annotations

import logging
import subprocess
import tempfile
from pathlib import Path

import httpx
from pydub import AudioSegment
from pydub.silence import detect_nonsilent

from core.models import Segment

logger = logging.getLogger(__name__)

MIN_SILENCE_LEN_MS = 400
SILENCE_THRESH_DBFS = -40
MIN_SILENCE_LEN_MS_RELAXED = 250
SILENCE_THRESH_DBFS_RELAXED = -35
MIN_SEGMENT_MS = 2000
MAX_SEGMENT_MS = 30000


class ASRTranscriber:
    """Transcribes audio using per-segment SiliconFlow SenseVoiceSmall API calls."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str = "FunAudioLLM/SenseVoiceSmall",
    ):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model

    async def transcribe(self, audio_path: str) -> list[Segment]:
        """Transcribe audio by splitting on silence and calling ASR per segment."""
        logger.info("Loading audio for silence detection: %s", audio_path)
        audio = AudioSegment.from_wav(audio_path)

        nonsilent = detect_nonsilent(
            audio,
            min_silence_len=MIN_SILENCE_LEN_MS,
            silence_thresh=SILENCE_THRESH_DBFS,
        )

        if len(nonsilent) <= 2 and len(audio) > 10000:
            logger.info("Only %d ranges, retrying with relaxed params", len(nonsilent))
            nonsilent = detect_nonsilent(
                audio,
                min_silence_len=MIN_SILENCE_LEN_MS_RELAXED,
                silence_thresh=SILENCE_THRESH_DBFS_RELAXED,
            )

        if not nonsilent:
            logger.warning("No non-silent ranges detected, treating entire audio as one segment")
            nonsilent = [[0, len(audio)]]

        segments_raw = self._merge_small_segments(nonsilent)
        logger.info("Prepared %d audio segments for ASR (%.1fs total)",
                     len(segments_raw), sum(e - s for s, e in segments_raw) / 1000.0)

        segments: list[Segment] = []
        for idx, (start_ms, end_ms) in enumerate(segments_raw):
            chunk = audio[start_ms:end_ms]
            text = await self._transcribe_chunk(chunk, idx)

            if not text or not text.strip():
                logger.info("Segment %d: empty text, skipping", idx)
                continue

            seg = Segment(
                idx=len(segments),
                start=round(start_ms / 1000.0, 3),
                end=round(end_ms / 1000.0, 3),
                text_en=text.strip(),
            )
            segments.append(seg)
            logger.info("Segment %d: [%.1f-%.1fs] '%.80s'",
                        seg.idx, seg.start, seg.end, seg.text_en)

        logger.info("ASR complete: %d segments with text", len(segments))
        return segments

    async def _transcribe_chunk(self, chunk: AudioSegment, idx: int) -> str:
        """Call SiliconFlow ASR API for a single audio chunk."""
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            chunk.export(f.name, format="wav")
            chunk_path = f.name

        try:
            url = f"{self.base_url}/audio/transcriptions"
            async with httpx.AsyncClient(timeout=60.0) as client:
                with open(chunk_path, "rb") as audio_file:
                    response = await client.post(
                        url,
                        files={"file": ("chunk.wav", audio_file, "audio/wav")},
                        data={"model": self.model},
                        headers={"Authorization": f"Bearer {self.api_key}"},
                    )
                response.raise_for_status()
                result = response.json()
                return result.get("text", "").strip()
        except Exception as e:
            logger.error("ASR API failed for chunk %d: %s", idx, e)
            return ""
        finally:
            Path(chunk_path).unlink(missing_ok=True)

    @staticmethod
    def _merge_small_segments(
        ranges: list[list[int]],
    ) -> list[tuple[int, int]]:
        """Merge adjacent small segments and split overly long ones."""
        if not ranges:
            return []

        merged: list[tuple[int, int]] = []
        current_start, current_end = ranges[0][0], ranges[0][1]

        for start, end in ranges[1:]:
            gap = start - current_end
            current_duration = current_end - current_start

            if current_duration < MIN_SEGMENT_MS and gap < 2000:
                current_end = end
            elif gap < 1000 and current_duration + (end - current_start) < MAX_SEGMENT_MS:
                current_end = end
            else:
                merged.append((current_start, current_end))
                current_start, current_end = start, end

        merged.append((current_start, current_end))

        split: list[tuple[int, int]] = []
        for start, end in merged:
            duration = end - start
            if duration > MAX_SEGMENT_MS:
                num_parts = int(duration / MAX_SEGMENT_MS) + 1
                part_dur = duration / num_parts
                for i in range(num_parts):
                    p_start = int(start + i * part_dur)
                    p_end = int(start + (i + 1) * part_dur) if i < num_parts - 1 else end
                    split.append((p_start, p_end))
            else:
                split.append((start, end))

        return split

    async def extract_reference_audio(
        self, audio_path: str, segments: list[Segment]
    ) -> tuple[str, str]:
        """Extract a clean reference audio clip for voice cloning."""
        if not segments:
            raise ValueError("No segments to extract reference from")

        best = None
        best_score = -1
        for s in segments[:30]:
            dur = s.duration
            if 8 <= dur <= 35:
                score = 1.0 - abs(dur - 15) / 30
                if score > best_score:
                    best_score = score
                    best = s

        if best is None:
            best = segments[0]
            if best.duration < 5 and len(segments) > 1:
                end_time = min(segments[1].end, best.start + 20)
            else:
                end_time = best.end
        else:
            end_time = best.end

        start_time = max(0, best.start - 0.2)
        ref_path = str(Path(audio_path).parent / "reference.wav")

        subprocess.run(
            [
                "ffmpeg", "-y",
                "-i", audio_path,
                "-ss", str(start_time),
                "-to", str(end_time),
                "-ac", "1",
                "-ar", "16000",
                "-f", "wav",
                ref_path,
            ],
            capture_output=True,
            check=True,
        )

        ref_text = best.text_en

        logger.info("Reference audio extracted: %s (%.1fs, text: %.50s...)",
                     ref_path, end_time - start_time, ref_text)
        return ref_path, ref_text
