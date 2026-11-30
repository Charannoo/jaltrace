"""Regression tests for evidence integrity and diagnostic gates."""
from app.inference import CONVERGENCE, MIN_HOUSEHOLDS, Engine, Session, entropy
from app.network import build_colony, load_or_compute

NET = build_colony()
ENGINE = Engine(NET, load_or_compute(NET))


def fresh(fault=None):
    s = Session(ENGINE)
    s.reset(fault)
    return s


def test_five_identical_reports_equal_one():
    a, b = fresh(), fresh()
    a.observe("H-L1-3-A", "none", source="live_voice")
    for _ in range(5):
        b.observe("H-L1-3-A", "none", source="live_voice")
    assert a.posterior == b.posterior
    assert len(b.obs) == 1 and len(b.reports) == 5 and b.reports[-1]["duplicate"] is True


def test_new_report_replaces_previous_from_same_household():
    s, ref = fresh(), fresh()
    s.observe("H-L1-3-A", "none", source="live_voice")
    s.observe("H-L1-3-A", "normal", source="typed")
    ref.observe("H-L1-3-A", "normal", source="typed")
    assert s.posterior == ref.posterior
    assert s.obs["H-L1-3-A"]["state"] == "normal" and s.reports[-1]["replaced"] == "none"


def test_posterior_is_recomputed_from_prior_independent_of_order():
    a, b = fresh(), fresh()
    seq = [("H-L1-3-A", "none"), ("H-L0-2-A", "normal"), ("H-L1-1-B", "low")]
    for h, st in seq:
        a.observe(h, st)
    for h, st in reversed(seq):
        b.observe(h, st)
    for k in a.posterior:
        assert abs(a.posterior[k] - b.posterior[k]) < 1e-12


def test_held_reports_do_not_enter_inference():
    s = fresh()
    h0 = entropy(s.posterior)
    s.observe("H-L1-3-A", "none", supply_expected="no")
    s.observe("H-L1-4-A", "low", supply_expected="unsure")
    s.observe("H-L1-5-A", "none", supply_expected=None)
    assert entropy(s.posterior) == h0
    snap = s.snapshot()
    assert snap["status"]["code"] == "held" and snap["recommendation"] is None
    assert snap["counts"]["held"] == 3 and snap["next_ask"] is None


def test_all_normal_reports_give_no_recommendation():
    s = fresh()
    for h in ["H-L0-1-A", "H-L1-2-A", "H-L2-3-A", "H-L3-4-A", "H-L4-5-A", "H-M2-A"]:
        s.observe(h, "normal")
    snap = s.snapshot()
    assert snap["status"]["code"] == "no_fault"
    assert snap["recommendation"] is None and not snap["converged"] and snap["next_ask"] is None


def test_needs_min_households_before_recommending():
    s = fresh("break:P17")
    exp = ENGINE.expected["break:P17"]
    first = next(h for h in ENGINE.households if exp[h["node"]] != "normal")
    s.observe(first["id"], exp[first["node"]])
    snap = s.snapshot()
    assert len(s.obs) < MIN_HOUSEHOLDS and snap["recommendation"] is None


def test_conflicting_reports_require_operator_review():
    s = fresh()
    # whole Krishna St (lane 2) and its neighbours dry, then contradictory "normal" reports inside it
    for h in ["H-L2-1-A", "H-L2-2-A", "H-L2-3-A", "H-L2-4-A", "H-L2-5-A"]:
        s.observe(h, "none")
    for h in ["H-L2-2-B", "H-L2-3-B", "H-L2-4-B"]:
        s.observe(h, "normal")
    snap = s.snapshot()
    assert snap["status"]["code"] == "review"
    assert snap["recommendation"] is None


def test_indistinguishable_faults_shown_as_candidate_group():
    multi = [g for g, m in ENGINE.groups.items() if len(m) > 1]
    assert multi, "expected at least one group of indistinguishable faults"
    sid = ENGINE.groups[multi[0]][0]
    s = fresh(sid)
    exp = ENGINE.expected[sid]
    first = next(h for h in ENGINE.households if exp[h["node"]] != "normal")
    s.observe(first["id"], exp[first["node"]])
    for _ in range(14):
        snap = s.snapshot()
        if snap["converged"] or not snap["next_ask"]:
            break
        q = snap["next_ask"]
        s.observe(q["household"], exp[q["node"]])
    rec = s.snapshot()["recommendation"]
    assert rec and rec["indistinguishable"] and len(rec["members"]) == len(ENGINE.groups[multi[0]])
    assert {m["id"] for m in rec["members"]} == set(ENGINE.groups[multi[0]])


def test_hidden_fault_not_revealed_on_convergence():
    s = fresh("break:P17")
    exp = ENGINE.expected["break:P17"]
    first = next(h for h in ENGINE.households if exp[h["node"]] != "normal")
    s.observe(first["id"], exp[first["node"]])
    for _ in range(14):
        snap = s.snapshot()
        if snap["converged"] or not snap["next_ask"]:
            break
        s.observe(snap["next_ask"]["household"], exp[snap["next_ask"]["node"]])
    snap = s.snapshot()
    assert snap["converged"] and snap["true_fault"] is None
    s.revealed = True
    assert s.snapshot()["true_fault"]["id"] == "break:P17"


def test_muddy_water_is_a_quality_warning_not_evidence():
    a, b = fresh(), fresh()
    a.observe("H-L1-3-A", "low", muddy=True)
    b.observe("H-L1-3-A", "low", muddy=False)
    assert a.posterior == b.posterior
    assert len(a.snapshot()["quality_warnings"]) == 1 and not b.snapshot()["quality_warnings"]


def test_sources_are_counted_separately():
    s = fresh()
    s.observe("H-L1-3-A", "none", source="live_voice")
    s.observe("H-L1-4-A", "none", source="typed")
    s.observe("H-L0-1-A", "normal", source="simulated")
    c = s.snapshot()["counts"]
    assert (c["live_voice"], c["typed"], c["simulated"]) == (1, 1, 1)


def test_dont_know_does_not_update_and_is_not_reasked():
    s = fresh()
    s.observe("H-L1-3-A", "none")
    post = dict(s.posterior)
    q = s.next_question()
    s.record_unknown(q["household"], "I don't know")
    assert s.posterior == post
    assert s.next_question()["household"] != q["household"]


def test_confidence_threshold_constant():
    assert 0.5 < CONVERGENCE < 1
