"""Full 150-segment run using the already-downloaded video.

Reuses outputs/766c24e5239a/source.mp4 to avoid YouTube bot detection.
"""

import asyncio
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings
from core.models import PipelineResult
from pipeline.aligner import AudioAligner
from pipeline.asr import ASRTranscriber
from pipeline.composer import VideoComposer
from pipeline.fetcher import VideoFetcher
from pipeline.tts import CosyVoiceTTS
from pipeline.translator import DeepSeekTranslator

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("full_run")


async def main():
    settings = get_settings()

    task_id = "766c24e5239a"
    task_dir = settings.output_dir / task_id
    video_path = task_dir / "source.mp4"
    audio_path = task_dir / "audio_16k.wav"

    if not video_path.exists():
        logger.error("Video not found at %s. Run quick_m0_test.py first.", video_path)
        return 1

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

    total_duration = await fetcher.get_duration(str(video_path))
    logger.info("Video: %s (%.1fs)", video_path, total_duration)

    # Stage 2: ASR
    t0 = time.time()
    logger.info("Stage 2: ASR...")
    segments = await asr.transcribe(str(audio_path))
    logger.info("ASR done: %d segments in %.1fs", len(segments), time.time() - t0)

    ref_path, ref_text = await asr.extract_reference_audio(str(audio_path), segments)

    # Stage 3: Translate ALL segments
    t0 = time.time()
    logger.info("Stage 3: Translating %d segments...", len(segments))
    segments = await translator.translate(segments)
    logger.info("Translation done in %.1fs", time.time() - t0)

    # Stage 5: TTS ALL segments (preset voice by default)
    use_clone = "--clone" in sys.argv
    t0 = time.time()
    logger.info("Stage 5: TTS %d segments (mode=%s)...", len(segments),
                "clone" if use_clone else "preset")
    audio_segments = await tts.synthesize_batch(segments, ref_path, ref_text, use_clone=use_clone)
    logger.info("TTS done in %.1fs", time.time() - t0)

    # Stage 6: Align
    t0 = time.time()
    logger.info("Stage 6: Aligning...")
    audio_track = aligner.align(audio_segments, segments, total_duration)
    logger.info("Alignment done in %.1fs", time.time() - t0)

    # Stage 7: Compose
    t0 = time.time()
    logger.info("Stage 7: Composing...")
    output_video = composer.compose(str(video_path), audio_track, task_id)
    output_srt = composer.export_srt(segments, task_id)
    logger.info("Composition done in %.1fs", time.time() - t0)

    logger.info("=" * 60)
    logger.info("FULL RUN COMPLETE!")
    logger.info("  Output video: %s", output_video)
    logger.info("  Output SRT:   %s", output_srt)
    logger.info("  Segments: %d", len(segments))
    logger.info("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
