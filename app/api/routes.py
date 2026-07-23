"""API routes for video dubbing tasks."""

from __future__ import annotations

import asyncio
import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from app.api.schemas import (
    CreateTaskRequest,
    CreateTaskResponse,
    HealthResponse,
    TaskStatusResponse,
)
from app.config import get_settings
from app.task_store import task_store
from core.models import TaskStatus
from core.orchestrator import PipelineOrchestrator

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


@router.get("/health", response_model=HealthResponse)
async def health():
    return HealthResponse(active_tasks=task_store.active_count())


@router.post("/tasks", response_model=CreateTaskResponse, status_code=202)
async def create_task(
    req: CreateTaskRequest, bg: BackgroundTasks
):
    task_id = uuid.uuid4().hex[:12]
    task_store.create(task_id, req.url)

    bg.add_task(_run_pipeline, task_id, req.url, req.use_clone)

    return CreateTaskResponse(task_id=task_id, status="queued", url=req.url)


@router.get("/tasks/{task_id}", response_model=TaskStatusResponse)
async def get_task(task_id: str):
    record = task_store.get(task_id)
    if not record:
        raise HTTPException(status_code=404, detail="Task not found")

    return TaskStatusResponse(
        task_id=record.task_id,
        status=record.status.value,
        url=record.url,
        duration_sec=record.duration_sec,
        segments_count=record.segments_count,
        output_video=f"/api/tasks/{task_id}/download/video" if record.output_video else None,
        output_srt=f"/api/tasks/{task_id}/download/srt" if record.output_srt else None,
        error=record.error,
        stage_timings=record.stage_timings,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


@router.get("/tasks/{task_id}/debug")
async def debug_task(task_id: str):
    """Return detailed segment info for debugging."""
    import json
    settings = get_settings()
    task_dir = settings.output_dir / task_id
    srt_path = task_dir / "subtitles.srt"
    if srt_path.exists():
        srt_content = srt_path.read_text(encoding="utf-8")
        return JSONResponse({"task_id": task_id, "srt": srt_content[:5000]})
    return JSONResponse({"task_id": task_id, "error": "No SRT found"})


@router.get("/tasks/{task_id}/download/{file_type}")
async def download_file(task_id: str, file_type: str):
    record = task_store.get(task_id)
    if not record:
        raise HTTPException(status_code=404, detail="Task not found")
    if record.status != TaskStatus.DONE:
        raise HTTPException(status_code=409, detail=f"Task not done (status={record.status.value})")

    if file_type == "video":
        path = record.output_video
        filename = f"{task_id}_dubbed.mp4"
        media_type = "video/mp4"
    elif file_type == "srt":
        path = record.output_srt
        filename = f"{task_id}_subtitles.srt"
        media_type = "application/x-subrip"
    else:
        raise HTTPException(status_code=400, detail="file_type must be 'video' or 'srt'")

    if not path or not Path(path).exists():
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(path, media_type=media_type, filename=filename)


def _run_pipeline(task_id: str, url: str, use_clone: bool):
    """Background task wrapper — runs the async pipeline in a new event loop."""
    asyncio.run(_run_pipeline_async(task_id, url, use_clone))


async def _run_pipeline_async(task_id: str, url: str, use_clone: bool):
    settings = get_settings()
    orchestrator = PipelineOrchestrator(settings)

    def on_status(status: TaskStatus):
        task_store.update(task_id, status=status)

    result = await orchestrator.run(url, task_id, use_clone=use_clone, on_status=on_status)

    if result.error:
        task_store.update(task_id, status=TaskStatus.FAILED, error=result.error)
    else:
        task_store.update(
            task_id,
            status=TaskStatus.DONE,
            duration_sec=result.duration_sec,
            segments_count=len(result.segments),
            output_video=result.output_video_path,
            output_srt=result.output_srt_path,
            stage_timings=result.stage_timings,
        )
