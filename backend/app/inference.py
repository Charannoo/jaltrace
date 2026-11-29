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
P_MUDDY_NEAR_LEAK = 0.55
P_MUDDY_OTHER = 0.08
CONVERGENCE = 0.80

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

    def muddy_likelihood(self, sid: str, node: str) -> float:
        s = self.meta[sid]
        if s["type"] == "leak" and self.hops[s["target"]].get(node, 99) <= 2:
            return P_MUDDY_NEAR_LEAK
        return P_MUDDY_OTHER

    def group_label(self, gid: str) -> str:
        return " / ".join(self.meta[m]["label"] for m in self.groups[gid])

    def group_targets(self, gid: str) -> list[str]:
        return [self.meta[m]["target"] for m in self.groups[gid]]


class Session:
    def __init__(self, engine: Engine):
        self.e = engine
        self.lock = threading.Lock()
        self.reset()

    def reset(self, true_fault: str | None = None):
        n = len(self.e.expected)
        self.posterior = {sid: 1.0 / n for sid in self.e.expected}
        self.reports: list[dict] = []
        self.heard: set[str] = set()
        self.pending: dict | None = None
        self.true_fault = true_fault if true_fault in self.e.expected else None
        self.revealed = False
        self.started = time.time()

    # ------------------------------------------------------------ updates
    def observe(self, household_id: str, state: str, muddy: bool = False):
        node = self.e.hh[household_id]["node"]
        new = {}
        for sid, p in self.posterior.items():
            lik = LIKELIHOOD[self.e.expected[sid][node]][state]
            if muddy:
                lik *= self.e.muddy_likelihood(sid, node)
            new[sid] = p * lik
        z = sum(new.values()) or 1e-300
        self.posterior = {k: v / z for k, v in new.items()}
        self.heard.add(household_id)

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

    def next_question(self) -> dict | None:
        if not self.reports:
            return None
        gains = {}
        for node in {h["node"] for h in self.e.households}:
            gains[node] = self.expected_info_gain(node)
        best = None
        for h in self.e.households:
            if h["id"] in self.heard:
                continue
            g = gains[h["node"]]
            # small penalty for re-asking a block we already heard from
            if any(self.e.hh[x]["node"] == h["node"] for x in self.heard):
                g *= 0.6
            if best is None or g > best[0]:
                best = (g, h)
        if best is None or best[0] < 0.02:
            return None
        g, h = best
        return {
            "household": h["id"], "name": h["name"], "lang": h["lang"], "node": h["node"],
            "address": h["address"], "eig_bits": round(g, 3),
            "question": QUESTION[h["lang"]].format(name=h["name"]),
        }

    def simulated_answer(self, household_id: str) -> str:
        h = self.e.hh[household_id]
        truth = self.true_fault or max(self.posterior, key=self.posterior.get)
        state = self.e.expected[truth][h["node"]]
        return SIM_ANSWERS[state][h["lang"]]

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

    def snapshot(self) -> dict:
        gp = self.group_posterior()
        top_groups = sorted(gp.items(), key=lambda kv: -kv[1])[:6]
        link_heat, node_heat = self.heat()
        best_gid, best_p = top_groups[0]
        exp = self.e.expected[self.e.groups[best_gid][0]]
        affected = [h for h in self.e.households if exp[h["node"]] != "normal"]
        converged = bool(self.reports) and best_p >= CONVERGENCE
        rec = None
        if converged:
            members = self.e.groups[best_gid]
            pipes = sorted({self.e.meta[m]["target"] for m in members if self.e.meta[m]["type"] == "break"})
            junctions = sorted({self.e.meta[m]["target"] for m in members if self.e.meta[m]["type"] == "leak"})
            rec = {
                "group": best_gid, "confidence": round(best_p, 3), "label": self.e.group_label(best_gid),
                "inspect_pipes": pipes, "inspect_junctions": junctions,
                "affected_households": len(affected),
                "voice_reports_used": len(self.reports),
            }
        latest = {}
        for r in self.reports:
            latest[r["node"]] = r["state"]
        out = {
            "engine": self.e.engine_name,
            "entropy_bits": round(entropy(self.posterior), 3),
            "max_entropy_bits": round(math.log2(len(self.posterior)), 3),
            "hypotheses": len(self.posterior),
            "groups": [{"group": g, "prob": round(p, 4), "label": self.e.group_label(g),
                        "targets": self.e.group_targets(g)} for g, p in top_groups],
            "link_heat": link_heat, "node_heat": node_heat,
            "observations": latest,
            "reports": self.reports[-40:],
            "next_ask": self.next_question(),
            "pending": self.pending,
            "converged": converged,
            "recommendation": rec,
            "demo_active": self.true_fault is not None,
            "true_fault": (self.e.meta[self.true_fault] | {"group": self.e.group_of[self.true_fault]})
            if (self.true_fault and (self.revealed or converged)) else None,
        }
        return out
