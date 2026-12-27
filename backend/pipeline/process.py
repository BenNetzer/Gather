"""Validate, venue-match and dedupe raw collected events → out/staging-<date>.json (status draft).

Usage (from the repo root or backend/):
    python backend/pipeline/process.py backend/pipeline/out/raw-2026-11-15.json [more raw files...]
Options:
    --today YYYY-MM-DD   treat this as today (default: system date)
    --events PATH        existing published events (default: backend/data/events.json)
    --venues PATH        known venues (default: backend/data/venues.json)
    --out PATH           staging file (default: backend/pipeline/out/staging-<today>.json)
    --pages DIR          page snapshots from fetch.py (out/pages/<date>): every source_text must
                         appear in one of them, or the event is rejected (source_text_not_in_page)
    --sources PATH       sources.json (default: next to this script), for each source's default_venue

source_text may join several quotes from the same page with " … " (e.g. a show title at the
top of a page and a date further down); each quote must appear in that page.
An event whose venue_text is its own source's default_venue (raw "source_id") passes the venue
check even when the page doesn't repeat the venue's name: the page is that venue's own listing.

Review fields start with "_" (e.g. _venue_match, _sources, _source_text, _flags);
publish.py strips them. To drop an event during review, delete it or set "status": "rejected".
"""
import argparse
import re
from collections import Counter, OrderedDict
from datetime import date, timedelta
from pathlib import Path

from common import (OUT, DATA, VenueIndex, contains_words, date_in_text, dedup_key,
                    normalize, parse_date, parse_iso_dt, read_json, strip_links, to_iso,
                    utf8_stdout, write_json)


QUOTE_SEP = re.compile(r"\s+(?:…|\.\.\.)\s+")


def quotes(source_text):
    """The normalized quotes in a source_text (split on " … ")."""
    return [q for q in (normalize(strip_links(part)) for part in QUOTE_SEP.split(str(source_text or ""))) if q]


def default_venues(sources_path):
    return {s["id"]: s["default_venue"] for s in read_json(sources_path, []) or [] if s.get("default_venue")}


def load_pages(pages_dir):
    """Normalized text of every page snapshot in a fetch.py output folder."""
    return [normalize(strip_links(p.read_text(encoding="utf-8")))
            for p in sorted(Path(pages_dir).glob("*.txt"))]


def validate(raw, today, pages=None, own_venues=None):
    """Return (reason, parsed_date). reason is None when the event is acceptable.
    pages: normalized page snapshots; when given, source_text must be quoted from one of them.
    own_venues: {source_id: default_venue}; that venue need not be named in source_text."""
    title = (raw.get("title") or "").strip()
    venue = (raw.get("venue_text") or raw.get("venue") or "").strip()
    src = normalize(raw.get("source_text") or "")
    d = parse_date(raw.get("date"))
    if not raw.get("date"):
        return "no_date", None
    if d is None:
        return "bad_date", None
    if d < today:
        return "past_date", d
    if not title:
        return "no_title", d
    if not venue:
        return "no_venue", d
    if not to_iso(d, raw.get("start_time")):
        return "no_start_time", d
    if not src:
        return "no_source_text", d
    if not contains_words(src, normalize(title)):
        return "title_not_in_source", d
    if not date_in_text(d, src):
        return "date_not_in_source", d
    own = (own_venues or {}).get(raw.get("source_id"))
    if not contains_words(src, normalize(venue)) and not (own and normalize(own) == normalize(venue)):
        return "venue_not_in_source", d
    if pages is not None:
        qs = quotes(raw.get("source_text"))
        if not any(all(f" {q} " in f" {p} " for q in qs) for p in pages):
            return "source_text_not_in_page", d
    return None, d


AUDIENCES = ("adults", "students", "family", "parents_kids")


def build_event(raw, d, venues):
    venue_text = (raw.get("venue_text") or raw.get("venue") or "").strip()
    v, how = venues.match(venue_text)
    start = to_iso(d, raw.get("start_time"))
    end = None
    if raw.get("end_time"):
        end = to_iso(d, raw["end_time"])
        if end and parse_iso_dt(end) < parse_iso_dt(start):       # ends after midnight
            end = to_iso(d + timedelta(days=1), raw["end_time"])
    is_free = raw.get("is_free")
    ev = OrderedDict(
        id=None,
        title=raw["title"].strip(),
        description="",
        start_time=start,
        end_time=end,
        venue_name=v["name"] if v else venue_text,
        address=v["address"] if v else None,
        lat=v["lat"] if v else None,
        lng=v["lng"] if v else None,
        source_url=raw.get("source_url"),
        source_name=raw.get("source_name"),
        origin="collected",
        is_free=is_free if isinstance(is_free, bool) else None,
        price_text=(raw.get("price_text") or "").strip(),
        payment_link=None,
        audiences=[a for a in AUDIENCES if a in (raw.get("audiences") or [])] or None,
        status="draft",
        dedup_key=dedup_key(raw["title"], d, v["name"] if v else venue_text),
        _venue_text=venue_text,
        _venue_match=how or "none",
        _sources=[{"source_name": raw.get("source_name"), "source_url": raw.get("source_url")}],
        _source_text=raw.get("source_text"),
        _existing=False,
        _flags=[],
    )
    if not v:
        ev["_flags"].append("unmatched_venue")
    elif how == "partial":
        ev["_flags"].append("partial_venue_match")
    return ev


def merge_into(base, other):
    """Merge a duplicate from another source into base (fill blanks, keep both sources)."""
    for k in ("end_time", "price_text", "source_url", "source_name"):
        if not base.get(k) and other.get(k):
            base[k] = other[k]
    if base.get("is_free") is None and other.get("is_free") is not None:
        base["is_free"] = other["is_free"]
    if not base.get("audiences") and other.get("audiences"):
        base["audiences"] = other["audiences"]
    for s in other["_sources"]:
        if s not in base["_sources"]:
            base["_sources"].append(s)
    if "merged_sources" not in base["_flags"]:
        base["_flags"].append("merged_sources")


def process(raws, venues, existing, today, pages=None, own_venues=None):
    """Pure function used by the CLI and the tests. Returns (staging_events, report dict)."""
    rejected = []
    kept = OrderedDict()
    merged = 0
    for raw in raws:
        reason, d = validate(raw, today, pages, own_venues)
        if reason:
            rejected.append({"reason": reason, "title": raw.get("title"),
                             "source_name": raw.get("source_name"), "date": raw.get("date")})
            continue
        ev = build_event(raw, d, venues)
        key = ev["dedup_key"]
        if key in kept:
            merge_into(kept[key], ev)
            merged += 1
        else:
            kept[key] = ev

    by_key = {e.get("dedup_key"): e for e in existing if e.get("dedup_key")}
    matched_existing = 0
    for key, ev in kept.items():
        old = by_key.get(key)
        if old:
            matched_existing += 1
            ev["id"] = old.get("id")
            ev["_existing"] = True
            for k in ("description", "end_time", "price_text", "payment_link", "audiences"):
                if not ev.get(k) and old.get(k):
                    ev[k] = old[k]
            if ev.get("is_free") is None and old.get("is_free") is not None:
                ev["is_free"] = old["is_free"]

    staging = list(kept.values())
    report = {
        "raw": len(raws),
        "rejected": len(rejected),
        "rejection_reasons": dict(Counter(r["reason"] for r in rejected)),
        "rejected_items": rejected,
        "merged_duplicates": merged,
        "matched_existing": matched_existing,
        "staged": len(staging),
        "unmatched_venues": sorted({e["_venue_text"] for e in staging if e["_venue_match"] == "none"}),
        "partial_venue_matches": sorted({f'{e["_venue_text"]} → {e["venue_name"]}'
                                         for e in staging if e["_venue_match"] == "partial"}),
    }
    return staging, report


def print_report(report, out_path):
    print(f"Raw events:          {report['raw']}")
    print(f"Rejected:            {report['rejected']}")
    for reason, n in sorted(report["rejection_reasons"].items(), key=lambda x: -x[1]):
        print(f"  - {reason}: {n}")
    for r in report["rejected_items"]:
        print(f"      [{r['reason']}] {r['title']!s} ({r['source_name']}, {r['date']})")
    print(f"Merged duplicates:   {report['merged_duplicates']}")
    print(f"Already in events:   {report['matched_existing']}")
    print(f"Staged (draft):      {report['staged']}  →  {out_path}")
    if report["unmatched_venues"]:
        print("Unmatched venues (add to data/venues.json or fix in staging):")
        for v in report["unmatched_venues"]:
            print(f"  ! {v}")
    if report["partial_venue_matches"]:
        print("Partial venue matches (check):")
        for v in report["partial_venue_matches"]:
            print(f"  ~ {v}")


def main(argv=None):
    utf8_stdout()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("raw", nargs="+")
    ap.add_argument("--today")
    ap.add_argument("--events", default=str(DATA / "events.json"))
    ap.add_argument("--venues", default=str(DATA / "venues.json"))
    ap.add_argument("--out")
    ap.add_argument("--pages")
    ap.add_argument("--sources", default=str(Path(__file__).resolve().parent / "sources.json"))
    a = ap.parse_args(argv)

    today = date.fromisoformat(a.today) if a.today else date.today()
    raws = []
    for p in a.raw:
        data = read_json(p, [])
        if not isinstance(data, list):
            raise SystemExit(f"{p}: expected a JSON array of events")
        raws.extend(data)
    existing = read_json(a.events, []) or []
    pages = load_pages(a.pages) if a.pages else None
    if pages is not None and not pages:
        raise SystemExit(f"{a.pages}: no page snapshots (*.txt) found")
    staging, report = process(raws, VenueIndex.load(a.venues), existing, today, pages,
                              default_venues(a.sources))
    out = a.out or str(OUT / f"staging-{today.isoformat()}.json")
    write_json(out, staging)
    print_report(report, out)
    return report


if __name__ == "__main__":
    main()
