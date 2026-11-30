/* JalTrace frontend: resident voice app + live network heatmap + operator console.
   No build step, no framework, no keys. Speech uses the browser's Web Speech API.

   Resident flow: speak -> transcript + extracted fields -> spoken read-back ->
   resident confirms or corrects (voice, tap, or text) -> for "no water" / "low
   pressure", resident says whether water is normally supplied now -> only then
   does the observation reach the model. */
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
  const LANG_EN = { te: "Telugu", hi: "Hindi", en: "English" };
  const LANG_CODE = { te: "te-IN", hi: "hi-IN", en: "en-IN" };
  const STATE_LABEL = { none: "No water", low: "Low pressure", normal: "Normal" };
  const SOURCE_LABEL = { live_voice: "Live voice", typed: "Typed", simulated: "Simulated" };
  const HOLD_LABEL = { scheduled_off: "Held · not normal supply time", supply_unverified: "Held · supply time unverified" };
  const SUPPLY_LABEL = { yes: "normally supplied now", no: "not normally supplied now", unsure: "resident unsure of supply time", observed_flowing: "water observed flowing" };
  const UI = { // resident-facing button labels: native + English
    en: { yes: "Yes, correct", no: "No", dk: "I don't know", sYes: "Yes", sNo: "No", sUnsure: "Not sure", none: "No water", low: "Low pressure", normal: "Normal" },
    hi: { yes: "हाँ, सही है", no: "नहीं", dk: "पता नहीं", sYes: "हाँ", sNo: "नहीं", sUnsure: "पता नहीं", none: "पानी नहीं", low: "कम दबाव", normal: "ठीक है" },
    te: { yes: "అవును, సరైనదే", no: "కాదు", dk: "తెలియదు", sYes: "అవును", sNo: "లేదు", sUnsure: "తెలియదు", none: "నీళ్లు రావట్లేదు", low: "తక్కువ ప్రెషర్", normal: "బాగానే ఉన్నాయి" },
  };
  const SAMPLES = {
    te: ["ఉదయం నుండి నీళ్లు రావడం లేదు", "నీళ్లు చాలా తక్కువగా వస్తున్నాయి", "నీళ్లు బాగానే వస్తున్నాయి", "నీళ్లు బురదగా, మురికిగా వస్తున్నాయి"],
    hi: ["सुबह से पानी बिल्कुल नहीं आ रहा", "पानी बहुत कम आ रहा है", "पानी ठीक आ रहा है", "पानी गंदा और मटमैला आ रहा है"],
    en: ["No water since 6 am", "Water is coming but very weak", "Water is fine here", "The water is muddy and smells"],
  };

  let NET = null, HH = {}, NODES = {}, SNAP = null, CFG = null;
  let currentHH = null, LANG = "te";
  let busy = false, autoRunning = false, shownPendingTs = 0;
  let DRAFT = null; // { ...server draft, final_state, decision }

  // ------------------------------------------------------------------ api
  async function api(path, body) {
    const opt = body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
    const r = await fetch(path, opt);
    if (!r.ok) {
      let msg = path + " " + r.status;
      try { const j = await r.json(); if (j.detail) msg = typeof j.detail === "string" ? j.detail : msg; } catch (_) { /* not json */ }
      const err = new Error(msg); err.status = r.status; throw err;
    }
    return r.json();
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const pct = (p) => (p * 100).toFixed(p >= 0.995 || p < 0.1 ? 1 : 0) + "%";
  const srcBadge = (s) => s ? `<span class="src ${esc(s)}">${esc(SOURCE_LABEL[s] || s)}</span>` : "";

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
    const wm = el("text", { class: "watermark", x: 985, y: 712, "text-anchor": "end" }, svg); wm.textContent = "SYNTHETIC NETWORK · not a real utility";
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
    const started = Object.keys(SNAP.observations).length > 0;
    for (const l of NET.links) {
      const v = started ? Math.min(1, Math.sqrt((lh[l.id] || 0) / maxH)) : 0;
      $("#pipe-" + l.id).setAttribute("stroke", heatColor(v));
      $("#glow-" + l.id).setAttribute("stroke-opacity", (v > 0.35 ? v * 0.35 : 0).toFixed(2));
    }
    const obsColor = { none: "#EF4444", low: "#F59E0B", normal: "#22D3EE" };
    for (const n of NET.nodes) {
      if (n.kind === "tank") continue;
      const o = SNAP.node_obs[n.id];
      const c = $("#node-" + n.id);
      c.setAttribute("fill", o && o.eligible ? obsColor[o.state] : "#2A2A4A");
      c.classList.toggle("held", !!(o && !o.eligible));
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
    if (SNAP.recommendation) mark(SNAP.recommendation.members.map((m) => m.target), "target");
    if (SNAP.true_fault) mark([SNAP.true_fault.target], "truth");
  }

  // ------------------------------------------------------------------ operator UI
  function membersText(members) {
    return members.map((m) => (m.type === "break" ? `break on ${m.target}` : `leak near ${m.target}`)).join(" · ");
  }

  function renderStatus(s) {
    const st = s.status;
    const card = $("#statusCard");
    card.className = "card status st-" + st.code;
    $("#statusTitle").textContent = st.title;
    $("#statusDetail").textContent = st.detail;
    const c = st.checks;
    $("#checks").innerHTML = Object.keys(s.current).length || s.reports.length ? [
      [c.confidence.ok, `Confidence ${pct(c.confidence.value)} (needs ${pct(c.confidence.need)})`],
      [c.households.ok, `${c.households.value} household${c.households.value === 1 ? "" : "s"} with usable reports (needs ${c.households.need})`],
      [c.abnormal.ok, `${c.abnormal.value} confirmed abnormal report${c.abnormal.value === 1 ? "" : "s"} (needs 1)`],
      [c.conflicts.ok, `${c.conflicts.value} contradicting report${c.conflicts.value === 1 ? "" : "s"} (max ${c.conflicts.max}, or 20%)`],
    ].map(([ok, t]) => `<li class="${ok ? "ok" : "no"}">${ok ? "✓" : "·"} ${esc(t)}</li>`).join("") : "";
  }

  function renderOperator() {
    if (!SNAP) return;
    const s = SNAP;
    renderStatus(s);
    $("#bits").textContent = s.entropy_bits.toFixed(2) + " bits";
    $("#bitsBar").style.width = Math.max(2, (100 * s.entropy_bits) / s.max_entropy_bits) + "%";
    $("#hypText").textContent = `${s.hypotheses} simulated failure hypotheses · ${s.counts.households} household${s.counts.households === 1 ? "" : "s"} with a current confirmed report`;
    const k = s.counts;
    $("#counts").innerHTML = `In model: ${srcBadge("live_voice")}${k.live_voice} ${srcBadge("typed")}${k.typed} ${srcBadge("simulated")}${k.simulated}` +
      `<span class="muted"> · held ${k.held} · don't know ${k.unknown} · replaced ${k.replaced}</span>`;

    const q = s.next_ask;
    if (s.converged) {
      $("#askBody").innerHTML = `<span class="eig">Recommendation gates met. No more questions needed.</span>`;
    } else if (q) {
      const pa = q.predicted_answer;
      $("#askBody").innerHTML = `<div class="askname">📍 <b>${esc(q.name)}</b> · ${esc(q.address)}</div>
        <div class="muted">Speaks ${LANG_EN[q.lang]} · pipe junction ${esc(q.node)}</div>
        <div class="eig">Expected information gain: ${q.eig_bits.toFixed(2)} bits (highest of all unasked households)</div>
        <div class="sub">Why: the model is split on what this household is experiencing. Predicted answer:
          <b>${pct(pa.none)}</b> no water · <b>${pct(pa.low)}</b> low · <b>${pct(pa.normal)}</b> normal.
          Any answer rules out a large share of the remaining candidates.</div>`;
    } else {
      $("#askBody").innerHTML = `<span class="muted">${s.status.code === "awaiting" ? "Waiting for a confirmed report…" :
        s.status.code === "held" ? "Not investigating: reports are on hold until supply time is verified." :
        s.status.code === "no_fault" ? "Not investigating: no confirmed abnormal report." : "No remaining household would add useful information."}</span>`;
    }
    $("#callBtn").disabled = !q || s.converged || autoRunning;
    $("#autoBtn").disabled = !s.demo_active || ((!q || s.converged) && !autoRunning);
    $("#autoBtn").textContent = autoRunning ? "Stop" : "Auto-investigate (simulated)";
    $("#simBtn").disabled = !s.demo_active;
    $("#revealBtn").disabled = !s.demo_active || s.revealed;
    $("#modeBadge").textContent = s.demo_active ? "Demo · hidden injected fault" : "Live mode · no injected fault";
    $("#modeBadge").classList.toggle("demo-on", s.demo_active);

    const started = Object.keys(s.observations).length > 0;
    $("#suspects").innerHTML = started ? s.groups.slice(0, 5).map((g) => `
      <li><span class="p">${pct(g.prob)}</span>${esc(g.label)}
      ${g.members.length > 1 ? `<div class="members">${g.members.length} indistinguishable candidates: ${esc(membersText(g.members))}</div>` : ""}
      <div class="pbar"><div style="width:${(g.prob * 100).toFixed(1)}%"></div></div></li>`).join("")
      : `<li class="muted">All ${s.hypotheses} simulated failures are equally likely until a resident confirms a usable report.</li>`;

    const qw = s.quality_warnings;
    $("#qualityCard").classList.toggle("hidden", !qw.length);
    $("#quality").innerHTML = qw.map((w) => `<li><div class="meta">${esc(w.name)} · ${esc(w.address)} ${srcBadge(w.source)}</div><div class="t">“${esc(w.text)}”</div></li>`).join("");

    $("#feed").innerHTML = s.reports.length ? s.reports.slice().reverse().map(feedItem).join("") : `<li class="muted">No reports yet.</li>`;
    renderBanner(s);
  }

  function feedItem(r) {
    const head = `<div class="meta">${esc(r.name)} · ${esc(r.address)} · ${LANG_EN[r.lang] || r.lang} ${srcBadge(r.source)}</div>
      <div class="t">“${esc(r.text)}”</div>`;
    if (r.kind === "unknown") return `<li class="ev unknown">${head}<div><span class="tagx">Said "don't know"</span><span class="meta"> model unchanged; will not be re-asked</span></div></li>`;
    if (r.kind === "rejected") return `<li class="ev rejected">${head}<div><span class="tagx">Interpretation rejected by resident</span><span class="meta"> (heard ${esc(STATE_LABEL[r.said_state] || "unclear")}) · not used</span></div></li>`;
    if (r.kind === "quality") return `<li class="ev">${head}<div><span class="chip-state muddy">Quality warning only</span><span class="meta"> no flow information · not used for location</span></div></li>`;
    const status = r.eligible ? `<span class="tagx ok">Confirmed · in model</span>` : `<span class="tagx hold">${esc(HOLD_LABEL[r.hold_reason] || "Held")}</span>`;
    const notes = [];
    if (r.corrected) notes.push(`corrected by resident (heard ${esc(STATE_LABEL[r.said_state] || "unclear")})`);
    if (r.replaced) notes.push(r.duplicate ? "repeat of current report: no change" : `replaced earlier report (${esc(STATE_LABEL[r.replaced])})`);
    notes.push(esc(SUPPLY_LABEL[r.supply_expected] || ""));
    const tb = r.top_before, ta = r.top_after;
    const moved = r.eligible && tb && ta ? (tb.group === ta.group ? `top candidate ${pct(tb.prob)} → ${pct(ta.prob)}` : `top candidate changed to ${esc(ta.label)} (${pct(ta.prob)})`) : "";
    return `<li class="ev ${r.eligible ? "" : "held"}">${head}
      <div><span class="chip-state ${r.state}">${STATE_LABEL[r.state]}</span>${r.muddy ? '<span class="chip-state muddy">Muddy</span>' : ""}${status}
      ${r.since ? `<span class="meta">${esc(r.since)}</span>` : ""}</div>
      <div class="meta">${notes.filter(Boolean).join(" · ")}</div>
      <div class="meta">uncertainty ${r.entropy_before.toFixed(2)} → ${r.entropy_after.toFixed(2)} bits${moved ? " · " + moved : ""}${r.parser ? " · parser: " + esc(r.parser) : ""}</div></li>`;
  }

  function renderBanner(s) {
    const b = $("#banner");
    b.className = "banner";
    let html = "";
    if (s.recommendation) {
      const r = s.recommendation, bs = r.by_source;
      html = `🔧 <b>Inspect first:</b> ${esc(r.label)}`;
      if (r.indistinguishable) html += `<br><span class="sub2">Candidate group (tap reports cannot tell these apart): ${esc(membersText(r.members))}</span>`;
      html += `<br>Model-estimated confidence <b>${pct(r.confidence)}</b> from ${r.households_used} households ` +
        `(${bs.live_voice} live voice, ${bs.typed} typed, ${bs.simulated} simulated). About ${r.affected_households} registered households would be affected. ` +
        `<span class="sub2">Not a verified diagnosis: confirm on site.</span>`;
    } else if (["held", "review", "no_fault"].includes(s.status.code)) {
      b.classList.add("abstain");
      html = `⏸ <b>${esc(s.status.title)}</b><br><span class="sub2">${esc(s.status.detail)}</span>`;
    }
    if (s.true_fault) {
      const ok = s.recommendation && s.true_fault.group === s.recommendation.group;
      html += `${html ? "<br>" : ""}${s.recommendation ? (ok ? "✅ Recommendation contains the injected fault" : "❌ Injected fault was elsewhere") : "Injected fault"}: ${esc(s.true_fault.label)}`;
      if (ok) b.classList.add("truth-ok");
    }
    b.innerHTML = html;
    b.classList.toggle("hidden", !html);
  }

  function render() { renderOperator(); updateMap(); maybeShowPending(); }

  // ------------------------------------------------------------------ capability notices
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const notes = new Set();
  function capNote(msg) { notes.add(msg); $("#capNote").innerHTML = [...notes].map(esc).join("<br>"); $("#capNote").classList.remove("hidden"); }
  function checkCapabilities() {
    if (!SR) capNote("Voice input is not supported in this browser. Use Chrome or Edge, or type / tap below.");
    else if (!window.isSecureContext) capNote("Microphone needs HTTPS or localhost. Type / tap below instead.");
    if (!("speechSynthesis" in window)) capNote("This browser cannot speak aloud. Questions and read-backs are shown as text.");
  }

  // ------------------------------------------------------------------ resident UI
  function setLang(l) {
    LANG = l;
    document.querySelectorAll(".lang").forEach((b) => b.classList.toggle("active", b.dataset.lang === l));
    $("#chips").innerHTML = SAMPLES[l].map((t) => `<button type="button">${esc(t)}</button>`).join("");
    const u = UI[l], en = UI.en;
    const lab = (key) => l === "en" ? esc(en[key]) : `${esc(u[key])} <small>${esc(en[key])}</small>`;
    $("#yesBtn").innerHTML = lab("yes"); $("#noBtn").innerHTML = lab("no"); $("#dkBtn").innerHTML = lab("dk");
    $("#sYes").innerHTML = lab("sYes"); $("#sNo").innerHTML = lab("sNo"); $("#sUnsure").innerHTML = lab("sUnsure");
    $("#cNone").innerHTML = lab("none"); $("#cLow").innerHTML = lab("low"); $("#cNormal").innerHTML = lab("normal");
  }
  function selectHousehold(id) {
    if (!HH[id]) return;
    if (currentHH !== id) { clearDialog(); if (currentHH) hint("Tap and tell us about your water"); }
    currentHH = id;
    $("#householdSel").value = id;
    const h = HH[id];
    $("#whoCard").innerHTML = `<b>${esc(h.name)}</b> · ${esc(h.address)}<br>Household ID ${esc(h.id)} · prefers ${LANG_NAME[h.lang]}`;
    setLang(h.lang);
  }
  function hint(t) { $("#micHint").textContent = t; }
  function renderTranscript(final, interim) {
    $("#transcript").innerHTML = esc(final) + (interim ? ` <span class="interim">${esc(interim)}</span>` : "");
  }
  function clearDialog() {
    DRAFT = null;
    $("#dialog").classList.add("hidden");
    $("#supplyBox").classList.add("hidden");
    $("#understood").innerHTML = "";
    $("#srcBadge").innerHTML = "";
  }
  function setDialogEnabled(on) {
    document.querySelectorAll("#dialog button").forEach((b) => (b.disabled = !on));
  }

  function showDraft(d) {
    const f = [["Flow", d.state ? `<span class="chip-state ${d.state}">${STATE_LABEL[d.state]}</span>` : `<span class="muted">not stated</span>`],
      ["Water quality", d.muddy ? `<span class="chip-state muddy">Muddy / dirty</span> <span class="muted">(operator warning only)</span>` : `<span class="muted">no complaint</span>`],
      ["Since", d.since ? esc(d.since) : `<span class="muted">not stated</span>`],
      ["Understood by", esc(d.parser === "gemini" ? "Gemini + rules" : "keyless rules parser")]];
    $("#fields").innerHTML = f.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("");
    $("#readback").textContent = "🔊 " + d.readback;
    $("#confirmRow").classList.remove("hidden");
    $("#correctRow").classList.remove("hidden");
    $("#supplyBox").classList.add("hidden");
    $("#dialog").classList.remove("hidden");
    setDialogEnabled(true);
    $("#understood").innerHTML = `<span class="muted">Not recorded yet: please confirm.</span>`;
  }

  async function beginReport(text, source) {
    if (!currentHH || !text.trim()) return;
    clearDialog();
    renderTranscript(text, "");
    $("#understood").innerHTML = '<span class="muted">Understanding…</span>';
    let res;
    try {
      res = await api("/api/interpret", { session: SESSION, household: currentHH, text, source });
    } catch (e) { $("#understood").innerHTML = `<span class="muted">Could not reach the server.</span>`; return; }
    $("#srcBadge").innerHTML = srcBadge(res.source) + (res.source_forced ? ` <span class="muted">(server-generated demo answer)</span>` : "");
    if (res.kind === "unclear") { $("#understood").innerHTML = `<span class="muted">${esc(res.message)}</span>`; return; }
    if (res.kind === "unknown") {
      SNAP = res.state; render(); $("#callCard").classList.add("hidden");
      $("#understood").innerHTML = `<span class="tagx">Recorded as "don't know"</span> <span class="muted">The model was not updated.</span>`;
      return;
    }
    DRAFT = { ...res.draft, supply_question: res.supply_question };
    showDraft(DRAFT);
    if (res.source === "simulated") { // demo resident: auto-confirms during supply hours, clearly labelled
      await sleep(autoRunning ? 250 : 700);
      $("#understood").innerHTML = `<span class="muted">Simulated resident confirms (demo).</span>`;
      await applyDecision("confirm", DRAFT.state, true);
      return;
    }
    await speak(DRAFT.readback, DRAFT.lang);
    if (source === "live_voice" && DRAFT) await listenReply("confirm");
    else hint("Tap Yes or No below, or tap the mic and say yes / no.");
  }

  async function listenReply(step) {
    if (!DRAFT || !SR || !window.isSecureContext) { hint("Tap an answer below."); return; }
    const draftId = DRAFT.draft_id;
    const heard = await listenOnce(DRAFT.lang, step === "confirm" ? "Say yes or no…" : "Say yes, no, or not sure…");
    if (!DRAFT || DRAFT.draft_id !== draftId || !heard) { if (DRAFT) hint("Tap an answer below, or tap the mic to answer."); return; }
    $("#understood").innerHTML = `<span class="muted">You replied: “${esc(heard)}”</span>`;
    await handleReplyText(heard, step);
  }

  async function handleReplyText(text, step) {
    if (!DRAFT) return;
    if (step === "supply") {
      const r = await api("/api/reply", { text, step: "supply" });
      if (r.supply_expected) return submitConfirm(r.supply_expected);
      hint("Didn't catch that. Tap Yes, No or Not sure.");
      return;
    }
    const r = await api("/api/reply", { text, step: "confirm", current_state: DRAFT.state });
    if (r.decision === "confirm" || r.decision === "correct") return applyDecision(r.decision, r.state);
    if (r.decision === "reject") return rejectDraft();
    if (r.decision === "unknown") return finishUnknown();
    hint("Didn't catch that. Tap Yes or No, or correct it below.");
  }

  async function applyDecision(decision, state, simulated = false) {
    if (!DRAFT) return;
    DRAFT.decision = decision; DRAFT.final_state = state ?? DRAFT.state;
    if (DRAFT.final_state === "none" || DRAFT.final_state === "low") {
      if (simulated) return submitConfirm("yes");
      $("#confirmRow").classList.add("hidden"); $("#correctRow").classList.add("hidden");
      $("#supplyQ").textContent = "🔊 " + DRAFT.supply_question;
      $("#supplyBox").classList.remove("hidden");
      await speak(DRAFT.supply_question, DRAFT.lang);
      if (DRAFT && DRAFT.source === "live_voice") await listenReply("supply");
      else hint("Tap Yes, No or Not sure.");
      return;
    }
    return submitConfirm(null);
  }

  async function submitConfirm(supply) {
    if (!DRAFT) return;
    const d = DRAFT; setDialogEnabled(false);
    try {
      const res = await api("/api/confirm", { session: SESSION, draft_id: d.draft_id, decision: d.decision === "correct" ? "correct" : "confirm",
        state: d.final_state, supply_expected: supply });
      SNAP = res.state; DRAFT = null; render();
      $("#callCard").classList.add("hidden");
      $("#dialog").classList.add("hidden");
      const ev = res.event;
      if (res.recorded === "quality") $("#understood").innerHTML = `<span class="chip-state muddy">Quality warning recorded</span> <span class="muted">No flow information, so the fault model is unchanged.</span>`;
      else if (ev.eligible) $("#understood").innerHTML = `<span class="chip-state ${ev.state}">${STATE_LABEL[ev.state]}</span><span class="tagx ok">Confirmed · used as evidence</span> ${srcBadge(ev.source)}`;
      else $("#understood").innerHTML = `<span class="chip-state ${ev.state}">${STATE_LABEL[ev.state]}</span><span class="tagx hold">${esc(HOLD_LABEL[ev.hold_reason])}</span> <span class="muted">Not used to locate a fault.</span>`;
      hint("Thank you. Your report is recorded.");
      if (d.source !== "simulated") speak(res.thanks, d.lang);
    } catch (e) {
      $("#understood").innerHTML = `<span class="muted">${esc(e.message)}</span>`;
      DRAFT = null; $("#dialog").classList.add("hidden");
    }
  }

  async function rejectDraft() {
    if (!DRAFT) return;
    const d = DRAFT; DRAFT = null;
    try { const res = await api("/api/confirm", { session: SESSION, draft_id: d.draft_id, decision: "reject" }); SNAP = res.state; render(); } catch (_) { /* ignore */ }
    $("#dialog").classList.add("hidden");
    $("#understood").innerHTML = `<span class="muted">Not recorded. Please tell us again, or tap a correction.</span>`;
    hint("Tap the mic and describe your water again.");
  }

  async function finishUnknown() {
    if (!DRAFT) return;
    const d = DRAFT; DRAFT = null;
    const res = await api("/api/confirm", { session: SESSION, draft_id: d.draft_id, decision: "unknown" });
    SNAP = res.state; render();
    $("#dialog").classList.add("hidden"); $("#callCard").classList.add("hidden");
    $("#understood").innerHTML = `<span class="tagx">Recorded as "don't know"</span> <span class="muted">The model was not updated.</span>`;
  }

  // ------------------------------------------------------------------ speech
  let rec = null, recStop = null;
  function listenOnce(lang, listeningHint) {
    return new Promise((resolve) => {
      if (!SR) { hint("Voice input needs Chrome or Edge. You can type or tap below."); return resolve(null); }
      if (rec) { try { rec.stop(); } catch (_) { /* ignore */ } }
      let final = "", interim = "";
      const r = new SR();
      rec = r;
      r.lang = LANG_CODE[lang] || "en-IN";
      r.interimResults = true;
      r.continuous = false;
      r.onstart = () => { $("#micBtn").classList.add("listening"); hint(listeningHint || "Listening… speak in " + LANG_NAME[lang]); };
      r.onresult = (e) => {
        interim = "";
        for (let i = e.resultIndex; i < e.results.length; i++) {
          const t = e.results[i][0].transcript;
          if (e.results[i].isFinal) final += t; else interim += t;
        }
        if (!DRAFT) renderTranscript(final, interim);
      };
      r.onerror = (e) => {
        if (e.error === "not-allowed" || e.error === "service-not-allowed") capNote("Microphone permission is blocked. Allow it in the browser's site settings, or type / tap below.");
        else if (e.error === "no-speech") hint("Didn't hear anything. Tap the mic and try again.");
        else if (e.error === "network") capNote("Browser speech recognition needs an internet connection. Type / tap below.");
        else if (e.error === "language-not-supported") capNote(`This browser cannot recognise ${LANG_EN[lang]} speech. Type / tap below.`);
        else if (e.error !== "aborted") hint("Voice error: " + e.error);
      };
      r.onend = () => { $("#micBtn").classList.remove("listening"); if (rec === r) rec = null; resolve((final || interim).trim() || null); };
      recStop = () => r.stop();
      try { r.start(); } catch (e) { rec = null; hint("Could not start the microphone."); resolve(null); }
    });
  }

  let voicesReady = null;
  function voices() {
    if (!("speechSynthesis" in window)) return Promise.resolve([]);
    if (!voicesReady) voicesReady = new Promise((res) => {
      const v = speechSynthesis.getVoices();
      if (v.length) return res(v);
      speechSynthesis.addEventListener("voiceschanged", () => res(speechSynthesis.getVoices()), { once: true });
      setTimeout(() => res(speechSynthesis.getVoices()), 1200);
    });
    return voicesReady;
  }
  async function speak(text, lang) {
    if (!("speechSynthesis" in window) || autoRunning) return;
    const v = (await voices()).find((x) => x.lang && x.lang.toLowerCase().replace("_", "-").startsWith(lang));
    if (!v && lang !== "en") { capNote(`No ${LANG_EN[lang]} voice is installed on this device, so questions are shown as text only.`); return; }
    return new Promise((resolve) => {
      const u = new SpeechSynthesisUtterance(text);
      u.lang = LANG_CODE[lang]; if (v) u.voice = v; u.rate = 0.98;
      u.onend = resolve; u.onerror = resolve;
      speechSynthesis.cancel(); speechSynthesis.speak(u);
      setTimeout(resolve, 15000);
    });
  }

  async function micClick() {
    if (rec) { recStop && recStop(); return; }
    if (DRAFT) { // mic during the dialogue answers the current question
      const step = $("#supplyBox").classList.contains("hidden") ? "confirm" : "supply";
      return listenReply(step);
    }
    renderTranscript("", "");
    const text = await listenOnce(LANG);
    if (text) beginReport(text, "live_voice");
  }

  async function maybeShowPending() {
    const p = SNAP && SNAP.pending;
    if (!p || p.ts === shownPendingTs || VIEW === "operator") return;
    shownPendingTs = p.ts;
    selectHousehold(p.household);
    $("#questionText").textContent = p.question;
    $("#callCard").classList.remove("hidden");
    $("#transcript").innerHTML = ""; clearDialog();
    hint("Answer by voice: tap the mic");
    if (!autoRunning) {
      await speak(p.question, p.lang);
      if (SR && window.isSecureContext && SNAP.pending && SNAP.pending.ts === p.ts && !DRAFT) {
        const text = await listenOnce(p.lang);
        if (text) beginReport(text, "live_voice");
      }
    }
  }

  async function simulateAnswer() {
    if (!currentHH) return;
    let r;
    try { r = await api("/api/simulate_answer", { session: SESSION, household: currentHH }); }
    catch (e) { hint(e.status === 409 ? "Simulated answers are only available in demo mode." : "Could not reach the server."); return; }
    let shown = "";
    for (const ch of r.text) { shown += ch; renderTranscript(shown, ""); await sleep(autoRunning ? 6 : 18); }
    await beginReport(r.text, "simulated");
  }

  // ------------------------------------------------------------------ operator actions
  async function askNext() {
    const q = SNAP && SNAP.next_ask; if (!q) return;
    SNAP = await api("/api/ask", { session: SESSION, household: q.household });
    render();
  }
  async function autoInvestigate() {
    if (autoRunning) { autoRunning = false; render(); return; }
    if (!SNAP.demo_active) return;
    autoRunning = true; render();
    for (let i = 0; i < 16 && autoRunning; i++) {
      if (!SNAP.next_ask || SNAP.converged) break;
      await askNext();
      await sleep(700);
      await simulateAnswer();
      await sleep(600);
    }
    autoRunning = false; render();
  }

  async function startIncident() {
    const tf = $("#scenarioSel").value || null;
    const snap = await api("/api/session/reset", { session: SESSION, true_fault: tf });
    SNAP = snap; shownPendingTs = 0;
    $("#callCard").classList.add("hidden"); $("#transcript").innerHTML = ""; clearDialog();
    if (snap.suggested_reporter) {
      selectHousehold(snap.suggested_reporter);
      hint(`${HH[snap.suggested_reporter].name} has a water problem. Tap the mic and report it.`);
    } else hint("Tap and tell us about your water");
    render();
  }

  // ------------------------------------------------------------------ boot
  async function boot() {
    const [cfg, net] = await Promise.all([api("/api/config"), api("/api/network")]);
    CFG = cfg; NET = net;
    net.nodes.forEach((n) => (NODES[n.id] = n));
    net.households.forEach((h) => (HH[h.id] = h));
    $("#engineBadge").textContent = cfg.engine.startsWith("WNTR") ? "Hydraulics: WNTR (EPA), pre-computed" : "Hydraulics: graph approx.";
    $("#engineBadge").classList.add("on");
    $("#aiBadge").textContent = cfg.ai.enabled ? "Understanding: Gemini + rules" : "Understanding: keyless rules (AI key not set)";
    if (cfg.ai.enabled) $("#aiBadge").classList.add("on");

    const sel = $("#householdSel");
    const byStreet = {};
    net.households.forEach((h) => { const st = h.address.split(", ").slice(1).join(", ").split(",")[0]; (byStreet[st] = byStreet[st] || []).push(h); });
    sel.innerHTML = Object.entries(byStreet).map(([st, hs]) => `<optgroup label="${esc(st)}">${hs.map((h) =>
      `<option value="${h.id}">${esc(h.name)} · ${esc(h.address)} (${LANG_NAME[h.lang]})</option>`).join("")}</optgroup>`).join("");
    const sc = $("#scenarioSel");
    sc.insertAdjacentHTML("beforeend", `<optgroup label="Demo: choose the injected fault">${net.scenarios.map((s) =>
      `<option value="${s.id}">${esc(s.label)}</option>`).join("")}</optgroup>`);

    buildMap();
    checkCapabilities();
    selectHousehold(params.get("house") || net.households[0].id);
    SNAP = await api("/api/state?session_id=" + encodeURIComponent(SESSION));
    render();

    sel.addEventListener("change", () => selectHousehold(sel.value));
    document.querySelectorAll(".lang").forEach((b) => b.addEventListener("click", () => setLang(b.dataset.lang)));
    $("#chips").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) beginReport(b.textContent, "typed"); });
    $("#typedForm").addEventListener("submit", (e) => {
      e.preventDefault(); const v = $("#typedInput").value; $("#typedInput").value = "";
      if (!v.trim()) return;
      if (DRAFT) handleReplyText(v, $("#supplyBox").classList.contains("hidden") ? "confirm" : "supply"); // typed reply to the dialogue
      else beginReport(v, "typed");
    });
    $("#micBtn").addEventListener("click", micClick);
    $("#confirmRow").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-act]"); if (!b || !DRAFT) return;
      if (b.dataset.act === "confirm") applyDecision("confirm", DRAFT.state);
      else if (b.dataset.act === "reject") rejectDraft();
      else finishUnknown();
    });
    $("#correctRow").addEventListener("click", (e) => { const b = e.target.closest("button[data-state]"); if (b && DRAFT) applyDecision("correct", b.dataset.state); });
    $("#supplyBox").addEventListener("click", (e) => { const b = e.target.closest("button[data-supply]"); if (b && DRAFT) submitConfirm(b.dataset.supply); });
    $("#replayBtn").addEventListener("click", () => SNAP.pending && speak(SNAP.pending.question, SNAP.pending.lang));
    $("#simBtn").addEventListener("click", simulateAnswer);
    $("#callBtn").addEventListener("click", askNext);
    $("#autoBtn").addEventListener("click", autoInvestigate);
    $("#startBtn").addEventListener("click", startIncident);
    $("#revealBtn").addEventListener("click", async () => {
      if (!SNAP.demo_active || !confirm("Reveal the hidden injected fault? Do this only after the recommendation, to check it.")) return;
      SNAP = await api("/api/reveal", { session: SESSION }); render();
    });
    voices();

    // multi-device sync (operator laptop + resident phone on the same ?session=)
    setInterval(async () => {
      if (busy || autoRunning || document.hidden) return;
      busy = true;
      try {
        const s = await api("/api/state?session_id=" + encodeURIComponent(SESSION));
        const lastId = (x) => (x.reports.length ? x.reports[x.reports.length - 1].id : 0);
        const changed = !SNAP || lastId(s) !== lastId(SNAP) || (s.pending && s.pending.ts) !== (SNAP.pending && SNAP.pending.ts) ||
          s.converged !== SNAP.converged || s.revealed !== SNAP.revealed || s.demo_active !== SNAP.demo_active;
        if (changed) { SNAP = s; render(); }
      } catch (_) { /* offline tick */ } finally { busy = false; }
    }, 2500);
  }

  boot().catch((e) => { document.body.insertAdjacentHTML("afterbegin", `<p style="padding:12px;color:#FCA5A5">JalTrace failed to load: ${esc(e.message)}</p>`); });
})();
