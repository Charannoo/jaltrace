# JalTrace: 3-minute demo video script

Target: **2:50**. Record the screen at 1600×900 in Chrome, with your mic on. Speak yourself for at least two reports; let judges *hear* real voice.

| Time | On screen | Say (voiceover) |
|---|---|---|
| 0:00–0:20 | Title card → app idle | "When water stops in a Hyderabad colony, residents call the water board and someone types a complaint. The board learns *who* has a problem, but not *which pipe failed*. Crews inspect lane by lane." |
| 0:20–0:35 | Click **Start incident** (hidden fault) | "This is Jal Colony: an overhead tank, a main road, five lanes, simulated with the US EPA's WNTR hydraulic engine. We've hidden a pipe failure somewhere. 51 possibilities." |
| 0:35–1:00 | Tap mic, **speak Telugu**: *"ఉదయం నుండి నీళ్లు రావడం లేదు"* | "A resident just speaks, in Telugu. No form, no typing. JalTrace understands *no water since morning*, and the heatmap lights up every pipe that could explain it. Uncertainty drops from 5.7 bits." |
| 1:00–1:30 | Point at **Whom to ask next** → click **Ask by voice** → phone rings, question is spoken in Hindi → **answer by voice** | "Here's the key idea. Instead of waiting for more complaints, JalTrace *chooses whom to ask*: the household whose answer will cut uncertainty the most. It calls them in their own language, and they answer by voice." |
| 1:30–2:05 | Click **Auto-investigate** (or answer 2 more by voice) | "Each spoken answer updates a Bayesian model over every simulated failure. Watch the heatmap tighten." |
| 2:05–2:25 | Banner: **Dispatch crew: … NN% after N voice reports** → **Reveal truth** ✅ | "A handful of voice answers, and it names the exact pipe segment. In our benchmark JalTrace needs about 6 reports on average; asking random households succeeds only 26% of the time, using more than twice as many calls." |
| 2:25–2:45 | Terminal: `docker compose up` → app; flash README benchmark table | "It runs without any API keys: `docker compose up`, browser speech, pre-computed hydraulics. Plug in a water board's real network model and the same engine works." |
| 2:45–2:50 | Logo + tagline | "JalTrace. Every voice is a sensor." |

**Before recording:** pick the hidden fault from the dropdown (e.g. *Pipe break on P22*) so you know which lane is affected, then choose a Telugu-speaking resident on that lane as the first reporter. Do one dry run. Keep the video **under 3:00**, and upload it to YouTube as **Unlisted** (not Private).
