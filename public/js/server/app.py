"""Cupid.js local-model service (spec 9.3), Stage 0 stub.

One fixed endpoint, POST /tiny, so the model behind it can be swapped without touching
Cupid. No model is wired in yet: /tiny answers 503, and `cupid local` falls back to Haiku
and logs that it did. Decision D10: the service stays switched off until Stage 0 shows a
local model matches Haiku on the same tiny jobs.

Run: uvicorn app:app --host 127.0.0.1 --port 8765   (from src/server/)
"""
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel

TINY_JOBS = {"summarise", "classify", "sort", "check-folder", "pick"}

app = FastAPI(title="Cupid.js local", version="0.1.0")


class TinyJob(BaseModel):
    job: str
    text: str


@app.get("/health")
def health():
    return {"ok": True, "model": None, "jobs": sorted(TINY_JOBS)}


@app.post("/tiny")
def tiny(req: TinyJob):
    if req.job not in TINY_JOBS:
        return JSONResponse(status_code=400, content={"error": f"tiny jobs only: {sorted(TINY_JOBS)}"})
    # Stage 0 wires a local model here (for example an OpenAI-compatible server on localhost).
    return JSONResponse(status_code=503, content={"error": "no local model wired in yet; use the Haiku fallback"})
