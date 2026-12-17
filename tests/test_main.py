"""Offline CLI checks using a real SQLite database and email template."""
import io
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

from car_assistant.main import main
from tests.helpers import listing_html, records


class OfflineCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.db = root / "inventory.db"
        self.preview = root / "out" / "preview.html"
        self.config = root / "config.yaml"
        self.listing = root / "cars.html"
        self.cars = records()[:12]
        self.listing.write_text(listing_html(self.cars), encoding="utf-8")
        self.config.write_text(yaml.safe_dump({"paths": {
            "db": str(self.db), "preview": str(self.preview),
            "photo_dir": str(root / "photos"), "env": str(root / ".env"),
            "evidence_dir": str(root / "evidence"),
        }}), encoding="utf-8")
        self.send = self.enterContext(patch("car_assistant.mailer.send"))
        self.http = self.enterContext(patch("car_assistant.main.HttpFetcher"))

    def tearDown(self):
        self.send.assert_not_called()
        self.http.assert_not_called()

    def invoke(self, *args):
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()
        with redirect_stdout(self.stdout), redirect_stderr(self.stderr):
            return main(["--config", str(self.config), "--listing-file", str(self.listing), *args])

    def snapshot(self):
        with closing(sqlite3.connect(self.db)) as conn:
            return list(conn.iterdump())

    def test_baseline_required_and_cannot_be_replaced(self):
        self.assertEqual(self.invoke(), 1)
        self.assertIn("--bootstrap", self.stderr.getvalue())
        self.assertEqual(self.invoke("--bootstrap"), 0)
        self.assertIn("12 cars", self.stdout.getvalue())
        before = self.snapshot()
        self.assertEqual(self.invoke("--bootstrap"), 1)
        self.assertIn("already exists", self.stderr.getvalue())
        self.assertEqual(self.snapshot(), before)

    def test_dry_run_without_baseline_does_not_create_database(self):
        self.assertFalse(self.db.exists())
        self.assertEqual(self.invoke("--dry-run"), 1)
        self.assertIn("--bootstrap", self.stderr.getvalue())
        self.assertFalse(self.db.exists(), "--dry-run created the database on disk")

    def test_preview_renders_price_change_without_persisting_it(self):
        self.assertEqual(self.invoke("--bootstrap"), 0)
        before = self.snapshot()
        self.cars[2]["sell_price"] -= 1000
        self.listing.write_text(listing_html(self.cars), encoding="utf-8")
        self.assertEqual(self.invoke("--dry-run"), 0)
        html = self.preview.read_text(encoding="utf-8")
        self.assertIn("降价", html)
        self.assertIn(str(self.cars[2]["stock_NO"]), html)
        self.assertEqual(self.snapshot(), before)

    def test_malformed_listing_returns_two_and_no_preview(self):
        self.assertEqual(self.invoke("--bootstrap"), 0)
        self.listing.write_text("<html>maintenance</html>", encoding="utf-8")
        before = self.snapshot()
        self.assertEqual(self.invoke("--dry-run"), 2)
        self.assertIn("ALERT:", self.stderr.getvalue())
        self.assertFalse(self.preview.exists())
        self.assertEqual(self.snapshot(), before)
