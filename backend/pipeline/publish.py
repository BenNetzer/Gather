"""Publish a reviewed staging file.

Neon mode (DATABASE_URL set to the branch's connection string, in the environment or in
backend/pipeline/.env, which git ignores):
    upsert rows into public.events on dedup_key (status active), then mark past events 'past'.
Demo mode (env vars missing):
    merge into backend/data/events.json by dedup_key (status active), then mark past events 'past'.

Usage:
    python backend/pipeline/publish.py backend/pipeline/out/staging-2026-11-15.json
Options:
    --allow-unmatched   also publish events whose venue was not matched (no coordinates)
    --only-clean        publish only events with no review flags (see process.py _flags);
                        the rest go to review-<date>.json next to the staging file, for a
                        team member to check and publish with: publish.py review-<date>.json
    --dry-run           show what would be published, change nothing
    --events PATH       demo-mode target (default: backend/data/events.json)

Per event in the staging file:
    "status": "rejected" or "skip"  → not published
    "status": "cancelled"           → published as cancelled
    anything else (draft/active)    → published as active
"""
import argparse
import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta
from pathlib import Path

from common import DATA, load_env, now_utc, parse_iso_dt, read_json, utf8_stdout, write_json

# Columns of public.events that the pipeline writes (see backend/neon/schema.sql).
COLUMNS = ["title", "description", "start_time", "end_time", "venue_name", "address", "lat", "lng",
           "source_url", "source_name", "origin", "is_free", "price_text", "payment_link",
           "status", "dedup_key", "audiences"]
SKIP_STATUSES = {"rejected", "skip"}
PAST_GRACE = timedelta(hours=6)  # no end_time → treat as over 6h after start
# Flags that do not need a person to look (both sources agreed on the same event).
OK_FLAGS = {"merged_sources"}


def split_clean(staging):
    """(clean, held): clean = venue matched and no flag that needs review."""
    clean, held = [], []
    for e in staging:
        flags = set(e.get("_flags") or []) - OK_FLAGS
        (held if flags or e.get("lat") is None else clean).append(e)
    return clean, held


def review_path(staging_path):
    p = Path(staging_path)
    name = p.name.replace("staging-", "review-", 1) if p.name.startswith("staging-") else p.stem + "-review.json"
    return p.with_name(name)


def select_rows(staging, allow_unmatched):
    rows, skipped = [], []
    for e in staging:
        status = (e.get("status") or "draft").lower()
        if status in SKIP_STATUSES:
            skipped.append((e.get("title"), "status " + status))
            continue
        if e.get("lat") is None and not allow_unmatched:
            skipped.append((e.get("title"), "unmatched venue (use --allow-unmatched or fill lat/lng)"))
            continue
        if not e.get("dedup_key") or not e.get("title") or not e.get("start_time"):
            skipped.append((e.get("title"), "missing title/start_time/dedup_key"))
            continue
        row = {k: e.get(k) for k in COLUMNS}
        row["status"] = "cancelled" if status == "cancelled" else "active"
        row["origin"] = row["origin"] or "collected"
        row["_id"] = e.get("id")
        rows.append(row)
    return rows, skipped


def is_past(ev, now):
    end = parse_iso_dt(ev.get("end_time"))
    start = parse_iso_dt(ev.get("start_time"))
    if end:
        return end < now
    return bool(start) and start + PAST_GRACE < now


# ---------------------------------------------------------------------------
# Demo mode: data/events.json
# ---------------------------------------------------------------------------
def publish_demo(rows, events_path, now=None):
    events = read_json(events_path, []) or []
    index = {e.get("dedup_key"): i for i, e in enumerate(events) if e.get("dedup_key")}
    added = updated = 0
    for r in rows:
        r = dict(r)
        rid = r.pop("_id", None)
        i = index.get(r["dedup_key"])
        if i is not None:
            old = events[i]
            old.update({k: v for k, v in r.items() if v is not None or k not in old})
            updated += 1
        else:
            r["id"] = rid or "c-" + hashlib.sha1(r["dedup_key"].encode("utf-8")).hexdigest()[:12]
            events.append({"id": r.pop("id"), **r})
            index[r["dedup_key"]] = len(events) - 1
            added += 1
    now = now or now_utc()
    past = 0
    for e in events:
        if e.get("status") == "active" and is_past(e, now):
            e["status"] = "past"
            past += 1
    events.sort(key=lambda e: e.get("start_time") or "")
    write_json(events_path, events)
    return added, updated, past


# ---------------------------------------------------------------------------
# Neon mode
# ---------------------------------------------------------------------------
def _query(database_url, query, params=()):
    """Run one statement; returns the number of affected rows."""
    return _sql(database_url, query, params).get("rowCount") or 0


def _sql(database_url, query, params=()):
    """Run one statement over Neon's HTTP endpoint; returns the decoded response."""
    host = urllib.parse.urlsplit(database_url).hostname
    body = json.dumps({"query": query, "params": list(params)}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(f"https://{host}/sql", data=body, method="POST", headers={
        "Content-Type": "application/json", "Neon-Connection-String": database_url})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raise SystemExit(f"Neon {err.code}: {err.read().decode('utf-8', 'replace')}")


def publish_neon(rows, database_url):
    payload = [{k: r.get(k) for k in COLUMNS} for r in rows]
    if payload:
        cols = ", ".join(COLUMNS)
        # A re-collected event without a classification keeps the one it already has.
        # An event the team hid (draft) or cancelled in the Console stays that way.
        special = {
            "audiences": "coalesce(excluded.audiences, events.audiences)",
            "status": "case when events.status in ('draft', 'cancelled') "
                      "then events.status else excluded.status end",
        }
        updates = ", ".join(f"{c} = {special.get(c, 'excluded.' + c)}"
                            for c in COLUMNS if c != "dedup_key")
        _query(database_url,
               f"insert into public.events ({cols}) "
               f"select {cols} from jsonb_populate_recordset(null::public.events, $1::jsonb) "
               f"on conflict (dedup_key) do update set {updates}",
               [json.dumps(payload, ensure_ascii=False)])
    # Mark past: rows with end_time in the past, or no end_time and start_time older than the grace.
    now = now_utc()
    past = _query(database_url,
                  "update public.events set status = 'past' where status = 'active' and "
                  "(end_time < $1::timestamptz or (end_time is null and start_time < $2::timestamptz))",
                  [now.isoformat(), (now - PAST_GRACE).isoformat()])
    return len(payload), past


def sync_venues(database_url, venues_path=DATA / "venues.json"):
    """Copy data/venues.json into public.venues. A failure only warns: events are already in."""
    venues = [{"name": v["name"], "aliases": v.get("aliases") or [], "address": v.get("address"),
               "lat": v["lat"], "lng": v["lng"], "position": i}
              for i, v in enumerate(read_json(venues_path, []) or [])]
    if not venues:
        return 0
    try:
        _query(database_url,
               "insert into public.venues (name, aliases, address, lat, lng, position) "
               "select name, aliases, address, lat, lng, position "
               "from jsonb_populate_recordset(null::public.venues, $1::jsonb) "
               "on conflict (name) do update set aliases = excluded.aliases, "
               "address = excluded.address, lat = excluded.lat, lng = excluded.lng, "
               "position = excluded.position",
               [json.dumps(venues, ensure_ascii=False)])
    except SystemExit as err:
        print(f"  warning: venues not synced (run neon/schema.sql?): {err}")
        return 0
    return len(venues)


def main(argv=None):
    utf8_stdout()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("staging")
    ap.add_argument("--allow-unmatched", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only-clean", action="store_true")
    ap.add_argument("--events", default=str(DATA / "events.json"))
    a = ap.parse_args(argv)

    staging = read_json(a.staging)
    if not isinstance(staging, list):
        raise SystemExit(f"{a.staging}: expected a JSON array (a staging file from process.py)")
    held = []
    if a.only_clean:
        staging, held = split_clean(staging)
        rp = review_path(a.staging)
        if not a.dry_run:
            write_json(rp, held)
        print(f"Held for review: {len(held)} → {rp}")
        for e in held:
            print(f"  hold: {e.get('title')} — {', '.join(e.get('_flags') or ['no coordinates'])}")
    rows, skipped = select_rows(staging, a.allow_unmatched)
    for title, why in skipped:
        print(f"  skip: {title} — {why}")

    load_env()
    database_url = os.environ.get("DATABASE_URL")
    mode = "neon" if database_url else "demo"
    print(f"Mode: {mode}. {len(rows)} to publish, {len(skipped)} skipped.")
    summary = {"mode": mode, "to_publish": len(rows), "skipped": len(skipped), "held": len(held),
               "added": 0, "updated": 0, "past": 0, "dry_run": a.dry_run}
    if a.dry_run:
        for r in rows:
            print(f"  would publish: {r['start_time']}  {r['title']} @ {r['venue_name']}")
        return summary
    if mode == "neon":
        n, past = publish_neon(rows, database_url)
        summary.update(updated=n, past=past)
        print(f"Upserted {n} rows to Neon; marked {past} past.")
        print(f"Synced {sync_venues(database_url)} venues to Neon.")
    else:
        added, updated, past = publish_demo(rows, a.events)
        summary.update(added=added, updated=updated, past=past)
        print(f"events.json: +{added} new, {updated} updated, {past} marked past → {a.events}")
    return summary

if __name__ == "__main__":
    main()
