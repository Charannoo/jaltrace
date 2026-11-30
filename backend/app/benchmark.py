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
    """Returns (correct, wrong, abstained, mean reports) over every detectable scenario.

    correct   = gates passed and the recommended group contains the hidden fault
    wrong     = gates passed but the recommended group does not contain it
    abstained = no recommendation within budget (held / review / still gathering)
    Every simulated answer is treated as confirmed, during supply hours.
    """
    rng = random.Random(seed)
    used, correct, wrong = [], 0, 0
    for sid in e.expected:
        s = Session(e)
        s.reset(sid)
        exp = e.expected[sid]
        first = rng.choice([h for h in e.households if exp[h["node"]] != "normal"])
        s.observe(first["id"], exp[first["node"]], source="simulated", supply_expected="yes")
        n = 1
        while n < budget:
            snap = s.snapshot()
            if snap["converged"]:
                break
            if strategy == "infogain":
                q = snap["next_ask"]
                hid = q["household"] if q else None
            else:
                pool = [h["id"] for h in e.households if h["id"] not in s.asked]
                hid = rng.choice(pool) if pool else None
            if not hid:
                break
            st = noisy(exp[e.hh[hid]["node"]], rng, noise)
            s.observe(hid, st, source="simulated", supply_expected="yes")
            n += 1
        snap = s.snapshot()
        if snap["converged"]:
            ok = snap["recommendation"]["group"] == e.group_of[sid]
            correct += ok
            wrong += not ok
        used.append(n)
    k = len(e.expected)
    return correct / k, wrong / k, (k - correct - wrong) / k, statistics.mean(used)


if __name__ == "__main__":
    net = build_colony()
    e = Engine(net, load_or_compute(net))
    print(f"Hypotheses: {len(e.expected)} detectable failure scenarios ({e.engine_name})")
    print("Gates: confidence >= 80%, >= 3 households, <= 1 contradicting report (or <= 20%)")
    print(f"{'strategy':<12}{'noise':<8}{'correct':<10}{'wrong':<8}{'abstain':<10}{'avg reports':<12}")
    for strategy in ("infogain", "random"):
        for noise in (False, True):
            rs = [run(e, strategy, noise, seed) for seed in range(5)]
            c, w, a, n = (statistics.mean(x) for x in zip(*rs))
            print(f"{strategy:<12}{str(noise):<8}{c:<10.0%}{w:<8.0%}{a:<10.0%}{n:<12.1f}")
