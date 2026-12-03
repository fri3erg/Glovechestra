"""http api and pages of the web app. the browser never talks mqtt: it calls this api, and gets
glove updates pushed over server-sent events (one long http response, plain text, auto-reconnect)."""

import asyncio
import json
import random
from pathlib import Path
from typing import Awaitable, Callable
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field

from backend.agent import mapping as agent_mapping
from backend.agent.shortcuts import ALLOWLIST
from backend.common import contract as c
from backend.webapp.hub import Hub, RecordingBusy
from backend.webapp.trainer import Trainer, TrainerBusy
from backend.webapp.plan import COUNTDOWN_S, INSTRUCTIONS, record_plan, seconds_for

STATIC = Path(__file__).parent / "static"
LOCAL_HOSTS = ["localhost", "127.0.0.1"]
PAGES = {"/": "index.html", "/calibrate": "calibrate.html", "/record": "record.html",
         "/train": "train.html", "/map": "map.html", "/live": "live.html"}
TRAIN_OUT = Path(__file__).resolve().parents[2] / "analysis" / "out"


class ModeBody(BaseModel):
    value: str


class CalibrateBody(BaseModel):
    step: str


class RecordBody(BaseModel):
    label: str
    person: str


class TrainBody(BaseModel):
    source: str


class PlanBody(BaseModel):
    reps: int = Field(ge=0, le=50)
    none_reps: int = Field(ge=0, le=20)


def sse(event_id: int, event: dict) -> str:
    """one server-sent event; the id lets the browser resume after a reconnect."""
    return f"id: {event_id}\ndata: {json.dumps(event)}\n\n"


def make_app(hub: Hub, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
             hosts: list[str] = (), mapping_path: Path = agent_mapping.LIVE_PATH,
             trainer: Trainer | None = None, grafana_panels: list[str] = ()) -> FastAPI:
    """hosts: extra names the app may be reached by (besides localhost), e.g. when WEBAPP_HOST is a lan ip.
    mapping_path: the agent's live mapping file. grafana_panels: embed urls for the live page."""
    allowed = LOCAL_HOSTS + list(hosts)
    trainer = trainer or Trainer(TRAIN_OUT)
    # only http(s) urls end up in an iframe src: a javascript: url would run in our page
    panels = [u for u in grafana_panels if urlsplit(u).scheme in ("http", "https")]
    app = FastAPI(title="glovechestra web app")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def same_site_only(request: Request, call_next):
        # a page on another site may post here from the user's browser (csrf); browsers send Origin on
        # cross-site posts, so refuse any whose origin isn't one of our own names
        origin = request.headers.get("origin")
        if request.method != "GET" and origin and urlsplit(origin).hostname not in allowed:
            return JSONResponse({"detail": "cross-site request refused"}, status_code=403)
        return await call_next(request)

    # dns rebinding: a site can make its own name resolve to 127.0.0.1, but the browser still sends
    # that name as Host, so only our names get through (added last, so it runs first)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed)

    @app.exception_handler(c.ContractError)
    async def bad_value(request: Request, e: c.ContractError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=422)

    @app.exception_handler(agent_mapping.MappingError)
    async def bad_mapping(request: Request, e: agent_mapping.MappingError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=422)

    @app.exception_handler(RecordingBusy)
    @app.exception_handler(TrainerBusy)
    async def busy(request: Request, e: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=409)

    for path, name in PAGES.items():
        app.add_api_route(path, lambda name=name: FileResponse(STATIC / name), include_in_schema=False)

    @app.get("/api/info")
    def info() -> dict:
        return {"labels": list(c.RECORD_LABELS), "steps": list(c.CALIBRATE_STEPS),
                "countdown_s": COUNTDOWN_S, "seconds": {l: seconds_for(l) for l in c.RECORD_LABELS},
                "instructions": INSTRUCTIONS}

    @app.get("/api/devices")
    def devices() -> dict:
        return hub.snapshot()

    @app.post("/api/devices/{device}/mode")
    def mode(device: str, body: ModeBody) -> dict:
        hub.set_mode(device, body.value)
        return {"ok": True}

    @app.post("/api/devices/{device}/calibrate")
    def calibrate(device: str, body: CalibrateBody) -> dict:
        hub.calibrate(device, body.step)  # the result arrives later, as a calibration event
        return {"ok": True}

    @app.post("/api/devices/{device}/record")
    async def record(device: str, body: RecordBody) -> dict:
        # the server times the recording, so a closed tab can't leave the glove recording
        session = hub.start_recording(device, body.label, body.person)
        try:
            await sleep(seconds_for(body.label))
        finally:  # also when the request is cancelled mid-way
            try:
                hub.stop_recording(device)
            except RecordingBusy:  # the glove went offline meanwhile: nothing left to stop
                pass
        return {"session": session}

    @app.post("/api/plan")
    def plan(body: PlanBody) -> dict:
        if body.reps + body.none_reps == 0:
            raise c.ContractError("plan: nothing to record")
        return {"plan": record_plan(body.reps, body.none_reps, random.Random())}

    # --- map: the desktop agent's gesture x mode -> command table ---

    @app.get("/api/mapping")
    def get_mapping() -> dict:
        return {"mapping": agent_mapping.read(mapping_path), "modes": list(c.MODES),
                "gestures": list(c.GESTURES), "commands": {k: list(v) for k, v in ALLOWLIST.items()}}

    @app.put("/api/mapping")
    def put_mapping(body: dict) -> dict:
        # the agent notices the new file by its mtime and reloads it: no restart, no message needed
        return {"mapping": agent_mapping.save(mapping_path, body)}

    # --- train ---

    @app.get("/api/train")
    def train_status() -> dict:
        return trainer.status()

    @app.post("/api/train", status_code=202)
    def train(body: TrainBody) -> dict:
        trainer.start(body.source)
        return trainer.status()

    @app.get("/api/train/figure/{name}")
    def figure(name: str) -> FileResponse:
        path = trainer.figure(name)  # only the known figure names, never a path from the url
        if path is None:
            raise HTTPException(404, "no figure yet: run a training first")
        return FileResponse(path, headers={"Cache-Control": "no-cache"})

    # --- live ---

    @app.get("/api/live")
    def live() -> dict:
        return {"grafana_panels": panels}

    @app.get("/api/events")
    async def events(request: Request) -> StreamingResponse:
        # a new page starts from now (old calibration results would look fresh); a reconnect resumes
        resume = request.headers.get("last-event-id", "")
        last = int(resume) if resume.isdigit() else hub.last_event_id()

        async def stream():
            nonlocal last
            yield ": connected\n\n"  # a comment line: opens the stream at once
            while not await request.is_disconnected():
                for i, event in hub.events_since(last):
                    last = i
                    yield sse(i, event)
                await asyncio.sleep(0.2)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache"})

    return app
