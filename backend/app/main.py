"""JalTrace API: every voice is a sensor."""
from __future__ import annotations

import os
import random
import time
from collections import OrderedDict

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import llm
from .inference import QUESTION, Engine, Session, entropy
from .network import build_colony, load_or_compute

FRONTEND_DIR = os.environ.get(
    "FRONTEND_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "frontend")
)

app = FastAPI(title="JalTrace", version="2.0.0")

NET = build_colony()
ENGINE = Engine(NET, load_or_compute(NET))
SESSIONS: "OrderedDict[str, Session]" = OrderedDict()
MAX_SESSIONS = 300


def session(sid: str) -> Session:
    sid = (sid or "default")[:64]
    if sid not in SESSIONS:
        SESSIONS[sid] = Session(ENGINE)
        while len(SESSIONS) > MAX_SESSIONS:
            SESSIONS.popitem(last=False)
    SESSIONS.move_to_end(sid)
    return SESSIONS[sid]


class ResetIn(BaseModel):
    session: str = "default"
    true_fault: str | None = Field(None, description="scenario id, 'random', or null")


class ReportIn(BaseModel):
    session: str = "default"
    household: str
    text: str = Field(..., max_length=600)
    source: str = "voice"  # voice | typed | followup | simulated


class AskIn(BaseModel):
    session: str = "default"
    household: str


class ParseIn(BaseModel):
    text: str = Field(..., max_length=600)


@app.get("/api/health")
def health():
    return {"ok": True, "engine": ENGINE.engine_name, "scenarios": len(ENGINE.expected)}


@app.get("/api/config")
def config():
    return {
        "engine": ENGINE.engine_name,
        "ai": llm.status(),
        "hypotheses": len(ENGINE.expected),
        "undetectable": len(ENGINE.undetectable),
        "speech": "Browser Web Speech API (no key). Typed input works everywhere.",
    }


@app.get("/api/network")
def network():
    return {
        "nodes": [vars(n) for n in NET.nodes.values()],
        "links": [vars(l) for l in NET.links.values()],
        "households": ENGINE.households,
        "scenarios": [ENGINE.meta[s] for s in ENGINE.expected],
    }


@app.post("/api/session/reset")
def reset(body: ResetIn):
    s = session(body.session)
    tf = body.true_fault
    if tf == "random":
        tf = random.choice(list(ENGINE.expected))
    with s.lock:
        s.reset(tf)
        snap = s.snapshot()
    # suggest a first reporter who is actually affected, so the demo starts naturally
    if s.true_fault:
        exp = ENGINE.expected[s.true_fault]
        affected = [h for h in ENGINE.households if exp[h["node"]] != "normal"]
        snap["suggested_reporter"] = random.choice(affected)["id"] if affected else None
    return snap


@app.get("/api/state")
def state(session_id: str = "default"):
    s = session(session_id)
    with s.lock:
        return s.snapshot()


@app.post("/api/parse")
def parse(body: ParseIn):
    return llm.understand(body.text)


@app.post("/api/report")
def report(body: ReportIn):
    s = session(body.session)
    if body.household not in ENGINE.hh:
        raise HTTPException(404, "unknown household")
    understood = llm.understand(body.text)
    h = ENGINE.hh[body.household]
    if understood["state"] is None:
        return JSONResponse({"accepted": False, "understood": understood,
                             "message": "Could not tell if water is coming. Please say: no water, low pressure, or water is fine."},
                            status_code=200)
    with s.lock:
        before = round(entropy(s.posterior), 3)
        s.observe(body.household, understood["state"], understood["muddy"])
        s.reports.append({
            "household": h["id"], "name": h["name"], "lang": h["lang"], "node": h["node"],
            "address": h["address"], "text": understood["text"], "state": understood["state"],
            "muddy": understood["muddy"], "since": understood["since"], "source": body.source,
            "parser": understood["engine"], "ts": time.time(), "entropy_before": before,
            "entropy_after": round(entropy(s.posterior), 3),
        })
        if s.pending and s.pending.get("household") == body.household:
            s.pending = None
        snap = s.snapshot()
    return {"accepted": True, "understood": understood, "state": snap}


@app.post("/api/ask")
def ask(body: AskIn):
    """Operator dispatches a voice question to a household (resident view picks it up)."""
    s = session(body.session)
    if body.household not in ENGINE.hh:
        raise HTTPException(404, "unknown household")
    with s.lock:
        nq = s.next_question()
        h = ENGINE.hh[body.household]
        s.pending = {"household": h["id"], "name": h["name"], "lang": h["lang"], "node": h["node"],
                     "question": QUESTION[h["lang"]].format(name=h["name"]),
                     "eig_bits": nq["eig_bits"] if nq and nq["household"] == h["id"] else None,
                     "ts": time.time()}
        return s.snapshot()


@app.post("/api/simulate_answer")
def simulate_answer(body: AskIn):
    """Demo helper: what this household would say if the hidden fault were real."""
    s = session(body.session)
    if body.household not in ENGINE.hh:
        raise HTTPException(404, "unknown household")
    with s.lock:
        return {"text": s.simulated_answer(body.household), "lang": ENGINE.hh[body.household]["lang"]}


@app.post("/api/reveal")
def reveal(body: ResetIn):
    s = session(body.session)
    with s.lock:
        s.revealed = True
        return s.snapshot()


# ---------------------------------------------------------------- frontend
if os.path.isdir(FRONTEND_DIR):
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")

    @app.get("/")
    def index():
        return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))
else:  # pragma: no cover
    @app.get("/")
    def index_missing():
        return {"error": "frontend directory not found", "expected": FRONTEND_DIR}
