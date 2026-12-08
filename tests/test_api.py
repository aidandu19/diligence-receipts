from fastapi.testclient import TestClient

from receipts.api import app


def test_ask_baseline():
    c = TestClient(app)
    assert c.get("/health").json()["ok"]
    r = c.post("/ask", json={"question": "How is the fund classified under SFDR?", "backend": "baseline"}).json()
    assert r["answer"]["verdict"] == "verified_conflict"
    assert any(s["kind"] == "check" for s in r["trace"])


def test_rejects_unknown_backend():
    assert TestClient(app).post("/ask", json={"question": "anything at all", "backend": "gpt"}).status_code == 422
