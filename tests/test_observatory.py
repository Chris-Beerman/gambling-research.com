"""Media observatory: pool, page reading, coding, screening and reliability.
No network: Media Cloud, article pages and the AI coder are all faked."""
import datetime as dt
import json

import pytest

from pipeline.common import load_json, load_yaml
from pipeline.observatory import reliability as rel
from pipeline.observatory import run as obs
from pipeline.observatory.coder import Page, build_prompt, code_story, outside_snippets, parse_answer, read_page
from pipeline.observatory.mediacloud import MediaCloud
from pipeline.observatory.pool import draw_order, group_syndicated, headline_key, pool_summary

CFG = load_yaml("observatory.yml")


class Resp:
    def __init__(self, payload=None, status=200, text=""):
        self._p, self.status_code, self.text = payload, status, text

    def json(self):
        return self._p

    def raise_for_status(self):
        if self.status_code >= 400:
            raise AssertionError(self.status_code)


class FakeSession:
    def __init__(self, responses):
        self.responses, self.calls, self.headers = list(responses), [], {}

    def get(self, url, params=None, **kw):
        self.calls.append((url, dict(params or {})))
        return self.responses.pop(0)


def test_config_is_product_terms_only():
    q = CFG["query"].lower()
    assert "sports betting" in q and "kalshi" in q
    assert "addiction" not in q and "problem gambling" not in q
    # the phrase printed in helpline disclaimers on promo pages must not flag harm stories
    assert "gambling problem" not in [t.lower() for t in CFG["harm_terms"]]


def test_mediacloud_pages_until_no_token():
    s = FakeSession([
        Resp({"stories": [{"id": 1, "title": " A ", "url": "u1", "media_name": "x.com", "publish_date": "2026-03-02T00:00:00"}], "pagination_token": "t1"}),
        Resp({"stories": [{"id": 2, "title": "B", "url": "u2", "media_name": "y.com", "publish_date": None}], "pagination_token": None}),
    ])
    mc = MediaCloud("k", pause=0, session=s)
    got = list(mc.stories("q", dt.date(2026, 1, 1), dt.date(2026, 1, 7), 34412234))
    assert [g["id"] for g in got] == ["1", "2"]
    assert got[0] == {"id": "1", "title": "A", "url": "u1", "outlet": "x.com", "date": "2026-03-02"}
    assert s.calls[0][1]["cs"] == "34412234" and "pagination_token" not in s.calls[0][1]
    assert s.calls[1][1]["pagination_token"] == "t1"
    assert s.headers["Authorization"] == "Token k"


def test_mediacloud_needs_a_key_and_reports_a_refused_one():
    with pytest.raises(RuntimeError):
        MediaCloud("")
    mc = MediaCloud("bad", pause=0, session=FakeSession([Resp(status=403)]))
    with pytest.raises(RuntimeError, match="refused"):
        mc.count("q", dt.date(2026, 1, 1), dt.date(2026, 1, 2), 1)


def test_mediacloud_strips_a_pasted_key_and_fails_fast_on_a_bad_request():
    s = FakeSession([Resp({"count": 7})])
    assert MediaCloud("  k\n", pause=0, session=s).count("q", dt.date(2026, 1, 1), dt.date(2026, 1, 2), 1) == 7
    assert s.headers["Authorization"] == "Token k"
    with pytest.raises(RuntimeError):
        MediaCloud(" \n")
    s = FakeSession([Resp(status=400, text="bad query")])
    mc = MediaCloud("k", pause=0, session=s)
    with pytest.raises(RuntimeError, match="HTTP 400: bad query"):
        mc.count("q", dt.date(2026, 1, 1), dt.date(2026, 1, 2), 1)
    assert mc.requests_made == 1  # no retries on an error a retry cannot fix
    s = FakeSession([Resp(status=503), Resp({"count": 3})])
    assert MediaCloud("k", pause=0, session=s).count("q", dt.date(2026, 1, 1), dt.date(2026, 1, 2), 1) == 3


def test_mediacloud_count_shapes_and_peek():
    s = FakeSession([Resp({"count": {"relevant": 59170, "total": 3534000}}), Resp({"count": 12}),
                     Resp({"stories": [{"id": 1, "title": "t", "url": "u", "media_name": "m", "publish_date": "2026-12-01"}], "pagination_token": "x"})])
    mc = MediaCloud("k", pause=0, session=s)
    assert mc.count("q", dt.date(2026, 1, 1), dt.date(2026, 1, 2), 1) == 59170
    assert mc.count("q", dt.date(2026, 1, 1), dt.date(2026, 1, 2), 1) == 12
    p = mc.peek("q", dt.date(2026, 1, 1), dt.date(2026, 1, 2), 1)
    assert p == {"stories": 1, "fields": ["id", "media_name", "publish_date", "title", "url"], "has_token": True}
    assert s.calls[-1][1]["page_size"] == 5


def _row(i, title, outlet, date="2026-07-17", level="local", url=None):
    return {"id": str(i), "title": title, "url": url or f"https://{outlet}/{i}", "outlet": outlet, "date": date, "level": level}


def test_syndicated_copies_become_one_story():
    t = "Kalshi says it's not a sportsbook even as World Cup bets surge"
    rows = [_row(1, t, "wbhm.org"), _row(2, t + " | WXPR", "wxpr.org"), _row(3, t.upper(), "npr.org", date="2026-07-16", level="national"),
            _row(4, "State sportsbooks post record October handle", "al.com")]
    out = group_syndicated(rows)
    assert len(out) == 2
    npr = next(o for o in out if "Kalshi" in o["title"] or "KALSHI" in o["title"])
    assert npr["placements"] == 3 and npr["outlet"] == "npr.org" and npr["level"] == "national"


def test_same_link_in_both_collections_counts_once_and_generic_headlines_stay_apart():
    rows = [_row(1, "Sports betting bill clears the state senate", "inquirer.com", level="local", url="https://inquirer.com/a"),
            _row(1, "Sports betting bill clears the state senate", "inquirer.com", level="national", url="https://inquirer.com/a"),
            _row(2, "Sports betting", "a.com"), _row(3, "Sports betting", "b.com")]
    out = group_syndicated(rows)
    assert len(out) == 3
    assert next(o for o in out if o["url"] == "https://inquirer.com/a")["placements"] == 1
    assert headline_key("Betting | ESPN") != headline_key("Betting")  # too short to strip a suffix from


def test_draw_order_is_reproducible_and_seeded():
    stories = group_syndicated([_row(i, f"Sports betting story number {i} about a bill", f"o{i}.com") for i in range(40)])
    a = [s["sid"] for s in draw_order(stories, 7)]
    assert a == [s["sid"] for s in draw_order(list(reversed(stories)), 7)]
    assert a != [s["sid"] for s in draw_order(stories, 8)]
    assert pool_summary([], stories)["distinct_stories"] == 40


ARTICLE = "<html><body><nav>Home Sports</nav><article><h1>Helpline calls double</h1>" + "".join(
    f"<p>Sports betting has grown quickly in the state and counselors say the calls keep coming, paragraph {i} of the report with more detail about what regulators found.</p>" for i in range(12)
) + "{inside}</article><footer>{footer}</footer></body></html>"


def test_read_page_finds_help_text_outside_the_story_only():
    html = ARTICLE.replace("{inside}", "").replace("{footer}", "Gambling problem? Call 1-800-GAMBLER. 21+ only.")
    page = read_page("https://x.com/a", CFG["coder"], FakeSession([Resp(text=html)]))
    assert page.status == "ok" and "1-800-GAMBLER" not in page.text
    assert len(page.outside) == 1 and "1-800-GAMBLER" in page.outside[0]
    inside = ARTICLE.replace("{inside}", "<p>If you need help, call 1-800-GAMBLER, the national helpline.</p>").replace("{footer}", "")
    page = read_page("https://x.com/b", CFG["coder"], FakeSession([Resp(text=inside)]))
    assert "1-800-GAMBLER" in page.text and page.outside == []


def test_read_page_unreadable_cases():
    assert read_page("u", CFG["coder"], FakeSession([Resp(status=404)])).detail == "http 404"
    short = "<html><body><article><p>Sports betting is up.</p><p>Subscribe to continue reading.</p></article></body></html>"
    assert read_page("u", CFG["coder"], FakeSession([Resp(text=short)])).detail == "paywall"
    assert outside_snippets("call 1-800-GAMBLER now", "story says call 1-800-GAMBLER now") == []


def test_parse_answer_accepts_only_codebook_values():
    ok = parse_answer('Sure: {"in_scope": true, "scope_reason": null, "truncated": false, "help_code": "help_pointer", "story_type": "harm_focused", "product": "sports_betting", "summary": "Calls rose."}')
    assert ok == {"in_scope": True, "help_code": "help_pointer", "story_type": "harm_focused", "product": "sports_betting", "summary": "Calls rose."}
    assert parse_answer('{"in_scope": false, "scope_reason": "odds_picks"}') == {"in_scope": False, "scope_reason": "odds_picks"}
    assert parse_answer('{"in_scope": true, "truncated": true}')["truncated"] is True
    for bad in ['{"in_scope": true, "help_code": "maybe", "story_type": "industry", "product": "both", "summary": "x"}',
                '{"in_scope": false, "scope_reason": "boring"}', '{"in_scope": "yes"}', "no json here"]:
        with pytest.raises(ValueError):
            parse_answer(bad)


class FakeCoder:
    def __init__(self, answers):
        self.answers, self.prompts = list(answers), []
        self.usage = {}

    def ask(self, prompt):
        self.prompts.append(prompt)
        return self.answers.pop(0)


STORY = {"sid": "s1", "title": "Helpline calls double", "url": "https://x.com/a", "outlet": "x.com", "date": "2026-05-02", "level": "local", "placements": 2}
IN = json.dumps({"in_scope": True, "truncated": False, "help_code": "mention_only", "story_type": "harm_focused", "product": "sports_betting", "summary": "Calls to a helpline doubled."})


def test_code_story_stores_codes_but_never_the_text():
    page = Page("ok", "Reporters found problem gambling rising. " * 30, ["footer: call 1-800-GAMBLER"])
    coder = FakeCoder(["not json", IN])  # one bad answer, then a good one
    row = code_story(STORY, CFG["coder"], coder, CFG["harm_terms"], reader=lambda *a: page)
    assert row["status"] == "in_scope" and row["help_code"] == "mention_only" and row["harm_flag"] is True
    assert set(row) == {"sid", "title", "url", "outlet", "date", "level", "placements", "status", "help_code", "story_type", "product", "harm_flag", "summary"}
    assert "Reporters found" not in json.dumps(row)
    assert "<codebook>" in coder.prompts[0] and "footer: call 1-800-GAMBLER" in coder.prompts[0]
    assert "boilerplate_only" in build_prompt(STORY, page, 100)


def test_code_story_other_outcomes():
    page = Page("ok", "text " * 200)
    out = code_story(STORY, CFG["coder"], FakeCoder(['{"in_scope": false, "scope_reason": "promo_review"}']), [], reader=lambda *a: page)
    assert out["status"] == "out_of_scope" and out["scope_reason"] == "promo_review" and "help_code" not in out
    assert code_story(STORY, CFG["coder"], FakeCoder([]), [], reader=lambda *a: Page("unreadable", detail="http 403"))["status"] == "unreadable"
    assert code_story(STORY, CFG["coder"], FakeCoder(['{"in_scope": true, "truncated": true}']), [], reader=lambda *a: page)["status"] == "unreadable"
    assert code_story(STORY, CFG["coder"], FakeCoder(["x", "y"]), [], reader=lambda *a: page)["status"] == "error"


def _stories(n):
    return [{"sid": f"s{i:03d}", "title": f"t{i}", "url": f"https://o.com/{i}", "outlet": "o.com", "date": "2026-02-01", "level": "local", "placements": 1} for i in range(n)]


def test_screen_stops_at_target_and_resumes(tmp_path):
    out = tmp_path / "b.json"
    page = Page("ok", "text " * 200)
    OUTJ = '{"in_scope": false, "scope_reason": "odds_picks"}'
    coder = FakeCoder([IN, OUTJ, IN, OUTJ, IN, IN, IN, IN])
    order = _stories(20)
    res = obs.screen(order, out, CFG, coder, target=3, max_screened=100, meta={"seed": 1}, reader=lambda *a: page)
    assert res["in_scope"] == 3 and res["screened"] == 5 and len(coder.prompts) == 5
    doc = load_json(out, {})
    assert doc["status"] == "unvalidated" and doc["seed"] == 1 and len(doc["stories"]) == 5
    # a second run with a higher target carries on from story 6 and recodes nothing
    res = obs.screen(order, out, CFG, coder, target=5, max_screened=100, meta={"seed": 1}, reader=lambda *a: page)
    assert res["in_scope"] == 5 and len(coder.prompts) == 7
    # max_screened is a hard stop
    res = obs.screen(order, out, CFG, FakeCoder([OUTJ] * 20), target=50, max_screened=9, meta={}, reader=lambda *a: page)
    assert res["screened"] == 9


def _coded(n_pos, n_oth):
    rows = []
    for i in range(n_pos + n_oth):
        rows.append({"sid": f"s{i:03d}", "title": f"t{i}", "url": "u", "outlet": "o", "date": "2026-03-01", "level": "national" if i % 2 else "local",
                     "placements": 1, "status": "in_scope", "help_code": "help_pointer" if i < n_pos else "none",
                     "story_type": "industry", "product": "sports_betting", "harm_flag": False, "summary": "s"})
    return rows


def test_reliability_sheet_is_blind_and_capped(tmp_path):
    rows = _coded(80, 320) + [{"sid": "x", "status": "out_of_scope", "scope_reason": "odds_picks", "title": "t", "url": "u", "outlet": "o", "date": "", "level": "local", "placements": 1}]
    sample = rel.reliability_sample(rows, CFG["reliability"])
    assert len(sample) == 120 and sum(1 for r in sample if r["help_code"] == "help_pointer") == 60
    path = tmp_path / "sheet.csv"
    rel.write_sheet(path, sample)
    text = path.read_text()
    assert "help_pointer" not in text and "none" not in text.split("\n", 1)[1]
    assert rel.read_sheet(path)[0]["hand_help_code"] == ""
    assert len(rel.inclusion_sample(rows, 50, 1)) == 50


def test_reliability_scores_weight_strata_back_to_the_full_sample():
    rows = _coded(40, 360)  # AI: 10% help pointers
    hand = [{"sid": f"s{i:03d}", "hand_in_scope": "yes", "hand_help_code": "help_pointer" if i < 36 else "none"} for i in range(40)]
    hand += [{"sid": f"s{i:03d}", "hand_in_scope": "yes", "hand_help_code": "help_pointer" if i < 43 else "none"} for i in range(40, 100)]
    res = rel.score_reliability(rows, hand, CFG["reliability"])
    # positives: 36/40 right. others: 3/60 missed, which stands for 18 of 360.
    assert res["precision"] == 0.9
    assert res["recall"] == round(36 / (36 + 18), 3)
    a, b, c, d = 36 / 400, 4 / 400, 18 / 400, 342 / 400
    po, pe = a + d, (a + b) * (a + c) + (c + d) * (b + d)
    assert res["kappa"] == round((po - pe) / (1 - pe), 3)
    assert res["hand_estimated_share"] == round(54 / 400, 4) and res["ai_share"] == 0.1
    assert res["passed"] is True  # kappa 0.735, precision 0.9
    worse = [dict(h, hand_help_code="none") if i < 12 else h for i, h in enumerate(hand)]
    assert rel.score_reliability(rows, worse, CFG["reliability"])["passed"] is False
    assert rel.score_reliability(rows, hand[:40], CFG["reliability"])["passed"] is False  # one stratum only


def test_inclusion_score():
    rows = _coded(5, 45) + [{"sid": f"o{i}", "status": "out_of_scope"} for i in range(10)]
    hand = [{"sid": f"s{i:03d}", "hand_in_scope": "yes"} for i in range(40)] + [{"sid": f"o{i}", "hand_in_scope": "no" if i < 6 else "yes"} for i in range(10)]
    assert rel.score_inclusion(rows, hand) == {"checked": 50, "agree": 46, "passed": True}


def test_summary_headline_and_small_group_rule():
    rows = _coded(40, 360) + [{"sid": "u1", "status": "unreadable", "level": "national", "placements": 1, "date": ""},
                              {"sid": "o1", "status": "out_of_scope", "scope_reason": "odds_picks", "level": "local", "placements": 1, "date": ""}]
    for r in rows[:30]:
        r["story_type"] = "personal_story"
    s = obs.summarize(rows)
    assert s["headline"]["n"] == 400 and s["headline"]["share"] == 0.1
    lo, hi = s["headline"]["ci95"]
    assert 0.07 < lo < 0.1 < hi < 0.14
    assert s["breakdowns"]["story_type"]["personal_story"] == {"n": 30, "note": "fewer than 50 stories"}
    assert s["breakdowns"]["story_type"]["industry"]["n"] == 370
    assert s["excluded_by_reason"] == {"odds_picks": 1}
    assert s["unreadable_by_level"]["national"]["unreadable"] == 1
    assert obs.wilson(0, 0) is None
