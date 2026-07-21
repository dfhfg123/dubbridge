"""Application configuration — reads from .env via pydantic-settings."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration loaded from .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # SiliconFlow (primary platform: TTS + Translation)
    siliconflow_api_key: str = ""
    siliconflow_base_url: str = "https://api.siliconflow.cn/v1"

    # Models
    translation_model: str = "deepseek-ai/DeepSeek-V4-Flash"
    tts_model: str = "FunAudioLLM/CosyVoice2-0.5B"

    # ASR
    whisper_model: str = "large-v3"
    whisper_device: str = "cpu"  # Mac M-series: cpu with int8 quantization
    whisper_compute_type: str = "int8"  # int8 for CPU, float16 for GPU

    # Output
    output_dir: Path = Path("./outputs")

    # BizyAir (backup, unused in M0)
    bizyair_api_key: str = ""
    bizyair_base_url: str = "https://api.bizyair.cn/x/v1"

    @property
    def output_dir_resolved(self) -> Path:
        """Ensure output directory exists."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        return self.output_dir


def get_settings() -> Settings:
    """Get cached settings instance."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


_settings: Settings | None = None
