#!/usr/bin/env python3
"""Local diagnostic: run pipeline on a short video and dump all intermediate data.

Usage: .venv/bin/python3 scripts/diagnose.py <YOUTUBE_URL>
"""

import asyncio
import json
import logging
import sys
import os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# Load .env
for line in open(".env"):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
    stream=sys.stdout,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

from app.config import Settings
from pipeline.asr import ASRTranscriber
from pipeline.translator import DeepSeekTranslator
from pipeline.tts import CosyVoiceTTS
from pipeline.aligner import AudioAligner
from pipeline.fetcher import VideoFetcher
from pydub import AudioSegment
import io

async def main(url: str):
    settings = Settings()
    out_dir = Path("./outputs/diag_test")
    out_dir.mkdir(parents=True, exist_ok=True)

    fetcher = VideoFetcher(out_dir)
    asr = ASRTranscriber(
        api_key=settings.siliconflow_api_key,
        base_url=settings.siliconflow_base_url,
        model=settings.asr_model,
    )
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

    # === Stage 1: Fetch ===
    print("\n" + "="*60)
    print("STAGE 1: FETCH")
    print("="*60)
    video_path, audio_path = await fetcher.fetch(url, "diag_test")
    total_duration = await fetcher.get_duration(video_path)
    print(f"Video: {video_path}")
    print(f"Audio: {audio_path}")
    print(f"Duration: {total_duration:.1f}s")

    # === Stage 2: ASR ===
    print("\n" + "="*60)
    print("STAGE 2: ASR (per-segment API calls)")
    print("="*60)
    raw_segments = await asr.transcribe(audio_path)

    print(f"\n--- ASR Results: {len(raw_segments)} segments ---")
    for s in raw_segments:
        print(f"  seg {s.idx:3d} | [{s.start:7.2f} - {s.end:7.2f}] dur={s.duration:6.2f}s | {s.text_en[:100]}")

    if not raw_segments:
        print("ERROR: No segments produced!")
        return

    avg_dur = sum(s.duration for s in raw_segments) / len(raw_segments)
    max_dur = max(s.duration for s in raw_segments)
    min_dur = min(s.duration for s in raw_segments)
    print(f"\nSegment stats: count={len(raw_segments)}, avg={avg_dur:.1f}s, min={min_dur:.1f}s, max={max_dur:.1f}s")

    # === Stage 2b: Reference ===
    print("\n" + "="*60)
    print("STAGE 2b: REFERENCE EXTRACTION")
    print("="*60)
    ref_path, ref_text = await asr.extract_reference_audio(audio_path, raw_segments)
    print(f"Reference: {ref_path}")
    print(f"Ref text: {ref_text[:100]}")

    # === Stage 3: Translation ===
    print("\n" + "="*60)
    print("STAGE 3: TRANSLATION")
    print("="*60)
    segments = raw_segments  # No merge
    segments = await translator.translate(segments)

    print(f"\n--- Translation Results ---")
    for s in segments:
        zh = s.text_zh or "(None)"
        en_len = len(s.text_en)
        zh_len = len(s.text_zh) if s.text_zh else 0
        target = int(s.duration * 5)
        print(f"  seg {s.idx:3d} | slot={s.duration:5.2f}s | en={en_len:4d}c zh={zh_len:4d}c target={target:4d}c | {zh[:80]}")

    # === Stage 5: TTS ===
    print("\n" + "="*60)
    print("STAGE 5: TTS")
    print("="*60)
    audio_segments = await tts.synthesize_batch(segments, ref_path, ref_text, use_clone=False)

    print(f"\n--- TTS Results ---")
    tts_durs = []
    for i, (seg, audio_bytes) in enumerate(zip(segments, audio_segments)):
        if audio_bytes:
            clip = AudioSegment.from_mp3(io.BytesIO(audio_bytes))
            dur = len(clip) / 1000.0
            tts_durs.append(dur)
            ratio = dur / seg.duration if seg.duration > 0 else 0
            status = "OK" if ratio <= 1.1 else ("STRETCH" if ratio <= 2.0 else "OVERFLOW")
            print(f"  seg {seg.idx:3d} | slot={seg.duration:5.2f}s tts={dur:5.2f}s ratio={ratio:.2f} {status}")
        else:
            tts_durs.append(0.0)
            print(f"  seg {seg.idx:3d} | slot={seg.duration:5.2f}s tts=  empty (skipped)")

    total_tts = sum(d for d in tts_durs if d > 0)
    total_slots = sum(s.duration for s in segments)
    print(f"\nTTS total: {total_tts:.1f}s, Slots total: {total_slots:.1f}s, Ratio: {total_tts/total_slots:.2f}")

    # === Stage 6: Align ===
    print("\n" + "="*60)
    print("STAGE 6: ALIGN")
    print("="*60)
    audio_track = aligner.align(audio_segments, segments, total_duration)
    print(f"Final audio track: {len(audio_track)} bytes")

    # === Summary ===
    print("\n" + "="*60)
    print("SUMMARY")
    print("="*60)
    print(f"Video duration: {total_duration:.1f}s")
    print(f"ASR segments:   {len(raw_segments)}")
    print(f"Avg seg dur:    {avg_dur:.1f}s")
    print(f"TTS speed:      {tts._global_speed:.3f}")
    print(f"TTS total:      {total_tts:.1f}s")
    print(f"Slots total:    {total_slots:.1f}s")
    overflow_count = sum(1 for d, s in zip(tts_durs, segments) if d > s.duration * 1.1)
    print(f"Overflow segs:  {overflow_count}/{len(segments)}")

    # Save SRT for inspection
    from pipeline.composer import VideoComposer
    composer = VideoComposer(out_dir)
    srt_path = composer.export_srt(segments, "diag_test", bilingual=True)
    print(f"\nSRT saved to: {srt_path}")
    print("\n--- SRT content (first 2000 chars) ---")
    print(Path(srt_path).read_text()[:2000])


if __name__ == "__main__":
    url = sys.argv[1] if len(sys.argv) > 1 else "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    print(f"Running diagnostic on: {url}")
    asyncio.run(main(url))
