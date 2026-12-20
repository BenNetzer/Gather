"""Download the enabled sources in sources.json and save each one as a text snapshot.

Usage (from the repo root or backend/):
    python backend/pipeline/fetch.py
Options:
    --today YYYY-MM-DD   treat this as today (default: system date)
    --only ID[,ID...]    fetch only these source ids (enabled or not)
    --sources PATH       source list (default: backend/pipeline/sources.json)

Output, under backend/pipeline/out/pages/:
    <date>/<id>.txt        page text (links kept as "[link: URL]") + any schema.org Event JSON-LD
    <date>/manifest.json   per source: ok, changed, urls, error
    state.json             per source: last hash, when it last changed, days in a row with no events

Politeness: obeys robots.txt for our User-Agent, waits Crawl-delay (or DELAY seconds) between
requests to the same host, one retry on failure. Sites that block automated clients are
disabled in sources.json; do not work around a block.
"""
import argparse
import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from datetime import date, timedelta
from html.parser import HTMLParser

from common import LINK_RE, OUT, now_utc, read_json, utf8_stdout, write_json

USER_AGENT = "GatherEventsBot/0.1 (student course project: Jerusalem events listing; links back to sources)"
TIMEOUT = 30
DELAY = 2.0            # seconds between requests to the same host when robots.txt sets none
RETRY_WAIT = 5.0
PAGES = OUT / "pages"
SOURCES = OUT.parent / "sources.json"


# ---------------------------------------------------------------------------
# HTML → text
# ---------------------------------------------------------------------------
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
             "param", "source", "track", "wbr"}
SKIP_TAGS = {"script", "style", "noscript", "svg", "template", "iframe", "head"}
BLOCK_TAGS = {"p", "div", "section", "article", "li", "ul", "ol", "tr", "table", "br", "hr",
              "h1", "h2", "h3", "h4", "h5", "h6", "header", "footer", "main", "aside",
              "dl", "dt", "dd", "figure", "figcaption", "form", "time", "td", "th"}


class _TextParser(HTMLParser):
    def __init__(self, base_url):
        super().__init__(convert_charrefs=True)
        self.base = base_url
        self.parts = []
        self.stack = []      # open elements, so a skipped element left unclosed (a common
        self.skip_at = []    # <svg> bug) ends where its parent ends, as in a browser
        self.href = None
        self.jsonld = []
        self._ld = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script" and (a.get("type") or "").lower() == "application/ld+json":
            self._ld = []
        if tag == "body" and "head" in self.stack:   # <head> never closed
            self._close(self.stack.index("head"))
        if tag not in VOID_TAGS:
            self.stack.append(tag)
            if tag in SKIP_TAGS:
                self.skip_at.append(len(self.stack) - 1)
        if self.skip:
            return
        if tag in BLOCK_TAGS:
            self.parts.append("\n")
        if tag == "a":
            self.href = link_target(self.base, a.get("href"))

    def handle_endtag(self, tag):
        if tag == "script" and self._ld is not None:
            self.jsonld.append("".join(self._ld))
            self._ld = None
        was_skipping = self.skip
        if tag in self.stack:
            self._close(len(self.stack) - 1 - self.stack[::-1].index(tag))
        if was_skipping or tag in SKIP_TAGS:
            return
        if tag == "a":
            # Always end a link with a space, so adjacent links don't glue their texts together.
            self.parts.append(f" [link: {self.href}] " if self.href else " ")
            self.href = None
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    @property
    def skip(self):
        return bool(self.skip_at)

    def _close(self, i):
        """Close the element at stack index i and everything opened inside it."""
        del self.stack[i:]
        self.skip_at = [d for d in self.skip_at if d < i]

    def handle_data(self, data):
        if self._ld is not None:
            self._ld.append(data)
            return
        if not self.skip:
            self.parts.append(data)

    def text(self):
        lines = []
        for line in "".join(self.parts).split("\n"):
            line = re.sub(r"\s+", " ", line).strip()
            if line and line != "[link: " and (not lines or line != lines[-1]):
                lines.append(line)
        return "\n".join(lines)


def link_target(base, href):
    """Absolute http(s) URL for a link worth keeping, else None (anchors, mailto:, tel:, js)."""
    if not href:
        return None
    href = href.strip()
    if href.startswith(("#", "mailto:", "tel:", "javascript:", "whatsapp:")):
        return None
    url = urllib.parse.urljoin(base, href)
    p = urllib.parse.urlparse(url)
    if p.scheme not in ("http", "https"):
        return None
    return urllib.parse.urlunparse(p._replace(fragment=""))


def jsonld_events(blocks):
    """schema.org Event objects from JSON-LD blocks (also inside @graph and lists)."""
    out = []

    def walk(x):
        if isinstance(x, list):
            for y in x:
                walk(y)
        elif isinstance(x, dict):
            t = x.get("@type")
            types = t if isinstance(t, list) else [t]
            if any(isinstance(s, str) and s.endswith("Event") for s in types):
                out.append(x)
            if "@graph" in x:
                walk(x["@graph"])

    for b in blocks:
        try:
            walk(json.loads(b))
        except ValueError:
            continue
    return out


def html_to_text(html, base_url):
    """Return (text, links, jsonld_events)."""
    p = _TextParser(base_url)
    p.feed(html)
    p.close()
    text = p.text()
    links = re.findall(r"\[link: ([^\]]+)\]", text)
    return text, links, jsonld_events(p.jsonld)


# ---------------------------------------------------------------------------
# Polite fetching
# ---------------------------------------------------------------------------
class Fetcher:
    def __init__(self, user_agent=USER_AGENT, delay=DELAY, opener=None, sleep=time.sleep):
        self.ua = user_agent
        self.delay = delay
        self.open = opener or urllib.request.urlopen
        self.sleep = sleep
        self.robots = {}
        self.last = {}

    def _host(self, url):
        p = urllib.parse.urlparse(url)
        return f"{p.scheme}://{p.netloc}"

    def robots_for(self, url):
        host = self._host(url)
        if host not in self.robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                body = self._get(host + "/robots.txt", check_robots=False)
                rp.parse(body.splitlines())
            except urllib.error.HTTPError as e:
                # 4xx: no robots.txt → everything allowed; 5xx: be careful, allow nothing.
                rp.parse([] if e.code < 500 else ["User-agent: *", "Disallow: /"])
            except (urllib.error.URLError, OSError, ValueError):
                rp.parse([])
            self.robots[host] = rp
        return self.robots[host]

    def allowed(self, url):
        return self.robots_for(url).can_fetch(self.ua, url)

    def _wait(self, host):
        rp = self.robots.get(host)
        delay = (rp.crawl_delay(self.ua) if rp else None) or self.delay
        last = self.last.get(host)
        if last is not None:
            gap = time.monotonic() - last
            if gap < delay:
                self.sleep(delay - gap)

    def _get(self, url, check_robots=True):
        host = self._host(url)
        if check_robots and not self.allowed(url):
            raise PermissionError(f"robots.txt disallows {url}")
        req = urllib.request.Request(url, headers={
            "User-Agent": self.ua, "Accept-Language": "he,en;q=0.5", "Accept": "text/html,*/*;q=0.8"})
        self._wait(host)
        try:
            with self.open(req, timeout=TIMEOUT) as r:
                raw = r.read()
                charset = r.headers.get_content_charset() or "utf-8"
        finally:
            self.last[host] = time.monotonic()
        return raw.decode(charset, errors="replace")

    def get(self, url):
        """GET with one retry (not on 4xx or robots refusals)."""
        try:
            return self._get(url)
        except PermissionError:
            raise
        except urllib.error.HTTPError as e:
            if e.code < 500:
                raise
        except (urllib.error.URLError, OSError):
            pass
        self.sleep(RETRY_WAIT)
        return self._get(url)


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------
def source_urls(src, today):
    """The list page(s) for a source: url_pattern expanded for days_ahead days, else url."""
    pat = src.get("url_pattern")
    if pat and "{YYYY-MM-DD}" in pat:
        days = int(src.get("days_ahead") or 7)
        return [pat.replace("{YYYY-MM-DD}", (today + timedelta(days=i)).isoformat()) for i in range(days)]
    return [src["url"]]


def follow_links(src, links):
    f = src.get("follow")
    if not f:
        return []
    rx = re.compile(f["pattern"])
    seen = []
    for u in links:
        if rx.search(u) and u not in seen:
            seen.append(u)
    return seen[: int(f.get("max") or 20)]


LINK_URL = re.compile(r"\[link: ([^\]]*)\]")


def _first(lines, rx, start=0):
    return next((i for i in range(start, len(lines)) if rx.search(lines[i])), None)


def trim_text(text, rules, url):
    """Apply a source's "trim" rules (sources.json) to one page's text, so the extraction step
    reads only the part that lists events. Returns (text, problems). Rule keys:
      url          regex; apply the rule only to pages whose URL matches
      from, to     keep lines from the first line matching `from` up to (not including) the
                   next line matching `to` (or the end). `back`: also keep that many lines
                   before `from` (e.g. a title just above a fixed heading). `if_missing`:
                   "drop" empties a page that lacks `from` instead of keeping it whole, for
                   sites whose pages without that heading are never single events. If `from` is missing, the page is kept
                   whole and a problem is reported: better too much text than lost events.
      split, drop  lines matching `split` start blocks; drop each block whose first line
                   matches `drop` (e.g. a whole archive entry).
      drop_lines   drop single lines matching it (boilerplate repeated under every event)."""
    lines, problems = text.split("\n"), []
    for r in rules or []:
        if r.get("url") and not re.search(r["url"], url):
            continue
        if r.get("from"):
            start = _first(lines, re.compile(r["from"]))
            if start is None:
                if r.get("if_missing") == "drop":
                    return "(no event details on this page)", problems
                problems.append(f"{url}: trim marker not found, page kept whole: {r['from']}")
                continue
            end = _first(lines, re.compile(r["to"]), start + 1) if r.get("to") else None
            lines = lines[max(0, start - int(r.get("back") or 0)):end]
        if r.get("split") and r.get("drop"):
            split, drop = re.compile(r["split"]), re.compile(r["drop"])
            kept, dropping = [], False
            for line in lines:
                if split.search(line):
                    dropping = bool(drop.search(line))
                if not dropping:
                    kept.append(line)
            lines = kept
        if r.get("drop_lines"):
            rx = re.compile(r["drop_lines"])
            lines = [line for line in lines if not rx.search(line)]
    return "\n".join(lines), problems


def json_links(body):
    """If body is a JSON document, return every http(s) URL in it (a list), else None.
    Some sites load their event list as a static JSON file; its URLs are what `follow` needs,
    and its text is left out of the snapshot (the event pages carry the details)."""
    if body.lstrip()[:1] not in ("{", "["):
        return None
    try:
        data = json.loads(body)
    except ValueError:
        return None
    found = []

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str) and x.startswith(("http://", "https://")) and x not in found:
            found.append(x)
    walk(data)
    return found


def snapshot_source(src, fetcher, today):
    """Fetch one source. Returns (snapshot_text, urls_fetched, errors)."""
    sections, fetched, errors = [], [], []
    queue = source_urls(src, today)
    followed = False
    while queue:
        url = queue.pop(0)
        try:
            html = fetcher.get(url)
        except Exception as e:  # noqa: BLE001 - report any failure per URL, keep going
            errors.append(f"{url}: {type(e).__name__}: {e}")
            continue
        links = json_links(html)
        if links is not None:
            fetched.append(url)
            sections.append(f"=== PAGE {url} ===\n(JSON list of {len(links)} links; followed below)")
            if not followed:
                queue.extend(follow_links(src, links))
                followed = True
            continue
        text, links, events = html_to_text(html, url)
        if src.get("trim"):
            text, problems = trim_text(text, src["trim"], url)
            errors.extend(problems)
            links = LINK_URL.findall(text)      # follow only links in the kept part
        fetched.append(url)
        sections.append(f"=== PAGE {url} ===\n{text}")
        if events:
            sections.append(f"=== JSON-LD EVENTS {url} ===\n"
                            + "\n".join(json.dumps(e, ensure_ascii=False) for e in events))
        if not followed:
            queue.extend(follow_links(src, links))
            followed = True
    return "\n\n".join(sections), fetched, errors


def content_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def run(sources, today, fetcher, pages_dir=PAGES):
    """Fetch every source, write snapshots, manifest and state. Returns the manifest."""
    utf8_stdout()   # source names are Hebrew; the Windows console would fail on them
    day_dir = pages_dir / today.isoformat()
    state_path = pages_dir / "state.json"
    state = read_json(state_path, {}) or {}
    manifest = {"date": today.isoformat(), "fetched_at": now_utc().isoformat(timespec="seconds"),
                "sources": []}
    for src in sources:
        sid = src["id"]
        print(f"→ {sid} ({src['name']})", flush=True)
        body, urls, errors = snapshot_source(src, fetcher, today)
        entry = {"id": sid, "name": src["name"], "default_venue": src.get("default_venue"),
                 "urls": urls, "errors": errors, "ok": bool(urls), "changed": False, "file": None}
        st = state.setdefault(sid, {})
        st["last_fetched"] = manifest["fetched_at"]
        st["last_ok"] = entry["ok"]
        if urls:
            h = content_hash(body)
            entry["changed"] = h != st.get("hash")
            if entry["changed"]:
                st["hash"] = h
                st["last_changed"] = today.isoformat()
            path = day_dir / f"{sid}.txt"
            path.parent.mkdir(parents=True, exist_ok=True)
            header = f"# source: {sid} | {src['name']} | default venue: {src.get('default_venue') or ''}\n"
            path.write_text(header + body + "\n", encoding="utf-8")
            entry["file"] = str(path)
        state[sid] = st
        manifest["sources"].append(entry)
        flag = "changed" if entry["changed"] else ("unchanged" if entry["ok"] else "FAILED")
        print(f"   {flag}: {len(urls)} page(s)" + (f", {len(errors)} error(s)" if errors else ""))
        for e in errors:
            print(f"   ! {e}")
    write_json(day_dir / "manifest.json", manifest)
    write_json(state_path, state)
    return manifest


def load_sources(path, only=None):
    sources = read_json(path, []) or []
    if only:
        ids = set(only)
        return [s for s in sources if s["id"] in ids]
    return [s for s in sources if s.get("enabled")]


def main(argv=None):
    utf8_stdout()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--today")
    ap.add_argument("--only")
    ap.add_argument("--sources", default=str(SOURCES))
    a = ap.parse_args(argv)
    today = date.fromisoformat(a.today) if a.today else date.today()
    sources = load_sources(a.sources, a.only.split(",") if a.only else None)
    manifest = run(sources, today, Fetcher())
    changed = [s["id"] for s in manifest["sources"] if s["changed"]]
    failed = [s["id"] for s in manifest["sources"] if not s["ok"]]
    print(f"\nFetched {len(manifest['sources'])} source(s): {len(changed)} changed, {len(failed)} failed.")
    if changed:
        print("Changed: " + ", ".join(changed))
    if failed:
        print("Failed: " + ", ".join(failed))
    return manifest


if __name__ == "__main__":
    main()
