---
title: Dubbridge API
emoji: 🎬
colorFrom: blue
colorTo: purple
sdk: docker
app_port: 7860
pinned: false
---

# Dubbridge API

AI-powered video dubbing pipeline — translate and dub English educational videos into Chinese with time-aligned audio.

## API Endpoints

- `POST /api/tasks` — Submit a video URL for processing
- `GET /api/tasks/{task_id}` — Check task status
- `GET /api/tasks/{task_id}/download/video` — Download dubbed video
- `GET /api/tasks/{task_id}/download/srt` — Download subtitles
- `GET /api/health` — Health check
- `GET /docs` — Interactive API documentation (Swagger UI)

## Environment Secrets

Set these in your Space's Settings → Secrets:

- `SILICONFLOW_API_KEY` — **Required**. SiliconFlow API key for ASR, translation, and TTS models.
- `SILICONFLOW_BASE_URL` — Optional. Defaults to `https://api.siliconflow.cn/v1`.
- `ASR_MODEL` — Optional. Defaults to `FunAudioLLM/SenseVoiceSmall`.
- `TRANSLATION_MODEL` — Optional. Defaults to `deepseek-ai/DeepSeek-V4-Flash`.
- `TTS_MODEL` — Optional. Defaults to `FunAudioLLM/CosyVoice2-0.5B`.

## Tech Stack

- **ASR**: SiliconFlow SenseVoiceSmall (cloud API)
- **Translation**: DeepSeek-V4-Flash via SiliconFlow (isochrony-aware length control)
- **TTS**: CosyVoice2-0.5B via SiliconFlow (preset voice / voice cloning)
- **Alignment**: Gap-borrowing + audiostretchy (never trims TTS audio)
- **Composition**: FFmpeg with ASS subtitle burn-in + bilingual SRT export
