from __future__ import annotations

import os
import tempfile
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sse_starlette import EventSourceResponse

from app.config import settings
from app.events import EventBroker
from app.jobs import JobManager


broker = EventBroker()
jobs = JobManager(broker)


@asynccontextmanager
async def lifespan(_: FastAPI):
    os.makedirs(settings.upload_dir, exist_ok=True)
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.get("/")
def ui_index():
    return FileResponse("app/static/index.html")


@app.get("/health")
def health():
    return {"ok": True, "service": settings.app_name}


@app.post("/api/jobs")
async def upload_mdb(file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(".mdb"):
        raise HTTPException(status_code=400, detail="Sadece .mdb dosyası yüklenebilir")

    tmp_fd, tmp_name = tempfile.mkstemp(prefix="upload_", suffix=".mdb")
    os.close(tmp_fd)
    with open(tmp_name, "wb") as f:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)

    state = jobs.create_job(file.filename, tmp_name)
    return JSONResponse(
        {
            "jobId": state.job_id,
            "status": state.status,
            "fileName": state.file_name,
            "createdAt": state.created_at,
        }
    )


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    state = jobs.get(job_id)
    if not state:
        raise HTTPException(status_code=404, detail="Job bulunamadı")
    return state.__dict__


@app.get("/api/jobs/{job_id}/events")
async def job_events(job_id: str):
    state = jobs.get(job_id)
    if not state:
        raise HTTPException(status_code=404, detail="Job bulunamadı")

    q = broker.subscribe(job_id)

    async def gen():
        try:
            yield {
                "event": "job",
                "data": '{"status":"subscribed"}',
            }
            while True:
                item = q.get()
                yield item.as_sse()
                if item.event == "job" and item.data.get("status") in ("done", "failed"):
                    break
        finally:
            broker.unsubscribe(job_id, q)

    return EventSourceResponse(gen())