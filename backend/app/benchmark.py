"""
Benchmark: how many voice reports does JalTrace need to localise a fault?

Compares information-gain questioning against asking random households,
with and without resident answer noise. Run:  python -m app.benchmark
"""
from __future__ import annotations

import random
import statistics

from .inference import LIKELIHOOD, Engine, Session
from .network import STATES, build_colony, load_or_compute


def noisy(state: str, rng: random.Random, noise: bool) -> str:
    if not noise:
        return state
    r, acc = rng.random(), 0.0
    for obs in STATES:
        acc += LIKELIHOOD[state][obs]
        if r <= acc:
            return obs
    return state


def run(e: Engine, strategy: str, noise: bool, seed: int = 0, budget: int = 15):
    rng = random.Random(seed)
    used, correct = [], 0
    for sid in e.expected:
        s = Session(e)
        s.reset(sid)
        exp = e.expected[sid]
        first = rng.choice([h for h in e.households if exp[h["node"]] != "normal"])
        s.observe(first["id"], exp[first["node"]])
        s.reports.append({"node": first["node"], "state": exp[first["node"]]})
        n = 1
        while n < budget:
            snap = s.snapshot()
            if snap["converged"]:
                break
            if strategy == "infogain":
                q = snap["next_ask"]
                hid = q["household"] if q else None
            else:
                pool = [h["id"] for h in e.households if h["id"] not in s.heard]
                hid = rng.choice(pool) if pool else None
            if not hid:
                break
            st = noisy(exp[e.hh[hid]["node"]], rng, noise)
            s.observe(hid, st)
            s.reports.append({"node": e.hh[hid]["node"], "state": st})
            n += 1
        snap = s.snapshot()
        top = snap["groups"][0]["group"]
        correct += int(snap["converged"] and top == e.group_of[sid])
        used.append(n)
    return correct / len(e.expected), statistics.mean(used)


if __name__ == "__main__":
    net = build_colony()
    e = Engine(net, load_or_compute(net))
    print(f"Hypotheses: {len(e.expected)} detectable failure scenarios ({e.engine_name})")
    print(f"{'strategy':<22}{'noise':<8}{'accuracy':<10}{'avg reports':<12}")
    for strategy in ("infogain", "random"):
        for noise in (False, True):
            accs, ns = zip(*(run(e, strategy, noise, seed) for seed in range(5)))
            print(f"{strategy:<22}{str(noise):<8}{statistics.mean(accs):<10.0%}{statistics.mean(ns):<12.1f}")
