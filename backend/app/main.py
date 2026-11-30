"""JalTrace API: every voice is a sensor. Ask the right household next."""
from __future__ import annotations

import logging
import os
import random
import time
from collections import OrderedDict
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import dialogue, llm, parser
from .inference import (CONFLICT_FRACTION, CONVERGENCE, MAX_CONFLICTS, MIN_HOUSEHOLDS, QUESTION, Engine,
                        Session, entropy)
from .network import build_colony, load_or_compute

FRONTEND_DIR = os.environ.get(
    "FRONTEND_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "frontend")
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("jaltrace")

app = FastAPI(title="JalTrace", version="2.1.0")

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


SOURCE_ALIASES = {"live_voice": "live_voice", "voice": "live_voice", "followup": "live_voice",
                  "typed": "typed", "chip": "typed", "simulated": "simulated"}


class ResetIn(BaseModel):
    session: str = "default"
    true_fault: str | None = Field(None, description="scenario id, 'random', or null for live mode")


class InterpretIn(BaseModel):
    session: str = "default"
    household: str
    text: str = Field(..., max_length=600)
    source: str = Field("typed", description="live_voice | typed | simulated")


class ConfirmIn(BaseModel):
    session: str = "default"
    draft_id: str
    decision: Literal["confirm", "correct", "reject", "unknown"]
    state: Literal["none", "low", "normal"] | None = None
    supply_expected: Literal["yes", "no", "unsure"] | None = None


class ReplyIn(BaseModel):
    text: str = Field(..., max_length=300)
    step: Literal["confirm", "supply"]
    current_state: Literal["none", "low", "normal"] | None = None


class AskIn(BaseModel):
    session: str = "default"
    household: str


class ParseIn(BaseModel):
    text: str = Field(..., max_length=600)


def _household(hid: str) -> dict:
    if hid not in ENGINE.hh:
        raise HTTPException(404, "unknown household")
    return ENGINE.hh[hid]


def _source(s: Session, household: str, text: str, claimed: str) -> tuple[str, bool]:
    """Simulated answers are generated server-side, so they can never be relabelled as live."""
    src = SOURCE_ALIASES.get((claimed or "").strip().lower())
    if src is None:
        raise HTTPException(422, "source must be live_voice, typed or simulated")
    if src != "simulated" and (household, text.strip()) in s.sim_texts:
        return "simulated", True
    return src, False


@app.get("/api/health")
def health():
    return {"ok": True, "engine": ENGINE.engine_name, "scenarios": len(ENGINE.expected)}


@app.get("/api/config")
def config():
    return {
        "engine": ENGINE.engine_name,
        "network": "synthetic",
        "ai": llm.status(),
        "hypotheses": len(ENGINE.expected),
        "undetectable": len(ENGINE.undetectable),
        "speech": "Browser Web Speech API (no key). Typed input works everywhere.",
        "thresholds": {"confidence": CONVERGENCE, "min_households": MIN_HOUSEHOLDS,
                       "max_conflicts": MAX_CONFLICTS, "conflict_fraction": CONFLICT_FRACTION},
        "dialogue": {"supply_question": dialogue.SUPPLY_QUESTION, "thanks": dialogue.THANKS},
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
    # demo only: suggest a first reporter who is actually affected, so the demo starts naturally
    if s.true_fault:
        exp = ENGINE.expected[s.true_fault]
        affected = [h for h in ENGINE.households if exp[h["node"]] != "normal"]
        snap["suggested_reporter"] = random.choice(affected)["id"] if affected else None
    log.info("session=%s reset mode=%s", body.session[:16], "demo" if s.true_fault else "live")
    return snap


@app.get("/api/state")
def state(session_id: str = "default"):
    s = session(session_id)
    with s.lock:
        return s.snapshot()


@app.post("/api/parse")
def parse(body: ParseIn):
    return llm.understand(body.text)


@app.post("/api/interpret")
def interpret(body: InterpretIn):
    """Step 1: parse what the resident said. Nothing enters inference until /api/confirm."""
    s = session(body.session)
    h = _household(body.household)
    with s.lock:
        src, forced = _source(s, body.household, body.text, body.source)
    rules = parser.parse(body.text)
    # "I don't know" on its own is logged; "I don't know since when, but no water" is a report.
    if dialogue.is_dont_know(body.text) and rules["state"] is None and not rules["muddy"]:
        with s.lock:
            s.record_unknown(body.household, text=body.text.strip(), source=src)
            snap = s.snapshot()
        log.info("session=%s household=%s source=%s kind=unknown", body.session[:16], h["id"], src)
        return {"kind": "unknown", "source": src, "source_forced": forced, "state": snap,
                "message": "Recorded as \"don't know\". The model was not updated."}
    understood = llm.understand(body.text)
    if understood["state"] is None and not understood["muddy"]:
        return {"kind": "unclear", "understood": understood, "source": src,
                "message": "Could not tell if water is coming. Please say: no water, low pressure, or water is fine."}
    with s.lock:
        d = s.create_draft(body.household, understood, src,
                           dialogue.readback(h["lang"], understood["state"], understood["muddy"]))
    return {"kind": "draft", "draft": d, "understood": understood, "source": src, "source_forced": forced,
            "supply_question": dialogue.SUPPLY_QUESTION[h["lang"]]}


@app.post("/api/reply")
def reply(body: ReplyIn):
    """Interpret a short spoken reply (yes / no / correction / not sure). Pure: changes nothing."""
    if body.step == "supply":
        return {"supply_expected": dialogue.interpret_supply(body.text)}
    return dialogue.interpret_confirmation(body.text, body.current_state)


@app.post("/api/confirm")
def confirm(body: ConfirmIn):
    """Step 2: the resident confirmed, corrected or rejected the read-back."""
    s = session(body.session)
    with s.lock:
        d = s.drafts.pop(body.draft_id, None)
        if d is None:
            raise HTTPException(404, "draft not found (expired, replaced, or already answered)")
        hid = d["household"]
        if body.decision == "reject":
            keep_pending = s.pending  # the resident still owes an answer
            s._event(hid, "rejected", text=d["text"], source=d["source"], state=None, said_state=d["state"],
                     entropy_before=round(entropy(s.posterior), 3), entropy_after=round(entropy(s.posterior), 3))
            s.pending = keep_pending
            ev_kind = "rejected"
        elif body.decision == "unknown":
            s.record_unknown(hid, text=d["text"], source=d["source"])
            ev_kind = "unknown"
        else:
            final = body.state if (body.decision == "correct" and body.state) else d["state"]
            if final is None:
                if not d["muddy"]:
                    s.drafts[d["draft_id"]] = d
                    raise HTTPException(422, "a flow state (none, low, normal) is required")
                s.record_quality_only(hid, d["text"], d["source"])
                ev_kind = "quality"
            else:
                s.observe(hid, final, muddy=d["muddy"], source=d["source"], supply_expected=body.supply_expected,
                          text=d["text"], said_state=d["state"], corrected=final != d["state"],
                          since=d["since"], parser=d["parser"])
                ev_kind = "observation"
        snap = s.snapshot()
    last = snap["reports"][-1] if snap["reports"] else None
    log.info("session=%s household=%s source=%s kind=%s state=%s eligible=%s", body.session[:16], hid,
             d["source"], ev_kind, last and last.get("state"), last and last.get("eligible"))
    return {"recorded": ev_kind, "event": last, "state": snap,
            "thanks": dialogue.THANKS.get(ENGINE.hh[hid]["lang"], dialogue.THANKS["en"])}


@app.post("/api/ask")
def ask(body: AskIn):
    """Operator dispatches a voice question to a household (resident view picks it up)."""
    s = session(body.session)
    h = _household(body.household)
    with s.lock:
        nq = s.next_question()
        s.pending = {"household": h["id"], "name": h["name"], "lang": h["lang"], "node": h["node"],
                     "address": h["address"],
                     "question": QUESTION[h["lang"]].format(name=h["name"]),
                     "eig_bits": nq["eig_bits"] if nq and nq["household"] == h["id"] else None,
                     "ts": time.time()}
        return s.snapshot()


@app.post("/api/simulate_answer")
def simulate_answer(body: AskIn):
    """Demo helper: what this household would say if the hidden injected fault were real.
    Answers are remembered server-side, so they are always labelled 'simulated'."""
    s = session(body.session)
    _household(body.household)
    with s.lock:
        try:
            text = s.simulated_answer(body.household)
        except ValueError as e:
            raise HTTPException(409, str(e))
        return {"text": text, "lang": ENGINE.hh[body.household]["lang"], "source": "simulated"}


@app.post("/api/reveal")
def reveal(body: ResetIn):
    """Operator explicitly reveals the hidden injected fault (demo mode only)."""
    s = session(body.session)
    with s.lock:
        s.revealed = s.true_fault is not None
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
