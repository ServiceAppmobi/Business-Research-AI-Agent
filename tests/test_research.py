from app import research


def test_search_skips_failed_queries_gracefully(monkeypatch):
    def fake_search(query, max_results=5):
        raise RuntimeError("temporary search error")

    monkeypatch.setattr(research, "_free_search", fake_search)
    assert research.search_web("Acme", "Software", "Spain", "Market entry") == []


def test_search_deduplicates_urls_without_api_key(monkeypatch):
    calls = []

    def fake_search(query, max_results=5):
        calls.append((query, max_results))
        return [
            {"title": "Market report", "url": "https://example.com/report", "content": "Relevant market evidence", "score": None},
            {"title": "Market report duplicate", "url": "https://example.com/report", "content": "Duplicate", "score": None},
        ]

    monkeypatch.setattr(research, "_free_search", fake_search)
    results = research.search_web("Acme", "Software", "Spain", "Market entry")
    assert len(results) == 1
    assert results[0]["url"] == "https://example.com/report"
    assert len(calls) == 5
