"""Full 150-segment run with sentence merging + overflow alignment."""

import asyncio
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings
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
    logger.info("Stage 3: Translating %d sentences...", len(segments))
    segments = await translator.translate(segments)
    logger.info("Translation done in %.1fs", time.time() - t0)

    t0 = time.time()
    logger.info("Stage 5: TTS %d sentences (preset voice)...", len(segments))
    audio_segments = await tts.synthesize_batch(
        segments, ref_path, ref_text, use_clone=False
    )
    logger.info("TTS done in %.1fs", time.time() - t0)

    t0 = time.time()
    logger.info("Stage 6: Aligning (overflow borrowing)...")
    audio_track = aligner.align(audio_segments, segments, total_duration)
    logger.info("Alignment done in %.1fs", time.time() - t0)

    t0 = time.time()
    logger.info("Stage 7: Composing...")
    output_video = composer.compose(video_path, audio_track, "full_v3")
    output_srt = composer.export_srt(segments, "full_v3")
    logger.info("Composition done in %.1fs", time.time() - t0)

    logger.info("=" * 60)
    logger.info("FULL V3 RUN COMPLETE!")
    logger.info("  Output video: %s", output_video)
    logger.info("  Output SRT:   %s", output_srt)
    logger.info("  Sentences: %d (from %d raw segments)", len(segments), len(raw_segments))
    logger.info("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
