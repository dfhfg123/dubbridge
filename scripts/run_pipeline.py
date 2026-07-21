"""M0 validation script — run the full pipeline on a test video.

Usage:
    python scripts/run_pipeline.py "https://www.youtube.com/watch?v=VIDEO_ID"
    python scripts/run_pipeline.py "https://www.youtube.com/watch?v=8nD5DeNGNHU"
"""

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

# Ensure project root is on path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings
from core.orchestrator import PipelineOrchestrator


def setup_logging(verbose: bool = False):
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


async def main(url: str):
    setup_logging(verbose=True)
    logger = logging.getLogger("m0")

    settings = get_settings()
    logger.info("Settings loaded:")
    logger.info("  Translation model: %s", settings.translation_model)
    logger.info("  TTS model: %s", settings.tts_model)
    logger.info("  Whisper: %s (%s/%s)", settings.whisper_model,
                settings.whisper_device, settings.whisper_compute_type)
    logger.info("  Output dir: %s", settings.output_dir_resolved)

    orchestrator = PipelineOrchestrator(settings)

    logger.info("=" * 60)
    logger.info("Starting pipeline for: %s", url)
    logger.info("=" * 60)

    result = await orchestrator.run(url)

    logger.info("=" * 60)
    if result.error:
        logger.error("PIPELINE FAILED: %s", result.error)
    else:
        logger.info("PIPELINE SUCCESS!")
        logger.info("  Output video: %s", result.output_video_path)
        logger.info("  Output SRT:   %s", result.output_srt_path)
        logger.info("  Duration: %.1fs", result.duration_sec)
        logger.info("  Segments: %d", len(result.segments))
        logger.info("  Timings:")
        for stage, dur in result.stage_timings.items():
            logger.info("    %s: %.1fs", stage, dur)
        logger.info("  Total processing time: %.1fs", sum(result.stage_timings.values()))

    # Save result summary as JSON
    result_file = settings.output_dir_resolved / result.task_id / "result.json"
    result_file.write_text(
        result.model_dump_json(indent=2), encoding="utf-8"
    )
    logger.info("Result saved to: %s", result_file)

    return 0 if not result.error else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the video dubbing pipeline on a test video")
    parser.add_argument("url", help="YouTube or other supported video URL")
    args = parser.parse_args()

    exit_code = asyncio.run(main(args.url))
    sys.exit(exit_code)
