"""M3 acceptance tests (proposal section 8) and the email rules in 7.2 and 7.7."""
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from car_assistant import mailer
from car_assistant.posts import Builder, Post
from car_assistant.run import DELISTED, NEW, PRICE_DROP, SOLD, Event, RunResult, run
from tests.helpers import FakeFetcher, cfg, day, db, new_record, records


class FakeSMTP:
    sent = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self, user, password):
        self.user = user

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)


def email_cfg(c):
    c["email"]["to"] = ["lei@example.com"]
    c["email"]["from"] = "inventory@example.com"
    return c


class Base(unittest.TestCase):
    def setUp(self):
        FakeSMTP.sent = []
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = email_cfg(cfg())
        self.cfg["paths"]["photo_dir"] = self.tmp.name
        self.conn = db()
        self.recs = records()
        self.fetcher = FakeFetcher(self.recs)
        self.b = Builder(self.cfg, None, photos=False)
        os.environ["GMAIL_APP_PASSWORD"] = "test-password"
        self.deliver = mailer.make_deliver(self.cfg, self.b.general_replies(), smtp_factory=FakeSMTP)
        run(self.conn, self.fetcher, self.cfg, day(0), bootstrap=True)

    def tearDown(self):
        os.environ.pop("GMAIL_APP_PASSWORD", None)
        self.tmp.cleanup()

    def go(self, when, recs=None, **kw):
        if recs is not None:
            self.fetcher.set(recs)
        kw.setdefault("deliver", self.deliver)
        kw.setdefault("build", self.b)
        return run(self.conn, self.fetcher, self.cfg, when, **kw)


class SendRules(Base):
    def test_same_day_rerun_sends_no_second_email(self):
        r1 = self.go(day(1))
        self.assertTrue(r1.delivered)
        added = new_record(self.recs[0], 900020, "TESTVIN0000000020")
        r2 = self.go(day(1).replace(hour=20), self.recs + [added])   # same local date
        self.assertFalse(r2.delivered)
        self.assertEqual(len(FakeSMTP.sent), 1)
        self.assertTrue(any("already sent" in a for a in r2.alerts))
        r3 = self.go(day(2))                                          # the new car is still pending
        self.assertEqual([e.kind for e in r3.events], [NEW])

    def test_force_send_resends_the_same_day(self):
        self.go(day(1))
        r = self.go(day(1).replace(hour=20), force_send=True)
        self.assertTrue(r.delivered)
        self.assertEqual(len(FakeSMTP.sent), 2)

    def test_send_failure_commits_nothing(self):
        def broken(host, port, timeout=None):
            raise OSError("Gmail down")
        deliver = mailer.make_deliver(self.cfg, self.b.general_replies(), smtp_factory=broken)
        added = new_record(self.recs[0], 900021, "TESTVIN0000000021")
        r = self.go(day(1), self.recs + [added], deliver=deliver)
        self.assertFalse(r.delivered)
        picked = self.conn.execute("SELECT COUNT(*) FROM vehicles WHERE last_picked IS NOT NULL").fetchone()[0]
        self.assertEqual(picked, 0)                                   # pick rotation not advanced
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM sends").fetchone()[0], 0)
        r = self.go(day(2))
        self.assertEqual([e.kind for e in r.events], [NEW])

    def test_missing_config_or_password_fails_safely(self):
        os.environ.pop("GMAIL_APP_PASSWORD")
        self.cfg["paths"]["env"] = str(Path(self.tmp.name) / "no.env")
        deliver = mailer.make_deliver(self.cfg, {}, smtp_factory=FakeSMTP)
        r = self.go(day(1), deliver=deliver)
        self.assertFalse(r.delivered)
        self.assertTrue(any("GMAIL_APP_PASSWORD" in a for a in r.alerts))

    def test_env_file_is_read_and_loose_permissions_are_flagged(self):
        env = Path(self.tmp.name) / ".env"
        env.write_text("# secrets\nGMAIL_APP_PASSWORD='abcd efgh'\n")
        os.chmod(env, 0o644)
        values, warnings = mailer.load_env(env)
        self.assertEqual(values["GMAIL_APP_PASSWORD"], "abcd efgh")
        self.assertTrue(warnings)
        os.chmod(env, 0o600)
        self.assertEqual(mailer.load_env(env)[1], [])

    def test_no_change_day_can_skip_the_email(self):
        self.cfg["email"]["send_when_no_change"] = False
        r = self.go(day(1))
        self.assertFalse(r.delivered)
        self.assertEqual(FakeSMTP.sent, [])


class Picks(Base):
    def test_three_picks_rotate_and_advance_only_with_a_send(self):
        r1 = self.go(day(1))
        self.assertEqual(len(r1.picks), 3)
        r2 = self.go(day(2))
        first, second = {k for k, _ in r1.picks}, {k for k, _ in r2.picks}
        self.assertFalse(first & second)
        dates = {row[0] for row in self.conn.execute("SELECT last_picked FROM vehicles WHERE last_picked IS NOT NULL")}
        self.assertEqual(dates, {"2026-12-18", "2026-12-19"})

    def test_cars_in_todays_changes_are_not_picks(self):
        recs = records()
        recs[-1]["sell_price"] -= 1000            # the oldest car drops in price
        r = self.go(day(1), recs)
        changed = {e.car["key"] for e in r.events}
        self.assertTrue(changed)
        self.assertFalse(changed & {k for k, _ in r.picks})


def jpeg(path: Path, size: int) -> Path:
    path.write_bytes(b"\xff\xd8" + b"x" * (size - 2))
    return path


class Attachments(unittest.TestCase):
    """The 17MB cap (7.7): overflow cars get the cover only, the rest follow next time."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.cfg = cfg()
        self.cfg["posts"]["max_attach_mb"] = 25 / 1024   # 25 KB cap, 1 KB photos below
        patcher = mock.patch.object(mailer, "photo_bytes", lambda p, edge: (p.read_bytes(), True))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def photos(self, name, n):
        d = self.dir / name
        d.mkdir()
        return [jpeg(d / f"{i:02d}.jpg", 1024) for i in range(1, n + 1)]

    def event(self, key, stock, n):
        post = Post("xhs", "mp", [], {}, self.photos(stock, n), None, f"car {key}", stock)
        return Event(NEW, {"key": key, "stock_no": stock, "listing_id": key}, new_price=1000, post=post)

    def test_overflow_gets_cover_only_and_is_owed(self):
        result = RunResult("normal", "2026-12-18", events=[self.event(1, "A1", 9), self.event(2, "B2", 9),
                                                          self.event(3, "C3", 9)])
        plan = mailer.plan_attachments(result, self.cfg)
        names = [n for n, _ in plan.files]
        self.assertEqual(names[:9], [f"A1_{i}.jpg" for i in range(1, 10)])
        self.assertEqual(names[9:18], [f"B2_{i}.jpg" for i in range(1, 10)])
        self.assertEqual(names[18:], ["C3_1.jpg"])                     # cover only
        self.assertEqual(plan.owed, {3})
        self.assertIn("明天补发", plan.notes[("event", 2)])
        self.assertLessEqual(plan.total, 25 * 1024)

    def test_owed_photos_are_sent_next_time_numbered_from_2(self):
        paths = self.photos("C3", 9)[1:]
        result = RunResult("normal", "2026-12-19", owed=[(3, "car 3", "C3", paths)])
        plan = mailer.plan_attachments(result, self.cfg)
        self.assertEqual([n for n, _ in plan.files], [f"C3_{i}.jpg" for i in range(2, 10)])
        self.assertEqual(plan.sent, {3})
        self.assertEqual(plan.owed, set())

    def test_picks_come_last_and_are_never_owed(self):
        pick = Post("xhs", "mp", [], {}, self.photos("P9", 3), None, "pick", "P9")
        result = RunResult("normal", "2026-12-18", events=[self.event(1, "A1", 9), self.event(2, "B2", 9)],
                           picks=[(9, pick)])
        plan = mailer.plan_attachments(result, self.cfg)
        self.assertEqual([n for n, _ in plan.files][18:], ["P9_1.jpg", "P9_2.jpg", "P9_3.jpg"][:len(plan.files) - 18])
        self.assertNotIn(9, plan.owed)


class EmailContent(Base):
    def setUp(self):
        super().setUp()
        added = new_record(self.recs[0], 900030, "TESTVIN0000000030")
        drop = records()
        drop[3]["sell_price"] -= 1500
        gone = drop.pop(5)
        self.go(day(1), drop + [added])                             # first absence
        self.fetcher.detail_override["/cars/used/test-%d" % gone["id"]] = mock.Mock(status=404, text="")
        FakeSMTP.sent = []
        self.result = self.go(day(2), drop + [added], force_send=True)
        self.msg = FakeSMTP.sent[-1]
        self.html = self.msg.get_body(("html",)).get_content()

    def test_subject_and_parts(self):
        self.assertIn("【今日车源 12/19】", self.msg["Subject"])
        self.assertIsNotNone(self.msg.get_body(("plain",)))
        self.assertIn("lei@example.com", self.msg["To"])

    def test_sections_in_order(self):
        order = ["今天的发帖安排", "今日推荐", "已下架，请删帖", "常用回复"]
        pos = [self.html.find(s) for s in order]
        self.assertTrue(all(p >= 0 for p in pos), pos)
        self.assertEqual(pos, sorted(pos))

    def test_delisted_car_is_not_called_sold(self):
        self.assertIn("【已下架】", self.html)
        self.assertNotIn("【已售】", self.html)

    def test_copy_friendly_blocks_and_font_sizes(self):
        self.assertIn("white-space:pre-wrap", self.html)
        sizes = [int(x) for x in re.findall(r"font-size:(\d+)px", self.html)]
        self.assertTrue(sizes)
        self.assertGreaterEqual(min(sizes), 16)

    def test_english_replies_show_their_meaning_in_grey(self):
        self.assertIn("color:#888", self.html)
        self.assertIn("英文的意思", self.html)

    def test_no_change_day_renders(self):
        r = RunResult("normal", "2026-12-20")
        html = mailer.render_html(r, self.cfg, self.b.general_replies(), mailer.Plan())
        self.assertIn("没有变化", html)


if __name__ == "__main__":
    unittest.main()
