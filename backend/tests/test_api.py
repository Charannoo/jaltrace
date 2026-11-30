import os

os.environ.pop("GEMINI_API_KEY", None)  # judges run without keys

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

client = TestClient(app)


def say(sid, household, text, source="live_voice", supply="yes", decision="confirm", state=None):
    """Resident speaks, hears the read-back, confirms, answers the supply-time question."""
    r = client.post("/api/interpret", json={"session": sid, "household": household,
                                            "text": text, "source": source}).json()
    if r["kind"] != "draft":
        return r
    return client.post("/api/confirm", json={"session": sid, "draft_id": r["draft"]["draft_id"],
                                             "decision": decision, "state": state,
                                             "supply_expected": supply}).json()


def test_starts_without_keys_and_serves_main_screen():
    assert client.get("/api/health").json()["ok"]
    cfg = client.get("/api/config").json()
    assert cfg["ai"]["enabled"] is False and "key not set" in cfg["ai"]["message"]
    assert cfg["network"] == "synthetic"
    html = client.get("/").text
    assert "JalTrace" in html and "micBtn" in html and "Synthetic network" in html


def test_full_voice_flow():
    sid = "pytest"
    snap = client.post("/api/session/reset", json={"session": sid, "true_fault": "break:P17"}).json()
    reporter = snap["suggested_reporter"]
    assert reporter
    r = say(sid, reporter, "నీళ్లు చాలా తక్కువగా వస్తున్నాయి")
    assert r["recorded"] == "observation" and r["event"]["source"] == "live_voice"
    for _ in range(14):
        st = r["state"]
        if st["converged"]:
            break
        q = st["next_ask"]
        client.post("/api/ask", json={"session": sid, "household": q["household"]})
        ans = client.post("/api/simulate_answer", json={"session": sid, "household": q["household"]}).json()
        r = say(sid, q["household"], ans["text"], source="simulated")
        assert r["event"]["source"] == "simulated"
    st = r["state"]
    assert st["converged"] and st["status"]["code"] == "recommend"
    assert "P17" in st["recommendation"]["label"]
    # hidden fault is NOT exposed automatically, only after an explicit reveal
    assert st["true_fault"] is None
    st = client.post("/api/reveal", json={"session": sid}).json()
    assert st["true_fault"]["id"] == "break:P17"


def test_unclear_report_not_accepted():
    r = client.post("/api/interpret", json={"session": "x", "household": "H-L0-1-A", "text": "hello"}).json()
    assert r["kind"] == "unclear"


def test_unconfirmed_draft_does_not_change_posterior():
    sid = "draft-only"
    before = client.post("/api/session/reset", json={"session": sid, "true_fault": None}).json()
    r = client.post("/api/interpret", json={"session": sid, "household": "H-L1-3-A",
                                            "text": "no water since morning", "source": "live_voice"}).json()
    assert r["kind"] == "draft" and r["draft"]["state"] == "none"
    after = client.get(f"/api/state?session_id={sid}").json()
    assert after["entropy_bits"] == before["entropy_bits"] and after["current"] == []
    # resident says "no" to the read-back: still nothing enters inference
    rej = client.post("/api/confirm", json={"session": sid, "draft_id": r["draft"]["draft_id"],
                                            "decision": "reject"}).json()
    assert rej["recorded"] == "rejected" and rej["state"]["entropy_bits"] == before["entropy_bits"]


def test_simulated_text_cannot_be_relabelled_live():
    sid = "sim-label"
    snap = client.post("/api/session/reset", json={"session": sid, "true_fault": "leak:L2-3"}).json()
    hid = snap["suggested_reporter"]
    ans = client.post("/api/simulate_answer", json={"session": sid, "household": hid}).json()
    r = say(sid, hid, ans["text"], source="live_voice")
    assert r["event"]["source"] == "simulated"
    assert r["state"]["counts"]["simulated"] == 1 and r["state"]["counts"]["live_voice"] == 0


def test_simulation_refused_in_live_mode():
    sid = "live-mode"
    client.post("/api/session/reset", json={"session": sid, "true_fault": None})
    r = client.post("/api/simulate_answer", json={"session": sid, "household": "H-L0-1-A"})
    assert r.status_code == 409


def test_dont_know_is_logged_without_update():
    sid = "dk"
    before = client.post("/api/session/reset", json={"session": sid, "true_fault": None}).json()
    r = client.post("/api/interpret", json={"session": sid, "household": "H-L0-2-A",
                                            "text": "पता नहीं", "source": "live_voice"}).json()
    assert r["kind"] == "unknown"
    assert r["state"]["entropy_bits"] == before["entropy_bits"]
    assert r["state"]["counts"]["unknown"] == 1 and r["state"]["current"] == []


def test_scheduled_off_and_unsure_are_held_via_api():
    sid = "held"
    client.post("/api/session/reset", json={"session": sid, "true_fault": None})
    r = say(sid, "H-L3-2-A", "no water", supply="no")
    assert r["event"]["eligible"] is False and r["event"]["hold_reason"] == "scheduled_off"
    r = say(sid, "H-L3-3-A", "no water", supply="unsure")
    assert r["event"]["hold_reason"] == "supply_unverified"
    st = r["state"]
    assert st["status"]["code"] == "held" and st["recommendation"] is None
    assert st["entropy_bits"] == st["max_entropy_bits"]


def test_correction_by_voice_reply():
    sid = "correct"
    client.post("/api/session/reset", json={"session": sid, "true_fault": None})
    d = client.post("/api/interpret", json={"session": sid, "household": "H-L1-1-A",
                                            "text": "no water", "source": "live_voice"}).json()["draft"]
    rep = client.post("/api/reply", json={"text": "No, it is low pressure", "step": "confirm",
                                          "current_state": d["state"]}).json()
    assert rep == {"decision": "correct", "state": "low"}
    r = client.post("/api/confirm", json={"session": sid, "draft_id": d["draft_id"], "decision": "correct",
                                          "state": "low", "supply_expected": "yes"}).json()
    assert r["event"]["state"] == "low" and r["event"]["corrected"] is True and r["event"]["said_state"] == "none"


def test_dont_know_inside_a_real_complaint_is_still_a_report():
    sid = "dk-report"
    client.post("/api/session/reset", json={"session": sid, "true_fault": None})
    r = client.post("/api/interpret", json={"session": sid, "household": "H-L0-2-A", "source": "live_voice",
                                            "text": "पता नहीं कब से, पर पानी बिल्कुल नहीं आ रहा"}).json()
    assert r["kind"] == "draft" and r["draft"]["state"] == "none"
