from app.inference import Engine, Session, entropy
from app.network import build_colony, load_or_compute, scenario_list

NET = build_colony()
ENGINE = Engine(NET, load_or_compute(NET))


def test_hypothesis_space():
    assert len(scenario_list(NET)) == 62
    assert len(ENGINE.expected) >= 45  # detectable failures
    assert len(ENGINE.households) == 60


def test_report_reduces_uncertainty():
    s = Session(ENGINE)
    s.reset("break:P22")
    h0 = entropy(s.posterior)
    s.observe("H-L3-3-A", "low")
    assert entropy(s.posterior) < h0


def test_localises_every_detectable_fault_with_infogain():
    """With truthful answers, info-gain questioning finds every fault group in <= 12 voice reports."""
    for sid in ENGINE.expected:
        s = Session(ENGINE)
        s.reset(sid)
        exp = ENGINE.expected[sid]
        first = next(h for h in ENGINE.households if exp[h["node"]] != "normal")
        s.observe(first["id"], exp[first["node"]])
        s.reports.append({"node": first["node"], "state": exp[first["node"]]})
        for _ in range(11):
            snap = s.snapshot()
            if snap["converged"] or not snap["next_ask"]:
                break
            q = snap["next_ask"]
            st = exp[q["node"]]
            s.observe(q["household"], st)
            s.reports.append({"node": q["node"], "state": st})
        snap = s.snapshot()
        assert snap["converged"], sid
        assert snap["recommendation"]["group"] == ENGINE.group_of[sid], sid


def test_next_question_never_repeats_a_household():
    s = Session(ENGINE)
    s.reset("leak:L2-3")
    s.observe("H-L2-3-A", "none")
    s.reports.append({"node": "L2-3", "state": "none"})
    q = s.next_question()
    assert q and q["household"] != "H-L2-3-A" and q["eig_bits"] > 0
