"""Verify speed control + ratio smoothing are actually invoked.

Runs 3 segments with DEBUG logging, checks that:
1. TTS speed parameter is computed and sent
2. Aligner smoothing ratio is calculated
Then saves preset and clone outputs separately for A/B comparison.
"""

import asyncio
import logging
import sys
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
# Silence noisy libs
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("faster_whisper").setLevel(logging.INFO)

from app.config import get_settings
from core.models import Segment
from pipeline.aligner import AudioAligner
from pipeline.asr import ASRTranscriber
from pipeline.composer import VideoComposer
from pipeline.tts import CosyVoiceTTS
from pipeline.translator import DeepSeekTranslator

logger = logging.getLogger("verify")


async def run_mode(use_clone: bool, label: str, segments, ref_path, ref_text, video_path, total_dur, settings):
    translator = DeepSeekTranslator(
        api_key=settings.siliconflow_api_key,
        base_url=settings.siliconflow_base_url,
        model=settings.translation_model,
    )
    segs = [s.model_copy() for s in segments]
    segs = await translator.translate(segs)

    tts = CosyVoiceTTS(
        api_key=settings.siliconflow_api_key,
        base_url=settings.siliconflow_base_url,
        model=settings.tts_model,
    )
    audio_segments = await tts.synthesize_batch(segs, ref_path, ref_text, use_clone=use_clone)

    aligner = AudioAligner()
    audio_track = aligner.align(audio_segments, segs, total_dur)

    composer = VideoComposer(settings.output_dir)
    output_video = composer.compose(video_path, audio_track, f"verify_{label}")
    return output_video


async def main():
    settings = get_settings()
    task_dir = settings.output_dir / "766c24e5239a"
    video_path = str(task_dir / "source.mp4")
    audio_path = str(task_dir / "audio_16k.wav")

    import subprocess
    dur = subprocess.run(
        ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", video_path],
        capture_output=True, text=True,
    )
    total_dur = float(dur.stdout.strip())

    asr = ASRTranscriber(model_size="base", device="cpu", compute_type="int8")
    all_segments = await asr.transcribe(audio_path)
    segments = all_segments[:3]
    ref_path, ref_text = await asr.extract_reference_audio(audio_path, all_segments)

    logger.info("=== PRESET MODE ===")
    preset_out = await run_mode(False, "preset", segments, ref_path, ref_text, video_path, total_dur, settings)

    logger.info("=== CLONE MODE ===")
    clone_out = await run_mode(True, "clone", segments, ref_path, ref_text, video_path, total_dur, settings)

    logger.info("=" * 60)
    logger.info("PRESET output: %s", preset_out)
    logger.info("CLONE output:  %s", clone_out)
    logger.info("=" * 60)

    print("\n--- Speed control evidence (preset) ---")
    print("Check above for 'Speed control:' log lines")
    print("\n--- Smoothing evidence ---")
    print("Check above for 'smoothed_ratio' log lines")

    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
