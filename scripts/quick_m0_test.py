"""M0 quick validation — run only 5 segments through translate→TTS→align→compose.

Reuses the already-downloaded video from the previous full run.
Validates that the last 4 pipeline stages work end-to-end without bugs.

Usage:
    python scripts/quick_m0_test.py
"""

import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings
from core.models import Segment
from pipeline.aligner import AudioAligner
from pipeline.asr import ASRTranscriber
from pipeline.composer import VideoComposer
from pipeline.tts import CosyVoiceTTS
from pipeline.translator import DeepSeekTranslator

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("quick_m0")


async def main():
    settings = get_settings()

    # Reuse the already-downloaded video from previous run
    task_dir = settings.output_dir / "766c24e5239a"
    video_path = task_dir / "source.mp4"
    audio_path = task_dir / "audio_16k.wav"

    if not video_path.exists():
        logger.error("Previous run data not found at %s", task_dir)
        logger.error("Run the full pipeline first: python scripts/run_pipeline.py <url>")
        return 1

    # Stage 2: Re-run ASR but only keep first 5 segments
    logger.info("Stage 2: ASR (first 5 segments only)")
    asr = ASRTranscriber(model_size="base", device="cpu", compute_type="int8")
    all_segments = await asr.transcribe(str(audio_path))
    segments = all_segments[:5]
    for s in segments:
        logger.info("  seg %d [%.1f-%.1f]: %s", s.idx, s.start, s.end, s.text_en[:60])

    # Extract reference audio
    ref_path, ref_text = await asr.extract_reference_audio(str(audio_path), all_segments)
    logger.info("Reference: %s (%.50s...)", ref_path, ref_text)

    # Stage 3: Translate 5 segments
    logger.info("Stage 3: Translation (%d segments)", len(segments))
    translator = DeepSeekTranslator(
        api_key=settings.siliconflow_api_key,
        base_url=settings.siliconflow_base_url,
        model=settings.translation_model,
    )
    segments = await translator.translate(segments)
    for s in segments:
        logger.info("  seg %d zh: %s", s.idx, s.text_zh[:60] if s.text_zh else "NONE")

    # Stage 5: TTS
    use_clone = "--clone" in sys.argv
    logger.info("Stage 5: TTS (%d segments, mode=%s)", len(segments),
                "clone" if use_clone else "preset")
    tts = CosyVoiceTTS(
        api_key=settings.siliconflow_api_key,
        base_url=settings.siliconflow_base_url,
        model=settings.tts_model,
    )
    audio_segments = await tts.synthesize_batch(segments, ref_path, ref_text, use_clone=use_clone)
    for i, a in enumerate(audio_segments):
        logger.info("  audio %d: %d bytes", i, len(a))

    # Stage 6: Align
    logger.info("Stage 6: Alignment")
    aligner = AudioAligner()
    import subprocess
    dur_result = subprocess.run(
        ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
        capture_output=True, text=True,
    )
    total_duration = float(dur_result.stdout.strip())
    logger.info("  Video duration: %.1fs", total_duration)
    audio_track = aligner.align(audio_segments, segments, total_duration)
    logger.info("  Aligned track: %d bytes WAV", len(audio_track))

    # Stage 7: Compose
    logger.info("Stage 7: Composition")
    composer = VideoComposer(settings.output_dir)
    output_video = composer.compose(str(video_path), audio_track, "quick_m0")
    output_srt = composer.export_srt(segments, "quick_m0")

    logger.info("=" * 60)
    logger.info("M0 QUICK TEST PASSED!")
    logger.info("  Output video: %s", output_video)
    logger.info("  Output SRT:   %s", output_srt)
    logger.info("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
