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
        self.deliver = mailer.make_deliver(self.cfg, self.b.general_replies(), smtp_factory=FakeSMTP, pause=0)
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
        first_day = len(FakeSMTP.sent)                                # 3 picks + the overview
        self.assertEqual(first_day, 4)
        added = new_record(self.recs[0], 900020, "TESTVIN0000000020")
        r2 = self.go(day(1).replace(hour=20), self.recs + [added])   # same local date
        self.assertFalse(r2.delivered)
        self.assertEqual(len(FakeSMTP.sent), first_day)
        self.assertTrue(any("already sent" in a for a in r2.alerts))
        r3 = self.go(day(2))                                          # the new car is still pending
        self.assertEqual([e.kind for e in r3.events], [NEW])

    def test_force_send_resends_the_same_day(self):
        self.go(day(1))
        n = len(FakeSMTP.sent)
        r = self.go(day(1).replace(hour=20), force_send=True)
        self.assertTrue(r.delivered)
        self.assertGreater(len(FakeSMTP.sent), n)

    def test_send_failure_commits_nothing(self):
        def broken(host, port, timeout=None):
            raise OSError("Gmail down")
        deliver = mailer.make_deliver(self.cfg, self.b.general_replies(), smtp_factory=broken, pause=0)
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
        deliver = mailer.make_deliver(self.cfg, {}, smtp_factory=FakeSMTP, pause=0)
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


class PerCarEmails(Base):
    """One email per car to post, plus an overview sent last (Lei, 2026-12-17)."""

    def setUp(self):
        super().setUp()
        added = new_record(self.recs[0], 900030, "TESTVIN0000000030")
        drop = records()
        drop[3]["sell_price"] -= 1500
        self.dropped = drop[3]["id"]
        gone = drop.pop(5)
        self.go(day(1), drop + [added], deliver=None)               # observed, not sent; first absence
        self.fetcher.detail_override["/cars/used/test-%d" % gone["id"]] = mock.Mock(status=404, text="")
        FakeSMTP.sent = []
        self.result = self.go(day(2), drop + [added])
        self.sent = list(FakeSMTP.sent)
        self.overview = self.sent[-1]
        self.html = self.overview.get_body(("html",)).get_content()

    def test_one_email_per_car_then_the_overview(self):
        subjects = [m["Subject"] for m in self.sent]
        # sent last-to-first so the inbox (newest on top) reads overview, new, drop, picks
        self.assertEqual(len(self.sent), 1 + 1 + 3 + 1)
        self.assertTrue(subjects[-1].startswith("【今日车源 12/19】"))
        self.assertTrue(subjects[-2].startswith("【新到 12/19】"))
        self.assertTrue(subjects[-3].startswith("【降价 12/19】"))
        self.assertTrue(all(x.startswith("【今日推荐 12/19】") for x in subjects[:3]))

    def test_car_email_carries_its_posts_replies_and_price_change(self):
        drop_mail = self.sent[-3]
        html = drop_mail.get_body(("html",)).get_content()
        for field in ("【标题】", "【正文】", "【标签】", ">Title<", ">Description<"):
            self.assertIn(field, html)
        self.assertNotIn("white-space:pre", html)                   # line breaks never rely on \n
        self.assertIn("还在吗？", html)
        self.assertIn("→", html)                                    # old → new total
        self.assertIsNotNone(drop_mail.get_body(("plain",)))

    def test_overview_lists_cars_and_carries_the_rest(self):
        for text in ("今天的发帖安排", "今天要处理的车（5 封单独的邮件）", "已下架，请删帖", "【已下架】", "常用回复"):
            self.assertIn(text, self.html)
        self.assertNotIn("【已售】", self.html)                     # no evidence: never "sold"
        self.assertNotIn("【正文】", self.html)                        # posts are in the car emails
        self.assertEqual(list(self.overview.iter_attachments()), [])

    def test_font_sizes_and_grey_meaning(self):
        for m in self.sent:
            html = m.get_body(("html",)).get_content()
            sizes = [int(x) for x in re.findall(r"font-size:(\d+)px", html)]
            self.assertGreaterEqual(min(sizes), 16, m["Subject"])
        self.assertIn("英文的意思", self.html)
        self.assertIn("color:#888", self.html)

    def test_no_change_day_renders(self):
        html = mailer.render_overview(RunResult("normal", "2026-12-20"), self.cfg, self.b.general_replies())
        self.assertIn("没有变化", html)

    def test_partial_failure_keeps_sent_cars_and_resends_the_rest(self):
        class Flaky(FakeSMTP):
            def send_message(self, msg):
                if len(FakeSMTP.sent) == 2:
                    raise OSError("connection dropped")
                FakeSMTP.sent.append(msg)

        FakeSMTP.sent = []
        added = new_record(self.recs[0], 900031, "TESTVIN0000000031")
        added2 = new_record(self.recs[0], 900032, "TESTVIN0000000032")
        deliver = mailer.make_deliver(self.cfg, self.b.general_replies(), smtp_factory=Flaky, pause=0)
        recs = [r for r in records() if r["id"] != self.result.events[-1].car["listing_id"]]
        r = self.go(day(3), recs + [added, added2], deliver=deliver)
        self.assertFalse(r.delivered)
        self.assertEqual(len(r.sent_keys), 2)                       # two picks went out before the drop
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM sends WHERE local_date='2026-12-20'").fetchone()[0], 0)
        FakeSMTP.sent = []
        r = self.go(day(3).replace(hour=20), recs + [added, added2])   # Lei retries the same day
        self.assertTrue(r.delivered)
        self.assertEqual(sorted(e.car["listing_id"] for e in r.events if e.kind == NEW), [900031, 900032])
        picks_before = {k for k in self.conn.execute("SELECT key FROM vehicles WHERE last_picked='2026-12-20'")}
        self.assertGreaterEqual(len(picks_before), 2)


class LineRendering(unittest.TestCase):
    def test_every_line_is_its_own_div(self):
        html = str(mailer.as_lines("车型：Model Y\n里程：44,210 公里\n\n<b>价格</b>"))
        self.assertEqual(html, "<div>车型：Model Y</div><div>里程：44,210 公里</div><div><br></div>"
                               "<div>&lt;b&gt;价格&lt;/b&gt;</div>")

    def test_no_newline_inside_copy_boxes(self):
        c = cfg()
        b = Builder(c, None, photos=False)
        from tests.test_posts import LISTINGS, TESLA, TODAY
        from car_assistant.vehicle import build_car
        lst = LISTINGS[TESLA]
        post = b.post(build_car(TESLA, lst.slug, lst.facts, b.mapper, c), None, TODAY, [], False)
        cm = mailer.CarMail(1, NEW, "x", post.url, post)
        msg, _ = mailer.build_car_message(cm, RunResult("normal", "2026-12-18"), email_cfg(c))
        html = msg.get_body(("html",)).get_content()
        body = html[html.index("【正文】"):html.index("【标签】")]
        self.assertNotIn("\n", body[body.index("<div style"):].split("</div>\n")[0])
        self.assertIn("<div>里程：44,210 公里</div>", html)


class AttachmentCap(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = cfg()
        patcher = mock.patch.object(mailer, "photo_bytes", lambda p, edge: (p.read_bytes(), True))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_names_and_per_email_cap(self):
        paths = [jpeg(Path(self.tmp.name) / f"{i:02d}.jpg", 1024) for i in range(1, 10)]
        att = mailer.attach_photos(paths, "576161", self.cfg)
        self.assertEqual(att.names, [f"576161_{i}.jpg" for i in range(1, 10)])
        self.assertEqual(att.note, "")
        self.cfg["posts"]["max_attach_mb"] = 4.5 / 1024              # room for 4 photos
        att = mailer.attach_photos(paths, "576161", self.cfg)
        self.assertEqual(len(att.files), 4)
        self.assertIn("车行网页", att.note)


if __name__ == "__main__":
    unittest.main()
