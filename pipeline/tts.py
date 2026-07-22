"""Stage 5: Text-to-Speech synthesis via CosyVoice2.

Two voice modes:
  - preset (default): standard Chinese voice for clear pronunciation
  - clone: zero-shot voice cloning from source video speaker

Speed control uses a global uniform factor (direction B) rather than
per-segment speed, eliminating the "fast/slow jitter" problem.
"""

from __future__ import annotations

import logging
from pathlib import Path

import httpx

from core.models import Segment

logger = logging.getLogger(__name__)

TTS_ENDPOINT = "/audio/speech"
DEFAULT_PRESET_VOICE = "FunAudioLLM/CosyVoice2-0.5B:alex"
CHARS_PER_SEC = 5.0


class CosyVoiceTTS:
    """Synthesizes Chinese speech with preset voice or voice cloning."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str = "FunAudioLLM/CosyVoice2-0.5B",
        preset_voice: str = DEFAULT_PRESET_VOICE,
    ):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.preset_voice = preset_voice
        self._clone_ref_b64: str | None = None
        self._clone_ref_text: str | None = None
        self._global_speed: float = 1.0

    @staticmethod
    def _file_to_base64(path: str) -> str:
        import base64
        data = Path(path).read_bytes()
        b64 = base64.b64encode(data).decode("utf-8")
        return f"data:audio/wav;base64,{b64}"

    def set_clone_reference(self, reference_audio_path: str, reference_text: str) -> None:
        self._clone_ref_b64 = self._file_to_base64(reference_audio_path)
        self._clone_ref_text = reference_text
        logger.info("Voice clone reference set: %.50s...", reference_text)

    def compute_global_speed(self, segments: list[Segment]) -> float:
        """Compute a single uniform speed factor across all segments.

        global_speed = sum(natural_tts_duration) / sum(slot_duration)

        With length-controlled translation, natural TTS duration should
        be close to slot duration, so global_speed stays near 1.0.
        All segments use this same speed → no per-segment jitter.
        """
        total_natural = 0.0
        total_slots = 0.0
        for seg in segments:
            if not seg.text_zh:
                continue
            total_natural += len(seg.text_zh) / CHARS_PER_SEC
            total_slots += seg.duration

        if total_slots < 0.1 or total_natural < 0.1:
            self._global_speed = 1.0
        else:
            self._global_speed = max(0.5, min(2.0, total_natural / total_slots))

        logger.info("Global speed factor: %.3f (natural=%.1fs, slots=%.1fs)",
                     self._global_speed, total_natural, total_slots)
        return self._global_speed

    async def synthesize(
        self,
        text: str,
        use_clone: bool = False,
    ) -> bytes:
        payload: dict = {
            "model": self.model,
            "input": text,
            "response_format": "mp3",
            "stream": False,
        }

        payload["speed"] = round(self._global_speed, 3)

        if use_clone and self._clone_ref_b64:
            payload["references"] = [
                {
                    "audio": self._clone_ref_b64,
                    "text": self._clone_ref_text,
                }
            ]
        else:
            payload["voice"] = self.preset_voice

        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{self.base_url}{TTS_ENDPOINT}",
                json=payload,
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
            response.raise_for_status()
            return response.content

    async def synthesize_batch(
        self,
        segments: list[Segment],
        reference_audio_path: str | None = None,
        reference_text: str | None = None,
        use_clone: bool = False,
    ) -> list[bytes]:
        if use_clone:
            if not reference_audio_path or not reference_text:
                raise ValueError("Clone mode requires reference_audio_path and reference_text")
            self.set_clone_reference(reference_audio_path, reference_text)
            logger.info("TTS mode: voice cloning")
        else:
            logger.info("TTS mode: preset voice (%s)", self.preset_voice)

        self.compute_global_speed(segments)

        audio_segments: list[bytes] = []
        total = len(segments)

        for i, seg in enumerate(segments):
            if not seg.text_zh or not seg.text_zh.strip():
                logger.warning("Segment %d has no Chinese text, skipping TTS", seg.idx)
                audio_segments.append(b"")
                continue

            try:
                logger.info("TTS [%d/%d] seg %d: %.50s...",
                            i + 1, total, seg.idx, seg.text_zh)
                audio_bytes = await self.synthesize(seg.text_zh, use_clone=use_clone)
                audio_segments.append(audio_bytes)
            except Exception as e:
                logger.error("TTS failed for segment %d: %s", seg.idx, e)
                audio_segments.append(b"")

        logger.info("TTS complete: %d/%d segments synthesized (global speed=%.3f)",
                     sum(1 for a in audio_segments if a), total, self._global_speed)
        return audio_segments
