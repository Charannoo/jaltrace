"""
JalTrace hydraulic layer.

Builds a small but realistic gravity-fed colony distribution network
("Jal Colony": an overhead tank feeding a main road and five lanes with a
few loop connections), then pre-computes what every household *should*
experience under every plausible failure:

  * pipe break  -> the broken segment is isolated (closed)
  * major leak  -> a burst at a junction drains pressure around it

The primary engine is WNTR (US EPA Water Network Tool for Resilience) with
pressure-dependent demand. If WNTR is unavailable, a graph-based
approximation is used so the app still starts and works.
"""
from __future__ import annotations

import json
import os
from collections import deque
from dataclasses import dataclass, field

# Pre-computed WNTR results ship with the repo, so the app works even on
# platforms where the WNTR wheel cannot be installed (e.g. some ARM images).
CACHE_PATH = os.environ.get(
    "JALTRACE_CACHE", os.path.join(os.path.dirname(__file__), "data", "scenarios.json")
)

LANES = ["Ganga St", "Godavari St", "Krishna St", "Kaveri St", "Musi St"]
MAIN_ROAD = "Tank Bund Rd"
N_LANES = 5
LANE_DEPTH = 5

# Observation categories a resident can report
STATES = ("none", "low", "normal")


@dataclass
class Node:
    id: str
    x: float
    y: float
    label: str
    elevation: float = 0.0
    kind: str = "junction"  # junction | tank


@dataclass
class Link:
    id: str
    a: str
    b: str
    diameter: float
    length: float
    label: str
    kind: str = "lane"  # feeder | main | lane | loop


@dataclass
class Network:
    nodes: dict[str, Node] = field(default_factory=dict)
    links: dict[str, Link] = field(default_factory=dict)

    def neighbors(self, node_id: str, skip_link: str | None = None):
        for l in self.links.values():
            if l.id == skip_link:
                continue
            if l.a == node_id:
                yield l.b
            elif l.b == node_id:
                yield l.a

    def hop_distances(self, start: str) -> dict[str, int]:
        dist = {start: 0}
        q = deque([start])
        while q:
            n = q.popleft()
            for m in self.neighbors(n):
                if m not in dist:
                    dist[m] = dist[n] + 1
                    q.append(m)
        return dist


def build_colony() -> Network:
    """Topology of Jal Colony. Coordinates are in abstract map units."""
    net = Network()
    net.nodes["TANK"] = Node("TANK", -1.2, -0.9, "Overhead tank (OHT)", 32.0, "tank")
    for c in range(N_LANES):
        net.nodes[f"M{c}"] = Node(f"M{c}", c, 0, f"{MAIN_ROAD} x {LANES[c]}", 2.0)
        for k in range(1, LANE_DEPTH + 1):
            net.nodes[f"L{c}-{k}"] = Node(
                f"L{c}-{k}", c, k, f"{LANES[c]}, block {k}", 2.0 + 0.4 * k
            )

    def add(a: str, b: str, d: float, kind: str, label: str):
        lid = f"P{len(net.links) + 1:02d}"
        net.links[lid] = Link(lid, a, b, d, 120.0 if kind != "feeder" else 300.0, label, kind)

    add("TANK", "M0", 0.25, "feeder", "Tank outlet feeder main")
    for c in range(N_LANES - 1):
        add(f"M{c}", f"M{c+1}", 0.20 - 0.025 * c, "main", f"{MAIN_ROAD} ({LANES[c]} to {LANES[c+1]})")
    for c in range(N_LANES):
        add(f"M{c}", f"L{c}-1", 0.10, "lane", f"{LANES[c]} entry")
        for k in range(1, LANE_DEPTH):
            add(f"L{c}-{k}", f"L{c}-{k+1}", 0.08, "lane", f"{LANES[c]} block {k} to {k+1}")
    for (c1, c2, k) in [(0, 1, 5), (2, 3, 5)]:
        add(f"L{c1}-{k}", f"L{c2}-{k}", 0.05, "loop", f"Cross-link {LANES[c1]} - {LANES[c2]} at block {k}")
    return net


def scenario_list(net: Network) -> list[dict]:
    scen = []
    for l in net.links.values():
        scen.append({"id": f"break:{l.id}", "type": "break", "target": l.id,
                     "label": f"Pipe break on {l.id} ({l.label})"})
    for n in net.nodes.values():
        if n.kind == "junction":
            scen.append({"id": f"leak:{n.id}", "type": "leak", "target": n.id,
                         "label": f"Major leak near {n.id} ({n.label})"})
    return scen


def classify(ratio: float, pressure: float) -> str:
    if ratio < 0.25 or pressure < 2.0:
        return "none"
    if ratio < 0.9 or pressure < 12.0:
        return "low"
    return "normal"


# ---------------------------------------------------------------- WNTR engine
BASE_DEMAND = 0.0010  # m3/s per junction (~0.6 L/s, a block of houses)
LEAK_AREA = 0.0040    # m2 burst orifice


def _wntr_model(net: Network):
    import wntr

    wn = wntr.network.WaterNetworkModel()
    for n in net.nodes.values():
        if n.kind == "tank":
            wn.add_reservoir(n.id, base_head=n.elevation, coordinates=(n.x, -n.y))
        else:
            wn.add_junction(n.id, base_demand=BASE_DEMAND, elevation=n.elevation,
                            coordinates=(n.x, -n.y))
    for l in net.links.values():
        wn.add_pipe(l.id, l.a, l.b, length=l.length, diameter=l.diameter, roughness=110)
    wn.options.hydraulic.demand_model = "PDD"
    wn.options.hydraulic.required_pressure = 15.0
    wn.options.hydraulic.minimum_pressure = 0.0
    wn.options.time.duration = 0
    return wn


def _run_wntr(net: Network, scenario: dict | None) -> dict[str, str]:
    import wntr

    wn = _wntr_model(net)
    if scenario and scenario["type"] == "break":
        pipe = wn.get_link(scenario["target"])
        pipe.initial_status = wntr.network.LinkStatus.Closed
    elif scenario and scenario["type"] == "leak":
        j = wn.get_node(scenario["target"])
        j.add_leak(wn, area=LEAK_AREA, start_time=0)
    sim = wntr.sim.WNTRSimulator(wn)
    res = sim.run_sim()
    pressure = res.node["pressure"].iloc[0]
    demand = res.node["demand"].iloc[0]
    out = {}
    for n in net.nodes.values():
        if n.kind != "junction":
            continue
        ratio = float(demand[n.id]) / BASE_DEMAND
        out[n.id] = classify(ratio, float(pressure[n.id]))
    return out


# ---------------------------------------------------------------- Graph fallback
def _run_graph(net: Network, scenario: dict | None) -> dict[str, str]:
    skip = scenario["target"] if scenario and scenario["type"] == "break" else None
    seen = {"TANK"}
    q = deque(["TANK"])
    while q:
        n = q.popleft()
        for m in net.neighbors(n, skip_link=skip):
            if m not in seen:
                seen.add(m)
                q.append(m)
    out = {n.id: ("normal" if n.id in seen else "none")
           for n in net.nodes.values() if n.kind == "junction"}
    if scenario and scenario["type"] == "leak":
        d = net.hop_distances(scenario["target"])
        for nid in out:
            h = d.get(nid, 99)
            out[nid] = "none" if h == 0 else ("low" if h <= 2 else out[nid])
    return out


# ---------------------------------------------------------------- Public API
def engine_available() -> bool:
    try:
        import wntr  # noqa: F401
        return True
    except Exception:
        return False


def compute_scenarios(net: Network) -> dict:
    use_wntr = engine_available()
    runner = _run_wntr if use_wntr else _run_graph
    engine = "WNTR hydraulic simulation (pressure-dependent demand)" if use_wntr else "Graph connectivity approximation"
    baseline = runner(net, None)
    table = {}
    for s in scenario_list(net):
        try:
            table[s["id"]] = runner(net, s)
        except Exception:
            table[s["id"]] = _run_graph(net, s)
    return {"engine": engine, "baseline": baseline, "expected": table}


def load_or_compute(net: Network) -> dict:
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if set(data.get("expected", {})) == {s["id"] for s in scenario_list(net)}:
            return data
    except Exception:
        pass
    data = compute_scenarios(net)
    try:
        os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
        with open(CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        pass
    return data


if __name__ == "__main__":  # used by Dockerfile to bake the cache at build time
    import sys
    import time
    if "--if-missing" in sys.argv and os.path.exists(CACHE_PATH):
        print(f"Using pre-computed scenario cache at {CACHE_PATH}")
        raise SystemExit(0)
    t = time.time()
    d = compute_scenarios(build_colony())
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(d, f)
    print(f"{len(d['expected'])} scenarios via {d['engine']} in {time.time()-t:.1f}s")
