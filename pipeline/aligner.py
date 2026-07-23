"""Stage 6: Audio alignment — gap-borrowing, never trim TTS audio.

Core principle: TTS audio is sacred, never cut it. If it's longer than
the slot, borrow from the gap after. If no gap, stretch (speed up) but
only as last resort. Trim only at the very end of the entire track.
"""

from __future__ import annotations

import io
import logging
import tempfile
from pathlib import Path

import numpy as np
from audiostretchy.stretch import stretch_audio
from pydub import AudioSegment

from core.models import Segment

logger = logging.getLogger(__name__)

SAFE_RATIO_MIN = 0.5
SAFE_RATIO_MAX = 1.5
TARGET_SR = 24000


class AudioAligner:

    def align(
        self,
        audio_segments: list[bytes],
        segments: list[Segment],
        target_total_duration: float,
    ) -> bytes:
        if not audio_segments:
            return self._silence_to_wav_bytes(target_total_duration)

        tts_clips: list[AudioSegment | None] = []
        tts_durations: list[float] = []
        for audio_bytes in audio_segments:
            if not audio_bytes:
                tts_clips.append(None)
                tts_durations.append(0.0)
                continue
            clip = AudioSegment.from_mp3(io.BytesIO(audio_bytes))
            tts_clips.append(clip)
            tts_durations.append(len(clip) / 1000.0)

        plans = self._plan_slots(segments, tts_durations)

        track_samples: list[np.ndarray] = []
        current_pos = 0.0

        for i, seg in enumerate(segments):
            clip = tts_clips[i]
            p = plans[i]
            tts_dur = tts_durations[i]

            gap_before = seg.start - current_pos
            if gap_before > 0.001:
                track_samples.append(np.zeros(int(gap_before * TARGET_SR), dtype=np.float32))

            if clip is None or tts_dur < 0.01:
                track_samples.append(np.zeros(int(seg.duration * TARGET_SR), dtype=np.float32))
                current_pos = seg.end
                continue

            if p["action"] == "place":
                samples = self._to_float_samples(clip)
                if len(samples) < int(p["final_duration"] * TARGET_SR):
                    samples = np.pad(samples, (0, int(p["final_duration"] * TARGET_SR) - len(samples)))
                track_samples.append(samples)

            elif p["action"] == "borrow":
                samples = self._to_float_samples(clip)
                track_samples.append(samples)

            elif p["action"] == "stretch":
                samples = self._stretch_audio(clip, p["ratio"])
                track_samples.append(samples)

            current_pos = seg.start + p["effective_duration"]

        full_track = np.concatenate(track_samples)

        target_samples = int(target_total_duration * TARGET_SR)
        if len(full_track) < target_samples:
            full_track = np.pad(full_track, (0, target_samples - len(full_track)))
        else:
            fade = int(0.05 * TARGET_SR)
            if fade > 0 and len(full_track) > target_samples:
                ramp = np.linspace(1.0, 0.0, fade, dtype=np.float32)
                full_track[target_samples - fade:target_samples] *= ramp
            full_track = full_track[:target_samples]

        logger.info("Aligned audio: %.2f seconds (%d samples)",
                     len(full_track) / TARGET_SR, len(full_track))
        return self._float_to_wav_bytes(full_track)

    def _plan_slots(
        self, segments: list[Segment], tts_durations: list[float]
    ) -> list[dict]:
        plans: list[dict] = []
        n = len(segments)

        for i, seg in enumerate(segments):
            tts_dur = tts_durations[i]
            slot_dur = seg.duration

            if tts_dur < 0.01:
                plans.append({"action": "place", "final_duration": slot_dur,
                              "effective_duration": slot_dur})
                continue

            next_start = segments[i + 1].start if i + 1 < n else seg.end + 999
            available_gap = max(0.0, next_start - seg.end)
            diff = tts_dur - slot_dur

            if diff <= 0:
                plans.append({"action": "place", "final_duration": slot_dur,
                              "effective_duration": slot_dur})
                continue

            if diff <= available_gap:
                plans.append({"action": "borrow", "final_duration": tts_dur,
                              "effective_duration": tts_dur})
                continue

            ratio = slot_dur / tts_dur
            if ratio >= SAFE_RATIO_MIN:
                plans.append({"action": "stretch", "ratio": ratio,
                              "final_duration": slot_dur,
                              "effective_duration": slot_dur})
            else:
                borrow = min(available_gap, (tts_dur - slot_dur) * 0.5)
                effective = slot_dur + borrow
                ratio = effective / tts_dur
                ratio = max(SAFE_RATIO_MIN, min(SAFE_RATIO_MAX, ratio))
                plans.append({"action": "stretch", "ratio": ratio,
                              "final_duration": effective,
                              "effective_duration": effective})

        place_count = sum(1 for p in plans if p["action"] == "place")
        borrow_count = sum(1 for p in plans if p["action"] == "borrow")
        stretch_count = sum(1 for p in plans if p["action"] == "stretch")
        logger.info("Plan: %d place, %d borrow, %d stretch",
                     place_count, borrow_count, stretch_count)
        return plans

    def _to_float_samples(self, audio: AudioSegment) -> np.ndarray:
        samples = np.array(audio.get_array_of_samples(), dtype=np.float32) / (2**15)
        if audio.frame_rate != TARGET_SR:
            samples = self._resample(samples, audio.frame_rate, TARGET_SR)
        return samples

    def _stretch_audio(self, audio: AudioSegment, ratio: float) -> np.ndarray:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f_in:
            audio.export(f_in.name, format="wav")
            in_path = f_in.name
        out_path = in_path.replace(".wav", "_stretched.wav")
        stretch_audio(in_path, out_path, ratio=ratio, sample_rate=TARGET_SR)
        stretched = AudioSegment.from_wav(out_path)
        samples = np.array(stretched.get_array_of_samples(), dtype=np.float32) / (2**15)
        Path(in_path).unlink(missing_ok=True)
        Path(out_path).unlink(missing_ok=True)
        return samples

    @staticmethod
    def _resample(samples: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
        if orig_sr == target_sr:
            return samples
        ratio = target_sr / orig_sr
        n_samples = int(len(samples) * ratio)
        indices = np.linspace(0, len(samples) - 1, n_samples)
        return np.interp(indices, np.arange(len(samples)), samples).astype(np.float32)

    @staticmethod
    def _float_to_wav_bytes(samples: np.ndarray) -> bytes:
        samples = np.clip(samples, -1.0, 1.0)
        int_samples = (samples * 32767).astype(np.int16)
        audio = AudioSegment(
            int_samples.tobytes(),
            frame_rate=TARGET_SR,
            sample_width=2,
            channels=1,
        )
        buf = io.BytesIO()
        audio.export(buf, format="wav")
        return buf.getvalue()

    @staticmethod
    def _silence_to_wav_bytes(duration: float) -> bytes:
        samples = np.zeros(int(duration * TARGET_SR), dtype=np.float32)
        return AudioAligner._float_to_wav_bytes(samples)
