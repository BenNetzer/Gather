# CLAUDE.md

Course project (Data & Technology). The product is **Gather**: a mobile-first Hebrew RTL web app
listing culture/leisure events in Jerusalem for ages 20–35. The spec is
`Gather – MVP Product Requirements Document.docx` at the repo root. All code lives in `gather/`;
`gather/README.md` is the user-facing setup guide.

## Stack and constraints

- Static site: plain HTML/CSS/JS, **no build step, no npm, no framework**. Leaflet for maps (CDN).
- Backend: Supabase free tier, called directly via its REST API (PostgREST) from `js/data.js`.
- Pipeline: Python, **stdlib only** (no pip dependencies).
- UI text is Hebrew, `dir="rtl"`. Keep new UI strings in Hebrew and layouts RTL-safe.
- Not a git repo. The path contains Hebrew and spaces: quote it in shell commands.

## Run

```bash
python -m http.server 8765 --directory gather
```

(`.claude/launch.json` config `gather` does the same.) Opening `index.html` from `file://` does not work.

## Layout

| Path | Role |
|---|---|
| `gather/index.html` | Single page; hash routes `#/` (list + map), `#/event/<id>`, `#/post`, `#/contact` |
| `gather/js/config.js` | `GATHER_CONFIG.SUPABASE_URL` / `SUPABASE_ANON_KEY`; empty = demo mode |
| `gather/js/data.js` | `GatherData`: `loadEvents`, `loadVenues`, `submitPrivate`, `submitContact` |
| `gather/js/dates.js`, `gather/js/app.js` | Date helpers; UI, filters, map, post form, router |
| `gather/data/events.json` | Events for demo mode |
| `gather/data/venues.json` | Venues with `name`, `aliases`, `address`, `lat`, `lng` |
| `gather/supabase/schema.sql` | `events` table, RLS policies, column grants |
| `gather/pipeline/` | `sources.json`, `fetch.py`, `run.py`, `common.py`, `process.py`, `publish.py`, `make_sample.py`; output in `pipeline/out/` (ignored by git) |
| `.claude/commands/collect.md` | `/collect [date] [source ids]`: extraction step, reads page snapshots, writes `pipeline/out/raw-<date>.json` |

## Data model (`events`)

Columns: `id, title, description, start_time, end_time, venue_name, address, lat, lng,
source_url, source_name, origin, is_free, price_text, payment_link, status, dedup_key,
poster_contact, created_at`.

- `origin`: `collected` (pipeline) | `private` (user-submitted form).
- `status`: `draft` | `active` | `cancelled` | `past`. Only `active` is shown.
- `dedup_key` = `normalize(title)|YYYY-MM-DD|normalize(venue)` (see `common.dedup_key`), unique.
- Times are ISO with Israel offset (`+02:00` / `+03:00`, see `common.to_iso`).
- Sample rows in `events.json` carry `"sample": true` (shown with a "דוגמה" badge); there is no
  such DB column, so strip it before sending to Supabase.

## Security rules (do not weaken)

- Anon (public site) may SELECT only `status='active'` rows and **never `poster_contact`**;
  `PUBLIC_COLS` in `data.js` must stay in sync with the SELECT grant in `schema.sql`.
- Anon may INSERT only `origin='private'`, `status='draft'`, and only the columns `submitPrivate`
  sends. If the form sends a new field, add it to the INSERT grant in `schema.sql` too.
- Inserts use `Prefer: return=minimal` (anon cannot read back drafts).
- No anon UPDATE/DELETE. Drafts are approved by a team member in the Supabase Table Editor
  (`status` → `active`).
- The `service_role` key is used only by `pipeline/publish.py` from the local environment
  (env vars or `gather/pipeline/.env`, which git ignores).
  Never put it in `js/config.js`, any file under `gather/` that is served, or anything committed.
- `contact_messages` (contact form): anon may INSERT only `name, contact, topic, message`;
  no anon SELECT/UPDATE/DELETE. Team reads it in the Table Editor and sets `handled`.
- Render untrusted text with `esc()` and links through `safeUrl()` in `app.js`.

## Pipeline

Run by hand by the team member who collects (no scheduled task; only step 2 uses Claude usage;
see `gather/README.md`):

1. `python gather/pipeline/run.py fetch` → `fetch.py` downloads every `enabled` source in
   `sources.json` into `pipeline/out/pages/<date>/<id>.txt` (links kept as `[link: URL]`, JSON-LD
   events appended) and marks which changed since the last run (`pages/state.json`).
   It obeys robots.txt and `Crawl-delay` (the Cinematheque asks for 180 s, so a run takes ~20 min),
   and identifies itself honestly (`fetch.USER_AGENT`). A site that blocks it gets `enabled: false`
   with the reason in `notes`; never work around a block.
2. `/collect` → Claude reads the changed snapshots only and writes `pipeline/out/raw-<date>.json`.
   Precision over recall: every field must be stated by the page; `source_text` is copied verbatim
   (several quotes from one page joined with ` … `); never invent fields.
3. `python gather/pipeline/run.py finish` → `process.py --pages` (rejects any `source_text` not found
   in the snapshots, checks title/date/time/venue against it, matches venues, builds `dedup_key`),
   then `publish.py --only-clean`: events with no review flags go live; the rest go to
   `pipeline/out/review-<date>.json`. Writes `pipeline/out/report-<date>.md`.

Held events: check them, fix or delete, then `python gather/pipeline/publish.py <review file>`.
New source: add it to `sources.json` (with `notes` on how its page shows dates/times/venue,
`url_pattern` + `days_ahead` for day-by-day pages, `follow` for list pages that link to detail
pages, `trim` to keep only the part of each page that lists events: `/collect` costs Claude usage
per character read; options are documented in `fetch.trim_text`). A `url` that returns JSON (a
site's own event-list file) is used only for its links, which `follow` then fetches) and its venue to `data/venues.json`. A `trim` marker that stops matching keeps
the page whole and is reported in the manifest's `errors`. Tests: `python -m unittest discover gather/pipeline/tests`.

`python gather/pipeline/make_sample.py` adds sample events; `--clear` removes them.

Pipeline scripts call `common.utf8_stdout()` so Hebrew prints on the Windows console, and write
JSON with `ensure_ascii=False` (real Hebrew, not `\u05..` escapes).
