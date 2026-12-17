"""Media observatory runs.

    python -m pipeline.observatory count               # raw matches per collection (checks the key)
    python -m pipeline.observatory baseline --trial    # pull the pool, screen the first `trial` stories
    python -m pipeline.observatory baseline            # carry on until `target_in_scope` stories are coded
    python -m pipeline.observatory weekly              # the seven days ending yesterday (UTC)
    python -m pipeline.observatory sheet --kind inclusion --out inclusion.csv
    python -m pipeline.observatory sheet --kind reliability --out reliability.csv
    python -m pipeline.observatory score --kind reliability --hand reliability.csv
    python -m pipeline.observatory summary

Needs MEDIACLOUD_API_KEY for the pulls and ANTHROPIC_API_KEY for coding. Runs
resume: a story already in the output file is not read or coded again.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import math
import os
import sys
from collections import Counter
from pathlib import Path

from ..common import DATA_DIR, ROOT, load_json, load_yaml, now_utc_iso, save_json, today_utc
from . import reliability as rel
from .coder import AnthropicCoder, code_story
from .mediacloud import MediaCloud
from .pool import draw_order, group_syndicated, pool_summary

OUT = DATA_DIR / "observatory"
CACHE = ROOT / "_cache"          # not committed: the raw pool is large
MIN_GROUP = 50                   # a breakdown is reported only for groups this large


def cfg() -> dict:
    return load_yaml("observatory.yml")


def pull_pool(mc: MediaCloud, c: dict, start: dt.date, end: dt.date) -> list[dict]:
    rows = []
    for level, cid in c["collections"].items():
        n = 0
        for st in mc.stories(c["query"], start, end, int(cid)):
            st["level"] = level
            rows.append(st)
            n += 1
        print(f"  {level}: {n} raw matches", file=sys.stderr)
    return rows


def cached_pool(name: str, fetch) -> list[dict]:
    path = CACHE / f"{name}.json.gz"
    if path.exists():
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    rows = fetch()
    CACHE.mkdir(exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(rows, f)
    return rows


def screen(order: list[dict], out_path: Path, c: dict, coder, *, target: int, max_screened: int, meta: dict, session=None, reader=None) -> dict:
    """Walk the random order, coding each story, until `target` are in scope or
    `max_screened` have been tried. Saves as it goes so a stopped run resumes."""
    doc = load_json(out_path, {})
    rows: list[dict] = doc.get("stories", [])
    done = {r["sid"] for r in rows if r.get("status") != "error"}  # a coder error is retried
    rows = [r for r in rows if r["sid"] in done]
    kw = {"reader": reader} if reader else {}

    def save():
        save_json(out_path, {**meta, "updated": now_utc_iso(), "status": "unvalidated", "stories": rows})

    for st in order:
        in_scope = sum(1 for r in rows if r["status"] == "in_scope")
        if in_scope >= target or len(rows) >= max_screened:
            break
        if st["sid"] in done:
            continue
        rows.append(code_story(st, c["coder"], coder, c.get("harm_terms") or [], session=session, **kw))
        done.add(st["sid"])
        if len(rows) % 25 == 0:
            save()
            print(f"  screened {len(rows)}, in scope {sum(1 for r in rows if r['status'] == 'in_scope')}", file=sys.stderr)
    save()
    return {"screened": len(rows), **Counter(r["status"] for r in rows)}


def wilson(k: int, n: int, z: float = 1.96) -> list[float] | None:
    if not n:
        return None
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [round(max(0.0, mid - half), 4), round(min(1.0, mid + half), 4)]


def share(rows: list[dict]) -> dict:
    n = len(rows)
    k = sum(1 for r in rows if r["help_code"] == "help_pointer")
    return {"n": n, "help_pointer": k, "share": round(k / n, 4) if n else None, "ci95": wilson(k, n)}


def summarize(rows: list[dict]) -> dict:
    coded = [r for r in rows if r["status"] == "in_scope"]
    out = {
        "screened": len(rows),
        "status": dict(Counter(r["status"] for r in rows)),
        "excluded_by_reason": dict(Counter(r["scope_reason"] for r in rows if r["status"] == "out_of_scope")),
        "unreadable_by_level": {
            lvl: {"unreadable": sum(1 for r in rows if r["level"] == lvl and r["status"] == "unreadable"),
                  "screened": sum(1 for r in rows if r["level"] == lvl)}
            for lvl in ("national", "local")
        },
        "headline": share(coded),
        "help_codes": dict(Counter(r["help_code"] for r in coded)),
        "placements": sum(r["placements"] for r in coded),
        "breakdowns": {},
    }
    for field in ("story_type", "product", "level", "harm_flag"):
        groups: dict = {}
        for r in coded:
            groups.setdefault(str(r[field]).lower() if isinstance(r[field], bool) else r[field], []).append(r)
        out["breakdowns"][field] = {k: (share(v) if len(v) >= MIN_GROUP else {"n": len(v), "note": f"fewer than {MIN_GROUP} stories"})
                                    for k, v in sorted(groups.items())}
    months: dict = {}
    for r in coded:
        months.setdefault(r["date"][:7] or "unknown", []).append(r)
    out["by_month"] = {m: {"n": len(v), "help_pointer": sum(1 for r in v if r["help_code"] == "help_pointer")} for m, v in sorted(months.items())}
    return out


def cmd_count(args) -> int:
    c = cfg()
    mc = MediaCloud(os.environ.get("MEDIACLOUD_API_KEY", ""), pause=float(c.get("mediacloud_pause", 31)))
    start, end = c["baseline"]["start"], min(c["baseline"]["end"], today_utc())
    for level, cid in c["collections"].items():
        print(f"{level}: {mc.count(c['query'], start, end, int(cid))} raw matches, {start} to {end}", flush=True)
    # One small page of the story list, so this cheap run tests both endpoints the pulls rely on.
    week = (end - dt.timedelta(days=7), end - dt.timedelta(days=1))
    need = {"id", "title", "url", "media_name", "publish_date"}
    for level, cid in c["collections"].items():
        p = mc.peek(c["query"], week[0], week[1], int(cid))
        missing = sorted(need - set(p["fields"])) if p["stories"] else []
        print(f"{level} story list: {p['stories']} stories on a page of 5, more pages: {p['has_token']}, missing fields: {missing or 'none'}", flush=True)
    return 0


def cmd_baseline(args) -> int:
    c = cfg()
    b = c["baseline"]
    start, end = b["start"], min(b["end"], today_utc() - dt.timedelta(days=1))
    name = f"baseline_{start.year}"
    mc = MediaCloud(os.environ.get("MEDIACLOUD_API_KEY", ""), pause=float(c.get("mediacloud_pause", 31)))
    rows = cached_pool(name, lambda: pull_pool(mc, c, start, end))
    stories = group_syndicated(rows)
    meta = {"codebook_version": c["version"], "query": " ".join(c["query"].split()), "window": [start.isoformat(), end.isoformat()],
            "seed": b["seed"], "model": c["coder"]["model"], "pool": pool_summary(rows, stories)}
    save_json(OUT / f"pool_{start.year}.json", {**meta, "pulled": now_utc_iso()})
    coder = AnthropicCoder(c["coder"], os.environ.get("ANTHROPIC_API_KEY", ""))
    limit = int(b["trial"]) if args.trial else int(b["max_screened"])
    res = screen(draw_order(stories, int(b["seed"])), OUT / f"{name}.json", c, coder,
                 target=int(b["target_in_scope"]), max_screened=limit, meta=meta)
    print(json.dumps({"result": res, "tokens": coder.usage}, indent=1))
    return cmd_summary(args)


def cmd_weekly(args) -> int:
    c = cfg()
    w = c["weekly"]
    if not w.get("enabled") and not args.force:
        print("weekly collection is off (config/observatory.yml, weekly.enabled)")
        return 0
    end = dt.date.fromisoformat(args.end) if args.end else today_utc() - dt.timedelta(days=1)
    start = end - dt.timedelta(days=6)
    mc = MediaCloud(os.environ.get("MEDIACLOUD_API_KEY", ""), pause=float(c.get("mediacloud_pause", 31)))
    rows = cached_pool(f"weekly_{end.isoformat()}", lambda: pull_pool(mc, c, start, end))
    stories = group_syndicated(rows)
    meta = {"codebook_version": c["version"], "query": " ".join(c["query"].split()), "window": [start.isoformat(), end.isoformat()],
            "seed": int(w["seed"]) + end.toordinal(), "model": c["coder"]["model"], "pool": pool_summary(rows, stories)}
    coder = AnthropicCoder(c["coder"], os.environ.get("ANTHROPIC_API_KEY", ""))
    res = screen(draw_order(stories, meta["seed"]), OUT / "weekly" / f"{end.isoformat()}.json", c, coder,
                 target=int(w["target_in_scope"]), max_screened=int(w["max_screened"]), meta=meta)
    print(json.dumps({"window": meta["window"], "result": res, "tokens": coder.usage}, indent=1))
    return 0


def _baseline_rows() -> list[dict]:
    files = sorted(OUT.glob("baseline_*.json"))
    if not files:
        raise SystemExit("no baseline file yet: run `python -m pipeline.observatory baseline --trial`")
    return load_json(files[-1], {}).get("stories", [])


def cmd_sheet(args) -> int:
    c = cfg()
    rows = _baseline_rows()
    r = c["reliability"]
    sample = rel.reliability_sample(rows, r) if args.kind == "reliability" else rel.inclusion_sample(rows, 50, int(r["seed"]) + 1)
    rel.write_sheet(Path(args.out), sample)
    print(f"{len(sample)} stories written to {args.out}. Fill hand_in_scope (yes/no)"
          + (" and hand_help_code (help_pointer, mention_only, boilerplate_only, none)." if args.kind == "reliability" else "."))
    return 0


def cmd_score(args) -> int:
    c = cfg()
    rows = _baseline_rows()
    hand = rel.read_sheet(Path(args.hand))
    res = rel.score_reliability(rows, hand, c["reliability"]) if args.kind == "reliability" else rel.score_inclusion(rows, hand)
    report = load_json(OUT / "reliability.json", {})
    report[args.kind] = {**res, "scored": now_utc_iso(), "codebook_version": c["version"], "model": c["coder"]["model"]}
    save_json(OUT / "reliability.json", report)
    print(json.dumps(res, indent=1))
    return 0 if res.get("passed") else 1


def cmd_summary(args) -> int:
    rows = _baseline_rows()
    s = summarize(rows)
    gate = load_json(OUT / "reliability.json", {}).get("reliability", {})
    s["reliability_passed"] = bool(gate.get("passed"))
    s["updated"] = now_utc_iso()
    save_json(OUT / "summary.json", s)
    print(json.dumps({k: s[k] for k in ("screened", "status", "headline", "reliability_passed")}, indent=1))
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m pipeline.observatory", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("count").set_defaults(fn=cmd_count)
    b = sub.add_parser("baseline")
    b.add_argument("--trial", action="store_true")
    b.set_defaults(fn=cmd_baseline)
    w = sub.add_parser("weekly")
    w.add_argument("--end", help="last day of the seven-day window, YYYY-MM-DD (default: yesterday, UTC)")
    w.add_argument("--force", action="store_true", help="run even if weekly.enabled is false")
    w.set_defaults(fn=cmd_weekly)
    sh = sub.add_parser("sheet")
    sh.add_argument("--kind", choices=["reliability", "inclusion"], required=True)
    sh.add_argument("--out", required=True)
    sh.set_defaults(fn=cmd_sheet)
    sc = sub.add_parser("score")
    sc.add_argument("--kind", choices=["reliability", "inclusion"], required=True)
    sc.add_argument("--hand", required=True)
    sc.set_defaults(fn=cmd_score)
    sub.add_parser("summary").set_defaults(fn=cmd_summary)
    args = p.parse_args(argv)
    return args.fn(args)
