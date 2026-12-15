"""Statistics, sourced: read, check and prepare the hand-kept entries.

The entries live in ``content/statistics.yml``: one commonly quoted figure each, with
the trail back to its primary source, a verdict and the date the sources were last
opened. This module reads that file, reports anything malformed, and shapes what is
left for ``templates/statistics.html``. Nothing here fetches anything; the tracing
is done by a person and recorded in the file.

``check`` returns problems as text instead of raising, for two callers that want
different things from it. The test suite asserts there are none, so a bad entry is
caught before it is merged. The build prints them and leaves the affected entries
off the page, so a slip in a hand-edited file cannot take the nightly build down.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import markdown
import yaml

from .common import CONTENT_DIR
from .exports import author_ref

PATH = CONTENT_DIR / "statistics.yml"

REQUIRED = ("id", "section", "figure", "claim", "said_by", "status", "verdict", "trace", "read_as", "basis", "checked", "sources")
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
URL_RE = re.compile(r"^https?://\S+$")
# The figure sits in a narrow margin column; longer than this and it wraps badly.
FIGURE_MAX = 16
# After this long an entry is flagged on the page as due for another check.
STALE_AFTER_DAYS = 365


def load(path: Path = PATH) -> dict:
    if not path.exists():
        return {"statuses": {}, "sections": {}, "entries": []}
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    data.setdefault("statuses", {})
    data.setdefault("sections", {})
    data.setdefault("entries", [])
    return data


def as_date(value) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError:
        return None


def check_entry(entry: dict, statuses: dict, sections: dict, today: dt.date | None = None) -> list[str]:
    """Everything wrong with one entry, as sentences. Empty when it is fit to publish."""
    who = entry.get("id") or "(entry without an id)"
    out: list[str] = []
    for key in REQUIRED:
        if not entry.get(key):
            out.append(f"{who}: missing `{key}`")
    if entry.get("id") and not ID_RE.match(str(entry["id"])):
        out.append(f"{who}: id must be lower-case words joined by hyphens; it is the entry's address on the page")
    if entry.get("status") and entry["status"] not in statuses:
        out.append(f"{who}: status `{entry['status']}` is not one of {', '.join(statuses)}")
    if entry.get("section") and entry["section"] not in sections:
        out.append(f"{who}: section `{entry['section']}` is not one of {', '.join(sections)}")
    if entry.get("figure") and len(str(entry["figure"])) > FIGURE_MAX:
        out.append(f"{who}: figure is longer than {FIGURE_MAX} characters; put the wording in `claim`")
    checked = as_date(entry.get("checked")) if entry.get("checked") else None
    if entry.get("checked") and checked is None:
        out.append(f"{who}: `checked` is not a date (YYYY-MM-DD)")
    if checked and today and checked > today:
        out.append(f"{who}: `checked` is in the future")
    sources = entry.get("sources") or []
    if not isinstance(sources, list):
        out.append(f"{who}: `sources` must be a list")
        sources = []
    for n, src in enumerate(sources, 1):
        if not isinstance(src, dict) or not src.get("cite"):
            out.append(f"{who}: source {n} has no `cite`")
            continue
        if src.get("url") and not URL_RE.match(str(src["url"])):
            out.append(f"{who}: source {n} has a link that is not a web address")
    if sources and not any(isinstance(s, dict) and s.get("url") for s in sources):
        out.append(f"{who}: no source has a link; a reader must be able to open at least one")
    return out


def check(data: dict, today: dt.date | None = None) -> list[str]:
    """Problems across the whole file. Drafts are checked too: they are about to be published."""
    statuses, sections = data.get("statuses") or {}, data.get("sections") or {}
    out: list[str] = []
    for slug, st in statuses.items():
        if not (isinstance(st, dict) and st.get("label") and st.get("means")):
            out.append(f"status `{slug}` needs a `label` and a `means`")
    seen: set[str] = set()
    for entry in data.get("entries") or []:
        if not isinstance(entry, dict):
            out.append("an entry is not a mapping")
            continue
        out.extend(check_entry(entry, statuses, sections, today))
        if entry.get("id") in seen:
            out.append(f"{entry['id']}: id is used twice")
        seen.add(entry.get("id"))
    return out


def citation(site: dict, title: str, path: str, *, checked_long: str, year: int) -> str:
    """The suggested citation for the page, in the shape the data pages use.

    The date is the most recent day any entry was checked, not the day of the build:
    the page changes when a person reopens a source, and that is the version a reader
    is citing.
    """
    return (
        f"{author_ref(site['editor']['name'])} ({year}). "
        f"{title}. {site['title']}. "
        f"Entries last checked {checked_long}. {site['url']}{path}"
    )


def inline(text: str) -> str:
    """Markdown for a field that is one paragraph: emphasis and code, no wrapping <p>."""
    html = markdown.markdown(str(text or "").strip(), output_format="html5")
    if html.startswith("<p>") and html.endswith("</p>") and html.count("<p>") == 1:
        html = html[3:-4]
    return html


def plain(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[*_`]", "", str(text or ""))).strip()


def prepare(data: dict, today: dt.date) -> dict:
    """The page's view of the file: published entries only, grouped, with their text rendered."""
    statuses, sections = data.get("statuses") or {}, data.get("sections") or {}
    entries = []
    for raw in data.get("entries") or []:
        if not isinstance(raw, dict) or raw.get("draft") or check_entry(raw, statuses, sections, today):
            continue
        checked = as_date(raw["checked"])
        entry = dict(raw)
        entry.update(
            checked=checked.isoformat(),
            stale=(today - checked).days > STALE_AFTER_DAYS,
            status_label=statuses[raw["status"]]["label"],
            verdict_html=inline(raw["verdict"]),
            trace_html=inline(raw["trace"]),
            read_as_html=inline(raw["read_as"]),
            # What the page's search box matches against.
            text=" ".join(
                plain(x) for x in (raw["figure"], raw["claim"], raw["said_by"], raw["verdict"], raw["trace"], raw["read_as"])
            ).lower()
            + " " + " ".join(plain(s.get("cite")) for s in raw["sources"]).lower(),
        )
        entries.append(entry)
    groups = [(slug, label, [e for e in entries if e["section"] == slug]) for slug, label in sections.items()]
    groups = [g for g in groups if g[2]]
    counts = {slug: sum(1 for e in entries if e["status"] == slug) for slug in statuses}
    checks = sorted(e["checked"] for e in entries)
    return {
        "entries": entries,
        "groups": groups,
        "statuses": [(slug, st["label"], st["means"], counts[slug]) for slug, st in statuses.items()],
        "count": len(entries),
        "n_sources": sum(len(e["sources"]) for e in entries),
        "last_checked": checks[-1] if checks else None,
        "first_checked": checks[0] if checks else None,
    }
