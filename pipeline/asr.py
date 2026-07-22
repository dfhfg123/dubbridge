"""Stage 2: Speech-to-text transcription via SiliconFlow SenseVoiceSmall API.

Uses the SiliconFlow /audio/transcriptions endpoint for high-accuracy
text recognition, then derives segment timestamps from local silence
detection with pydub. The API only returns plain text (no timestamps),
so we split the audio on silence boundaries and align the recognized
text to those segments.
"""

from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path

import httpx
from pydub import AudioSegment
from pydub.silence import detect_nonsilent

from core.models import Segment, SegmentWord

logger = logging.getLogger(__name__)

MIN_SILENCE_LEN_MS = 500
SILENCE_THRESH_DBFS = -40
MIN_SILENCE_LEN_MS_RELAXED = 300
SILENCE_THRESH_DBFS_RELAXED = -36


class ASRTranscriber:
    """Transcribes audio using SiliconFlow SenseVoiceSmall API + local segmentation."""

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
        """Transcribe audio file into segments with timestamps."""
        logger.info("Calling SiliconFlow ASR API (model=%s)...", self.model)
        full_text = await self._call_asr_api(audio_path)
        logger.info("ASR API returned %d characters", len(full_text))

        if not full_text.strip():
            logger.warning("ASR returned empty text, returning empty segments")
            return []

        logger.info("Detecting silence boundaries in %s", audio_path)
        chunks = self._silence_segments(audio_path)
        logger.info("Detected %d non-silent ranges via silence", len(chunks))

        segments = self._align_text_to_chunks(full_text, chunks)
        logger.info("Aligned text into %d segments (%.1f seconds)",
                     len(segments), segments[-1].end if segments else 0)

        return segments

    async def _call_asr_api(self, audio_path: str) -> str:
        """Call SiliconFlow audio/transcriptions API and return recognized text."""
        url = f"{self.base_url}/audio/transcriptions"

        async with httpx.AsyncClient(timeout=120.0) as client:
            with open(audio_path, "rb") as f:
                response = await client.post(
                    url,
                    files={"file": ("audio.wav", f, "audio/wav")},
                    data={"model": self.model},
                    headers={"Authorization": f"Bearer {self.api_key}"},
                )
            response.raise_for_status()
            result = response.json()

        return result.get("text", "").strip()

    def _silence_segments(self, audio_path: str) -> list[tuple[float, float]]:
        """Detect non-silent ranges and return (start_sec, end_sec) tuples."""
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
            logger.warning("Silence detection yielded 0 ranges, using entire audio")
            duration_sec = len(audio) / 1000.0
            return [(0.0, round(duration_sec, 3))]

        return [
            (round(start_ms / 1000.0, 3), round(end_ms / 1000.0, 3))
            for start_ms, end_ms in nonsilent
        ]

    def _align_text_to_chunks(
        self, full_text: str, chunks: list[tuple[float, float]]
    ) -> list[Segment]:
        """Align recognized text to audio chunks.

        Guarantees every returned Segment has non-empty text_en.
        """
        sentences = self._split_sentences(full_text)

        if not sentences or not chunks:
            if chunks:
                return [Segment(idx=0, start=chunks[0][0], end=chunks[-1][1],
                                text_en=full_text)]
            return []

        if len(chunks) > len(sentences):
            chunks = self._merge_chunks(chunks, len(sentences))

        if len(sentences) == len(chunks):
            return [
                Segment(idx=i, start=chunks[i][0], end=chunks[i][1], text_en=sentences[i])
                for i in range(len(sentences))
            ]

        return self._distribute_sentences(sentences, chunks)

    @staticmethod
    def _merge_chunks(
        chunks: list[tuple[float, float]], target_count: int
    ) -> list[tuple[float, float]]:
        """Merge adjacent chunks down to target_count by grouping."""
        if target_count >= len(chunks):
            return chunks

        result: list[tuple[float, float]] = []
        per_group = len(chunks) / target_count

        for i in range(target_count):
            start_idx = int(i * per_group)
            end_idx = int((i + 1) * per_group) if i < target_count - 1 else len(chunks)
            result.append((chunks[start_idx][0], chunks[end_idx - 1][1]))

        return result

    @staticmethod
    def _distribute_sentences(
        sentences: list[str], chunks: list[tuple[float, float]]
    ) -> list[Segment]:
        """Distribute sentences across chunks proportionally by duration.

        Precondition: len(sentences) >= len(chunks).
        Every chunk gets at least one sentence.
        """
        total_duration = sum(end - start for start, end in chunks)
        result: list[Segment] = []
        sent_idx = 0

        for i, (start, end) in enumerate(chunks):
            chunk_dur = end - start
            proportion = chunk_dur / total_duration if total_duration > 0 else 1.0 / len(chunks)

            if i == len(chunks) - 1:
                assigned = sentences[sent_idx:]
                count = len(assigned)
            else:
                count = max(1, round(len(sentences) * proportion))
                count = min(count, len(sentences) - sent_idx - (len(chunks) - i - 1))
                count = max(1, count)
                assigned = sentences[sent_idx:sent_idx + count]

            result.append(Segment(
                idx=i, start=start, end=end,
                text_en=" ".join(assigned),
            ))
            sent_idx += count

        return result

    @staticmethod
    def _split_sentences(text: str, target_count: int = 0) -> list[str]:
        """Split text into sentences at sentence-ending punctuation.

        If the text has no sentence-ending punctuation (common with
        SenseVoiceSmall which may not add punctuation), split by commas
        or by a fixed word count to avoid one giant segment.
        """
        text = text.strip()
        if not text:
            return []

        parts = re.split(r'(?<=[.!?])\s+', text)
        parts = [p.strip() for p in parts if p.strip()]

        if len(parts) <= 1:
            parts = re.split(r'(?<=[,;])\s+', text)
            parts = [p.strip() for p in parts if p.strip()]

        if len(parts) <= 1:
            words = text.split()
            chunk_size = 15
            parts = []
            for i in range(0, len(words), chunk_size):
                parts.append(" ".join(words[i:i + chunk_size]))

        return parts if parts else [text]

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
