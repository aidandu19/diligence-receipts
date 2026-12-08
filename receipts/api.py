"""HTTP API.  uvicorn receipts.api:app  ->  POST /ask {"question": "...", "backend": "claude"}"""
from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .corpus import DataRoom
from .graph import ask
from .guards import quarantine

ROOM_PATH = os.environ.get("RECEIPTS_DATA_ROOM", "data_room/kestrel-ridge-fund-ii")
app = FastAPI(title="Receipts", description="A due-diligence agent that shows its work.", version="0.1.0")
_room = DataRoom(ROOM_PATH)
_guard_events = quarantine(_room)


class AskIn(BaseModel):
    question: str = Field(min_length=5, max_length=500)
    backend: str = Field(default="baseline", pattern="^(baseline|claude)$")


@app.get("/health")
def health():
    return {"ok": True, "sections": len(_room.sections), "quarantined": len(_guard_events)}


@app.post("/ask")
def ask_endpoint(body: AskIn):
    try:
        final, tracer, _ = ask(body.question, _room, backend=body.backend)
    except Exception as e:  # noqa: BLE001 - surface as a 502 with the reason, never a silent 500
        raise HTTPException(status_code=502, detail=f"{type(e).__name__}: {e}") from e
    return {"answer": final, "totals": tracer.totals(), "trace": tracer.rows()}
