"""Core data models that flow through the entire pipeline."""

from __future__ import annotations

from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field


class SegmentStatus(str, Enum):
    """Processing status for a segment."""

    PENDING = "pending"
    OK = "ok"
    TO_RETRANSLATE = "to_retranslate"
    TO_STRETCH = "to_stretch"


class SegmentWord(BaseModel):
    """A single word with timing from ASR."""

    word: str
    start: float  # seconds
    end: float


class Segment(BaseModel):
    """A transcription segment — the atomic unit that flows through the pipeline.

    Each segment has a start/end timestamp from ASR, English text, and gets
    progressively enriched with Chinese translation, duration estimates, and
    status flags as it moves through the pipeline stages.
    """

    idx: int
    start: float  # seconds
    end: float
    text_en: str
    text_zh: str | None = None

    # Word-level timestamps (populated by ASR, used for reference audio extraction)
    words: list[SegmentWord] = Field(default_factory=list)

    # Duration estimation (populated by DurationEstimator — M1, placeholder in M0)
    est_zh_duration: float | None = None
    duration_ratio: float | None = None
    status: SegmentStatus = SegmentStatus.PENDING

    @property
    def duration(self) -> float:
        """Original segment duration in seconds."""
        return self.end - self.start


class PipelineResult(BaseModel):
    """Final output of a pipeline run."""

    task_id: str
    source_url: str
    duration_sec: float
    segments: list[Segment]
    reference_audio_path: str | None = None
    output_video_path: str | None = None
    output_srt_path: str | None = None
    stage_timings: dict[str, float] = Field(default_factory=dict)
    error: str | None = None


class TaskStatus(str, Enum):
    """Task-level status for the API layer."""

    QUEUED = "queued"
    FETCHING = "fetching"
    TRANSCRIBING = "transcribing"
    TRANSLATING = "translating"
    SYNTHESIZING = "synthesizing"
    ALIGNING = "aligning"
    COMPOSING = "composing"
    DONE = "done"
    FAILED = "failed"


# Type aliases for convenience
SegmentList = list[Segment]
AudioSegmentList = list[bytes]
