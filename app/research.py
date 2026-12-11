from app.config import settings


def _free_search(query: str, max_results: int = 5) -> list[dict]:
    """Free public web search via ddgs (no paid Tavily API key required)."""
    from ddgs import DDGS

    for backend in ("yandex", "duckduckgo", "bing", "brave", "yahoo"):
        try:
            raw = list(DDGS().text(query, max_results=max_results, backend=backend))
        except Exception:
            continue
        results = []
        seen = set()
        for item in raw:
            url = (item.get("href") or item.get("url") or "").strip()
            if not url.startswith(("http://", "https://")) or url in seen:
                continue
            seen.add(url)
            results.append({
                "title": (item.get("title") or "").strip(),
                "url": url,
                "content": (item.get("body") or item.get("content") or "").strip(),
                "score": None,
            })
        if results:
            return results
    return []


def search_web(company: str, industry: str, target_market: str, research_goal: str) -> list[dict]:
    """Retrieve source snippets via free public web search; failed individual queries are skipped."""
    queries = [
        f"{industry} market size trends {target_market}",
        f"{industry} competitors companies {target_market}",
        f"{industry} customer demand opportunities {target_market}",
        f"{company} company competitors products",
        f"{research_goal} {industry} {target_market}",
    ]
    collected = []
    seen = set()

    for query in queries:
        try:
            items = _free_search(query, max_results=5)
        except Exception:
            continue

        for item in items:
            url = item.get("url", "")
            if not url or url in seen:
                continue
            seen.add(url)
            collected.append({
                "title": item.get("title", "")[:500],
                "url": url[:2000],
                "snippet": item.get("content", "")[:2500],
                "score": item.get("score"),
            })

    return collected[:15]


def search_business_leads(industry: str, target_market: str, ideal_customer: str) -> list[dict]:
    """Find public company-level information via free web search; never harvest personal contact details."""
    queries = [
        f"companies {industry} {target_market}",
        f"{industry} businesses serving {target_market}",
        f"{ideal_customer} companies {target_market}",
        f"{industry} company directory {target_market}",
    ]
    collected = []
    seen = set()
    for query in queries:
        try:
            items = _free_search(query, max_results=5)
        except Exception:
            continue
        for item in items:
            url = item.get("url", "")
            if not url or url in seen:
                continue
            seen.add(url)
            collected.append({
                "title": item.get("title", "")[:500],
                "url": url[:2000],
                "snippet": item.get("content", "")[:2000],
            })
    return collected[:20]
