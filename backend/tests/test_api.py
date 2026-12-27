"""Run:  python backend/tests/test_api.py"""
import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402

ORIGIN = "http://front.test"


def submission(**extra):
    start = datetime.now(timezone.utc) + timedelta(days=2)
    body = {"title": "ג'אם בסלון", "description": "ערב פתוח", "address": "נחלאות",
            "poster_contact": "050-0000000", "start_time": start.isoformat(),
            "end_time": None, "lat": 31.78, "lng": 35.21, "is_free": True}
    body.update(extra)
    return body


class CleanTest(unittest.TestCase):
    def test_status_and_origin_are_forced(self):
        row = server.clean_submission(submission(status="active", origin="collected", id="x", user_id="y"))
        self.assertEqual((row["status"], row["origin"]), ("draft", "private"))
        self.assertNotIn("id", row)
        self.assertNotIn("user_id", row)

    def test_audiences(self):
        row = server.clean_submission(submission(audiences=["family", "adults", "family"]))
        self.assertEqual(row["audiences"], ["adults", "family"])
        self.assertIsNone(server.clean_submission(submission())["audiences"])
        for bad in (["seniors"], "adults"):
            with self.assertRaises(ValueError):
                server.clean_submission(submission(audiences=bad))

    def test_rejects_bad_input(self):
        for bad in ({"title": ""}, {"title": "א" * 121}, {"payment_link": "javascript:alert(1)"},
                    {"start_time": "2020-01-01T10:00:00+02:00"}, {"start_time": "2999-01-01T10:00:00"},
                    {"lat": "31"}, {"lng": 500}, {"poster_contact": None}):
            with self.assertRaises(ValueError, msg=bad):
                server.clean_submission(submission(**bad))


class HttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for name in ("NEON_DATA_API_URL", "NEON_AUTH_URL"):
            os.environ.pop(name, None)
        os.environ["ALLOWED_ORIGINS"] = ORIGIN
        server.Handler.log_message = lambda *a: None
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def call(self, path, body=None, origin=ORIGIN):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, headers={"Origin": origin})
        try:
            with urllib.request.urlopen(req) as res:
                return res.status, dict(res.headers), json.loads(res.read())
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), json.loads(err.read())

    def test_get(self):
        self.assertEqual(self.call("/health")[2], {"ok": True, "mode": "demo"})
        status, headers, events = self.call("/api/events")
        self.assertEqual(status, 200)
        self.assertTrue(all(e["status"] == "active" and "poster_contact" not in e for e in events))
        self.assertEqual(headers["Access-Control-Allow-Origin"], ORIGIN)
        self.assertTrue(self.call("/api/venues")[2])
        self.assertEqual(self.call("/server.py")[0], 404)

    def test_other_origin_gets_no_cors(self):
        self.assertNotIn("Access-Control-Allow-Origin", self.call("/health", origin="http://evil.test")[1])

    def test_post(self):
        self.assertEqual(self.call("/api/events", submission())[0], 201)
        self.assertEqual(self.call("/api/events", submission(title=""))[0], 400)

    def test_post_needs_token_in_neon_mode(self):
        os.environ["NEON_DATA_API_URL"] = os.environ["NEON_AUTH_URL"] = "http://127.0.0.1:1"
        try:
            self.assertEqual(self.call("/api/events", submission())[0], 401)
        finally:
            del os.environ["NEON_DATA_API_URL"], os.environ["NEON_AUTH_URL"]

    def test_contact(self):
        msg = {"name": "דנה", "contact": "dana@example.com", "topic": "bug", "message": "א" * 2000}
        self.assertEqual(self.call("/api/contact", msg)[0], 201)
        self.assertEqual(self.call("/api/contact", dict(msg, topic="x"))[0], 400)
        self.assertEqual(self.call("/api/contact", dict(msg, message=""))[0], 400)
        self.assertNotIn("handled", server.clean_contact(dict(msg, handled=True)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
