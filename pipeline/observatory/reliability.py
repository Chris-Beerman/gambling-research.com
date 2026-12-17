"""Human checks on the AI coder: blind hand-coding sheets, and the scores.

Reliability sheet: every story the AI coded as a help pointer (a random draw if
there are more than the cap) plus a random draw from the other in-scope
stories. Because help pointers are over-sampled, the scores weight each stratum
back to its share of the full sample.

Inclusion sheet: a random draw of screened stories, in scope and out, for the
check on the main-subject rule.
"""
from __future__ import annotations

import csv
import math
import random
from pathlib import Path

SHEET_COLUMNS = ["sid", "title", "outlet", "date", "url", "hand_in_scope", "hand_help_code", "notes"]
POSITIVE = "help_pointer"
_YES = {"y", "yes", "in", "true", "1"}
_NO = {"n", "no", "out", "false", "0"}


def reliability_sample(rows: list[dict], cfg: dict) -> list[dict]:
    rng = random.Random(int(cfg.get("seed", 1)))
    coded = sorted((r for r in rows if r.get("status") == "in_scope"), key=lambda r: r["sid"])
    pos = [r for r in coded if r["help_code"] == POSITIVE]
    oth = [r for r in coded if r["help_code"] != POSITIVE]
    pick = rng.sample(pos, min(len(pos), int(cfg.get("positives", 60)))) + rng.sample(oth, min(len(oth), int(cfg.get("others", 60))))
    rng.shuffle(pick)  # the order must not reveal the AI's code
    return pick


def inclusion_sample(rows: list[dict], n: int, seed: int) -> list[dict]:
    readable = sorted((r for r in rows if r.get("status") in ("in_scope", "out_of_scope")), key=lambda r: r["sid"])
    return random.Random(seed).sample(readable, min(n, len(readable)))


def write_sheet(path: Path, sample: list[dict]) -> None:
    """The sheet carries no AI codes: the hand coder works blind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=SHEET_COLUMNS)
        w.writeheader()
        for r in sample:
            w.writerow({"sid": r["sid"], "title": r["title"], "outlet": r["outlet"], "date": r["date"], "url": r["url"],
                        "hand_in_scope": "", "hand_help_code": "", "notes": ""})


def read_sheet(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]


def _kappa(a: float, b: float, c: float, d: float) -> float | None:
    """Cohen's kappa from a 2x2 table of proportions: a = both yes, b = AI yes /
    hand no, c = AI no / hand yes, d = both no."""
    po = a + d
    pe = (a + b) * (a + c) + (c + d) * (b + d)
    return None if math.isclose(pe, 1.0) else (po - pe) / (1 - pe)


def score_reliability(rows: list[dict], hand: list[dict], cfg: dict) -> dict:
    ai = {r["sid"]: r for r in rows if r.get("status") == "in_scope"}
    n_pos_all = sum(1 for r in ai.values() if r["help_code"] == POSITIVE)
    n_oth_all = len(ai) - n_pos_all
    cells = {"pos": [0, 0], "oth": [0, 0]}  # stratum -> [hand yes, hand no]
    exact = total = scope_disagree = skipped = 0
    for h in hand:
        r = ai.get(h.get("sid", ""))
        code = h.get("hand_help_code", "").lower().replace(" ", "_")
        if r is None or not code:
            skipped += 1
            continue
        if h.get("hand_in_scope", "").lower() in _NO:
            scope_disagree += 1
            continue
        total += 1
        exact += code == r["help_code"]
        cells["pos" if r["help_code"] == POSITIVE else "oth"][0 if code == POSITIVE else 1] += 1
    n_pos, n_oth = sum(cells["pos"]), sum(cells["oth"])
    out = {"hand_coded": total, "skipped_blank": skipped, "hand_out_of_scope": scope_disagree,
           "sample": {"ai_help_pointer": n_pos, "ai_other": n_oth},
           "full_sample": {"ai_help_pointer": n_pos_all, "ai_other": n_oth_all},
           "exact_agreement_4_codes": round(exact / total, 3) if total else None}
    if not n_pos or not n_oth or not len(ai):
        out.update(precision=None, recall=None, kappa=None, passed=False, note="need hand codes in both strata")
        return out
    w_pos, w_oth = n_pos_all / len(ai), n_oth_all / len(ai)
    a = w_pos * cells["pos"][0] / n_pos
    b = w_pos * cells["pos"][1] / n_pos
    c = w_oth * cells["oth"][0] / n_oth
    d = w_oth * cells["oth"][1] / n_oth
    precision = cells["pos"][0] / n_pos
    recall = a / (a + c) if (a + c) else None
    kappa = _kappa(a, b, c, d)
    out.update(
        precision=round(precision, 3), recall=round(recall, 3) if recall is not None else None,
        kappa=round(kappa, 3) if kappa is not None else None,
        hand_estimated_share=round(a + c, 4), ai_share=round(w_pos, 4),
        passed=bool(kappa is not None and kappa >= float(cfg.get("kappa_min", 0.7)) and precision >= float(cfg.get("precision_min", 0.8))),
    )
    return out


def score_inclusion(rows: list[dict], hand: list[dict]) -> dict:
    ai = {r["sid"]: r.get("status") == "in_scope" for r in rows if r.get("status") in ("in_scope", "out_of_scope")}
    agree = total = 0
    for h in hand:
        v = h.get("hand_in_scope", "").lower()
        if h.get("sid") not in ai or v not in _YES | _NO:
            continue
        total += 1
        agree += (v in _YES) == ai[h["sid"]]
    return {"checked": total, "agree": agree, "passed": bool(total and agree / total >= 0.9)}
