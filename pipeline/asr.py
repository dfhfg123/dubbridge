"""Stage 2: Speech-to-text transcription via SiliconFlow SenseVoiceSmall API.

Uses the SiliconFlow /v1/audio/transcriptions endpoint for high-accuracy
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
from pydub.silence import split_on_silence

from core.models import Segment, SegmentWord

logger = logging.getLogger(__name__)

# Silence segmentation defaults
MIN_SILENCE_LEN_MS = 500
SILENCE_THRESH_DBFS = -40
KEEP_SILENCE_MS = 200

# Fallback: if silence detection yields too few chunks, retry with relaxed params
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
        """Transcribe audio file into segments with timestamps.

        Args:
            audio_path: Path to 16kHz mono WAV file.

        Returns:
            List of Segment objects with English text and timing.
        """
        # Step 1: Call SiliconFlow ASR API for full text
        logger.info("Calling SiliconFlow ASR API (model=%s)...", self.model)
        full_text = await self._call_asr_api(audio_path)
        logger.info("ASR API returned %d characters", len(full_text))

        if not full_text.strip():
            logger.warning("ASR returned empty text, returning empty segments")
            return []

        # Step 2: Local silence segmentation for timestamps
        logger.info("Detecting silence boundaries in %s", audio_path)
        chunks = self._silence_segments(audio_path)
        logger.info("Detected %d audio chunks via silence", len(chunks))

        # Step 3: Align text to segments
        segments = self._align_text_to_chunks(full_text, chunks)
        logger.info("Aligned text into %d segments (%.1f seconds)",
                     len(segments), segments[-1].end if segments else 0)

        return segments

    async def _call_asr_api(self, audio_path: str) -> str:
        """Call SiliconFlow audio/transcriptions API and return recognized text."""
        url = f"{self.base_url}/v1/audio/transcriptions"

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
        """Detect silence-based chunk boundaries and return (start, end) tuples in seconds."""
        audio = AudioSegment.from_wav(audio_path)

        chunks = split_on_silence(
            audio,
            min_silence_len=MIN_SILENCE_LEN_MS,
            silence_thresh=SILENCE_THRESH_DBFS,
            keep_silence=KEEP_SILENCE_MS,
        )

        # If too few chunks (e.g. continuous speech), retry with relaxed params
        if len(chunks) <= 2 and len(audio) > 10000:
            logger.info("Only %d chunks detected, retrying with relaxed silence params", len(chunks))
            chunks = split_on_silence(
                audio,
                min_silence_len=MIN_SILENCE_LEN_MS_RELAXED,
                silence_thresh=SILENCE_THRESH_DBFS_RELAXED,
                keep_silence=KEEP_SILENCE_MS,
            )

        # If still too few or empty, treat entire audio as one chunk
        if not chunks:
            logger.warning("Silence detection yielded 0 chunks, using entire audio as one segment")
            duration_sec = len(audio) / 1000.0
            return [(0.0, round(duration_sec, 3))]

        # Convert chunk offsets to (start_sec, end_sec) tuples
        # split_on_silence returns non-silent chunks; we compute their
        # absolute positions by tracking cumulative silence + chunk durations.
        segments: list[tuple[float, float]] = []

        # We need to reconstruct positions. split_on_silence doesn't give us
        # absolute positions, so we detect silence regions ourselves.
        # Alternative: use pydub's detect_nonsilent which gives absolute boundaries.
        from pydub.silence import detect_nonsilent

        nonsilent = detect_nonsilent(
            audio,
            min_silence_len=MIN_SILENCE_LEN_MS,
            silence_thresh=SILENCE_THRESH_DBFS,
            keep_silence=KEEP_SILENCE_MS,
        )

        if len(nonsilent) <= 2 and len(audio) > 10000:
            nonsilent = detect_nonsilent(
                audio,
                min_silence_len=MIN_SILENCE_LEN_MS_RELAXED,
                silence_thresh=SILENCE_THRESH_DBFS_RELAXED,
                keep_silence=KEEP_SILENCE_MS,
            )

        if not nonsilent:
            duration_sec = len(audio) / 1000.0
            return [(0.0, round(duration_sec, 3))]

        for start_ms, end_ms in nonsilent:
            segments.append((round(start_ms / 1000.0, 3), round(end_ms / 1000.0, 3)))

        return segments

    def _align_text_to_chunks(
        self, full_text: str, chunks: list[tuple[float, float]]
    ) -> list[Segment]:
        """Align recognized text to audio chunks by sentence splitting.

        Strategy:
        - Split full_text into sentences at sentence-ending punctuation
        - If sentence count == chunk count: direct 1:1 mapping
        - If sentence count > chunk count: assign multiple sentences per chunk
          proportionally by estimated reading time
        - If sentence count < chunk count: merge adjacent chunks to match sentences
        """
        # Split text into sentences
        sentences = self._split_sentences(full_text)

        if not sentences:
            # Fallback: assign all text to first chunk
            if chunks:
                return [Segment(idx=0, start=chunks[0][0], end=chunks[0][1],
                                text_en=full_text)]
            return []

        if not chunks:
            return []

        # If roughly equal, do 1:1 mapping
        if len(sentences) == len(chunks):
            return [
                Segment(idx=i, start=chunks[i][0], end=chunks[i][1], text_en=sentences[i])
                for i in range(len(sentences))
            ]

        # Otherwise, distribute text proportionally to chunk durations
        segments = self._distribute_text(sentences, chunks)
        return segments

    def _distribute_text(
        self, sentences: list[str], chunks: list[tuple[float, float]]
    ) -> list[Segment]:
        """Distribute sentences across chunks proportionally by chunk duration."""
        total_duration = sum(end - start for start, end in chunks)
        total_chars = sum(len(s) for s in sentences)

        if total_duration <= 0 or total_chars == 0:
            # Fallback: equal distribution
            per_chunk = max(1, len(sentences) // len(chunks))
            segments = []
            sent_idx = 0
            for i, (start, end) in enumerate(chunks):
                count = per_chunk if i < len(chunks) - 1 else (len(sentences) - sent_idx)
                count = max(1, count)
                chunk_sentences = sentences[sent_idx:sent_idx + count]
                segments.append(Segment(
                    idx=i, start=start, end=end,
                    text_en=" ".join(chunk_sentences),
                ))
                sent_idx += count
            return segments

        # Compute how many characters each chunk should get
        result: list[Segment] = []
        sent_idx = 0

        for i, (start, end) in enumerate(chunks):
            chunk_dur = end - start
            # Proportional character budget for this chunk
            char_budget = int(total_chars * (chunk_dur / total_duration))
            # But ensure at least the proportional number of sentences
            min_sents = max(1, round(len(sentences) * (chunk_dur / total_duration)))

            # Collect sentences that fit the budget
            chunk_text_parts: list[str] = []
            used_chars = 0
            count = 0
            while sent_idx + count < len(sentences) and count < min_sents:
                chunk_text_parts.append(sentences[sent_idx + count])
                used_chars += len(sentences[sent_idx + count])
                count += 1

            # If we still have budget and more sentences, keep adding
            while (sent_idx + count < len(sentences) and
                   used_chars + len(sentences[sent_idx + count]) <= char_budget * 1.5):
                chunk_text_parts.append(sentences[sent_idx + count])
                used_chars += len(sentences[sent_idx + count])
                count += 1

            # If this is the last chunk, take all remaining sentences
            if i == len(chunks) - 1:
                remaining = sentences[sent_idx + count:]
                if remaining:
                    chunk_text_parts.extend(remaining)
                    count += len(remaining)

            result.append(Segment(
                idx=i, start=start, end=end,
                text_en=" ".join(chunk_text_parts),
            ))
            sent_idx += count

        # Handle any remaining sentences (append to last segment)
        if sent_idx < len(sentences):
            remaining_text = " ".join(sentences[sent_idx:])
            if result:
                result[-1] = Segment(
                    idx=result[-1].idx,
                    start=result[-1].start,
                    end=result[-1].end,
                    text_en=result[-1].text_en + " " + remaining_text,
                )

        return result

    @staticmethod
    def _split_sentences(text: str) -> list[str]:
        """Split text into sentences at sentence-ending punctuation."""
        # Split on sentence-ending punctuation followed by whitespace
        parts = re.split(r'(?<=[.!?])\s+', text.strip())
        # Filter empty parts
        sentences = [p.strip() for p in parts if p.strip()]
        return sentences

    async def extract_reference_audio(
        self, audio_path: str, segments: list[Segment]
    ) -> tuple[str, str]:
        """Extract a clean reference audio clip for voice cloning.

        Picks the longest continuous speech segment from the first few minutes.

        Args:
            audio_path: Path to source audio.
            segments: ASR segments to pick from.

        Returns:
            Tuple of (reference_audio_path, reference_text).
        """
        if not segments:
            raise ValueError("No segments to extract reference from")

        # Find the best segment for reference: prefer 10-30s, prefer earlier segments
        best = None
        best_score = -1
        for s in segments[:30]:  # Only look at first ~30 segments
            dur = s.duration
            if 8 <= dur <= 35:
                # Prefer segments in the 10-25s sweet spot
                score = 1.0 - abs(dur - 15) / 30
                if score > best_score:
                    best_score = score
                    best = s

        # Fallback: use first segment if none in ideal range
        if best is None:
            best = segments[0]
            # If it's too short, extend to a neighboring segment
            if best.duration < 5 and len(segments) > 1:
                end_time = min(segments[1].end, best.start + 20)
            else:
                end_time = best.end
        else:
            end_time = best.end

        start_time = max(0, best.start - 0.2)  # small buffer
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

        # Use the original English text as reference text
        ref_text = best.text_en

        logger.info("Reference audio extracted: %s (%.1fs, text: %.50s...)",
                     ref_path, end_time - start_time, ref_text)
        return ref_path, ref_text
