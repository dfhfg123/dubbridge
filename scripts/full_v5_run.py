"""Full run with TTS verification + retranslate loop + improved aligner.

New stage 5b: after TTS, measure real audio durations. For segments where
real TTS > slot + gap (would be truncated even with borrow), retranslate
with tighter budget and re-synthesize.
"""

import asyncio
import logging
import sys
import time
import io
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings
from pydub import AudioSegment
from pipeline.aligner import AudioAligner
from pipeline.asr import ASRTranscriber
from pipeline.composer import VideoComposer
from pipeline.fetcher import VideoFetcher
from pipeline.merger import merge_into_sentences
from pipeline.tts import CosyVoiceTTS
from pipeline.translator import DeepSeekTranslator

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("huggingface_hub").setLevel(logging.WARNING)
logging.getLogger("faster_whisper").setLevel(logging.WARNING)

logger = logging.getLogger("full")


async def measure_tts_durations(audio_segments: list[bytes]) -> list[float]:
    durations = []
    for audio_bytes in audio_segments:
        if not audio_bytes:
            durations.append(0.0)
            continue
        clip = AudioSegment.from_mp3(io.BytesIO(audio_bytes))
        durations.append(len(clip) / 1000.0)
    return durations


async def main():
    settings = get_settings()
    task_dir = settings.output_dir / "766c24e5239a"
    video_path = str(task_dir / "source.mp4")
    audio_path = str(task_dir / "audio_16k.wav")

    fetcher = VideoFetcher(settings.output_dir)
    asr = ASRTranscriber(model_size="base", device="cpu", compute_type="int8")
    translator = DeepSeekTranslator(
        api_key=settings.siliconflow_api_key,
        base_url=settings.siliconflow_base_url,
        model=settings.translation_model,
    )
    tts = CosyVoiceTTS(
        api_key=settings.siliconflow_api_key,
        base_url=settings.siliconflow_base_url,
        model=settings.tts_model,
    )
    aligner = AudioAligner()
    composer = VideoComposer(settings.output_dir)

    total_duration = await fetcher.get_duration(video_path)
    logger.info("Video: %.1fs", total_duration)

    t0 = time.time()
    logger.info("Stage 2: ASR...")
    raw_segments = await asr.transcribe(audio_path)
    logger.info("ASR done: %d raw segments in %.1fs", len(raw_segments), time.time() - t0)

    ref_path, ref_text = await asr.extract_reference_audio(audio_path, raw_segments)

    t0 = time.time()
    logger.info("Stage 2b: Merging segments into sentences...")
    segments = merge_into_sentences(raw_segments)
    logger.info("Merge done in %.1fs", time.time() - t0)

    t0 = time.time()
    logger.info("Stage 3: Translating %d sentences (length-controlled)...", len(segments))
    segments = await translator.translate(segments)
    logger.info("Translation done in %.1fs", time.time() - t0)

    t0 = time.time()
    logger.info("Stage 5: TTS %d sentences (preset voice)...", len(segments))
    audio_segments = await tts.synthesize_batch(
        segments, ref_path, ref_text, use_clone=False
    )
    logger.info("TTS done in %.1fs", time.time() - t0)

    # Stage 5b: Verify and retranslate overflowing segments
    t0 = time.time()
    logger.info("Stage 5b: Verifying TTS durations...")
    tts_durations = await measure_tts_durations(audio_segments)

    retranslate_indices = []
    for i, seg in enumerate(segments):
        if tts_durations[i] < 0.01:
            continue
        next_start = segments[i + 1].start if i + 1 < len(segments) else seg.end + 999
        available_gap = max(0.0, next_start - seg.end)
        slot_plus_half_gap = seg.duration + available_gap * 0.5
        if tts_durations[i] > slot_plus_half_gap:
            retranslate_indices.append(i)

    if retranslate_indices:
        logger.info("Stage 5b: %d segments overflow slot+0.5*gap, retranslating...",
                     len(retranslate_indices))
        for i in retranslate_indices:
            seg = segments[i]
            next_start = segments[i + 1].start if i + 1 < len(segments) else seg.end + 999
            available_gap = max(0.0, next_start - seg.end)
            budget = int((seg.duration + available_gap * 0.5) * 4.5)

            logger.info("  seg %d: tts=%.1fs, slot=%.1fs, gap=%.1fs, budget=%d chars (was %d)",
                        seg.idx, tts_durations[i], seg.duration, available_gap,
                        budget, len(seg.text_zh))

            await translator.retranslate_with_budget(seg, seg.duration + available_gap * 0.5)

            new_audio = await tts.synthesize(seg.text_zh, use_clone=False)
            audio_segments[i] = new_audio

            new_clip = AudioSegment.from_mp3(io.BytesIO(new_audio))
            new_dur = len(new_clip) / 1000.0
            logger.info("  seg %d: retranslated, new tts=%.1fs (was %.1fs)",
                        seg.idx, new_dur, tts_durations[i])
            tts_durations[i] = new_dur
    else:
        logger.info("Stage 5b: All segments fit, no retranslation needed")

    logger.info("Stage 5b done in %.1fs", time.time() - t0)

    t0 = time.time()
    logger.info("Stage 6: Aligning (gap-borrowing, no hard-trim)...")
    audio_track = aligner.align(audio_segments, segments, total_duration)
    logger.info("Alignment done in %.1fs", time.time() - t0)

    t0 = time.time()
    logger.info("Stage 7: Composing...")
    output_video = composer.compose(video_path, audio_track, "full_v5",
                                     segments=segments, burn_subtitles=True)
    output_srt = composer.export_srt(segments, "full_v5")
    logger.info("Composition done in %.1fs", time.time() - t0)

    logger.info("=" * 60)
    logger.info("FULL V5 RUN COMPLETE!")
    logger.info("  Output video: %s", output_video)
    logger.info("  Output SRT:   %s", output_srt)
    logger.info("  Sentences: %d (from %d raw)", len(segments), len(raw_segments))
    logger.info("  Retranslated: %d", len(retranslate_indices))
    logger.info("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
