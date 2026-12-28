import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import polish  # noqa: E402
from common import write_json  # noqa: E402

SOURCE = {"id": "a1", "title": "ג'אם על הגג",
          "description": "מביאים כלי נגינה. מתחילים ב-20:00, פרטים ב-https://example.com/jam."}
GOOD = "ג'אם פתוח על הגג מ-20:00. הביאו כלי נגינה. פרטים: https://example.com/jam"


class CheckTests(unittest.TestCase):
    def test_accepts_a_rewrite_that_keeps_the_details(self):
        self.assertIsNone(polish.check(SOURCE, GOOD))

    def test_rejects_empty_long_lost_and_invented(self):
        self.assertEqual(polish.check(SOURCE, "  "), "empty")
        self.assertEqual(polish.check(SOURCE, "א" * 601), "too long")
        self.assertEqual(polish.check(SOURCE, "ג'אם פתוח על הגג."), "lost a number, link or email")
        self.assertEqual(polish.check(SOURCE, GOOD + " עלות 40 ₪"), "added a number, link or email")


class ApplyTests(unittest.TestCase):
    def test_saves_only_checked_texts_of_known_events(self):
        calls = []

        def fake_sql(url, query, params=()):
            calls.append(params)
            return {"rowCount": 1}

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(polish, "DIR", Path(tmp)), \
                mock.patch.object(polish, "_sql", fake_sql):
            write_json(Path(tmp) / "in.json", [SOURCE, {**SOURCE, "id": "a2"}])
            write_json(Path(tmp) / "out.json", [
                {"id": "a1", "description": GOOD},
                {"id": "a2", "description": "בלי פרטים"},
                {"id": "unknown", "description": GOOD},
            ])
            self.assertEqual(polish.apply("postgres://x"), 1)
        self.assertEqual(calls, [[GOOD, "a1", SOURCE["description"]]])

    def test_missing_column_warns_instead_of_failing(self):
        def fake_sql(url, query, params=()):
            raise SystemExit('Neon 400: column "original_description" does not exist')

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(polish, "DIR", Path(tmp)), \
                mock.patch.object(polish, "_sql", fake_sql):
            self.assertEqual(polish.fetch("postgres://x"), 0)


if __name__ == "__main__":
    unittest.main()
