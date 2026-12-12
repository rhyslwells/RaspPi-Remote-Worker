#!/usr/bin/env python3
"""
Raspberry Pi Remote Worker web UI: a small page for running and watching the task scripts.

    python scripts/web/app.py          # binds 127.0.0.1:8051 unless PI_CONTROL_HOST is set

Reach it only over Tailscale (set PI_CONTROL_HOST to the Pi's Tailscale address) or on
localhost. It must never be exposed to the internet. For local trying-out use
tools/dev.py control. Design: docs/web-ui.md.
"""

import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from web import docs, engine, health, notebooks  # noqa: E402

PAGE = Path(__file__).resolve().parent / "static" / "index.html"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    engine.reconcile()
    yield


app = FastAPI(title="Raspberry Pi Remote Worker", lifespan=lifespan)


@app.middleware("http")
async def require_header(request: Request, call_next):
    """
    Refuse any change request without our own header. A page on another site cannot
    add a custom header without a CORS preflight, which this app never allows, so this
    stops a web page you happen to have open from firing runs at the Pi.
    """
    if request.method not in ("GET", "HEAD") and request.headers.get("x-pi-control") != "1":
        return JSONResponse({"message": "Missing X-Pi-Control header"}, status_code=403)
    return await call_next(request)


@app.exception_handler(engine.EngineError)
async def engine_error(_request: Request, exc: engine.EngineError):
    return JSONResponse({"message": exc.message, "errors": exc.errors}, status_code=exc.status)


class RunRequest(BaseModel):
    params: Dict[str, Any] = Field(default_factory=dict)


@app.get("/")
def index():
    return FileResponse(PAGE, headers={"Cache-Control": "no-store"})


@app.get("/api/scripts")
def scripts():
    return engine.list_scripts()


@app.get("/api/notebooks")
def notebook_list():
    """The Marimo tab: scripts/marimo/<folder>/<name>.py plus the server status and the folder headings.
    They run in notebooks.service."""
    listed = notebooks.list_notebooks()
    return {
        "port": notebooks.PORT,
        "mount": notebooks.MOUNT,
        "service": notebooks.service_status(),
        "notebooks": listed,
        "groups": notebooks.group_headings(listed),
    }


@app.get("/api/docs")
def doc_list():
    """The Docs tab: README and docs/*.md (never docs/notes.md)."""
    return docs.list_docs()


@app.get("/api/docs/{name}")
def doc_text(name: str):
    text = docs.read_doc(name)
    if text is None:
        return JSONResponse({"message": "No such document"}, status_code=404)
    return {"name": name, "text": text}


@app.get("/api/health")
def pi_health(hours: int = 24):
    return health.snapshot(hours)


@app.get("/api/runs")
def runs(limit: int = 20, script: str = ""):
    return engine.list_runs(limit, script or None)


@app.get("/api/runs/{run_id}")
def run_detail(run_id: int):
    return engine.get_run(run_id)


@app.get("/api/log/{run_id}")
def log(run_id: int):
    return engine.read_log(run_id)


@app.post("/api/run/{name}")
def run(name: str, req: RunRequest):
    return engine.start_run(name, req.params)


@app.post("/api/stop/{name}")
def stop(name: str):
    return engine.stop_run(name)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=os.environ.get("PI_CONTROL_HOST", "127.0.0.1"),
        port=int(os.environ.get("PI_CONTROL_PORT", "8051")),
    )
