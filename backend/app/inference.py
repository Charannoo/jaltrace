"""
JalTrace inference engine.

Every failure scenario predicts what each household should experience
(none / low / normal). Resident voice reports are noisy observations of
that prediction. We maintain a Bayesian posterior over failure scenarios
and, crucially, decide *whom to ask next*: the household whose spoken
answer is expected to reduce our uncertainty the most (expected
information gain, in bits).
"""
from __future__ import annotations

import math
import random
import threading
import time
from collections import defaultdict

from .network import STATES, Network

# P(reported state | expected state). Residents are imperfect sensors:
# "low" and "none" get confused, and some people report late or exaggerate.
LIKELIHOOD = {
    "none":   {"none": 0.80, "low": 0.15, "normal": 0.05},
    "low":    {"none": 0.15, "low": 0.70, "normal": 0.15},
    "normal": {"none": 0.04, "low": 0.10, "normal": 0.86},
}

# ---------------------------------------------------------------- diagnostic gates
# Documented, fixed thresholds. They are design choices for this prototype,
# not values calibrated on field data.
CONVERGENCE = 0.80          # model-estimated probability needed to recommend a pipe group
MIN_HOUSEHOLDS = 3          # distinct households with eligible confirmed reports
MAX_CONFLICTS = 1           # reports contradicting the leading group (water vs no water) tolerated
CONFLICT_FRACTION = 0.20    # ...and only while contradictions stay at or below this share
MIN_EIG_BITS = 0.02         # below this, asking another household adds ~nothing

SOURCES = ("live_voice", "typed", "simulated")
SUPPLY_ANSWERS = ("yes", "no", "unsure")

FIRST_NAMES = {
    "te": ["Lakshmi", "Srinivas", "Padma", "Venkatesh", "Sravani", "Ramana", "Anjali", "Narsimha",
           "Swathi", "Raju", "Kavitha", "Mahesh", "Bhavani", "Prasad", "Sunitha", "Yadagiri"],
    "hi": ["Sunita", "Ramesh", "Farida", "Imran", "Geeta", "Arjun", "Meena", "Salim",
           "Rekha", "Vikram", "Shabana", "Deepak"],
    "en": ["Priya", "Rahul", "Ananya", "Joseph", "Neha", "Karthik", "Sarah", "Aditya"],
}

QUESTION = {
    "en": "Hello {name}, this is JalTrace calling for your water board. Is water coming at your tap right now? Normal, weak, or not at all?",
    "hi": "नमस्ते {name} जी, जलट्रेस से बात कर रहे हैं। क्या अभी आपके नल में पानी आ रहा है? ठीक है, कम है, या बिल्कुल नहीं?",
    "te": "నమస్తే {name} గారు, జల్‌ట్రేస్ నుండి మాట్లాడుతున్నాం. ఇప్పుడు మీ కుళాయిలో నీళ్లు వస్తున్నాయా? బాగానే వస్తున్నాయా, తక్కువగానా, లేక అసలు రావడం లేదా?",
}

SIM_ANSWERS = {
    "none": {"en": "No, no water at all since morning.",
             "hi": "नहीं, सुबह से बिल्कुल पानी नहीं आ रहा।",
             "te": "లేదు, ఉదయం నుండి అసలు నీళ్లు రావడం లేదు."},
    "low": {"en": "Water is coming but very weak, just a trickle.",
            "hi": "पानी आ रहा है पर बहुत कम, धीरे धीरे।",
            "te": "నీళ్లు వస్తున్నాయి కానీ చాలా తక్కువగా, నెమ్మదిగా."},
    "normal": {"en": "Yes, water is coming normally.",
               "hi": "हाँ, पानी ठीक आ रहा है।",
               "te": "అవును, నీళ్లు బాగానే వస్తున్నాయి."},
}


def make_households(net: Network) -> list[dict]:
    """Two registered households per junction block, with a mix of languages."""
    rng = random.Random(7)
    langs = ["te", "te", "hi", "te", "en", "hi"]
    counters = defaultdict(int)
    out = []
    for n in net.nodes.values():
        if n.kind != "junction":
            continue
        for suffix in ("A", "B"):
            lang = rng.choice(langs)
            pool = FIRST_NAMES[lang]
            name = pool[counters[lang] % len(pool)]
            counters[lang] += 1
            out.append({
                "id": f"H-{n.id}-{suffix}",
                "name": name,
                "lang": lang,
                "node": n.id,
                "address": f"{suffix == 'A' and 'Door 1' or 'Door 2'}, {n.label}",
            })
    return out


def entropy(p: dict[str, float]) -> float:
    return -sum(v * math.log2(v) for v in p.values() if v > 0)


class Engine:
    """Shared, read-only knowledge: network, scenario predictions, households."""

    def __init__(self, net: Network, scenario_data: dict):
        from .network import scenario_list

        self.net = net
        self.engine_name = scenario_data["engine"]
        baseline = scenario_data["baseline"]
        self.expected: dict[str, dict[str, str]] = {}
        self.meta: dict[str, dict] = {}
        self.undetectable = []
        for s in scenario_list(net):
            exp = scenario_data["expected"][s["id"]]
            if exp == baseline:  # residents would notice nothing: out of hypothesis space
                self.undetectable.append(s["id"])
                continue
            self.expected[s["id"]] = exp
            self.meta[s["id"]] = s
        # group scenarios that resident evidence can never tell apart
        sig_groups = defaultdict(list)
        for sid, exp in self.expected.items():
            sig_groups[tuple(sorted(exp.items()))].append(sid)
        self.group_of = {}
        self.groups = {}
        for i, members in enumerate(sig_groups.values()):
            gid = f"G{i:02d}"
            self.groups[gid] = members
            for m in members:
                self.group_of[m] = gid
        self.households = make_households(net)
        self.hh = {h["id"]: h for h in self.households}
        self.hops = {n: net.hop_distances(n) for n in net.nodes}

    def group_label(self, gid: str) -> str:
        return " / ".join(self.meta[m]["label"] for m in self.groups[gid])

    def group_targets(self, gid: str) -> list[str]:
        return [self.meta[m]["target"] for m in self.groups[gid]]


def eligibility(state: str, supply_expected: str | None) -> tuple[bool, str | None]:
    """Is a confirmed observation usable as hydraulic fault evidence?

    "Water is normal" proves supply is on, so it is always usable. "No water" or
    "low pressure" only counts when the resident confirms water is normally
    supplied at this time; otherwise it may be a scheduled shutdown, not a fault.
    """
    if state == "normal":
        return True, None
    if supply_expected == "yes":
        return True, None
    if supply_expected == "no":
        return False, "scheduled_off"
    return False, "supply_unverified"


HOLD_TEXT = {
    "scheduled_off": "resident says water is not normally supplied at this time",
    "supply_unverified": "resident is not sure water is normally supplied at this time",
}


class Session:
    """One incident. Holds at most one current confirmed observation per household."""

    def __init__(self, engine: Engine):
        self.e = engine
        self.lock = threading.Lock()
        self.reset()

    def reset(self, true_fault: str | None = None):
        n = len(self.e.expected)
        self.prior = {sid: 1.0 / n for sid in self.e.expected}
        self.posterior = dict(self.prior)
        self.obs: dict[str, dict] = {}      # household id -> current confirmed observation
        self.reports: list[dict] = []       # append-only event log shown to the operator
        self.asked: set[str] = set()        # households that answered (incl. "don't know")
        self.quality: dict[str, dict] = {}  # household id -> muddy-water warning
        self.drafts: dict[str, dict] = {}   # draft id -> parsed but unconfirmed report
        self.sim_texts: set[tuple[str, str]] = set()
        self.pending: dict | None = None
        self.true_fault = true_fault if true_fault in self.e.expected else None
        self.revealed = False
        self.started = time.time()
        self._seq = 0

    @property
    def heard(self) -> set[str]:
        return set(self.obs)

    # ------------------------------------------------------------ evidence
    def _recompute(self):
        """Posterior = prior x likelihood of every *current, eligible* observation."""
        post = dict(self.prior)
        for o in self.obs.values():
            if not o["eligible"]:
                continue
            for sid in post:
                post[sid] *= LIKELIHOOD[self.e.expected[sid][o["node"]]][o["state"]]
        z = sum(post.values()) or 1e-300
        self.posterior = {k: v / z for k, v in post.items()}

    def _top(self) -> dict:
        gp = self.group_posterior()
        gid = max(gp, key=gp.get)
        return {"group": gid, "label": self.e.group_label(gid), "prob": round(gp[gid], 4)}

    def _event(self, household_id: str, kind: str, **fields) -> dict:
        h = self.e.hh[household_id]
        self._seq += 1
        ev = {"id": self._seq, "kind": kind, "household": h["id"], "name": h["name"], "lang": h["lang"],
              "node": h["node"], "address": h["address"], "ts": time.time()} | fields
        self.reports.append(ev)
        if self.pending and self.pending.get("household") == household_id:
            self.pending = None
        return ev

    def observe(self, household_id: str, state: str, muddy: bool = False, source: str = "simulated",
                supply_expected: str | None = "yes", text: str = "", **extra) -> dict:
        """Record a confirmed observation. Replaces this household's previous one."""
        if state not in STATES:
            raise ValueError(f"bad state {state!r}")
        if source not in SOURCES:
            raise ValueError(f"bad source {source!r}")
        h = self.e.hh[household_id]
        ok, reason = eligibility(state, supply_expected)
        before_h, before_top = entropy(self.posterior), self._top()
        prev = self.obs.get(household_id)
        self.obs[household_id] = {
            "household": household_id, "name": h["name"], "node": h["node"], "address": h["address"],
            "lang": h["lang"], "state": state, "muddy": bool(muddy), "source": source,
            "supply_expected": supply_expected if state != "normal" else "observed_flowing",
            "eligible": ok, "hold_reason": reason, "text": text, "ts": time.time(),
        }
        self.asked.add(household_id)
        if muddy:
            self.quality[household_id] = {"household": household_id, "name": h["name"], "node": h["node"],
                                          "address": h["address"], "text": text, "source": source}
        else:
            self.quality.pop(household_id, None)
        self._recompute()
        identical = bool(prev and prev["state"] == state and prev["eligible"] == ok)
        ev = self._event(
            household_id, "observation", text=text, state=state, muddy=bool(muddy), source=source,
            supply_expected=self.obs[household_id]["supply_expected"], eligible=ok, hold_reason=reason,
            replaced=(prev["state"] if prev else None), duplicate=identical,
            entropy_before=round(before_h, 3), entropy_after=round(entropy(self.posterior), 3),
            top_before=before_top, top_after=self._top(), **extra)
        self.obs[household_id]["event_id"] = ev["id"]
        return ev

    def record_unknown(self, household_id: str, text: str = "", source: str = "live_voice") -> dict:
        """Resident said "I don't know". Logged, household not re-asked, inference untouched."""
        self.asked.add(household_id)
        e = round(entropy(self.posterior), 3)
        return self._event(household_id, "unknown", text=text, source=source, state=None,
                           entropy_before=e, entropy_after=e)

    def record_quality_only(self, household_id: str, text: str, source: str) -> dict:
        h = self.e.hh[household_id]
        self.quality[household_id] = {"household": household_id, "name": h["name"], "node": h["node"],
                                      "address": h["address"], "text": text, "source": source}
        e = round(entropy(self.posterior), 3)
        return self._event(household_id, "quality", text=text, source=source, state=None, muddy=True,
                           entropy_before=e, entropy_after=e)

    # ------------------------------------------------------------ drafts (parsed, not yet confirmed)
    def create_draft(self, household_id: str, understood: dict, source: str, readback: str) -> dict:
        for k in [k for k, d in self.drafts.items() if d["household"] == household_id]:
            del self.drafts[k]
        while len(self.drafts) > 100:
            self.drafts.pop(next(iter(self.drafts)))
        h = self.e.hh[household_id]
        self._seq += 1
        d = {"draft_id": f"d{self._seq}-{int(time.time() * 1000) % 100000}", "household": household_id,
             "name": h["name"], "lang": h["lang"], "text": understood["text"], "state": understood["state"],
             "muddy": bool(understood["muddy"]), "since": understood["since"], "parser": understood["engine"],
             "matched": understood.get("matched", []), "source": source, "readback": readback,
             "needs_supply_question": understood["state"] in ("none", "low"), "ts": time.time()}
        self.drafts[d["draft_id"]] = d
        return d

    # ------------------------------------------------------------ active questioning
    def expected_info_gain(self, node: str) -> float:
        h0 = entropy(self.posterior)
        exp_h = 0.0
        for obs in STATES:
            joint = {sid: p * LIKELIHOOD[self.e.expected[sid][node]][obs] for sid, p in self.posterior.items()}
            p_obs = sum(joint.values())
            if p_obs <= 0:
                continue
            exp_h += p_obs * entropy({k: v / p_obs for k, v in joint.items()})
        return h0 - exp_h

    def predicted_answer(self, node: str) -> dict[str, float]:
        out = {st: 0.0 for st in STATES}
        for sid, p in self.posterior.items():
            for obs in STATES:
                out[obs] += p * LIKELIHOOD[self.e.expected[sid][node]][obs]
        return {k: round(v, 3) for k, v in out.items()}

    def _abnormal_eligible(self) -> list[dict]:
        return [o for o in self.obs.values() if o["eligible"] and o["state"] != "normal"]

    def next_question(self) -> dict | None:
        # Only investigate once at least one resident has confirmed a usable abnormal report.
        if not self._abnormal_eligible():
            return None
        n_eligible = sum(o["eligible"] for o in self.obs.values())
        gains = {node: self.expected_info_gain(node) for node in {h["node"] for h in self.e.households}}
        best = None
        for h in self.e.households:
            if h["id"] in self.asked:
                continue
            g = gains[h["node"]]
            # small penalty for re-asking a block we already heard from
            if any(self.e.hh[x]["node"] == h["node"] for x in self.asked):
                g *= 0.6
            if best is None or g > best[0]:
                best = (g, h)
        if best is None:
            return None
        if best[0] < MIN_EIG_BITS and n_eligible >= MIN_HOUSEHOLDS:
            return None
        g, h = best
        return {
            "household": h["id"], "name": h["name"], "lang": h["lang"], "node": h["node"],
            "address": h["address"], "eig_bits": round(g, 3),
            "predicted_answer": self.predicted_answer(h["node"]),
            "question": QUESTION[h["lang"]].format(name=h["name"]),
        }

    def simulated_answer(self, household_id: str) -> str:
        """Demo only: what this household would say if the hidden injected fault were real."""
        if not self.true_fault:
            raise ValueError("simulation needs a demo incident with a hidden fault")
        h = self.e.hh[household_id]
        state = self.e.expected[self.true_fault][h["node"]]
        text = SIM_ANSWERS[state][h["lang"]]
        self.sim_texts.add((household_id, text))
        return text

    # ------------------------------------------------------------ views
    def group_posterior(self) -> dict[str, float]:
        g = defaultdict(float)
        for sid, p in self.posterior.items():
            g[self.e.group_of[sid]] += p
        return dict(g)

    def heat(self):
        link_heat = defaultdict(float)
        node_heat = defaultdict(float)
        for sid, p in self.posterior.items():
            s = self.e.meta[sid]
            if s["type"] == "break":
                link_heat[s["target"]] += p
            else:
                node_heat[s["target"]] += p
                for l in self.e.net.links.values():
                    if s["target"] in (l.a, l.b):
                        link_heat[l.id] += p * 0.35
        return dict(link_heat), dict(node_heat)

    def members(self, gid: str) -> list[dict]:
        return [{"id": m, "type": self.e.meta[m]["type"], "target": self.e.meta[m]["target"],
                 "label": self.e.meta[m]["label"]} for m in self.e.groups[gid]]

    def diagnosis(self, next_ask: dict | None) -> dict:
        """Transparent gates on top of the posterior. Returns status + reasons."""
        obs = list(self.obs.values())
        eligible = [o for o in obs if o["eligible"]]
        abnormal = [o for o in eligible if o["state"] != "normal"]
        held = [o for o in obs if not o["eligible"]]
        top = self._top()
        exp = self.e.expected[self.e.groups[top["group"]][0]]
        conflicts = [o for o in eligible if (exp[o["node"]] == "normal") != (o["state"] == "normal")]
        checks = {
            "confidence": {"value": top["prob"], "need": CONVERGENCE, "ok": top["prob"] >= CONVERGENCE},
            "households": {"value": len(eligible), "need": MIN_HOUSEHOLDS, "ok": len(eligible) >= MIN_HOUSEHOLDS},
            "abnormal": {"value": len(abnormal), "need": 1, "ok": len(abnormal) >= 1},
            "conflicts": {"value": len(conflicts), "max": MAX_CONFLICTS,
                          "ok": len(conflicts) <= MAX_CONFLICTS or len(conflicts) <= CONFLICT_FRACTION * len(eligible)},
        }
        n_off = sum(o["hold_reason"] == "scheduled_off" for o in held)
        n_unv = sum(o["hold_reason"] == "supply_unverified" for o in held)
        if not obs:
            code, title = "awaiting", "Waiting for a confirmed report"
            detail = "No resident has confirmed a report yet. Unconfirmed speech never changes the model."
        elif not abnormal and held:
            code, title = "held", "Diagnosis on hold: supply not verified"
            parts = []
            if n_off:
                parts.append(f"{n_off} report{'s' * (n_off > 1)} made outside normal supply time")
            if n_unv:
                parts.append(f"{n_unv} report{'s' * (n_unv > 1)} where the resident was unsure of supply time")
            detail = ("; ".join(parts) + ". This may be a scheduled shutdown, not a pipe fault. "
                      "Check the supply schedule and valve operations first. Held reports do not enter the model.")
        elif not abnormal:
            code, title = "no_fault", "No pipe recommended"
            detail = (f"All {len(eligible)} confirmed report{'s' * (len(eligible) > 1)} say water is normal. "
                      "There is no confirmed abnormal observation to explain.")
        elif not checks["conflicts"]["ok"]:
            code, title = "review", "Operator review required: conflicting reports"
            detail = (f"{len(conflicts)} confirmed reports contradict the leading candidate (water vs no water). "
                      "There may be more than one fault, a fault outside the model, or a mis-report. "
                      "Do not dispatch on this ranking alone.")
        elif checks["confidence"]["ok"] and checks["households"]["ok"]:
            code, title = "recommend", "Inspect this pipe group first"
            detail = (f"Model-estimated confidence {top['prob']:.0%} from {len(eligible)} households "
                      f"(thresholds: {CONVERGENCE:.0%}, {MIN_HOUSEHOLDS} households).")
        elif next_ask is None:
            code, title = "review", "Operator review required: insufficient evidence"
            detail = ("No remaining household is expected to add useful information, and the gates are not met "
                      f"(confidence {top['prob']:.0%} of {CONVERGENCE:.0%} needed; "
                      f"{len(eligible)} of {MIN_HOUSEHOLDS} households).")
        else:
            code, title = "investigating", "Gathering evidence"
            need = []
            if not checks["confidence"]["ok"]:
                need.append(f"confidence {top['prob']:.0%} (needs {CONVERGENCE:.0%})")
            if not checks["households"]["ok"]:
                need.append(f"{len(eligible)} of {MIN_HOUSEHOLDS} households")
            detail = "Not ready to recommend: " + ", ".join(need) + "."
        if held and code not in ("held",):
            detail += f" {len(held)} held report{'s' * (len(held) > 1)} excluded (supply not verified)."
        return {"code": code, "title": title, "detail": detail, "checks": checks,
                "conflicts": [o["household"] for o in conflicts]}

    def snapshot(self) -> dict:
        gp = self.group_posterior()
        top_groups = sorted(gp.items(), key=lambda kv: -kv[1])[:6]
        link_heat, node_heat = self.heat()
        nq = self.next_question()
        dx = self.diagnosis(nq)
        converged = dx["code"] == "recommend"
        best_gid, best_p = top_groups[0]
        rec = None
        if converged:
            mem = self.members(best_gid)
            exp = self.e.expected[mem[0]["id"]]
            eligible = [o for o in self.obs.values() if o["eligible"]]
            rec = {
                "group": best_gid, "confidence": round(best_p, 3), "label": self.e.group_label(best_gid),
                "members": mem, "indistinguishable": len(mem) > 1,
                "inspect_pipes": sorted({m["target"] for m in mem if m["type"] == "break"}),
                "inspect_junctions": sorted({m["target"] for m in mem if m["type"] == "leak"}),
                "affected_households": sum(exp[h["node"]] != "normal" for h in self.e.households),
                "households_used": len(eligible),
                "voice_reports_used": len(eligible),
                "by_source": {src: sum(o["source"] == src for o in eligible) for src in SOURCES},
            }
            nq = None
        node_obs = {}
        for o in sorted(self.obs.values(), key=lambda o: o["ts"]):
            prev = node_obs.get(o["node"])
            if prev and prev["eligible"] and not o["eligible"]:
                continue
            node_obs[o["node"]] = {"state": o["state"], "eligible": o["eligible"]}
        current = sorted(self.obs.values(), key=lambda o: -o["ts"])
        counts = {src: sum(o["source"] == src and o["eligible"] for o in current) for src in SOURCES}
        counts |= {"held": sum(not o["eligible"] for o in current),
                   "unknown": sum(r.get("kind") == "unknown" for r in self.reports),
                   "replaced": sum(bool(r.get("replaced")) for r in self.reports),
                   "households": len(current)}
        return {
            "engine": self.e.engine_name,
            "network": "synthetic",
            "entropy_bits": round(entropy(self.posterior), 3),
            "max_entropy_bits": round(math.log2(len(self.posterior)), 3),
            "hypotheses": len(self.posterior),
            "groups": [{"group": g, "prob": round(p, 4), "label": self.e.group_label(g),
                        "targets": self.e.group_targets(g), "members": self.members(g)} for g, p in top_groups],
            "link_heat": link_heat, "node_heat": node_heat,
            "observations": {n: v["state"] for n, v in node_obs.items() if v["eligible"]},
            "node_obs": node_obs,
            "current": current,
            "counts": counts,
            "quality_warnings": list(self.quality.values()),
            "reports": self.reports[-40:],
            "drafts_pending": len(self.drafts),
            "next_ask": nq,
            "pending": self.pending,
            "status": dx,
            "converged": converged,
            "recommendation": rec,
            "thresholds": {"confidence": CONVERGENCE, "min_households": MIN_HOUSEHOLDS,
                           "max_conflicts": MAX_CONFLICTS, "conflict_fraction": CONFLICT_FRACTION},
            "demo_active": self.true_fault is not None,
            "revealed": self.revealed,
            # The injected fault is never exposed until the operator explicitly reveals it.
            "true_fault": (self.e.meta[self.true_fault] | {"group": self.e.group_of[self.true_fault]})
            if (self.true_fault and self.revealed) else None,
        }
