from fastapi.testclient import TestClient

from lexrag.api import app


def test_ask_endpoint_end_to_end():
    with TestClient(app) as client:
        assert client.get("/health").json()["ok"] is True
        r = client.post("/ask", json={"question": "Do we need to appoint a data protection officer?"})
        body = r.json()
        assert r.status_code == 200 and body["covered"]
        assert body["citations"][0]["regulation"] == "GDPR" and body["citations"][0]["article"] == "37"
        assert body["disclaimer"]
        assert client.post("/ask", json={"question": "hi"}).status_code == 422
        assert set(client.get("/sources").json()) == {"GDPR", "AI Act"}
