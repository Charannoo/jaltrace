# JalTrace: every voice is a sensor

**Theme 01: Public infrastructure and civic services** · Scaler × Wispr Flow *Build for Bharat*, Round 2

When water stops in an Indian colony, residents phone the water board and someone types up a complaint ticket. The board then knows that *some* households have a problem, but not **which pipe failed**. Crews are sent to inspect lanes one by one.

JalTrace turns those spoken complaints into **diagnostic evidence**. Residents simply speak in Telugu, Hindi or English: *"నీళ్లు చాలా తక్కువగా వస్తున్నాయి"*, *"सुबह से पानी बिल्कुल नहीं आ रहा"*, *"no water since 6 am"*. JalTrace:

1. **understands** the report (no water / low pressure / normal, plus muddy water and since when),
2. **compares it** against hydraulic simulations of every plausible pipe break and leak in the network,
3. **decides whom to ask next**, picking the household whose spoken answer is expected to cut uncertainty the most (expected information gain),
4. **calls that resident with a one-line voice question** in their language, and
5. after a handful of answers, **names the failed pipe segment** and tells the operator where to send the crew.

> No other civic-complaint system asks residents questions. JalTrace treats residents as sensors it can query, and it chooses each question to be as informative as possible.

![JalTrace localising a leak](docs/screenshot-localised.png)

---

## Why voice-first (and not voice-enabled)

| Today (typing / tapping) | With JalTrace (speaking) |
|---|---|
| Resident phones the call centre; an agent types a free-text ticket | Resident taps the mic and speaks in their own language |
| Tickets pile up as a list or map of pins | Every utterance updates a probability over **51 simulated failure scenarios** |
| Engineer guesses which lane to inspect | System *asks* the next most informative household **by voice** and converges |
| No feedback loop with residents | Residents become an active, queryable sensor network |

Voice is not a shortcut to a form here; **the voice answers are the sensor readings.** The people affected most by supply failures (older residents and homemakers who are at home when the tap runs dry) are often the least comfortable typing in English on an app.

## Target users

- **Residents** of colonies served by municipal water boards (e.g. HMWSSB in Hyderabad), speaking Telugu, Hindi, English or code-mixed speech.
- **Water-board operators and section engineers** who decide where to send repair crews.

## Core workflow (the demo)

1. Operator clicks **Start incident** (demo mode hides a random pipe failure inside the simulated network).
2. An affected resident taps the mic and describes the problem by voice (Telugu, Hindi or English).
3. The heatmap updates: suspect pipes glow amber to red; the uncertainty meter (in bits) drops.
4. **Whom to ask next** shows the most informative household and its expected information gain.
5. Operator clicks **Ask by voice**: the resident's screen rings, the question is **spoken aloud in their language**, and the mic opens for the answer.
6. Repeat a few times. When one failure crosses 80% probability, JalTrace shows a dispatch order, e.g. **Dispatch crew: Major leak near L1-3 (Godavari St, block 3), 92% confidence after 4 voice reports**.
7. **Reveal truth** confirms against the hidden fault.

No second person available? **Auto-answer (judge mode)** replies exactly as that resident would, given the hidden fault. **Auto-investigate** runs the whole loop hands-free.

**Two devices:** open `/?view=operator&session=demo` on a laptop and `/?view=resident&session=demo` on a phone. Questions dispatched from the laptop ring on the phone.

| Asking the next household | Resident app (mobile) |
|---|---|
| ![asking](docs/screenshot-asking.png) | <img src="docs/screenshot-resident-mobile.png" width="260"> |

## Results (simulated benchmark)

`python -m app.benchmark` runs every detectable failure scenario as the hidden truth, starting from one complaint, averaged over 5 seeds, with a 15-report budget:

| Questioning strategy | Resident answers | Fault correctly localised | Avg. voice reports used |
|---|---|---|---|
| **JalTrace (expected information gain)** | truthful | **100%** | **5.7** |
| Ask random households | truthful | 26% | 13.5 |
| **JalTrace (expected information gain)** | noisy (residents mis-report 14 to 30% of the time) | **70%** | 8.1 |
| Ask random households | noisy | 18% | 13.9 |

Choosing *whom* to ask is what makes voice reports useful as diagnostics.

---

## Architecture

```
 Browser (resident)                     FastAPI backend                         Offline / build time
 ─────────────────                      ───────────────                         ────────────────────
 Web Speech API (te-IN/hi-IN/en-IN) ──► /api/report ─► Understanding layer        WNTR hydraulic simulator
 Speech synthesis (question TTS)  ◄──── /api/ask        ├ keyless trilingual      (US EPA, pressure-
                                                         │  rules parser (always)    dependent demand)
 Browser (operator)                                      └ Gemini (only if key)        │
 SVG network heatmap  ◄──────────────── /api/state ◄─ Bayesian engine  ◄──────── 62 failure scenarios
 Ask-next card, suspects, feed                          ├ posterior over faults      → expected none/low/
                                                         ├ expected info gain          normal per household
                                                         └ convergence → dispatch    (app/data/scenarios.json)
```

| Module | What it does |
|---|---|
| `backend/app/network.py` | Builds *Jal Colony* (overhead tank, main road, 5 lanes, loop links: 30 junctions, 32 pipes) and simulates every pipe break and junction leak with **WNTR**. Falls back to a graph model if WNTR is unavailable. |
| `backend/app/inference.py` | Resident-noise likelihood model, Bayesian posterior, **expected information gain** to choose the next household, grouping of faults that no resident evidence could tell apart, dispatch recommendation. |
| `backend/app/parser.py` | Keyless understanding of English, Hindi, Telugu, Hinglish and Tenglish: flow state, muddy water, and when the problem started. |
| `backend/app/llm.py` | Optional Gemini refinement. Without a key it reports *"key not set"* and the rules parser is used. |
| `backend/app/main.py` | REST API, per-browser sessions, demo scenario injection, serves the frontend. |
| `frontend/` | Single-page app, no build step: resident voice UI, heatmap, operator console. |

## Run it (Docker, no keys needed)

```bash
git clone <this-repo> jaltrace && cd jaltrace
docker compose up --build
```

Open **http://localhost:8000**. Use **Chrome or Edge** for voice input (allow microphone access). Typed input and the sample phrase chips work in every browser.

- No `.env` file is required. The app starts and the full voice flow works with no API keys.
- Hydraulic results are pre-computed in `backend/app/data/scenarios.json` and regenerated at build time only if missing, so the container starts in seconds on any CPU (including Apple Silicon).

### Without Docker

```bash
cd backend
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

## Environment variables

All optional. See `.env.example`.

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | *(unset)* | Enables Gemini to refine speech understanding. Unset → UI shows "AI key not set", rules parser used. |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model name. |
| `PORT` | `8000` | Port inside the container (hosting platforms set this). |

## Voice and AI dependencies (cost and availability)

| Dependency | Used for | Key? | Cost | Risk and mitigation |
|---|---|---|---|---|
| Browser Web Speech API (Chrome/Edge) | Speech-to-text in te-IN, hi-IN, en-IN | No | Free | In Chrome, audio is processed by Google's servers; needs internet; not in Firefox. **Mitigation:** typed input and sample chips; production path uses a self-hosted Indic ASR (e.g. AI4Bharat IndicConformer) or Bhashini. |
| Browser speech synthesis | Speaking the question in the resident's language | No | Free | Telugu voices aren't installed on every OS. **Mitigation:** question is always shown as text; production uses IVR / WhatsApp voice notes. |
| WNTR (US EPA, open source) | Hydraulic simulation of failure scenarios | No | Free (BSD) | No aarch64 wheel for some versions. **Mitigation:** results pre-computed and shipped; graph fallback built in. |
| Gemini (optional) | Better understanding of messy speech | Yes | Pay-per-use | Price/availability changes. **Mitigation:** fully optional; keyless parser is the default path. |
| Noto Sans Telugu (bundled) | Telugu rendering offline | No | Free (SIL OFL) | — |

## Testing

```bash
cd backend
pip install -r requirements-dev.txt
pytest -q                 # 36 tests: trilingual parser, inference, API end to end without keys
python -m app.benchmark   # info-gain vs random questioning
```

Manual check: `docker compose up --build`, open http://localhost:8000, click **Start incident**, tap a sample phrase (or speak), then **Auto-investigate**.

## Current limitations (honest)

- **Simulated network.** The demo uses a synthetic 30-junction colony, not a real utility's pipes. A real deployment loads the board's existing GIS / EPANET model; the inference code is network-agnostic.
- **Single-fault assumption.** The model looks for one failure at a time; simultaneous failures are future work.
- **Steady-state hydraulics.** Time-of-supply schedules (alternate-day supply), tank levels and valve operations are not yet modelled.
- **Location is assumed known** (the resident's registered connection). Free-form spoken addresses are not parsed yet.
- **Some faults are indistinguishable** from tap-level observations (e.g. a lane-entry break versus a leak right after it). JalTrace groups them and recommends inspecting the segment, rather than pretending to tell them apart.
- **The browser speech engine** is the accuracy ceiling for the prototype.

## Roadmap (Round 3)

- Real callbacks over **IVR and WhatsApp voice notes** (Exotel / Twilio) for feature-phone users.
- Load a **real EPANET network** and supply schedule; add tank-level and valve events.
- Priors from pipe age, material and complaint history; multi-fault inference.
- Self-hosted Indic speech recognition for privacy and offline resilience.
- Same engine for **power-feeder outages and sewer overflows**: any network where residents notice failures.

## Live deployment (optional bonus)

`render.yaml` deploys the same Docker image on Render (free tier). Any Docker host works; the container listens on `$PORT`. Note that browser microphones require **HTTPS** on non-localhost URLs.

## License

MIT for the code. Noto Sans Telugu is © Google, licensed under the SIL Open Font License 1.1.
