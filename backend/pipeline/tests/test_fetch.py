"""Tests for fetch.py, the page check in process.py, publish --only-clean and common.load_env.
Run:  python -m unittest discover backend/pipeline/tests      (no network: requests are faked)"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import common  # noqa: E402
import fetch  # noqa: E402
import process  # noqa: E402
import publish  # noqa: E402

TODAY = date(2026, 11, 15)
VENUES = HERE.parent.parent / "data" / "venues.json"

PAGE = """<!doctype html><html><head><title>t</title>
<script type="application/ld+json">{"@context":"https://schema.org","@graph":[
  {"@type":"Organization","name":"x"},
  {"@type":"MusicEvent","name":"ג'אם","startDate":"2026-11-20T21:00"}]}</script>
<style>.a{color:red}</style></head>
<body><nav><a href="/">בית</a></nav>
<div class="ev"><h3><a href="/event/jam">ערב ג'אם פתוח</a></h3>
<p>יום שישי <time>20.11.26</time> בשעה 21:00</p><p>בית הנסן</p></div>
<a href="mailto:a@b.c">mail</a><a href="#top">top</a>
<script>var x = "20.11.26 not text";</script></body></html>"""


class FakeResponse(io.BytesIO):
    def __init__(self, body, charset="utf-8"):
        super().__init__(body.encode(charset))
        self.headers = self
        self._charset = charset

    def get_content_charset(self):
        return self._charset

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class FakeWeb:
    """Maps URL → body (str) or an int HTTP status to raise. Records requests."""
    def __init__(self, pages):
        self.pages = pages
        self.requests = []

    def __call__(self, req, timeout=None):
        url = req.full_url
        self.requests.append((url, req.get_header("User-agent")))
        body = self.pages.get(url, 404)
        if isinstance(body, int):
            raise urllib.error.HTTPError(url, body, "err", {}, None)
        return FakeResponse(body)


def fetcher_for(pages):
    web = FakeWeb(pages)
    return fetch.Fetcher(opener=web, sleep=lambda s: None, delay=0), web


class HtmlToTextTest(unittest.TestCase):
    def test_text_links_and_jsonld(self):
        text, links, events = fetch.html_to_text(PAGE, "https://hansen.co.il/events/")
        self.assertIn("ערב ג'אם פתוח [link: https://hansen.co.il/event/jam]", text)
        self.assertIn("20.11.26", text)
        self.assertNotIn("not text", text)            # scripts dropped
        self.assertNotIn("color:red", text)           # styles dropped
        self.assertNotIn("[link: mailto", text)       # mailto/anchor links not kept
        self.assertIn("mail top", text)               # adjacent links stay separate words
        self.assertIn("https://hansen.co.il/", links)
        self.assertEqual([e["name"] for e in events], ["ג'אם"])   # MusicEvent inside @graph

    def test_source_urls_and_follow(self):
        src = {"url": "https://x/list", "url_pattern": "https://x/day?date={YYYY-MM-DD}", "days_ahead": 3}
        self.assertEqual(fetch.source_urls(src, TODAY), [
            "https://x/day?date=2026-11-15", "https://x/day?date=2026-11-16", "https://x/day?date=2026-11-17"])
        self.assertEqual(fetch.source_urls({"url": "https://x/list"}, TODAY), ["https://x/list"])
        src = {"follow": {"pattern": r"^https://x/shows/\d+/[^/]+$", "max": 2}}
        links = ["https://x/shows/1/a", "https://x/about", "https://x/shows/1/a", "https://x/shows/2/b",
                 "https://x/shows/3/c"]
        self.assertEqual(fetch.follow_links(src, links), ["https://x/shows/1/a", "https://x/shows/2/b"])


class TrimTest(unittest.TestCase):
    DAY = "תפריט\nשני | 14.12.26\n18:00\nכרטיסים\nסרט [link: https://x/event/2]\nלתכנית החודשית\nראשון |13.12.26\n21:00\nסרט היום"

    def test_from_to_keeps_only_the_block(self):
        rules = [{"from": r"^\S+ \| \d{1,2}\.\d{1,2}\.\d{2}$", "to": "^לתכנית החודשית"}]
        text, problems = fetch.trim_text(self.DAY, rules, "https://x/day")
        self.assertEqual(text, "שני | 14.12.26\n18:00\nכרטיסים\nסרט [link: https://x/event/2]")
        self.assertEqual(problems, [])

    def test_missing_marker_keeps_page_and_reports(self):
        text, problems = fetch.trim_text(self.DAY, [{"from": "^לא קיים$"}], "https://x/day")
        self.assertEqual(text, self.DAY)                 # never lose events to a layout change
        self.assertEqual(len(problems), 1)

    def test_if_missing_drop_empties_page(self):
        text, problems = fetch.trim_text(self.DAY, [{"from": "^לא קיים$", "if_missing": "drop"}], "https://x/day")
        self.assertEqual(text, "(no event details on this page)")
        self.assertEqual(problems, [])

    def test_url_filter_and_drop_blocks(self):
        page = "כותרת\nעכשיו:\nתערוכה\nארכיון:\nישן 1\nארכיון:\nישן 2\nבקרוב:\nאירוע"
        rules = [{"url": "/events", "split": "^[^\\[\\]]{2,40}:$", "drop": "^ארכיון:$"}]
        self.assertEqual(fetch.trim_text(page, rules, "https://x/events")[0],
                         "כותרת\nעכשיו:\nתערוכה\nבקרוב:\nאירוע")
        self.assertEqual(fetch.trim_text(page, rules, "https://x/other")[0], page)

    def test_follow_uses_only_links_in_kept_part(self):
        page = ('<a href="/shows/1/a">a</a><p>START</p><a href="/shows/2/b">b</a><p>END</p>'
                '<a href="/shows/3/c">c</a>')
        src = {"id": "s", "name": "s", "url": "https://x/list",
               "follow": {"pattern": r"/shows/\d+/", "max": 5}, "trim": [{"from": "^START$", "to": "^END$"}]}
        f, web = fetcher_for({"https://x/robots.txt": "", "https://x/list": page,
                              "https://x/shows/2/b": "<p>START</p><p>show</p>"})
        body, urls, errors = fetch.snapshot_source(src, f, TODAY)
        self.assertEqual(urls, ["https://x/list", "https://x/shows/2/b"])
        self.assertEqual(errors, [])


class SourceFixesTest(unittest.TestCase):
    def test_unclosed_svg_does_not_hide_the_page(self):
        html = ('<html><head><title>t</title></head><body><a href="/en/"><svg><g><path d="M0"/></g></a>'
                '</div><div><span>17.12</span> מופע 21:30</div></body></html>')
        text, _, _ = fetch.html_to_text(html, "https://x/")
        self.assertIn("17.12", text)
        self.assertIn("מופע 21:30", text)

    def test_unclosed_head_does_not_hide_the_body(self):
        text, _, _ = fetch.html_to_text("<html><head><title>t</title><body><p>תוכן</p>", "https://x/")
        self.assertEqual(text, "תוכן")

    def test_json_page_is_followed_not_copied(self):
        data = json.dumps({"dates": {"22/12/2026": [7]}, "events": {
            "7": {"title": "הלילה הארוך", "image": "https://x/a.jpg", "url": "https://x/event/night/"}}})
        src = {"id": "s", "name": "s", "url": "https://x/data.json",
               "follow": {"pattern": r"^https://x/event/[^/]+/$"},
               "trim": [{"url": "/event/", "from": "^פרטים$", "back": 1, "drop_lines": "^להזמנה$"}]}
        f, _ = fetcher_for({"https://x/robots.txt": "", "https://x/data.json": data,
                            "https://x/event/night/": "<p>תפריט</p><h1>הלילה הארוך</h1><p>פרטים</p>"
                                                      "<p>22/12 | 21:30-19:00</p><p>להזמנה</p>"})
        body, urls, errors = fetch.snapshot_source(src, f, TODAY)
        self.assertEqual(urls, ["https://x/data.json", "https://x/event/night/"])
        self.assertNotIn("a.jpg", body)
        self.assertIn("הלילה הארוך\nפרטים\n22/12 | 21:30-19:00", body)
        self.assertNotIn("להזמנה", body)
        self.assertNotIn("תפריט", body)


class FetcherTest(unittest.TestCase):
    def test_robots_disallow_is_respected(self):
        f, web = fetcher_for({"https://x/robots.txt": "User-agent: *\nDisallow: /private/\n",
                              "https://x/ok": "<p>ok</p>"})
        self.assertEqual(f.get("https://x/ok"), "<p>ok</p>")
        with self.assertRaises(PermissionError):
            f.get("https://x/private/page")
        self.assertNotIn("https://x/private/page", [u for u, _ in web.requests])
        self.assertTrue(all(ua == fetch.USER_AGENT for _, ua in web.requests))

    def test_missing_robots_allows_and_404_is_not_retried(self):
        f, web = fetcher_for({"https://x/ok": "<p>ok</p>"})    # robots.txt → 404
        self.assertEqual(f.get("https://x/ok"), "<p>ok</p>")
        with self.assertRaises(urllib.error.HTTPError):
            f.get("https://x/gone")
        self.assertEqual([u for u, _ in web.requests].count("https://x/gone"), 1)

    def test_run_writes_snapshots_and_detects_change(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            pages = {"https://x/robots.txt": "", "https://x/list": PAGE.replace("/event/jam", "https://x/shows/1/jam"),
                     "https://x/shows/1/jam": "<p>הצגה 21.11 שעה: 20:00</p>"}
            src = [{"id": "s", "name": "מקור", "url": "https://x/list",
                    "follow": {"pattern": r"/shows/\d+/", "max": 5}},
                   {"id": "dead", "name": "נפל", "url": "https://x/missing"}]
            f, _ = fetcher_for(pages)
            m = fetch.run(src, TODAY, f, pages_dir=tmp)
            s, dead = m["sources"]
            self.assertTrue(s["ok"] and s["changed"])
            self.assertEqual(s["urls"], ["https://x/list", "https://x/shows/1/jam"])
            body = Path(s["file"]).read_text(encoding="utf-8")
            self.assertIn("=== PAGE https://x/shows/1/jam ===", body)
            self.assertIn("=== JSON-LD EVENTS https://x/list ===", body)
            self.assertFalse(dead["ok"])
            self.assertTrue(dead["errors"])
            f, _ = fetcher_for(pages)
            m = fetch.run(src, TODAY, f, pages_dir=tmp)                  # same content again
            self.assertFalse(m["sources"][0]["changed"])
            state = json.loads((tmp / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["s"]["last_changed"], "2026-11-15")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class PageCheckTest(unittest.TestCase):
    RAW = {"title": "ערב ג'אם פתוח", "date": "2026-11-20", "start_time": "21:00",
           "venue_text": "בית הנסן", "source_name": "בית הנסן",
           "source_text": "ערב ג'אם פתוח יום שישי 20.11.26 בשעה 21:00 בית הנסן"}

    def setUp(self):
        text, _, _ = fetch.html_to_text(PAGE, "https://hansen.co.il/events/")
        self.pages = [common.normalize(common.strip_links(text))]
        self.venues = common.VenueIndex.load(VENUES)

    def test_quote_from_page_passes(self):
        _, rep = process.process([self.RAW], self.venues, [], TODAY, self.pages)
        self.assertEqual(rep["rejected"], 0)

    def test_invented_text_is_rejected(self):
        raw = dict(self.RAW, source_text="ערב ג'אם פתוח יום שישי 20.11.26 בשעה 21:00 בית הנסן כניסה חופשית")
        _, rep = process.process([raw], self.venues, [], TODAY, self.pages)
        self.assertEqual(rep["rejection_reasons"], {"source_text_not_in_page": 1})
        _, rep = process.process([raw], self.venues, [], TODAY)       # without --pages: not checked
        self.assertEqual(rep["rejected"], 0)


    def test_quotes_from_two_places_on_one_page(self):
        raw = dict(self.RAW, source_text="ערב ג'אם פתוח … 20.11.26 בשעה 21:00 … בית הנסן")
        _, rep = process.process([raw], self.venues, [], TODAY, self.pages)
        self.assertEqual(rep["rejected"], 0)
        raw = dict(raw, source_text="ערב ג'אם פתוח … 21.11.26 בשעה 21:00 … בית הנסן")   # date not on page
        _, rep = process.process([raw], self.venues, [], TODAY, self.pages)
        self.assertEqual(rep["rejected"], 1)

    def test_own_venue_need_not_be_named(self):
        raw = dict(self.RAW, source_text="ערב ג'אם פתוח … 20.11.26 בשעה 21:00", source_id="hansen")
        _, rep = process.process([raw], self.venues, [], TODAY, self.pages)
        self.assertEqual(rep["rejection_reasons"], {"venue_not_in_source": 1})
        _, rep = process.process([raw], self.venues, [], TODAY, self.pages, {"hansen": "בית הנסן"})
        self.assertEqual(rep["rejected"], 0)
        raw = dict(raw, venue_text="הצוללת הצהובה")          # not this source's own venue
        _, rep = process.process([raw], self.venues, [], TODAY, self.pages, {"hansen": "בית הנסן"})
        self.assertEqual(rep["rejection_reasons"], {"venue_not_in_source": 1})


class PublishCleanTest(unittest.TestCase):
    def test_split_clean_and_review_path(self):
        staging = [{"title": "a", "lat": 31.7, "_flags": []},
                   {"title": "b", "lat": 31.7, "_flags": ["merged_sources"]},
                   {"title": "c", "lat": 31.7, "_flags": ["partial_venue_match"]},
                   {"title": "d", "lat": None, "_flags": ["unmatched_venue"]}]
        clean, held = publish.split_clean(staging)
        self.assertEqual([e["title"] for e in clean], ["a", "b"])
        self.assertEqual([e["title"] for e in held], ["c", "d"])
        self.assertEqual(publish.review_path("out/staging-2026-11-15.json").name, "review-2026-11-15.json")

    def test_load_env_does_not_override(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            env = tmp / ".env"
            env.write_text('# c\nGATHER_T1="one"\nGATHER_T2=two\nbad line\n', encoding="utf-8")
            os.environ["GATHER_T2"] = "kept"
            common.load_env(env)
            self.assertEqual(os.environ["GATHER_T1"], "one")
            self.assertEqual(os.environ["GATHER_T2"], "kept")
        finally:
            os.environ.pop("GATHER_T1", None)
            os.environ.pop("GATHER_T2", None)
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    common.utf8_stdout()
    unittest.main(verbosity=2)
