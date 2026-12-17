"""The pool of matching stories: syndication grouping and the random draw order."""
from __future__ import annotations

import random
import re
from collections import Counter

from ..common import norm_title, stable_id

# Outlet tags that syndicating sites append to a wire headline.
_SUFFIX = re.compile(r"\s+[|\u2013\u2014-]\s+[^|\u2013\u2014-]{2,40}$")


def headline_key(title: str) -> str:
    """Headlines that differ only by case, punctuation or a trailing ' | Outlet'
    are the same story."""
    t = (title or "").strip()
    stripped = _SUFFIX.sub("", t)
    # Keep the suffix when removing it would leave too little to identify a story.
    if len(norm_title(stripped).split()) >= 5:
        t = stripped
    return norm_title(t)


def group_syndicated(rows: list[dict]) -> list[dict]:
    """rows: {id, title, url, outlet, date, level}. Returns one dict per distinct
    story: the earliest link is kept, the others are counted as placements. A
    headline of fewer than four words is too generic to group on and stays alone."""
    groups: dict[str, list[dict]] = {}
    for r in rows:
        if not r.get("url") or not r.get("title"):
            continue
        key = headline_key(r["title"])
        if len(key.split()) < 4:
            key = "url:" + r["url"]
        groups.setdefault(key, []).append(r)
    out = []
    for key, members in groups.items():
        # The same link can sit in both collections; count each link once.
        by_url: dict[str, dict] = {}
        for m in sorted(members, key=lambda m: (m.get("date") or "9999", m["url"])):
            cur = by_url.get(m["url"])
            if cur is None:
                by_url[m["url"]] = dict(m)
            elif m.get("level") == "national":
                cur["level"] = "national"
        uniq = list(by_url.values())
        first = uniq[0]
        out.append({
            "sid": stable_id(key),
            "title": first["title"],
            "url": first["url"],
            "outlet": first["outlet"],
            "date": first.get("date") or "",
            "level": "national" if any(u.get("level") == "national" for u in uniq) else "local",
            "placements": len({u["outlet"] or u["url"] for u in uniq}),
        })
    return out


def draw_order(stories: list[dict], seed: int) -> list[dict]:
    """A reproducible random order: sort by id, then shuffle with a fixed seed.
    Screening walks this order, so the stories screened are a simple random
    sample of distinct stories whatever number is reached."""
    ordered = sorted(stories, key=lambda s: s["sid"])
    random.Random(seed).shuffle(ordered)
    return ordered


def pool_summary(rows: list[dict], stories: list[dict]) -> dict:
    return {
        "raw_matches": dict(Counter(r.get("level") or "?" for r in rows)),
        "distinct_stories": len(stories),
        "distinct_by_month": dict(sorted(Counter((s["date"] or "unknown")[:7] for s in stories).items())),
        "distinct_by_level": dict(Counter(s["level"] for s in stories)),
        "placements": sum(s["placements"] for s in stories),
    }
