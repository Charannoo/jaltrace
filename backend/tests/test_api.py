import os

os.environ.pop("GEMINI_API_KEY", None)  # judges run without keys

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

client = TestClient(app)


def test_starts_without_keys_and_serves_main_screen():
    assert client.get("/api/health").json()["ok"]
    cfg = client.get("/api/config").json()
    assert cfg["ai"]["enabled"] is False and "key not set" in cfg["ai"]["message"]
    html = client.get("/").text
    assert "JalTrace" in html and "micBtn" in html


def test_full_voice_flow():
    sid = "pytest"
    snap = client.post("/api/session/reset", json={"session": sid, "true_fault": "break:P17"}).json()
    reporter = snap["suggested_reporter"]
    assert reporter
    r = client.post("/api/report", json={"session": sid, "household": reporter,
                                         "text": "నీళ్లు చాలా తక్కువగా వస్తున్నాయి", "source": "voice"}).json()
    assert r["accepted"]
    for _ in range(12):
        st = r["state"]
        if st["converged"]:
            break
        q = st["next_ask"]
        client.post("/api/ask", json={"session": sid, "household": q["household"]})
        ans = client.post("/api/simulate_answer", json={"session": sid, "household": q["household"]}).json()
        r = client.post("/api/report", json={"session": sid, "household": q["household"],
                                             "text": ans["text"], "source": "followup"}).json()
    st = r["state"]
    assert st["converged"]
    assert "P17" in st["recommendation"]["label"]
    assert st["true_fault"]["id"] == "break:P17"


def test_unclear_report_not_accepted():
    r = client.post("/api/report", json={"session": "x", "household": "H-L0-1-A", "text": "hello"}).json()
    assert r["accepted"] is False
