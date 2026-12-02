"""Checks on the hand-kept "Statistics, sourced" entries and the page built from them.

Run: python -m pytest -q
"""
import datetime as dt

from jinja2 import Environment, FileSystemLoader, select_autoescape

from pipeline import sourced_stats
from pipeline.build import fmt_date, read_markdown
from pipeline.common import CONTENT_DIR, TEMPLATE_DIR

TODAY = dt.date(2027, 1, 15)

STATUSES = {
    "holds": {"label": "Holds as quoted", "means": "The source says it."},
    "untraced": {"label": "No primary source found", "means": "The trail stops."},
}
SECTIONS = {"people": "How many people", "money": "Money"}


def entry(**kw) -> dict:
    base = {
        "id": "a-figure", "section": "people", "figure": "1 in 10", "claim": "One in ten.", "said_by": "A council.",
        "status": "holds", "verdict": "The survey says so.", "trace": "A *survey* of 100 people.", "read_as": "One survey.",
        "basis": "the paper's abstract", "checked": dt.date(2026, 12, 2),
        "sources": [{"cite": "Smith A (2020). A survey.", "url": "https://example.org/a"}],
    }
    base.update(kw)
    return base


def data(*entries) -> dict:
    return {"statuses": STATUSES, "sections": SECTIONS, "entries": list(entries)}


# ---------------------------------------------------------------- the published file
def test_the_published_entries_have_no_problems():
    problems = sourced_stats.check(sourced_stats.load(), dt.date.today())
    assert problems == []


def test_every_published_entry_reaches_the_page():
    raw = sourced_stats.load()
    view = sourced_stats.prepare(raw, dt.date.today())
    wanted = [e["id"] for e in raw["entries"] if not e.get("draft")]
    assert [e["id"] for e in view["entries"]] == wanted
    assert sum(len(items) for _, _, items in view["groups"]) == len(wanted)
    assert sum(n for _, _, _, n in view["statuses"]) == len(wanted)


def test_no_entry_is_dated_after_the_page():
    """The page's own 'updated' date is the latest day anything on it was checked."""
    meta, _ = read_markdown(CONTENT_DIR / "pages" / "statistics.md")
    newest = max(sourced_stats.as_date(e["checked"]) for e in sourced_stats.load()["entries"])
    assert newest <= sourced_stats.as_date(meta["updated"])


# ---------------------------------------------------------------- what counts as a problem
def test_a_complete_entry_passes():
    assert sourced_stats.check(data(entry()), TODAY) == []


def test_missing_fields_are_named():
    problems = sourced_stats.check(data(entry(verdict="", basis=None)), TODAY)
    assert any("`verdict`" in p for p in problems) and any("`basis`" in p for p in problems)


def test_unknown_status_and_section_are_refused():
    problems = sourced_stats.check(data(entry(status="probably-fine", section="misc")), TODAY)
    assert any("status" in p for p in problems) and any("section" in p for p in problems)


def test_an_entry_needs_a_source_a_reader_can_open():
    problems = sourced_stats.check(data(entry(sources=[{"cite": "A pamphlet nobody has put online."}])), TODAY)
    assert any("no source has a link" in p for p in problems)
    assert sourced_stats.check(data(entry(sources=[{"cite": "A pamphlet."}, {"cite": "A paper.", "url": "http://example.org/p.pdf"}])), TODAY) == []


def test_a_link_must_be_a_web_address():
    problems = sourced_stats.check(data(entry(sources=[{"cite": "A paper.", "url": "doi:10.1/x"}])), TODAY)
    assert any("not a web address" in p for p in problems)


def test_duplicate_ids_bad_ids_and_long_figures_are_caught():
    problems = sourced_stats.check(data(entry(), entry()), TODAY)
    assert any("used twice" in p for p in problems)
    assert sourced_stats.check(data(entry(id="Not An Anchor")), TODAY)
    assert sourced_stats.check(data(entry(figure="a figure far too long for the margin")), TODAY)


def test_checked_must_be_a_real_date_that_has_happened():
    assert any("not a date" in p for p in sourced_stats.check(data(entry(checked="last spring")), TODAY))
    assert any("future" in p for p in sourced_stats.check(data(entry(checked=dt.date(2027, 6, 1))), TODAY))
    assert sourced_stats.check(data(entry(checked="2026-12-02")), TODAY) == []


# ---------------------------------------------------------------- what the page is given
def test_drafts_and_broken_entries_stay_off_the_page():
    view = sourced_stats.prepare(data(entry(), entry(id="a-draft", draft=True), entry(id="broken", status="nope")), TODAY)
    assert [e["id"] for e in view["entries"]] == ["a-figure"]
    assert view["count"] == 1


def test_emphasis_is_rendered_and_the_search_text_is_plain():
    view = sourced_stats.prepare(data(entry()), TODAY)
    e = view["entries"][0]
    assert e["trace_html"] == "A <em>survey</em> of 100 people."
    assert "*" not in e["text"] and "smith a (2020)" in e["text"]
    assert e["status_label"] == "Holds as quoted"


def test_an_old_check_is_flagged():
    fresh = sourced_stats.prepare(data(entry()), TODAY)["entries"][0]
    old = sourced_stats.prepare(data(entry(checked=dt.date(2025, 1, 1))), TODAY)["entries"][0]
    assert fresh["stale"] is False and old["stale"] is True


def test_groups_follow_the_section_order_and_skip_empty_sections():
    view = sourced_stats.prepare(data(entry(id="m", section="money"), entry(id="p", section="people")), TODAY)
    assert [slug for slug, _, _ in view["groups"]] == ["people", "money"]
    view = sourced_stats.prepare(data(entry()), TODAY)
    assert [slug for slug, _, _ in view["groups"]] == ["people"]


# ---------------------------------------------------------------- the template
def render(view: dict, **extra) -> str:
    env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)), autoescape=select_autoescape(["html", "xml"]), trim_blocks=True, lstrip_blocks=True)
    env.filters["fmt_date"] = fmt_date
    # base.html imports the shared macros, which name the index's own filters. This page
    # uses none of them, so stand-ins are enough for the template to compile.
    for name in ("authors_line", "topic_label", "design_label", "news_label", "region_label", "slugify", "status_label",
                 "stage_label", "level_label", "language_name", "setting_names", "rfc822"):
        env.filters.setdefault(name, lambda value, *args: value)
    site = {"title": "Gambling Research Index", "descriptor": "d", "url": "https://gambling-research.com", "github_repo": "x/y",
            "editor": {"name": "Chris Beerman", "credentials": "LCSW"}}
    page = {"title": "Statistics, sourced", "deck": "A deck.", "description": "A description."}
    return env.get_template("statistics.html").render(site=site, nav=[], path="/statistics/", page=page, body="<p>Before.</p><!-- entries --><p>After.</p>", stats=view, **extra)


def test_the_page_gives_every_entry_an_address_a_verdict_and_its_sources():
    html = render(sourced_stats.prepare(data(entry(), entry(id="another", section="money", status="untraced")), TODAY))
    assert 'id="a-figure"' in html and 'id="another"' in html
    assert 'data-status="untraced"' in html and "No primary source found" in html
    assert '<a href="https://example.org/a" rel="noopener">Smith A (2020). A survey.</a>' in html
    assert "Checked" in html and "the paper&#39;s abstract" in html
    assert html.index("Before.") < html.index('id="a-figure"') < html.index("After.")


def test_text_from_the_file_is_escaped_on_the_page():
    html = render(sourced_stats.prepare(data(entry(claim="Losses <b>doubled</b> & more", said_by='A "council" <script>')), TODAY))
    assert "<b>doubled</b>" not in html and "&lt;b&gt;doubled&lt;/b&gt; &amp; more" in html
    assert '"council" <script>' not in html and "&lt;script&gt;" in html


def test_the_citation_names_the_editor_the_page_and_the_day_it_was_last_checked():
    site = {"title": "Gambling Research Index", "url": "https://gambling-research.com", "editor": {"name": "Chris Beerman"}}
    cite = sourced_stats.citation(site, "Statistics, sourced", "/statistics/", checked_long="December 2, 2026", year=2026)
    assert cite == ("Beerman, C. (2026). Statistics, sourced. Gambling Research Index. "
                    "Entries last checked December 2, 2026. https://gambling-research.com/statistics/")


def test_the_page_carries_a_cite_block_without_data_links():
    html = render(sourced_stats.prepare(data(entry()), TODAY), citation="Beerman, C. (2026). Statistics, sourced.", cite_note="Cite the source for the figure.")
    block = html[html.index('<aside class="cite"'):html.index("</aside>", html.index('<aside class="cite"'))]
    assert 'id="cite-text">Beerman, C. (2026). Statistics, sourced.</p>' in block
    assert "Cite the source for the figure." in block and "Copy citation" in block
    assert "CSV" not in block and "JSON" not in block
    assert html.index("After.") < html.index('<aside class="cite"') and "/static/cite.js" in html


def test_no_citation_no_cite_block():
    assert '<aside class="cite"' not in render(sourced_stats.prepare(data(entry()), TODAY))


def test_an_empty_file_still_renders_a_page():
    html = render(sourced_stats.prepare({"statuses": STATUSES, "sections": SECTIONS, "entries": []}, TODAY))
    assert "No figures have been traced yet." in html and "filters.js" not in html
