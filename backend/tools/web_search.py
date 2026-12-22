import asyncio

from ddgs import DDGS


def _search_sync(query: str, max_results: int) -> list[dict]:
    with DDGS() as ddgs:
        return list(ddgs.text(query, max_results=max_results))


async def web_search(query: str, max_results: int = 8) -> list[dict]:
    # The free search engines sometimes answer with nothing, and a second try usually works.
    try:
        if results := await asyncio.to_thread(_search_sync, query, max_results):
            return results
    except Exception:
        pass
    return await asyncio.to_thread(_search_sync, query, max_results)
