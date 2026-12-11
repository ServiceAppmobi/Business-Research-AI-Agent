from fastapi.testclient import TestClient
from app.main import app
from app.config import settings
from app import research

client = TestClient(app)


def test_lead_finder_rejects_unsupported_language(monkeypatch):
    monkeypatch.setattr(settings, "allow_direct_ai_api", True)
    response = client.post("/api/v1/leads/find", json={
        "industry": "Software",
        "target_market": "Spain",
        "ideal_customer": "Mid-sized logistics companies",
        "language": "xx",
    })
    assert response.status_code == 400


def test_company_search_uses_free_search_without_tavily_key(monkeypatch):
    monkeypatch.setattr(research.settings, "tavily_api_key", "")
    monkeypatch.setattr(
        research,
        "_free_search",
        lambda q, max_results=5: [
            {"title": "Logistics Co", "url": "https://logistics.example", "content": "Mid-sized logistics company in Spain"}
        ],
    )
    results = research.search_business_leads(
        "Software", "Spain", "Mid-sized logistics companies"
    )
    assert len(results) == 1
    assert results[0]["url"] == "https://logistics.example"


def test_lead_finder_validates_request_and_caps_results():
    response = client.post("/api/v1/leads/find", json={
        "industry": "Software",
        "target_market": "Spain",
        "ideal_customer": "Mid-sized logistics companies",
        "max_results": 21,
    })
    assert response.status_code == 422
