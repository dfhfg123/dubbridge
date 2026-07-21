"""Stage 2: Speech-to-text transcription with faster-whisper.

M0: Uses faster-whisper large-v3 with segment-level timestamps.
M1: Will add WhisperX for word-level alignment (<100ms precision).
"""

from __future__ import annotations

import logging

from faster_whisper import WhisperModel
from tqdm import tqdm

from core.models import Segment, SegmentWord

logger = logging.getLogger(__name__)


class ASRTranscriber:
    """Transcribes audio into timed segments using faster-whisper."""

    def __init__(
        self,
        model_size: str = "large-v3",
        device: str = "cpu",
        compute_type: str = "int8",
    ):
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self._model: WhisperModel | None = None

    def _get_model(self) -> WhisperModel:
        """Lazy-load the whisper model (first call downloads weights)."""
        if self._model is None:
            logger.info("Loading whisper model '%s' (device=%s, compute=%s)",
                        self.model_size, self.device, self.compute_type)
            self._model = WhisperModel(
                self.model_size,
                device=self.device,
                compute_type=self.compute_type,
            )
        return self._model

    async def transcribe(self, audio_path: str) -> list[Segment]:
        """Transcribe audio file into segments with timestamps.

        Args:
            audio_path: Path to 16kHz mono WAV file.

        Returns:
            List of Segment objects with English text and timing.
        """
        model = self._get_model()

        logger.info("Transcribing %s", audio_path)
        # beam_size=5 gives good accuracy; VAD filter removes silence
        segments_gen, info = model.transcribe(
            audio_path,
            beam_size=5,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=500),
            word_timestamps=True,
        )

        logger.info("Detected language: %s (%.1f%% probability)",
                     info.language, info.language_probability * 100)

        segments: list[Segment] = []
        for idx, seg in enumerate(segments_gen):
            words = []
            if seg.words:
                words = [
                    SegmentWord(word=w.word, start=w.start, end=w.end)
                    for w in seg.words
                ]

            segment = Segment(
                idx=idx,
                start=round(seg.start, 3),
                end=round(seg.end, 3),
                text_en=seg.text.strip(),
                words=words,
            )
            segments.append(segment)

        logger.info("Transcription complete: %d segments, %.1f seconds",
                     len(segments), segments[-1].end if segments else 0)

        return segments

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
        import subprocess
        from pathlib import Path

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
