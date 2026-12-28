"""Gather backend API (stdlib only).

Endpoints:
    GET  /health        -> {"ok": true, "mode": "neon" | "demo"}
    GET  /api/events    -> active upcoming events
    GET  /api/venues    -> known venues
    POST /api/events    -> private event submission (signed-in users, saved as draft)
    POST /api/contact   -> contact form message (write only)

Environment:
    NEON_DATA_API_URL, NEON_AUTH_URL   both set = Neon mode, otherwise demo mode (data/events.json)
    ALLOWED_ORIGINS                    comma-separated frontend origins allowed by CORS
    PORT                               default 8000
    CONTACT_WEBHOOK_URL, CONTACT_WEBHOOK_SECRET
                                       optional: email contact messages through email/contact-mail.gs

The backend holds no database password. It calls the Neon Data API with the visitor's
(anonymous) or signed-in user's token, so row-level security in neon/schema.sql still applies.
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
MAX_BODY = 20_000
# Must stay in sync with the SELECT grant in neon/schema.sql (never poster_contact).
PUBLIC_COLS = ("id,title,description,start_time,end_time,venue_name,address,lat,lng,"
               "source_url,source_name,origin,is_free,price_text,payment_link,status,dedup_key,audiences")
# field -> max length, for the text fields a visitor may send
TEXT_FIELDS = {"title": 120, "description": 600, "address": 160, "venue_name": 160,
               "price_text": 40, "payment_link": 500, "poster_contact": 120}
REQUIRED = ("title", "description", "address", "poster_contact")
AUDIENCES = ("adults", "students", "family", "parents_kids")

_token_lock = threading.Lock()
_token = {"value": None, "expires": 0.0}


def config():
    data_url = os.environ.get("NEON_DATA_API_URL", "").rstrip("/")
    auth_url = os.environ.get("NEON_AUTH_URL", "").rstrip("/")
    origins = {o.strip().rstrip("/") for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()}
    return data_url, auth_url, origins


def neon_mode():
    data_url, auth_url, _ = config()
    return bool(data_url and auth_url)


def anonymous_token(force=False):
    """Short-lived visitor JWT from Neon Auth, cached."""
    with _token_lock:
        if force or not _token["value"] or time.time() >= _token["expires"]:
            _, auth_url, _ = config()
            with urllib.request.urlopen(f"{auth_url}/token/anonymous", timeout=20) as res:
                _token["value"] = json.load(res)["token"]
            _token["expires"] = time.time() + 50 * 60
        return _token["value"]


def data_api(path, token, body=None):
    data_url, _, _ = config()
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Prefer"] = "return=minimal"   # visitors cannot read back drafts
    req = urllib.request.Request(data_url + path, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=20) as res:
        raw = res.read()
    return json.loads(raw) if raw else None


def load_events():
    if not neon_mode():
        rows = json.loads((DATA / "events.json").read_text(encoding="utf-8-sig"))
        return [e for e in rows if e.get("status") == "active"]
    since = (datetime.now(timezone.utc) - timedelta(hours=12)).isoformat()
    path = (f"/events?select={PUBLIC_COLS}&status=eq.active"
            f"&start_time=gte.{urllib.parse.quote(since)}&order=start_time.asc")
    return as_visitor(path)


def load_venues():
    """Known venues from Neon; the file in demo mode, or if the table is missing or empty."""
    if neon_mode():
        try:
            rows = as_visitor("/venues?select=name,aliases,address,lat,lng&order=position.asc,name.asc")
            if rows:
                return rows
        except (OSError, ValueError, KeyError) as err:
            print(f"venues from Neon failed: {type(err).__name__}", file=sys.stderr, flush=True)
    return json.loads((DATA / "venues.json").read_text(encoding="utf-8-sig"))


def _parse_time(value):
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else None


def clean_submission(body):
    """Return the row to insert, or raise ValueError. Unknown fields are dropped."""
    if not isinstance(body, dict):
        raise ValueError("expected a JSON object")
    row = {}
    for name, limit in TEXT_FIELDS.items():
        value = body.get(name)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{name}: must be text")
        value = (value or "").strip() or None
        if value and len(value) > limit:
            raise ValueError(f"{name}: too long")
        if name in REQUIRED and not value:
            raise ValueError(f"{name}: required")
        row[name] = value
    if row["payment_link"] and not row["payment_link"].lower().startswith(("http://", "https://")):
        raise ValueError("payment_link: must be an http(s) URL")

    start = _parse_time(body.get("start_time"))
    if not start:
        raise ValueError("start_time: ISO time with offset required")
    if start <= datetime.now(timezone.utc):
        raise ValueError("start_time: must be in the future")
    row["start_time"] = body["start_time"]
    row["end_time"] = None
    if body.get("end_time"):
        end = _parse_time(body["end_time"])
        if not end or end < start:
            raise ValueError("end_time: invalid")
        row["end_time"] = body["end_time"]

    for name, limit in (("lat", 90), ("lng", 180)):
        value = body.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not -limit <= value <= limit:
            raise ValueError(f"{name}: invalid")
        row[name] = value

    audiences = body.get("audiences") or []
    if not isinstance(audiences, list) or any(a not in AUDIENCES for a in audiences):
        raise ValueError("audiences: unknown")
    row["audiences"] = [a for a in AUDIENCES if a in audiences] or None

    row["is_free"] = body.get("is_free") is not False
    row["origin"] = "private"   # never taken from the client
    row["status"] = "draft"
    return row


CONTACT_FIELDS = {"name": (1, 80), "contact": (3, 120), "message": (1, 2000)}
TOPICS = ("general", "suggestion", "bug", "accessibility", "event")


def clean_contact(body):
    """Return the contact_messages row to insert, or raise ValueError."""
    if not isinstance(body, dict):
        raise ValueError("expected a JSON object")
    row = {}
    for name, (low, high) in CONTACT_FIELDS.items():
        value = body.get(name)
        value = value.strip() if isinstance(value, str) else ""
        if not low <= len(value) <= high:
            raise ValueError(f"{name}: invalid length")
        row[name] = value
    topic = body.get("topic", "general")
    if topic not in TOPICS:
        raise ValueError("topic: unknown")
    row["topic"] = topic
    return row


def as_visitor(path, body=None):
    """Call the Data API with the anonymous token, refreshing it once if expired."""
    try:
        return data_api(path, anonymous_token(), body)
    except urllib.error.HTTPError as err:
        if err.code != 401:
            raise
        return data_api(path, anonymous_token(force=True), body)


def email_contact(row):
    """Send a saved contact message to the mail script. Failures are only logged: the row is stored."""
    url = os.environ.get("CONTACT_WEBHOOK_URL", "")
    secret = os.environ.get("CONTACT_WEBHOOK_SECRET", "")
    if not url.startswith("https://") or not secret:
        return
    data = json.dumps(dict(row, secret=secret), ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            answer = res.read(100).strip()
        if answer != b"ok":
            print("contact email: the script did not answer ok", file=sys.stderr, flush=True)
    except (OSError, ValueError) as err:
        print(f"contact email failed: {type(err).__name__}", file=sys.stderr, flush=True)


POST_ROUTES = {"/api/events": ("/events", clean_submission),
               "/api/contact": ("/contact_messages", clean_contact)}


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def _send(self, status, payload=None):
        body = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        origin = self.headers.get("Origin")
        if origin and origin in config()[2]:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Vary", "Origin")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if payload is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._send(204)

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        try:
            if path == "/health":
                self._send(200, {"ok": True, "mode": "neon" if neon_mode() else "demo"})
            elif path == "/api/events":
                self._send(200, load_events())
            elif path == "/api/venues":
                self._send(200, load_venues())
            else:
                self._send(404, {"error": "not found"})
        except (OSError, ValueError, KeyError) as err:   # URLError/HTTPError are OSErrors
            self.log_error("GET %s failed: %r", path, err)
            self._send(502, {"error": "upstream error"})

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if path not in POST_ROUTES:
            return self._send(404, {"error": "not found"})
        table, clean = POST_ROUTES[path]
        token = None
        if table == "/events" and neon_mode():       # posting an event needs an account
            auth = self.headers.get("Authorization", "")
            token = auth[7:].strip() if auth.startswith("Bearer ") else ""
            if not token:
                return self._send(401, {"error": "sign in required"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                return self._send(413 if length > MAX_BODY else 400, {"error": "bad body size"})
            row = clean(json.loads(self.rfile.read(length).decode("utf-8")))
        except (ValueError, UnicodeDecodeError) as err:
            return self._send(400, {"error": str(err)})
        if not neon_mode():
            return self._send(201, {"demo": True})   # nothing is stored in demo mode
        try:
            if token:
                data_api(table, token, row)
            else:
                as_visitor(table, row)
        except urllib.error.HTTPError as err:
            self.log_error("insert failed: %s %s", err.code, err.read()[:500])
            if token and err.code in (401, 403):
                return self._send(401, {"error": "sign in required"})
            return self._send(502, {"error": "upstream error"})
        except (OSError, ValueError, KeyError) as err:
            self.log_error("insert failed: %r", err)
            return self._send(502, {"error": "upstream error"})
        if table == "/contact_messages":   # in the background: the visitor does not wait for the mail
            threading.Thread(target=email_contact, args=(row,), daemon=True).start()
        self._send(201, {"demo": False})


def main():
    port = int(os.environ.get("PORT", "8000"))
    print(f"Gather backend on :{port} ({'neon' if neon_mode() else 'demo'} mode)", file=sys.stderr, flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
