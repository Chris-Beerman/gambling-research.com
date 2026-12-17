"""Media Cloud search API: story counts and story lists (links and metadata only).

Media Cloud supplies no article text, and none is requested. The key is read
from MEDIACLOUD_API_KEY by the caller and never written anywhere.
"""
from __future__ import annotations

import datetime as dt
import time

import requests

from ..common import USER_AGENT

BASE = "https://search.mediacloud.org/api/"
PLATFORM = "onlinenews-mediacloud"


class MediaCloud:
    def __init__(self, api_key: str, pause: float = 31.0, session: requests.Session | None = None):
        if not api_key:
            raise RuntimeError("MEDIACLOUD_API_KEY is not set")
        self.pause = pause
        self.s = session or requests.Session()
        self.s.headers.update({"Authorization": f"Token {api_key}", "Accept": "application/json", "User-Agent": USER_AGENT})
        self.requests_made = 0

    def _get(self, endpoint: str, params: dict, tries: int = 4) -> dict:
        last = None
        for attempt in range(tries):
            try:
                self.requests_made += 1
                r = self.s.get(BASE + endpoint, params=params, timeout=120)
                if r.status_code in (401, 403):
                    raise RuntimeError(f"Media Cloud refused the key ({r.status_code})")
                if r.status_code in (429, 500, 502, 503, 504):
                    raise requests.HTTPError(f"{r.status_code} from {endpoint}")
                r.raise_for_status()
                return r.json()
            except RuntimeError:
                raise
            except (requests.RequestException, ValueError, OSError) as e:
                last = e
                time.sleep(max(self.pause, 1) * (attempt + 1))
        raise RuntimeError(f"Media Cloud {endpoint} failed after {tries} tries: {last}")

    @staticmethod
    def _params(query: str, start: dt.date, end: dt.date, collection: int) -> dict:
        return {"q": query, "start": start.isoformat(), "end": end.isoformat(), "platform": PLATFORM, "cs": str(collection)}

    def count(self, query: str, start: dt.date, end: dt.date, collection: int) -> int:
        return int(self._get("search/total-count", self._params(query, start, end, collection))["count"])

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
