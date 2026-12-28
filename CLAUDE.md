# CLAUDE.md

Course project (Data & Technology). The product is **Gather**: a mobile-first Hebrew RTL web app
listing culture/leisure events in Jerusalem for ages 20–35. The spec is
`Gather – MVP Product Requirements Document.docx` at the repo root. Code lives in `frontend/` and
`backend/`; `README.md` is the user-facing setup guide.

## Stack and constraints

- Frontend: plain HTML/CSS/JS, **no build step, no npm, no framework**. Leaflet for maps (CDN).
  Served by `frontend/server.py`, which generates `/js/config.js` from env vars.
- Backend: `backend/server.py`, a JSON API over Neon (Postgres) through the Neon Data API, using an
  anonymous Neon Auth token (never the database password). Posting an event requires
  signing in (Neon Auth: email/password or Google); browsing and the contact form do not.
- Pipeline: Python, **stdlib only** (no pip dependencies).
- UI text is Hebrew, `dir="rtl"`. Keep new UI strings in Hebrew and layouts RTL-safe.
- The path contains Hebrew and spaces: quote it in shell commands.

## Run

```bash
python backend/server.py    # :8000 (set ALLOWED_ORIGINS=http://localhost:8765)
python frontend/server.py   # :8765
```

`.claude/launch.json` configs `backend` and `frontend` do the same. Without `NEON_DATA_API_URL` /
`NEON_AUTH_URL` the app runs in demo mode (`backend/data/events.json`, submissions are not stored).

Tests: `python backend/tests/test_api.py` and `python -m unittest discover backend/pipeline/tests`.

## Layout

| Path | Role |
|---|---|
| `frontend/public/index.html` | Single page; hash routes `#/` (list + map), `#/event/<id>`, `#/post`, `#/contact`, `#/accessibility` |
| `frontend/public/js/data.js` | `GatherData`: `loadEvents`, `loadVenues`, `submitPrivate`, `submitContact` (call the backend) |
| `frontend/public/js/auth.js` | `GatherAuth`: sign-in through Neon Auth; only posting needs an account |
| `frontend/public/js/dates.js`, `app.js`, `a11y.js` | Date helpers; UI, filters, map, forms, router; accessibility menu |
| `frontend/public/js/contact-info.js` | Contact shown on the contact page and in the accessibility statement |
| `backend/server.py` | `/health`, `GET /api/events`, `GET /api/venues`, `POST /api/events`, `POST /api/contact` |
| `backend/data/` | `events.json` (demo mode), `venues.json` (`name`, `aliases`, `address`, `lat`, `lng`; copied to the Neon `venues` table by `publish.py`, read-only for visitors) |
| `backend/neon/schema.sql` | `events` and `contact_messages` tables, RLS policies, column grants |
| `backend/pipeline/` | `sources.json`, `fetch.py`, `run.py`, `common.py`, `process.py`, `publish.py`, `make_sample.py`; output in `pipeline/out/` (ignored by git) |
| `.claude/commands/collect.md` | `/collect [date] [source ids]`: extraction step, reads page snapshots, writes `pipeline/out/raw-<date>.json` |

## Data model (`events`)

Columns: `id, title, description, start_time, end_time, venue_name, address, lat, lng,
source_url, source_name, origin, is_free, price_text, payment_link, status, dedup_key,
poster_contact, created_at, audiences`.

- `origin`: `collected` (pipeline) | `private` (user-submitted form).
- `audiences`: `text[]` of `adults` | `students` | `family` | `parents_kids`; NULL = not classified.
- `status`: `draft` | `active` | `cancelled` | `past`. Only `active` is shown.
- `dedup_key` = `normalize(title)|YYYY-MM-DD|normalize(venue)` (see `common.dedup_key`), unique.
- Times are ISO with Israel offset (`+02:00` / `+03:00`, see `common.to_iso`).
- Sample rows in `events.json` carry `"sample": true` (shown with a "דוגמה" badge); there is no
  such DB column, so strip it before sending to Neon.

## Security rules (do not weaken)

- Visitors (`anonymous` and `authenticated` roles) may SELECT only `status='active'` rows and **never
  `poster_contact`**; `PUBLIC_COLS` in `backend/server.py` must stay in sync with the SELECT grant in `schema.sql`.
- Only signed-in users may INSERT events, only `origin='private'`, `status='draft'`, and only the columns
  `clean_submission` builds. A new form field must be added there and to the INSERT grant.
- Inserts use `Prefer: return=minimal` (visitors cannot read back drafts).
- No visitor UPDATE/DELETE. Drafts are approved by a team member in the Neon Console Tables page
  (`status` → `active`).
- `DATABASE_URL` is used only by `pipeline/publish.py`, from the local environment (env var or
  `backend/pipeline/.env`, which git ignores) or from the repository secret in
  `.github/workflows/collect.yml` (finish step only, never the Claude step). Never put it in the frontend, the
  backend service's variables, or anything committed.
- `contact_messages`: visitors may INSERT only `name, contact, topic, message`; no visitor
  SELECT/UPDATE/DELETE. The team reads it in the Neon Console and sets `handled`.
- Render untrusted text with `esc()` and links through `safeUrl()` in `app.js`.

## Pipeline

Run by hand by the team member who collects (no scheduled task; only step 2 uses Claude usage;
see `README.md`). The same three steps can be started by hand from GitHub Actions (`collect.yml`),
which publishes the clean events to Neon:

1. `python backend/pipeline/run.py fetch` → `fetch.py` downloads every `enabled` source in
   `sources.json` into `pipeline/out/pages/<date>/<id>.txt` (links kept as `[link: URL]`, JSON-LD
   events appended) and marks which changed since the last run (`pages/state.json`).
   It obeys robots.txt and `Crawl-delay` (the Cinematheque asks for 180 s, so a run takes ~20 min),
   and identifies itself honestly (`fetch.USER_AGENT`). A site that blocks it gets `enabled: false`
   with the reason in `notes`; never work around a block.
2. `/collect` → Claude reads the changed snapshots only and writes `pipeline/out/raw-<date>.json`.
   Precision over recall: every field must be stated by the page; `source_text` is copied verbatim
   (several quotes from one page joined with ` … `); never invent fields.
3. `python backend/pipeline/run.py finish` → `process.py --pages` (rejects any `source_text` not found
   in the snapshots, checks title/date/time/venue against it, matches venues, builds `dedup_key`),
   then `publish.py --only-clean`: events with no review flags go live; the rest go to
   `pipeline/out/review-<date>.json`. Writes `pipeline/out/report-<date>.md`.

Held events: check them, fix or delete, then `python backend/pipeline/publish.py <review file>`.
New source: add it to `sources.json` (with `notes` on how its page shows dates/times/venue,
`url_pattern` + `days_ahead` for day-by-day pages, `follow` for list pages that link to detail
pages, `trim` to keep only the part of each page that lists events: `/collect` costs Claude usage
per character read; options are documented in `fetch.trim_text`). A `url` that returns JSON (a
site's own event-list file) is used only for its links, which `follow` then fetches) and its venue to `data/venues.json`. A `trim` marker that stops matching keeps
the page whole and is reported in the manifest's `errors`. Tests: `python -m unittest discover backend/pipeline/tests`.

`python backend/pipeline/make_sample.py` adds sample events; `--clear` removes them.

Pipeline scripts call `common.utf8_stdout()` so Hebrew prints on the Windows console, and write
JSON with `ensure_ascii=False` (real Hebrew, not `\u05..` escapes).

## Deployment

Each folder has a `Dockerfile`; deploy as two Railway services, `frontend` (root `/frontend`,
variables `API_URL`, `NEON_AUTH_URL`) and `backend` (root `/backend`, variables `NEON_DATA_API_URL`, `NEON_AUTH_URL`,
`ALLOWED_ORIGINS`). Optional backend variables `CONTACT_WEBHOOK_URL` and `CONTACT_WEBHOOK_SECRET` email
contact messages through `backend/email/contact-mail.gs` (never commit their values). `dev` branch → dev environment, `main` → production.
