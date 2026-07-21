"""API request/response schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CreateTaskRequest(BaseModel):
    url: str = Field(..., description="Video URL (YouTube or other yt-dlp supported)")
    use_clone: bool = Field(False, description="Use voice cloning instead of preset voice")


class CreateTaskResponse(BaseModel):
    task_id: str
    status: str
    url: str


class TaskStatusResponse(BaseModel):
    task_id: str
    status: str
    url: str
    duration_sec: float | None = None
    segments_count: int | None = None
    output_video: str | None = None
    output_srt: str | None = None
    error: str | None = None
    stage_timings: dict[str, float] = {}
    created_at: float
    updated_at: float


class HealthResponse(BaseModel):
    status: str = "ok"
    active_tasks: int
