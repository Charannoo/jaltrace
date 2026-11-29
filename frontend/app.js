/* JalTrace frontend: resident voice app + live network heatmap + operator console.
   No build step, no framework, no keys. Speech uses the browser's Web Speech API. */
(() => {
  "use strict";
  const $ = (s) => document.querySelector(s);
  const params = new URLSearchParams(location.search);
  const VIEW = params.get("view") || "split"; // split | resident | operator
  document.body.classList.add("view-" + VIEW);

  let SESSION = params.get("session");
  if (!SESSION) {
    try { SESSION = localStorage.getItem("jt_session"); } catch (_) { /* storage blocked */ }
    if (!SESSION) SESSION = "s" + Math.random().toString(36).slice(2, 10);
    try { localStorage.setItem("jt_session", SESSION); } catch (_) { /* ignore */ }
  }

  const LANG_NAME = { te: "తెలుగు", hi: "हिंदी", en: "English" };
  const LANG_CODE = { te: "te-IN", hi: "hi-IN", en: "en-IN" };
  const STATE_LABEL = { none: "No water", low: "Low pressure", normal: "Normal" };
  const SAMPLES = {
    te: ["ఉదయం నుండి నీళ్లు రావడం లేదు", "నీళ్లు చాలా తక్కువగా వస్తున్నాయి", "నీళ్లు బురదగా, మురికిగా వస్తున్నాయి", "నీళ్లు బాగానే వస్తున్నాయి"],
    hi: ["सुबह से पानी बिल्कुल नहीं आ रहा", "पानी बहुत कम आ रहा है", "पानी गंदा और मटमैला आ रहा है", "पानी ठीक आ रहा है"],
    en: ["No water since 6 am", "Water is coming but very weak", "The water is muddy and smells", "Water is fine here"],
  };

  let NET = null, HH = {}, NODES = {}, SNAP = null;
  let currentHH = null, LANG = "te";
  let busy = false, autoRunning = false, shownPendingTs = 0;

  // ------------------------------------------------------------------ api
  async function api(path, body) {
    const opt = body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
    const r = await fetch(path, opt);
    if (!r.ok) throw new Error(path + " " + r.status);
    return r.json();
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ------------------------------------------------------------------ map
  const X = (x) => 70 + (x + 1.2) * 170;
  const Y = (y) => 60 + (y + 0.9) * 100;
  const svgNS = "http://www.w3.org/2000/svg";
  function el(tag, attrs, parent) {
    const e = document.createElementNS(svgNS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }

  function buildMap() {
    const svg = $("#map");
    svg.innerHTML = "";
    const gGlow = el("g", {}, svg), gPipe = el("g", {}, svg), gLbl = el("g", {}, svg);
    const gHalo = el("g", {}, svg), gNode = el("g", {}, svg);
    el("g", { id: "overlay" }, svg);
    for (const l of NET.links) {
      const a = NODES[l.a], b = NODES[l.b];
      const w = 4 + l.diameter * 36;
      el("line", { id: "glow-" + l.id, class: "pipe-glow", x1: X(a.x), y1: Y(a.y), x2: X(b.x), y2: Y(b.y),
        stroke: "#EF4444", "stroke-opacity": 0, "stroke-width": w + 14 }, gGlow);
      el("line", { id: "pipe-" + l.id, class: "pipe", x1: X(a.x), y1: Y(a.y), x2: X(b.x), y2: Y(b.y),
        stroke: "#34345E", "stroke-width": w }, gPipe).appendChild(Object.assign(document.createElementNS(svgNS, "title"), { textContent: l.id + " · " + l.label }));
      const t = el("text", { class: "pid", x: (X(a.x) + X(b.x)) / 2 + 6, y: (Y(a.y) + Y(b.y)) / 2 - 4 }, gLbl);
      t.textContent = l.id;
    }
    for (const n of NET.nodes) {
      if (n.kind === "tank") {
        el("rect", { x: X(n.x) - 26, y: Y(n.y) - 22, width: 52, height: 40, rx: 8, fill: "#0E7490", stroke: "#22D3EE", "stroke-width": 2 }, gNode);
        const t = el("text", { class: "lbl", x: X(n.x) - 40, y: Y(n.y) + 38 }, gLbl); t.textContent = "Overhead tank";
        continue;
      }
      el("circle", { id: "halo-" + n.id, cx: X(n.x), cy: Y(n.y), r: 26, fill: "#EF4444", "fill-opacity": 0 }, gHalo);
      const c = el("circle", { id: "node-" + n.id, class: "node", cx: X(n.x), cy: Y(n.y), r: 11, fill: "#2A2A4A" }, gNode);
      c.appendChild(Object.assign(document.createElementNS(svgNS, "title"), { textContent: n.id + " · " + n.label }));
    }
    const lanes = ["Ganga St", "Godavari St", "Krishna St", "Kaveri St", "Musi St"];
    lanes.forEach((name, c) => {
      const t = el("text", { class: "lbl lane", x: X(c), y: Y(5) + 34, "text-anchor": "middle" }, gLbl); t.textContent = name;
    });
    const mr = el("text", { class: "lbl", x: X(2), y: Y(0) - 18, "text-anchor": "middle" }, gLbl); mr.textContent = "Tank Bund Rd (main)";
  }

  function heatColor(v) { // 0..1 -> slate -> amber -> red
    const lerp = (a, b, t) => Math.round(a + (b - a) * t);
    if (v < 0.5) { const t = v / 0.5; return `rgb(${lerp(52, 245, t)},${lerp(52, 158, t)},${lerp(94, 11, t)})`; }
    const t = (v - 0.5) / 0.5; return `rgb(${lerp(245, 239, t)},${lerp(158, 68, t)},${lerp(11, 68, t)})`;
  }

  function updateMap() {
    if (!SNAP || !NET) return;
    const lh = SNAP.link_heat, nh = SNAP.node_heat;
    const maxH = Math.max(0.15, ...Object.values(lh), ...Object.values(nh));
    const started = SNAP.reports.length > 0;
    for (const l of NET.links) {
      const v = started ? Math.min(1, Math.sqrt((lh[l.id] || 0) / maxH)) : 0;
      $("#pipe-" + l.id).setAttribute("stroke", heatColor(v));
      $("#glow-" + l.id).setAttribute("stroke-opacity", (v > 0.35 ? v * 0.35 : 0).toFixed(2));
    }
    const obsColor = { none: "#EF4444", low: "#F59E0B", normal: "#22D3EE" };
    for (const n of NET.nodes) {
      if (n.kind === "tank") continue;
      const o = SNAP.observations[n.id];
      $("#node-" + n.id).setAttribute("fill", o ? obsColor[o] : "#2A2A4A");
      const v = started ? Math.min(1, Math.sqrt((nh[n.id] || 0) / maxH)) : 0;
      $("#halo-" + n.id).setAttribute("fill-opacity", (v * 0.45).toFixed(2));
    }
    const ov = $("#overlay"); ov.innerHTML = "";
    const ask = SNAP.pending || SNAP.next_ask;
    if (ask && !SNAP.converged) {
      const n = NODES[ask.node];
      el("circle", { class: "askring", cx: X(n.x), cy: Y(n.y), r: 16 }, ov);
    }
    const mark = (targets, cls) => targets.forEach((t) => {
      if (NODES[t]) { const n = NODES[t]; el("circle", { class: cls, cx: X(n.x), cy: Y(n.y), r: 22 }, ov); }
      else {
        const l = NET.links.find((k) => k.id === t); if (!l) return;
        const a = NODES[l.a], b = NODES[l.b];
        const cx = (X(a.x) + X(b.x)) / 2, cy = (Y(a.y) + Y(b.y)) / 2;
        el("ellipse", { class: cls, cx, cy, rx: Math.abs(X(a.x) - X(b.x)) / 2 + 18, ry: Math.abs(Y(a.y) - Y(b.y)) / 2 + 18 }, ov);
      }
    });
    if (SNAP.recommendation) mark([...SNAP.recommendation.inspect_pipes, ...SNAP.recommendation.inspect_junctions], "target");
    if (SNAP.true_fault) mark([SNAP.true_fault.target], "truth");
  }

  // ------------------------------------------------------------------ operator UI
  function renderOperator() {
    if (!SNAP) return;
    const s = SNAP;
    $("#bits").textContent = s.entropy_bits.toFixed(2) + " bits";
    $("#bitsBar").style.width = Math.max(2, (100 * s.entropy_bits) / s.max_entropy_bits) + "%";
    $("#hypText").textContent = `${s.hypotheses} failure hypotheses simulated · ${s.reports.length} voice report${s.reports.length === 1 ? "" : "s"} heard`;

    const q = s.next_ask;
    if (s.converged) {
      $("#askBody").innerHTML = `<span class="eig">Fault localised. No more questions needed.</span>`;
    } else if (q) {
      $("#askBody").innerHTML = `<div class="askname">📍 <b>${esc(q.name)}</b> · ${esc(q.address)}</div>
        <div class="muted">Speaks ${LANG_NAME[q.lang]}</div>
        <div class="eig">Expected information gain: ${q.eig_bits.toFixed(2)} bits</div>
        <div class="sub">Chosen because this answer best separates the remaining failure hypotheses.</div>`;
    } else {
      $("#askBody").innerHTML = `<span class="muted">${s.reports.length ? "No household would add information." : "Waiting for the first voice report…"}</span>`;
    }
    $("#callBtn").disabled = !q || s.converged || autoRunning;
    $("#autoBtn").disabled = (!q || s.converged) && !autoRunning;
    $("#autoBtn").textContent = autoRunning ? "Stop" : "Auto-investigate";

    $("#suspects").innerHTML = s.reports.length ? s.groups.slice(0, 5).map((g) => `
      <li><span class="p">${(g.prob * 100).toFixed(1)}%</span>${esc(g.label)}
      <div class="pbar"><div style="width:${(g.prob * 100).toFixed(1)}%"></div></div></li>`).join("")
      : `<li class="muted">All ${s.hypotheses} failures equally likely until someone speaks.</li>`;

    $("#feed").innerHTML = s.reports.length ? s.reports.slice().reverse().map((r) => `
      <li><div class="meta">${esc(r.name)} · ${esc(r.address)} · ${LANG_NAME[r.lang] || r.lang} · ${esc(r.source)}</div>
      <div class="t">“${esc(r.text)}”</div>
      <div><span class="chip-state ${r.state}">${STATE_LABEL[r.state]}</span>${r.muddy ? '<span class="chip-state muddy">Muddy</span>' : ""}
      ${r.since ? `<span class="meta">${esc(r.since)}</span>` : ""}
      <span class="meta"> · uncertainty ${r.entropy_before.toFixed(2)} → ${r.entropy_after.toFixed(2)} bits · ${esc(r.parser)}</span></div></li>`).join("")
      : `<li class="muted">No reports yet.</li>`;

    const b = $("#banner");
    if (s.recommendation) {
      const r = s.recommendation;
      let html = `🔧 <b>Dispatch crew:</b> ${esc(r.label)}<br>${(r.confidence * 100).toFixed(0)}% confidence after <b>${r.voice_reports_used}</b> voice reports · about ${r.affected_households} households affected.`;
      if (s.true_fault) {
        const ok = s.true_fault.group === r.group;
        html += `<br>${ok ? "✅ Matches the hidden fault" : "❌ Hidden fault was"}: ${esc(s.true_fault.label)}`;
        b.classList.toggle("truth-ok", ok);
      } else b.classList.remove("truth-ok");
      b.innerHTML = html; b.classList.remove("hidden");
    } else if (s.true_fault) {
      b.innerHTML = `Hidden fault: ${esc(s.true_fault.label)}`; b.classList.remove("hidden"); b.classList.add("truth-ok");
    } else b.classList.add("hidden");
  }

  function render() { renderOperator(); updateMap(); maybeShowPending(); }

  // ------------------------------------------------------------------ resident UI
  function setLang(l) {
    LANG = l;
    document.querySelectorAll(".lang").forEach((b) => b.classList.toggle("active", b.dataset.lang === l));
    $("#chips").innerHTML = SAMPLES[l].map((t) => `<button type="button">${esc(t)}</button>`).join("");
  }
  function selectHousehold(id) {
    if (!HH[id]) return;
    currentHH = id;
    $("#householdSel").value = id;
    const h = HH[id];
    $("#whoCard").innerHTML = `<b>${esc(h.name)}</b> · ${esc(h.address)}<br>Preferred language: ${LANG_NAME[h.lang]}`;
    setLang(h.lang);
  }
  function hint(t) { $("#micHint").textContent = t; }
  function renderTranscript(final, interim) {
    $("#transcript").innerHTML = esc(final) + (interim ? ` <span class="interim">${esc(interim)}</span>` : "");
  }

  async function submitReport(text, source) {
    if (!currentHH || !text.trim()) return;
    renderTranscript(text, "");
    $("#understood").innerHTML = '<span class="muted">Understanding…</span>';
    try {
      const res = await api("/api/report", { session: SESSION, household: currentHH, text, source });
      const u = res.understood;
      if (!res.accepted) { $("#understood").innerHTML = `<span class="muted">${esc(res.message)}</span>`; return; }
      $("#understood").innerHTML = `Heard: <span class="chip-state ${u.state}">${STATE_LABEL[u.state]}</span>` +
        (u.muddy ? '<span class="chip-state muddy">Muddy water</span>' : "") + (u.since ? `<span class="muted">${esc(u.since)}</span>` : "") +
        ` <span class="muted">· ${u.engine}</span>`;
      $("#callCard").classList.add("hidden");
      SNAP = res.state; render();
      hint("Thank you. Your report is helping locate the problem.");
    } catch (e) {
      $("#understood").innerHTML = `<span class="muted">Could not reach the server.</span>`;
    }
  }

  // ------------------------------------------------------------------ speech
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let rec = null;
  function startListening() {
    if (!SR) { hint("Voice input needs Chrome or Edge. You can type below."); return; }
    if (rec) { rec.stop(); return; }
    let final = "";
    rec = new SR();
    rec.lang = LANG_CODE[LANG];
    rec.interimResults = true;
    rec.continuous = false;
    rec.onstart = () => { $("#micBtn").classList.add("listening"); hint("Listening… speak in " + LANG_NAME[LANG]); renderTranscript("", ""); };
    rec.onresult = (e) => {
      let interim = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const t = e.results[i][0].transcript;
        if (e.results[i].isFinal) final += t; else interim += t;
      }
      renderTranscript(final, interim);
    };
    rec.onerror = (e) => {
      hint(e.error === "not-allowed" ? "Microphone blocked. Allow mic access, or type below." :
           e.error === "no-speech" ? "Didn't hear anything. Tap and try again." : "Voice error: " + e.error);
    };
    rec.onend = () => {
      $("#micBtn").classList.remove("listening");
      rec = null;
      if (final.trim()) submitReport(final.trim(), SNAP && SNAP.pending && SNAP.pending.household === currentHH ? "followup" : "voice");
    };
    try { rec.start(); } catch (e) { rec = null; hint("Could not start the microphone."); }
  }

  function speak(text, lang) {
    return new Promise((resolve) => {
      if (!("speechSynthesis" in window)) return resolve();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = LANG_CODE[lang];
      const v = speechSynthesis.getVoices().find((x) => x.lang && x.lang.toLowerCase().startsWith(lang));
      if (v) u.voice = v;
      u.rate = 0.98;
      u.onend = resolve; u.onerror = resolve;
      speechSynthesis.cancel();
      speechSynthesis.speak(u);
      setTimeout(resolve, 15000);
    });
  }

  async function maybeShowPending() {
    const p = SNAP && SNAP.pending;
    if (!p || p.ts === shownPendingTs || VIEW === "operator") return;
    shownPendingTs = p.ts;
    selectHousehold(p.household);
    $("#questionText").textContent = p.question;
    $("#callCard").classList.remove("hidden");
    $("#transcript").innerHTML = ""; $("#understood").innerHTML = "";
    hint("Answer by voice: tap the mic");
    if (!autoRunning) {
      await speak(p.question, p.lang);
      if (SR && SNAP.pending && SNAP.pending.ts === p.ts) startListening();
    }
  }

  async function simulateAnswer() {
    if (!currentHH) return;
    const r = await api("/api/simulate_answer", { session: SESSION, household: currentHH });
    let shown = "";
    for (const ch of r.text) { shown += ch; renderTranscript(shown, ""); await sleep(autoRunning ? 8 : 22); }
    await submitReport(r.text, "simulated");
  }

  // ------------------------------------------------------------------ operator actions
  async function askNext() {
    const q = SNAP && SNAP.next_ask; if (!q) return;
    SNAP = await api("/api/ask", { session: SESSION, household: q.household });
    render();
  }
  async function autoInvestigate() {
    if (autoRunning) { autoRunning = false; render(); return; }
    autoRunning = true; render();
    for (let i = 0; i < 14 && autoRunning; i++) {
      if (!SNAP.next_ask || SNAP.converged) break;
      await askNext();
      await sleep(900);
      await simulateAnswer();
      await sleep(700);
    }
    autoRunning = false; render();
  }

  async function startIncident() {
    const tf = $("#scenarioSel").value || null;
    const snap = await api("/api/session/reset", { session: SESSION, true_fault: tf });
    SNAP = snap; shownPendingTs = 0;
    $("#callCard").classList.add("hidden"); $("#transcript").innerHTML = ""; $("#understood").innerHTML = "";
    if (snap.suggested_reporter) {
      selectHousehold(snap.suggested_reporter);
      hint(`${HH[snap.suggested_reporter].name} has a problem with water. Tap the mic and report it.`);
    } else hint("Tap and tell us about your water");
    render();
  }

  // ------------------------------------------------------------------ boot
  async function boot() {
    const [cfg, net] = await Promise.all([api("/api/config"), api("/api/network")]);
    NET = net;
    net.nodes.forEach((n) => (NODES[n.id] = n));
    net.households.forEach((h) => (HH[h.id] = h));
    $("#engineBadge").textContent = cfg.engine.startsWith("WNTR") ? "Hydraulics: WNTR (EPA)" : "Hydraulics: graph approx.";
    $("#engineBadge").classList.add("on");
    $("#aiBadge").textContent = cfg.ai.enabled ? "Understanding: Gemini + rules" : "Understanding: keyless rules (AI key not set)";
    if (cfg.ai.enabled) $("#aiBadge").classList.add("on");

    const sel = $("#householdSel");
    const byStreet = {};
    net.households.forEach((h) => { const st = h.address.split(", ").slice(1).join(", ").split(",")[0]; (byStreet[st] = byStreet[st] || []).push(h); });
    sel.innerHTML = Object.entries(byStreet).map(([st, hs]) => `<optgroup label="${esc(st)}">${hs.map((h) =>
      `<option value="${h.id}">${esc(h.name)} · ${esc(h.address)} (${LANG_NAME[h.lang]})</option>`).join("")}</optgroup>`).join("");
    const sc = $("#scenarioSel");
    sc.insertAdjacentHTML("beforeend", `<optgroup label="Demo: choose the hidden fault">${net.scenarios.map((s) =>
      `<option value="${s.id}">${esc(s.label)}</option>`).join("")}</optgroup>`);

    buildMap();
    selectHousehold(params.get("house") || net.households[0].id);
    SNAP = await api("/api/state?session_id=" + encodeURIComponent(SESSION));
    render();

    sel.addEventListener("change", () => selectHousehold(sel.value));
    document.querySelectorAll(".lang").forEach((b) => b.addEventListener("click", () => setLang(b.dataset.lang)));
    $("#chips").addEventListener("click", (e) => { if (e.target.tagName === "BUTTON") submitReport(e.target.textContent, "typed"); });
    $("#typedForm").addEventListener("submit", (e) => { e.preventDefault(); const v = $("#typedInput").value; $("#typedInput").value = ""; submitReport(v, "typed"); });
    $("#micBtn").addEventListener("click", startListening);
    $("#replayBtn").addEventListener("click", () => SNAP.pending && speak(SNAP.pending.question, SNAP.pending.lang));
    $("#simBtn").addEventListener("click", simulateAnswer);
    $("#callBtn").addEventListener("click", askNext);
    $("#autoBtn").addEventListener("click", autoInvestigate);
    $("#startBtn").addEventListener("click", startIncident);
    $("#revealBtn").addEventListener("click", async () => { SNAP = await api("/api/reveal", { session: SESSION }); render(); });
    if ("speechSynthesis" in window) speechSynthesis.getVoices();

    // multi-device sync (operator laptop + resident phone on the same ?session=)
    setInterval(async () => {
      if (busy || autoRunning || document.hidden) return;
      busy = true;
      try {
        const s = await api("/api/state?session_id=" + encodeURIComponent(SESSION));
        const changed = !SNAP || s.reports.length !== SNAP.reports.length || (s.pending && s.pending.ts) !== (SNAP.pending && SNAP.pending.ts) || s.converged !== SNAP.converged;
        if (changed) { SNAP = s; render(); }
      } catch (_) { /* offline tick */ } finally { busy = false; }
    }, 2500);
  }

  boot().catch((e) => { document.body.insertAdjacentHTML("afterbegin", `<p style="padding:12px;color:#FCA5A5">JalTrace failed to load: ${esc(e.message)}</p>`); });
})();
