"""Pipeline orchestrator — chains all stages end-to-end.

Full pipeline: fetch → merge → translate → TTS → verify+retranslate → align → compose
"""

from __future__ import annotations

import io
import logging
import time
import uuid

from app.config import Settings
from core.models import PipelineResult, Segment, TaskStatus
from pipeline.aligner import AudioAligner
from pipeline.asr import ASRTranscriber
from pipeline.composer import VideoComposer
from pipeline.fetcher import VideoFetcher
from pipeline.tts import CosyVoiceTTS
from pipeline.translator import DeepSeekTranslator

logger = logging.getLogger(__name__)

CHARS_PER_SEC = 5.0


class PipelineOrchestrator:
    """Coordinates the full video dubbing pipeline."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.fetcher = VideoFetcher(settings.output_dir)
        self.asr = ASRTranscriber(
            api_key=settings.siliconflow_api_key,
            base_url=settings.siliconflow_base_url,
            model=settings.asr_model,
        )
        self.translator = DeepSeekTranslator(
            api_key=settings.siliconflow_api_key,
            base_url=settings.siliconflow_base_url,
            model=settings.translation_model,
        )
        self.tts = CosyVoiceTTS(
            api_key=settings.siliconflow_api_key,
            base_url=settings.siliconflow_base_url,
            model=settings.tts_model,
        )
        self.aligner = AudioAligner()
        self.composer = VideoComposer(settings.output_dir)

    async def run(
        self,
        url: str,
        task_id: str | None = None,
        use_clone: bool = False,
        on_status: callable | None = None,
    ) -> PipelineResult:
        """Run the full pipeline on a video URL.

        Args:
            url: Video URL (YouTube or other supported by yt-dlp).
            task_id: Optional task ID. Auto-generated if None.
            use_clone: If True, use voice cloning; if False, preset voice.
            on_status: Optional callback called with TaskStatus on each stage.
        """
        if task_id is None:
            task_id = uuid.uuid4().hex[:12]

        def _status(stage: TaskStatus):
            if on_status:
                on_status(stage)

        result = PipelineResult(
            task_id=task_id,
            source_url=url,
            duration_sec=0.0,
            segments=[],
        )

        timings: dict[str, float] = {}

        try:
            # Stage 1: Fetch
            t0 = time.time()
            _status(TaskStatus.FETCHING)
            logger.info("[%s] Stage 1: Fetching video...", task_id)
            video_path, audio_path = await self.fetcher.fetch(url, task_id)
            total_duration = await self.fetcher.get_duration(video_path)
            result.duration_sec = total_duration
            timings["fetch"] = time.time() - t0
            logger.info("[%s] Fetch done: %.1fs video in %.1fs",
                        task_id, total_duration, timings["fetch"])

            # Stage 2: ASR
            t0 = time.time()
            _status(TaskStatus.TRANSCRIBING)
            logger.info("[%s] Stage 2: ASR...", task_id)
            raw_segments = await self.asr.transcribe(audio_path)
            timings["asr"] = time.time() - t0
            logger.info("[%s] ASR done: %d raw segments in %.1fs",
                        task_id, len(raw_segments), timings["asr"])
            if raw_segments:
                for s in raw_segments[:5]:
                    logger.info("[%s]   seg %d: [%.1f-%.1f] '%.80s'",
                                task_id, s.idx, s.start, s.end, s.text_en)
                if len(raw_segments) > 5:
                    logger.info("[%s]   ... and %d more segments", task_id, len(raw_segments) - 5)

            # Stage 2b: Reference extraction (no merge — ASR segments are already right size)
            ref_path, ref_text = await self.asr.extract_reference_audio(audio_path, raw_segments)
            result.reference_audio_path = ref_path
            segments = raw_segments

            logger.info("[%s] Using %d ASR segments directly (no merge needed)", task_id, len(segments))
            if segments:
                avg_dur = sum(s.duration for s in segments) / len(segments)
                max_dur = max(s.duration for s in segments)
                logger.info("[%s] Segment stats: avg=%.1fs, max=%.1fs", task_id, avg_dur, max_dur)

            # Stage 3: Translation (length-controlled)
            t0 = time.time()
            _status(TaskStatus.TRANSLATING)
            logger.info("[%s] Stage 3: Translating %d sentences...", task_id, len(segments))
            segments = await self.translator.translate(segments)
            timings["translate"] = time.time() - t0
            logger.info("[%s] Translation done in %.1fs", task_id, timings["translate"])

            # Stage 5: TTS
            t0 = time.time()
            _status(TaskStatus.SYNTHESIZING)
            effective_use_clone = use_clone
            if use_clone and (not ref_path or not ref_text):
                logger.warning("[%s] Clone mode requested but reference is empty "
                               "(ref_path=%s, ref_text len=%d), falling back to preset",
                               task_id, bool(ref_path), len(ref_text or ""))
                effective_use_clone = False
            logger.info("[%s] Stage 5: TTS (mode=%s)...", task_id,
                        "clone" if effective_use_clone else "preset")
            audio_segments = await self.tts.synthesize_batch(
                segments, ref_path, ref_text, use_clone=effective_use_clone
            )
            timings["tts"] = time.time() - t0
            logger.info("[%s] TTS done in %.1fs", task_id, timings["tts"])

            # Stage 5b: Verify + retranslate overflows
            t0 = time.time()
            logger.info("[%s] Stage 5b: Verifying TTS durations...", task_id)
            retranslated = await self._verify_and_retranslate(
                segments, audio_segments
            )
            timings["verify"] = time.time() - t0
            logger.info("[%s] Verify done: %d retranslated in %.1fs",
                        task_id, retranslated, timings["verify"])

            # Stage 6: Align
            t0 = time.time()
            _status(TaskStatus.ALIGNING)
            logger.info("[%s] Stage 6: Aligning...", task_id)
            audio_track = self.aligner.align(audio_segments, segments, total_duration)
            timings["align"] = time.time() - t0
            logger.info("[%s] Alignment done in %.1fs", task_id, timings["align"])

            # Stage 7: Compose
            t0 = time.time()
            _status(TaskStatus.COMPOSING)
            logger.info("[%s] Stage 7: Composing...", task_id)
            output_video = self.composer.compose(
                video_path, audio_track, task_id,
                segments=segments, keep_original_volume=0.0, burn_subtitles=True,
            )
            output_srt = self.composer.export_srt(segments, task_id, bilingual=True)
            timings["compose"] = time.time() - t0
            logger.info("[%s] Composition done in %.1fs", task_id, timings["compose"])

            result.segments = segments
            result.output_video_path = output_video
            result.output_srt_path = output_srt
            result.stage_timings = timings

            total_time = sum(timings.values())
            logger.info("[%s] Pipeline complete! Total: %.1fs", task_id, total_time)
            for stage, dur in timings.items():
                logger.info("[%s]   %s: %.1fs", task_id, stage, dur)

            _status(TaskStatus.DONE)
            return result

        except Exception as e:
            logger.exception("[%s] Pipeline failed", task_id)
            result.error = str(e)
            result.stage_timings = timings
            _status(TaskStatus.FAILED)
            return result

    async def _verify_and_retranslate(
        self, segments: list[Segment], audio_segments: list[bytes]
    ) -> int:
        """Check TTS durations; retranslate segments that overflow slot + 0.5*gap."""
        from pydub import AudioSegment as _AS

        tts_durations: list[float] = []
        for audio_bytes in audio_segments:
            if not audio_bytes:
                tts_durations.append(0.0)
                continue
            clip = _AS.from_mp3(io.BytesIO(audio_bytes))
            tts_durations.append(len(clip) / 1000.0)

        retranslate_indices: list[int] = []
        for i, seg in enumerate(segments):
            if tts_durations[i] < 0.01:
                continue
            next_start = segments[i + 1].start if i + 1 < len(segments) else seg.end + 999
            available_gap = max(0.0, next_start - seg.end)
            threshold = seg.duration + available_gap * 0.5
            if tts_durations[i] > threshold:
                retranslate_indices.append(i)

        for i in retranslate_indices:
            seg = segments[i]
            next_start = segments[i + 1].start if i + 1 < len(segments) else seg.end + 999
            available_gap = max(0.0, next_start - seg.end)
            budget_dur = seg.duration + available_gap * 0.5

            logger.info("  seg %d: tts=%.1fs, slot=%.1fs, gap=%.1fs → retranslating",
                        seg.idx, tts_durations[i], seg.duration, available_gap)

            await self.translator.retranslate_with_budget(seg, budget_dur)
            new_audio = await self.tts.synthesize(seg.text_zh, use_clone=False)
            audio_segments[i] = new_audio

            new_clip = _AS.from_mp3(io.BytesIO(new_audio))
            new_dur = len(new_clip) / 1000.0
            logger.info("  seg %d: retranslated, new tts=%.1fs", seg.idx, new_dur)

        return len(retranslate_indices)
