"""http api and pages of the web app. the browser never talks mqtt: it calls this api, and gets
glove updates pushed over server-sent events (one long http response, plain text, auto-reconnect)."""

import asyncio
import json
import random
from pathlib import Path
from typing import Awaitable, Callable

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.common import contract as c
from backend.webapp.hub import Hub, RecordingBusy
from backend.webapp.plan import COUNTDOWN_S, INSTRUCTIONS, record_plan, seconds_for

STATIC = Path(__file__).parent / "static"
PAGES = {"/": "index.html", "/calibrate": "calibrate.html", "/record": "record.html"}


class ModeBody(BaseModel):
    value: str


class CalibrateBody(BaseModel):
    step: str


class RecordBody(BaseModel):
    label: str
    person: str


class PlanBody(BaseModel):
    reps: int = Field(ge=0, le=50)
    none_reps: int = Field(ge=0, le=20)


def sse(event_id: int, event: dict) -> str:
    """one server-sent event; the id lets the browser resume after a reconnect."""
    return f"id: {event_id}\ndata: {json.dumps(event)}\n\n"


def make_app(hub: Hub, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> FastAPI:
    app = FastAPI(title="glovechestra web app")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.exception_handler(c.ContractError)
    async def bad_value(request: Request, e: c.ContractError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=422)

    @app.exception_handler(RecordingBusy)
    async def busy(request: Request, e: RecordingBusy) -> JSONResponse:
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
