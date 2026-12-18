"""M4 acceptance tests (proposal section 8): alerts go to Lei only, the heartbeat reports
success or failure, one run at a time, a crash becomes an alert."""
import fcntl
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from car_assistant import config, main as entry
from car_assistant.fetch import Response
from tests.helpers import FakeFetcher, day, records

LEI, USER = "lei@example.com", "user@example.com"
HB = "https://hc-ping.example/abc"


class FakeSMTP:
    sent: list = []
    fail_for_user = False

    def __init__(self, host, port, timeout=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self, user, password):
        pass

    def send_message(self, msg):
        if FakeSMTP.fail_for_user and USER in msg["To"]:
            raise OSError("552 message rejected")
        FakeSMTP.sent.append(msg)


class BrokenSMTP(FakeSMTP):
    def login(self, user, password):
        raise OSError("535 bad credentials")


class Pings:
    def __init__(self):
        self.urls = []

    def __call__(self, req, timeout=None):
        self.urls.append(req.full_url)
        return mock.MagicMock()


class NotFound:
    """A wrong domain: every page is 404."""

    def get(self, url):
        return Response(404, "")


class Ops(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        env = d / ".env"
        env.write_text("GMAIL_APP_PASSWORD=abcd efgh ijkl mnop\n")
        env.chmod(0o600)
        self.cfg_path = d / "config.yaml"
        self.cfg_path.write_text(yaml.safe_dump({
            "email": {"to": [USER], "alert_to": [LEI], "from": "inventory@example.com"},
            "heartbeat_url": HB,
            "salesperson": {"phone_text": "604-000-0001"},
            "paths": {"db": str(d / "car.db"), "env": str(env), "lock": str(d / "run.lock"),
                      "evidence_dir": str(d / "evidence"), "photo_dir": str(d / "photos"),
                      "preview": str(d / "preview")},
        }))
        FakeSMTP.sent, FakeSMTP.fail_for_user = [], False
        self.pings = Pings()
        self.recs = records()
        self.go(day(0), "--bootstrap")
        FakeSMTP.sent.clear()
        self.pings.urls.clear()

    def tearDown(self):
        self.tmp.cleanup()

    def go(self, when, *flags, fetcher=None, smtp=FakeSMTP):
        with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
            return entry.main(["--config", str(self.cfg_path), "--no-photos", *flags],
                              fetcher=fetcher or FakeFetcher(self.recs), smtp_factory=smtp,
                              opener=self.pings, now=when)

    def to(self, who):
        return [m for m in FakeSMTP.sent if who in m["To"]]

    def test_wrong_domain_alerts_lei_only(self):
        code = self.go(day(1), fetcher=NotFound())
        self.assertEqual(code, entry.EXIT_ABNORMAL)
        self.assertEqual(self.to(USER), [])
        [msg] = FakeSMTP.sent
        self.assertEqual(msg["To"], LEI)
        self.assertIn("abnormal run", msg["Subject"])
        self.assertIn("HTTP 404", msg.get_content())
        self.assertEqual(self.pings.urls, [HB + "/fail"])

    def test_normal_day_emails_the_user_and_pings_success(self):
        self.recs = self.recs[1:]          # an ordinary day: no alerts
        code = self.go(day(1))
        self.assertEqual(code, entry.EXIT_OK)
        self.assertTrue(self.to(USER))
        self.assertEqual(self.to(LEI), [])
        self.assertEqual(self.pings.urls, [HB])

    def test_alerts_on_a_good_day_reach_lei_and_the_run_still_counts_as_healthy(self):
        self.recs[0]["sell_price"] = 1     # placeholder price -> alert, but the run is fine
        code = self.go(day(1))
        self.assertEqual(code, entry.EXIT_OK)
        self.assertTrue(self.to(USER))
        [msg] = self.to(LEI)
        self.assertIn("placeholder", msg.get_content())
        self.assertNotIn(USER, msg["To"])
        self.assertEqual(self.pings.urls, [HB])

    def test_crash_becomes_an_alert_with_the_traceback(self):
        with mock.patch.object(entry, "run", side_effect=KeyError("vehiclesData3")):
            code = self.go(day(1))
        self.assertEqual(code, entry.EXIT_ERROR)
        [msg] = FakeSMTP.sent
        self.assertEqual(msg["To"], LEI)
        self.assertIn("run crashed", msg["Subject"])
        self.assertIn("KeyError", msg.get_content())
        self.assertEqual(self.pings.urls, [HB + "/fail"])

    def test_failed_delivery_alerts_lei_and_pings_fail(self):
        FakeSMTP.fail_for_user = True
        code = self.go(day(1))
        self.assertEqual(code, entry.EXIT_ERROR)
        [msg] = FakeSMTP.sent
        self.assertIn("delivery failed", msg["Subject"])
        self.assertEqual(self.pings.urls, [HB + "/fail"])

    def test_when_gmail_is_down_the_heartbeat_still_reports_failure(self):
        code = self.go(day(1), smtp=BrokenSMTP)
        self.assertEqual(code, entry.EXIT_ERROR)
        self.assertEqual(FakeSMTP.sent, [])
        self.assertEqual(self.pings.urls, [HB + "/fail"])

    def test_second_run_exits_while_one_is_in_progress(self):
        lock = open(Path(self.tmp.name) / "run.lock", "w")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            self.assertEqual(self.go(day(1)), entry.EXIT_LOCKED)
        finally:
            lock.close()
        self.assertEqual(FakeSMTP.sent, [])
        self.assertEqual(self.pings.urls, [])

    def test_dry_run_neither_alerts_nor_pings(self):
        self.go(day(1), "--dry-run", fetcher=NotFound())
        self.assertEqual(FakeSMTP.sent, [])
        self.assertEqual(self.pings.urls, [])

    def test_no_heartbeat_url_means_no_ping(self):
        c = yaml.safe_load(self.cfg_path.read_text())
        c["heartbeat_url"] = ""
        self.cfg_path.write_text(yaml.safe_dump(c))
        self.go(day(1))
        self.assertEqual(self.pings.urls, [])


class Templates(unittest.TestCase):
    def test_service_finds_the_shipped_templates_from_another_directory(self):
        import os
        with tempfile.TemporaryDirectory() as d:
            old = os.getcwd()
            os.chdir(d)
            try:
                c = config.load(None)
            finally:
                os.chdir(old)
        self.assertTrue((Path(c["paths"]["templates_dir"]) / "mapping.yaml").exists())


if __name__ == "__main__":
    unittest.main()
