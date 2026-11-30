# JalTrace: 3-minute demo video script

Target: **2:50**. Record the screen at 1600×900 in **Chrome**, with your microphone on and system audio captured, so judges hear the read-back. Speak at least the first report and its confirmation yourself; that part must be **live voice**. Everything answered with the demo buttons is labelled **SIMULATED** on screen, so say so in the voiceover too.

**Before recording**
1. `docker compose up --build`, then open http://localhost:8000 (localhost counts as a secure context, so the mic works).
2. Check that a Telugu or Hindi TTS voice is installed (Chrome on Windows / Android usually has Hindi; Telugu varies). If the resident panel says *"No Telugu voice is installed"*, demo the first report in **Hindi or English** instead.
3. In the top-right dropdown, choose a known injected fault, e.g. **Pipe break on P22**. Pick a resident on Kaveri St whose language you can speak.
4. Do one full dry run, then press **Start incident** again to reset.

| Time | On screen | Say (voiceover) |
|---|---|---|
| 0:00–0:15 | App idle; point at the **SYNTHETIC NETWORK** label | "When water stops in a colony, the water board learns *who* has a problem but not *which pipe group* to inspect first. This is JalTrace, running on a synthetic colony network simulated with the US EPA's WNTR engine. It is not a real utility." |
| 0:15–0:45 | **Start incident** (demo, hidden fault). Tap mic, **speak**: *"ఉదయం నుండి నీళ్లు రావడం లేదు"* / *"सुबह से पानी बिल्कुल नहीं आ रहा"*. Transcript appears with the **LIVE VOICE** badge and the extracted fields. | "A resident just speaks in their own language. JalTrace shows what it heard and what it understood: no water, since morning." |
| 0:45–1:05 | JalTrace **reads it back aloud**. You say **"అవును"** / **"हाँ"**. It asks *"Is water normally supplied at this time?"* You say **"yes"**. The status card and heatmap update. | "It reads its understanding back, and the resident confirms by voice. Then it checks this is normal supply time, because a scheduled shutdown is not a pipe fault. Only now does the report become evidence." |
| 1:05–1:25 | Point at **Ask the right household next**: name, information gain, predicted answer split. Click **Ask by voice**: the resident card rings and the question is spoken. | "Instead of waiting for more complaints, JalTrace picks the household whose answer would split the remaining possibilities most, and asks them by voice." |
| 1:25–1:45 | Answer this one by voice with a **correction**: *"no water"*, then at the read-back say *"नहीं, पानी कम आ रहा है"* / *"no, it's low pressure"*. The log shows *corrected by resident*. | "Residents can correct it by voice. Saying the same thing twice never inflates confidence: each household has one current report, and the model is recomputed from scratch." |
| 1:45–2:10 | Click **Auto-investigate (simulated)**. Point at the **SIMULATED** badges and the counters: *Live voice 2 · Simulated N*. | "To save time, the remaining households are answered by simulated residents. They are clearly labelled and counted separately, and never shown as live voice." |
| 2:10–2:30 | Status card: all gates ✓ → **Inspect this pipe group first**; the banner shows the candidate group and *model-estimated confidence*. Then click **Reveal injected fault** → ✅. | "When confidence passes 80% with at least three households and no conflicting reports, it recommends which pipe group to inspect first, showing every candidate it cannot tell apart. This is model-estimated confidence, not a verified diagnosis. Only now do we reveal the injected fault." |
| 2:30–2:45 | Optional: **Live mode**, one resident says *"no water"* and answers **"no"** to the supply-time question → **Diagnosis on hold**. | "And when the evidence doesn't support a pipe, for example outside supply hours, JalTrace holds the diagnosis and says why." |
| 2:45–2:50 | Logo + tagline | "JalTrace. Every voice is a sensor. Ask the right household next." |

**Do not say:** that it is deployed with a water board, makes phone calls, has field accuracy, or is the first system of its kind. **Safe to say:** the benchmark figures in the README *as simulated, in-model results* (for example 100% correct candidate group with truthful simulated answers, in 5.7 reports on average; 66% correct / 10% wrong / 24% abstained with noisy simulated answers).

Keep the video **under 3:00** and upload it to YouTube as **Unlisted** (not Private).
