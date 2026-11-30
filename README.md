# JalTrace: every voice is a sensor

**Ask the right household next.**

**Theme 01: Public infrastructure and civic services** · Scaler × Wispr Flow *Build for Bharat*, Round 2

When water stops in an Indian colony, residents phone the water board and someone types up a complaint ticket. The board then knows that *some* households have a problem, but not **which pipe group to inspect first**.

JalTrace turns spoken water complaints into **confirmed diagnostic evidence**. A resident speaks freely in Telugu, Hindi or English. JalTrace reads its interpretation back aloud, and the resident confirms or corrects it by voice. JalTrace then picks the household whose answer would be most informative, asks them a spoken follow-up question, and recommends which pipe group the operator should inspect first. When the evidence does not support a recommendation, it says so.

> **Synthetic network.** Everything here runs on *Jal Colony*, a simulated 30-junction, 32-pipe network built for this prototype. It is not a real utility's network, and no field data has been used. The UI labels this permanently.

![JalTrace recommending a pipe group](docs/screenshot-localised.png)

---

**Demo video (2:54):** https://youtu.be/chqqBEX7lpE · Pitch deck: [`docs/pitch/JalTrace_pitch_deck.pdf`](docs/pitch/JalTrace_pitch_deck.pdf) (source: `docs/pitch/deck.html`, printed with headless Chromium).

## What is real, simulated, tested and unverified

| | |
|---|---|
| **Real (works in the prototype)** | Browser speech recognition (Web Speech API, te-IN / hi-IN / en-IN) and speech synthesis; keyless trilingual parser (+ optional Gemini); spoken read-back and voice / tap / text confirmation; supply-time question; one current observation per household with posterior recomputed from the prior; diagnostic gates; expected-information-gain questioning; two-device sync (operator laptop + resident phone on the same session). |
| **Simulated** | The pipe network (*Jal Colony*); the failure scenarios (WNTR hydraulics, pre-computed); the hidden injected fault in demo mode; **simulated resident answers** (demo button and *Auto-investigate*), which are always labelled SIMULATED; households and names; the resident-noise model used in the benchmark. |
| **Tested (automated)** | 127 pytest tests: parser, negation, leading "no" answers, "don't know" inside a complaint, confirmation / correction / "don't know" replies, evidence integrity (duplicates, replacement, order-independence), supply-time holds, all-normal abstention, conflict review, candidate groups, source labelling, no auto-reveal, end-to-end API flow without keys. JavaScript syntax check. Docker Compose start without `.env` (see *Verification*). |
| **Not verified** | Speech recognition accuracy on real residents, accents, noise or phone microphones; quality of the Hindi / Telugu read-back wording with native speakers; Telugu / Hindi TTS voice availability on judges' devices; any field accuracy; behaviour on a real utility network; multiple simultaneous faults. |
| **Planned (Round 3)** | See *Roadmap*. Nothing in the roadmap is implemented. |

| Asking the next household | Diagnosis held (supply time not verified) | Resident app (narrow screen) |
|---|---|---|
| ![asking](docs/screenshot-asking.png) | ![held](docs/screenshot-held.png) | <img src="docs/screenshot-resident-mobile.png" width="240"> |

Screenshots come from headless Chrome against API-driven sessions. Their reports are typed or simulated, as the badges show.

## The resident flow (voice-first)

1. **Speak freely.** Tap the mic and speak in the selected language. The transcript appears as you speak.
2. **See what was understood.** Flow (no water / low pressure / normal), water quality, since when, and which parser understood it.
3. **Hear it read back.** JalTrace speaks its interpretation in the resident's language, e.g. *"मैंने समझा: पानी बिल्कुल नहीं आ रहा। क्या यह सही है?"*
4. **Confirm or correct by voice**: "yes", "no", "no, it's low pressure", "नहीं, पानी कम आ रहा है", "లేదు, నీళ్లు తక్కువగా వస్తున్నాయి". Tap buttons and typing work as fallbacks.
5. **Supply-time check.** For *no water* / *low pressure*, JalTrace asks whether water is normally supplied at this time (yes / no / not sure, in all three languages).
6. **Only confirmed and eligible observations enter the model.** "I don't know" is recorded but changes nothing.
7. **Ask the right household next.** The operator sends a spoken follow-up question to the most informative household. Their phone rings, the question is spoken, and the same confirm loop runs.

Microphone, browser and voice handling: if speech recognition is missing (Firefox / Safari), the page is not on HTTPS or localhost, the microphone permission is blocked, or no Telugu / Hindi TTS voice is installed, the resident panel says so and falls back to text and tap. It never speaks Telugu text with an English voice.

## Evidence rules

- **One current observation per household per incident.** A new confirmed report from the same household **replaces** the old one.
- **The posterior is recomputed from the prior** using only current, eligible observations. Repeating the same report five times gives exactly the same posterior as saying it once, and report order does not matter.
- **Unconfirmed speech never changes the model.** Parsing creates a draft; only `/api/confirm` records evidence.
- **Sources are kept separate**: `live_voice` (spoken into the mic), `typed` (typed or sample chip) and `simulated` (demo answers). They have distinct badges, counters and log fields. Simulated answers are generated and remembered by the server, so the same text submitted as "live voice" is still recorded as **simulated**. `live_voice` vs `typed` is declared by the browser; the server cannot verify it.
- **Muddy / dirty water** is shown to the operator as a **water-quality warning**. It is not used to locate the fault, because the hydraulic model does not simulate water quality.
- **The hidden injected fault** (demo mode) is never shown until the operator clicks **Reveal injected fault**.

## Diagnostic gates

The Bayesian posterior ranks failure hypotheses. A recommendation is shown only when these fixed, documented gates pass (`backend/app/inference.py`). They are design choices for this prototype and have **not** been calibrated on field data.

| Situation | What the operator sees |
|---|---|
| No confirmed report | *Waiting for a confirmed report* |
| Abnormal reports exist but all are outside supply time or supply time is unsure | **Diagnosis on hold: supply not verified** (it may be a scheduled shutdown). Held reports never enter the model. |
| Every confirmed report says water is normal | **No pipe recommended** |
| More than 1 confirmed report contradicts the leading candidate on water vs no water, **and** contradictions are over 20% of eligible reports | **Operator review required: conflicting reports** |
| No household left that would add information, gates not met | **Operator review required: insufficient evidence** |
| Model-estimated confidence ≥ **80%**, ≥ **3** distinct households with eligible reports, ≥ 1 confirmed abnormal report, conflicts within limit | **Inspect this pipe group first** |

Faults that tap-level reports cannot tell apart (for example a lane-entry pipe break versus a leak just after it) are grouped. The **entire candidate group** is shown and highlighted on the map. Probabilities are labelled **model-estimated confidence**, not verified certainty. The gates reduce, but do not eliminate, wrong recommendations. They do not guarantee detection of multiple simultaneous faults or faults outside the modelled hypothesis set.

## Benchmark (simulated, rerun 2026-11-30 after the gate changes)

`python -m app.benchmark`: every one of the 51 detectable failure scenarios is used in turn as the hidden fault. Each run starts from one complaint, has a 15-report budget, and is averaged over 5 seeds. Every simulated answer is treated as confirmed during supply hours. "Noisy" answers are drawn from the same resident-noise model the inference assumes, so this is an optimistic **in-model** test, not a field result.

| Questioning strategy | Answers | Correct recommendation | Wrong recommendation | Abstained (no rec.) | Avg. reports used |
|---|---|---|---|---|---|
| **Expected information gain** | truthful | **100%** | 0% | 0% | **5.7** |
| Ask random households | truthful | 26% | 0% | 74% | 13.5 |
| **Expected information gain** | noisy | **66%** | 10% | 24% | 8.2 |
| Ask random households | noisy | 17% | 1% | 82% | 14.1 |

"Correct" means the recommended **candidate group** contains the injected fault. These numbers replace the earlier Round 2 table, which was produced without the household-count and conflict gates.

---

## Architecture

```
 Browser (resident)                       FastAPI backend                            Offline / build time
 ─────────────────                        ───────────────                            ────────────────────
 Web Speech API (te/hi/en-IN) ──► /api/interpret ─► parser (keyless) [+ Gemini]     WNTR hydraulic simulator
 Speech synthesis (read-back) ◄── draft + read-back text (dialogue.py)              (US EPA, pressure-
 Yes / no / correction / supply ─► /api/reply  (interpret reply, no side effects)    dependent demand)
                                 ─► /api/confirm ─► Session: one observation per          │
 Browser (operator)                                 household, eligibility, recompute     ▼
 SVG heatmap, status + gates ◄── /api/state ◄──── posterior from prior ◄────────── 62 failure scenarios
 Ask-next, candidates, log   ──► /api/ask          gates, expected info gain          → expected none/low/
                                                                                       normal per junction
```

| Module | What it does |
|---|---|
| `backend/app/network.py` | Builds the synthetic *Jal Colony* (overhead tank, main road, 5 lanes, loop links: 30 junctions, 32 pipes) and simulates every pipe break and junction leak with **WNTR**. Results are pre-computed in `app/data/scenarios.json`; there is a graph fallback. |
| `backend/app/inference.py` | Resident-noise likelihood model, current-observation store, posterior recomputed from the prior, supply-time eligibility, diagnostic gates, expected information gain, candidate groups. |
| `backend/app/parser.py` | Keyless understanding of English, Hindi, Telugu, Hinglish and Tenglish: flow state (with negations such as "no problem" and "pressure is not low"), muddy water, since when. |
| `backend/app/dialogue.py` | Spoken read-back and supply-time prompts (en / hi / te); interprets yes / no / corrections / "don't know" / "not sure". |
| `backend/app/llm.py` | Optional Gemini refinement. Without a key it reports *"key not set"* and uses the rules parser. |
| `backend/app/main.py` | REST API, per-browser sessions, demo fault injection, server-side simulated-answer labelling, logging by source. |
| `frontend/` | Single-page app, no build step: resident voice dialogue, heatmap, operator console. |

API: `POST /api/interpret` → `POST /api/reply` (optional, to interpret a spoken yes/no) → `POST /api/confirm`; `POST /api/ask`, `POST /api/simulate_answer` (demo only, 409 in live mode), `POST /api/reveal`, `GET /api/state`, `POST /api/session/reset`. Interactive docs are at `/docs`.

## Run it (Docker, no keys needed)

```bash
git clone <this-repo> jaltrace && cd jaltrace
docker compose up --build
```

Open **http://localhost:8000**. Use **Chrome or Edge** for voice input, and allow microphone access. Typed input, sample phrases and tap buttons work in every browser.

- No `.env` file is required. The app starts and the full flow works with no API keys.
- Hydraulic results are pre-computed, so the container starts in seconds on any CPU (including Apple Silicon).

**Two devices:** open `/?view=operator&session=demo` on a laptop and `/?view=resident&session=demo` on a phone. Questions dispatched from the laptop ring on the phone. Phone microphones require **HTTPS** on any non-localhost URL.

### Without Docker

```bash
cd backend
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

## Environment variables

All optional. Every variable is listed in `.env.example`.

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | *(unset)* | Enables Gemini to refine speech understanding. Unset or placeholder → rules parser, UI shows "AI key not set". |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model name. |
| `PORT` | `8000` | Port inside the container. |
| `BASE_IMAGE` | `python:3.12-slim` | Docker build arg for the base image. |
| `FRONTEND_DIR`, `JALTRACE_CACHE` | repo paths | Advanced: frontend location and scenario cache path. |

## Testing and verification

```bash
cd backend
pip install -r requirements-dev.txt
pytest -q                 # 127 tests
python -m app.benchmark   # info-gain vs random questioning, with gates
node --check ../frontend/app.js
```

Verified on 2026-11-30 on Linux x86_64 (Arch, Python 3.12, Docker 29.9.3 / Compose 5.7.0): `pytest` 127 passed; a fresh clone of this repository with no `.env` and no keys builds and starts with `docker compose up --build`; the container reports healthy, `/api/config` reports "key not set", and an end-to-end API incident reaches a recommendation. The test suite also passed on macOS arm64.

**Manual checks still required (they cannot be automated here):** speaking into a real microphone in te-IN / hi-IN / en-IN; hearing the read-back; answering yes / no / a correction by voice; the microphone-blocked message; the "no Telugu voice installed" message on a device without that voice; two-device sync over HTTPS.

## Voice and AI dependencies (cost and availability)

| Dependency | Used for | Key? | Cost | Risk and mitigation |
|---|---|---|---|---|
| Browser Web Speech API (Chrome/Edge) | Speech-to-text in te-IN, hi-IN, en-IN | No | Free | In Chrome, audio is processed by Google's servers and needs internet; not available in Firefox. **Mitigation:** typed input, tap confirmation, sample chips. |
| Browser speech synthesis | Speaking questions and read-backs | No | Free | Telugu / Hindi voices are not installed on every OS. **Mitigation:** detected and announced; text is always shown. |
| WNTR (US EPA, open source) | Hydraulic simulation of failure scenarios | No | Free (BSD) | No wheel for some platforms. **Mitigation:** results pre-computed and shipped; graph fallback. |
| Gemini (optional) | Better understanding of messy speech | Yes | Pay-per-use | **Mitigation:** fully optional; the keyless parser is the default. |
| Noto Sans Telugu (bundled) | Telugu rendering offline | No | Free (SIL OFL) | none |

## Current limitations

- **Synthetic network** and simulated failures. A real deployment would need the board's GIS / EPANET model and supply schedule.
- **Single-fault model.** Multiple simultaneous faults are not modelled. The conflict gate may flag some of these cases for review, but there is no guarantee.
- **Fixed, uncalibrated thresholds** (80%, 3 households, conflict limit) and an assumed resident-noise model.
- **Supply schedule comes from the resident**, not from the utility. Steady-state hydraulics only, with no tank levels or valve operations.
- **Location is the registered household** chosen in the UI. Spoken addresses are not parsed, and there is no authentication.
- **Source labels:** `simulated` is enforced by the server; `live_voice` vs `typed` is reported by the browser.
- **Browser speech** is the accuracy ceiling, and the Hindi / Telugu prompt wording has not been reviewed by native speakers.
- Sessions are in memory and are lost on restart.

## Roadmap (Round 3, not implemented)

- Callbacks over IVR / WhatsApp voice notes for feature-phone users.
- Load a real EPANET network and supply schedule; tank-level and valve events.
- Calibrate likelihoods and gate thresholds on historical complaints; priors from pipe age and material; multi-fault inference.
- Self-hosted Indic speech recognition for privacy and offline resilience.
- Native-speaker review of all prompts; field pilot with a water board.

## Live deployment (optional)

`render.yaml` deploys the same Docker image on Render (free tier). The container listens on `$PORT`. Browser microphones require **HTTPS** on non-localhost URLs.

## License

MIT for the code. Noto Sans Telugu is © Google, licensed under the SIL Open Font License 1.1.
