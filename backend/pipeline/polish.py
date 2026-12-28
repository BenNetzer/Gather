"""Draft a uniform wording for the descriptions of private events that await approval.

    python backend/pipeline/polish.py fetch    drafts not yet reworded → out/polish/in.json
    /polish-descriptions                       Claude writes out/polish/out.json
    python backend/pipeline/polish.py apply    check the new texts and save them in Neon

The poster's text moves to events.original_description and the new one goes to description.
The event stays a draft: a team member compares the two and approves. Only the title and the
description leave the database here, never the poster's contact details.
"""
import argparse
import os
import re

from common import OUT, load_env, read_json, utf8_stdout, write_json
from publish import _sql

DIR = OUT / "polish"
MAX_CHARS = 600     # the same limit as the form (server.py TEXT_FIELDS)
BATCH = 30
# Details a rewrite must neither lose nor make up.
FACT = re.compile(r"https?://[^\s,]+[^\s,.)]|[\w.+-]+@[\w-]+\.[\w.-]*\w|\d+")

SELECT = ("select id, title, description from public.events "
          "where origin = 'private' and status = 'draft' and original_description is null "
          "and description is not null and start_time > now() order by start_time limit $1")
# The description guard skips an event that someone edited while Claude was writing.
UPDATE = ("update public.events set original_description = description, description = $1 "
          "where id = $2 and status = 'draft' and original_description is null and description = $3")


def check(source, new):
    """Why the new text cannot be used, or None."""
    if not isinstance(new, str) or not new.strip():
        return "empty"
    if len(new.strip()) > MAX_CHARS:
        return "too long"
    before, after = set(FACT.findall(source["description"])), set(FACT.findall(new))
    if before - after:
        return "lost a number, link or email"
    if after - before - set(FACT.findall(source.get("title") or "")):
        return "added a number, link or email"
    return None


def fetch(database_url):
    try:
        rows = _sql(database_url, SELECT, [BATCH]).get("rows") or []
    except SystemExit as err:
        if "original_description" not in str(err):
            raise
        print("::warning::Column events.original_description is missing: run backend/neon/schema.sql")
        rows = []
    write_json(DIR / "in.json", rows)
    print(f"Drafts to reword: {len(rows)}")
    return len(rows)


def apply(database_url):
    sources = {r["id"]: r for r in read_json(DIR / "in.json", []) or []}
    results = read_json(DIR / "out.json", []) or []
    saved = 0
    for item in results:
        source = sources.pop(item.get("id"), None) if isinstance(item, dict) else None
        if not source:
            continue
        why = check(source, item.get("description"))
        if why:
            # Ids only: the run log must not repeat what people wrote.
            print(f"Kept the poster's text for {source['id']}: {why}")
            continue
        params = [item["description"].strip(), source["id"], source["description"]]
        saved += _sql(database_url, UPDATE, params).get("rowCount") or 0
    print(f"Reworded drafts saved: {saved}")
    return saved


def main(argv=None):
    utf8_stdout()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["fetch", "apply"])
    a = ap.parse_args(argv)
    load_env()
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise SystemExit("DATABASE_URL is not set")
    return fetch(database_url) if a.step == "fetch" else apply(database_url)


if __name__ == "__main__":
    main()
