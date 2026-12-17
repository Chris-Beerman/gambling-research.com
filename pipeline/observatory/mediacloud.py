"""Media Cloud search API: story counts and story lists (links and metadata only).

Media Cloud supplies no article text, and none is requested. The key is read
from MEDIACLOUD_API_KEY by the caller and never written anywhere.
"""
from __future__ import annotations

import datetime as dt
import sys
import time

import requests

from ..common import USER_AGENT

BASE = "https://search.mediacloud.org/api/"
PLATFORM = "onlinenews-mediacloud"


class MediaCloud:
    def __init__(self, api_key: str, pause: float = 31.0, session: requests.Session | None = None):
        api_key = (api_key or "").strip()  # a pasted key often carries a trailing newline
        if not api_key:
            raise RuntimeError("MEDIACLOUD_API_KEY is not set")
        self.pause = pause
        self.s = session or requests.Session()
        self.s.headers.update({"Authorization": f"Token {api_key}", "Accept": "application/json", "User-Agent": USER_AGENT})
        self.requests_made = 0

    def _get(self, endpoint: str, params: dict, tries: int = 4) -> dict:
        """Retries only what a retry can fix (network trouble, 429, 5xx). Anything
        else is reported at once with what the server said."""
        last = None
        for attempt in range(tries):
            self.requests_made += 1
            try:
                r = self.s.get(BASE + endpoint, params=params, timeout=120)
            except (requests.ConnectionError, requests.Timeout) as e:
                last = f"{type(e).__name__}: {str(e)[:160]}"
            else:
                if r.status_code in (401, 403):
                    raise RuntimeError(f"Media Cloud refused the key ({r.status_code})")
                if r.status_code in (429, 500, 502, 503, 504):
                    last = f"HTTP {r.status_code}"
                elif r.status_code != 200:
                    raise RuntimeError(f"Media Cloud {endpoint}: HTTP {r.status_code}: {(r.text or '')[:300]}")
                else:
                    try:
                        return r.json()
                    except ValueError:
                        raise RuntimeError(f"Media Cloud {endpoint}: the answer was not JSON: {(r.text or '')[:200]}") from None
            wait = max(self.pause, 1) * (attempt + 1)
            print(f"  Media Cloud {endpoint}: {last}; retrying in {wait:.0f}s", file=sys.stderr, flush=True)
            time.sleep(wait)
        raise RuntimeError(f"Media Cloud {endpoint} failed after {tries} tries: {last}")

    @staticmethod
    def _params(query: str, start: dt.date, end: dt.date, collection: int) -> dict:
        return {"q": query, "start": start.isoformat(), "end": end.isoformat(), "platform": PLATFORM, "cs": str(collection)}

    def count(self, query: str, start: dt.date, end: dt.date, collection: int) -> int:
        """Stories matching the query. The API answers either a number or
        {"relevant": matches, "total": all stories in the collection and window}."""
        c = self._get("search/total-count", self._params(query, start, end, collection))["count"]
        if isinstance(c, dict):
            c = c["relevant"]
        return int(c)

    def peek(self, query: str, start: dt.date, end: dt.date, collection: int, n: int = 5) -> dict:
        """One small story-list page, to check the endpoint and its fields."""
        params = self._params(query, start, end, collection)
        params["page_size"] = n
        res = self._get("search/story-list", params)
        stories = res.get("stories") or []
        return {"stories": len(stories), "fields": sorted(stories[0]) if stories else [], "has_token": bool(res.get("pagination_token"))}

    def stories(self, query: str, start: dt.date, end: dt.date, collection: int, page_size: int = 1000):
        """Every matching story in the window, one dict each: id, title, url,
        media_name, publish_date. Pages until the server stops returning a token."""
        params = self._params(query, start, end, collection)
        params["page_size"] = page_size
        token = None
        first = True
        while True:
            if not first:
                time.sleep(self.pause)
            first = False
            if token:
                params["pagination_token"] = token
            res = self._get("search/story-list", params)
            for st in res.get("stories") or []:
                yield {
                    "id": str(st.get("id") or ""),
                    "title": (st.get("title") or "").strip(),
                    "url": st.get("url") or "",
                    "outlet": st.get("media_name") or "",
                    "date": (st.get("publish_date") or "")[:10],
                }
            token = res.get("pagination_token")
            if not token or not res.get("stories"):
                return
