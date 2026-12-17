"""M1 acceptance tests (proposal section 8) plus the diff rules in 7.1 and 7.2."""
import unittest
from datetime import timedelta
from zoneinfo import ZoneInfo

from car_assistant import store
from car_assistant.fetch import Response
from car_assistant.run import BACK, DELISTED, NEW, NOW_PRICED, PRICE_DROP, PRICE_WITHDRAWN, SOLD, run
from tests.helpers import FakeFetcher, cfg, day, db, detail_html, new_record, records, slug_for


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = db()
        self.cfg = cfg()
        self.recs = records()
        self.fetcher = FakeFetcher(self.recs)
        self.delivered = []
        r = run(self.conn, self.fetcher, self.cfg, day(0), bootstrap=True)
        self.assertEqual(r.status, "bootstrap")

    def deliver(self, result):
        self.delivered.append(result)

    def go(self, when, recs=None, **kw):
        if recs is not None:
            self.fetcher.set(recs)
        kw.setdefault("deliver", self.deliver)
        return run(self.conn, self.fetcher, self.cfg, when, **kw)

    def kinds(self, result):
        return sorted(e.kind for e in result.events)

    def snapshot(self):
        return [tuple(r) for r in self.conn.execute("SELECT * FROM vehicles ORDER BY key")]


class Acceptance(Base):
    def test_second_run_shows_no_changes(self):
        r = self.go(day(1))
        self.assertEqual(r.status, "normal")
        self.assertEqual(r.events, [])
        self.assertTrue(r.delivered)   # "no changes" still sends

    def test_deleted_row_shows_as_new(self):
        vin = self.recs[0]["Vehicle"]["vin_number"]
        with self.conn:
            key = self.conn.execute("SELECT key FROM vehicles WHERE vin = ?", (vin,)).fetchone()[0]
            self.conn.execute("DELETE FROM price_history WHERE vehicle_key = ?", (key,))
            self.conn.execute("DELETE FROM vehicles WHERE key = ?", (key,))
        r = self.go(day(1))
        self.assertEqual(self.kinds(r), [NEW])
        self.assertEqual(r.events[0].car["vin"], vin)

    def test_raised_stored_price_shows_as_price_drop(self):
        vin = self.recs[3]["Vehicle"]["vin_number"]
        with self.conn:
            self.conn.execute("UPDATE vehicles SET reported_price = reported_price + 500 WHERE vin = ?", (vin,))
        r = self.go(day(1))
        self.assertEqual(self.kinds(r), [PRICE_DROP])
        self.assertEqual(r.events[0].old_price - r.events[0].new_price, 500)

    def test_abnormal_run_writes_nothing(self):
        before = self.snapshot()
        self.fetcher.listing = "<html>Service unavailable</html>"
        r = self.go(day(1))
        self.assertEqual(r.status, "abnormal")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.delivered, [])
        self.assertTrue(any("abnormal" in a for a in r.alerts))

    def test_send_failure_is_reported_again_next_day(self):
        recs = self.recs + [new_record(self.recs[0], 900001, "TESTVIN0000000001")]

        def broken(_):
            raise OSError("SMTP down")

        r1 = self.go(day(1), recs, deliver=broken)
        self.assertEqual(self.kinds(r1), [NEW])
        self.assertFalse(r1.delivered)
        r2 = self.go(day(2))
        self.assertEqual(self.kinds(r2), [NEW])
        self.assertTrue(r2.delivered)
        r3 = self.go(day(3))
        self.assertEqual(r3.events, [])

    def test_sudden_drop_holds_back_delisted_until_accepted(self):
        kept = self.recs[:30]                                   # 50 -> 30, a 40% drop
        added = new_record(self.recs[0], 900002, "TESTVIN0000000002")
        kept[1] = dict(kept[1], sell_price=kept[1]["sell_price"] - 1000)
        r1 = self.go(day(1), kept + [added])
        self.assertEqual(r1.status, "suspicious")
        self.assertTrue(r1.held_back)
        self.assertEqual(self.kinds(r1), [NEW, PRICE_DROP])     # still sent
        missing = self.conn.execute("SELECT COUNT(*) FROM vehicles WHERE state != 'active'").fetchone()[0]
        self.assertEqual(missing, 0)                            # vanished cars not even marked missing

        r2 = self.go(day(2))                                    # still suspicious, nothing new
        self.assertEqual(r2.status, "suspicious")
        self.assertEqual(r2.events, [])

        r3 = self.go(day(3), accept_snapshot=True)
        self.assertEqual(r3.status, "accepted")
        self.assertEqual(r3.events, [])                         # first absence: missing, not reported
        r4 = self.go(day(4))
        self.assertEqual(r4.status, "normal")                   # 31 is the new baseline
        self.assertEqual(self.kinds(r4), [DELISTED] * 20)

    def test_all_detail_pages_404_means_nothing_sold(self):
        self.fetcher.detail_default = Response(404, "")
        gone = self.recs[5]
        self.go(day(1), [r for r in self.recs if r is not gone])
        r = self.go(day(2))
        self.assertEqual(self.kinds(r), [DELISTED])
        self.assertTrue(any("control" in a for a in r.alerts))

    def test_two_same_day_runs_never_mark_a_car_sold(self):
        gone = self.recs[5]
        rest = [r for r in self.recs if r is not gone]
        self.fetcher.detail_override[slug_for(gone)] = Response(200, detail_html(gone["id"], "2026-12-17"))
        for hours in (0, 2, 6, 12):
            r = self.go(day(1).replace(hour=15 + hours) if hours < 9 else day(1.5), rest)
            self.assertEqual(r.events, [], f"after {hours}h")
        r = self.go(day(2), rest)
        self.assertEqual(self.kinds(r), [SOLD])


class DiffRules(Base):
    def test_delisting_threshold_is_measured_from_first_absence(self):
        first = day(1)
        self.go(first, self.recs[:-1])
        threshold = first + timedelta(hours=20)
        self.assertEqual(self.go(threshold - timedelta(seconds=1)).events, [])
        self.assertEqual(self.kinds(self.go(threshold)), [DELISTED])

    def test_same_day_price_drop_stays_pending_until_vancouver_midnight(self):
        local = day(2).astimezone(ZoneInfo("America/Vancouver"))
        midnight = local.replace(hour=0).astimezone(day(2).tzinfo)
        self.assertTrue(self.go(midnight - timedelta(minutes=2)).delivered)
        self.recs[2]["sell_price"] -= 500
        held = self.go(midnight - timedelta(minutes=1), self.recs)
        self.assertFalse(held.delivered)
        self.assertEqual(self.kinds(held), [PRICE_DROP])
        sent = self.go(midnight)
        self.assertTrue(sent.delivered)
        self.assertEqual(self.kinds(sent), [PRICE_DROP])
        self.assertEqual(self.go(midnight + timedelta(days=1)).events, [])

    def test_one_wrong_control_blocks_sold_check_even_with_a_sold_date(self):
        gone = self.recs[-1]
        self.go(day(1), self.recs[:-1])
        self.fetcher.detail_override[slug_for(self.recs[0])] = Response(200, detail_html(gone["id"]))
        self.fetcher.detail_override[slug_for(gone)] = Response(200, detail_html(gone["id"], "2026-12-18"))
        result = self.go(day(2))
        self.assertEqual(self.kinds(result), [DELISTED])
        self.assertTrue(any("sold check skipped" in alert for alert in result.alerts))
        self.assertFalse(any(url.endswith(slug_for(gone)) for url in self.fetcher.calls))

    def test_sold_needs_positive_evidence_after_control_check(self):
        gone = self.recs[7]
        rest = [r for r in self.recs if r is not gone]
        self.fetcher.detail_override[slug_for(gone)] = Response(200, detail_html(gone["id"], "2026-12-18"))
        self.go(day(1), rest)
        r = self.go(day(2), rest)
        self.assertEqual(self.kinds(r), [SOLD])
        self.assertFalse(any("control" in a for a in r.alerts))

    def test_vanished_car_without_evidence_is_delisted(self):
        gone = self.recs[7]
        rest = [r for r in self.recs if r is not gone]
        self.fetcher.detail_override[slug_for(gone)] = Response(404, "")
        self.go(day(1), rest)
        r = self.go(day(2), rest)
        self.assertEqual(self.kinds(r), [DELISTED])

    def test_absent_once_then_back_is_silent(self):
        gone = self.recs[7]
        self.go(day(1), [r for r in self.recs if r is not gone])
        r = self.go(day(2), self.recs)
        self.assertEqual(r.events, [])
        state = self.conn.execute(
            "SELECT state FROM vehicles WHERE listing_id = ?", (gone["id"],)
        ).fetchone()[0]
        self.assertEqual(state, "active")

    def test_back_in_stock_after_delisting(self):
        gone = self.recs[7]
        rest = [r for r in self.recs if r is not gone]
        self.go(day(1), rest)
        self.go(day(2), rest)                                   # delisted, reported
        r = self.go(day(3), self.recs)
        self.assertEqual(self.kinds(r), [BACK])

    def test_delisted_car_never_reported_is_not_listed(self):
        added = new_record(self.recs[0], 900003, "TESTVIN0000000003")

        def broken(_):
            raise OSError("down")

        r1 = self.go(day(1), self.recs + [added], deliver=broken)   # NEW never delivered
        self.assertEqual(self.kinds(r1), [NEW])
        r2 = self.go(day(2), self.recs)                              # gone: missing, so no longer NEW
        self.assertEqual(r2.events, [])
        r3 = self.go(day(3), self.recs)                              # delisted before she ever heard of it
        self.assertEqual(r3.events, [])

    def test_price_drop_threshold_and_increases(self):
        recs = records()
        recs[2]["sell_price"] -= 99                             # under the $100 threshold
        recs[4]["sell_price"] += 2000                           # increase: recorded, not reported
        r = self.go(day(1), recs)
        self.assertEqual(r.events, [])
        recs[2]["sell_price"] -= 1                              # cumulative drop reaches $100
        r = self.go(day(2), recs)
        self.assertEqual(self.kinds(r), [PRICE_DROP])

    def test_call_for_price_car_never_shows_a_price_drop(self):
        recs = records()
        cfp = next(r for r in recs if r["vehicle_site_detail"]["call_for_price"])
        cfp["sell_price"] -= 5000
        r = self.go(day(1), recs)
        self.assertEqual(r.events, [])

    def test_car_without_vin_is_tracked_by_listing_id(self):
        alphard = next(r for r in self.recs if r["id"] == 661711)
        self.assertFalse(alphard["Vehicle"]["vin_number"])
        recs = records()
        next(r for r in recs if r["id"] == 661711)["sell_price"] -= 1000
        r = self.go(day(1), recs)
        self.assertEqual(self.kinds(r), [PRICE_DROP])
        self.assertEqual(store.vehicle_count(self.conn), 50)

    def test_vin_typo_fix_keeps_one_car(self):
        recs = records()
        recs[9]["Vehicle"]["vin_number"] = "FIXEDVIN000000009"
        r = self.go(day(1), recs)
        self.assertEqual(r.events, [])
        self.assertTrue(any("VIN changed" in a for a in r.alerts))
        self.assertEqual(store.vehicle_count(self.conn), 50)

    def test_vin_and_id_pointing_at_different_cars_alerts(self):
        recs = records()
        recs[9]["Vehicle"]["vin_number"] = recs[10]["Vehicle"]["vin_number"]
        recs[10]["Vehicle"]["vin_number"] = "OTHERVIN000000010"
        r = self.go(day(1), recs)
        self.assertTrue(any("point to different cars" in a for a in r.alerts))

    def test_placeholder_price_is_treated_as_no_price(self):
        recs = records()
        recs[2]["sell_price"] = 1
        r = self.go(day(1), recs)
        # Her post shows the real price; the website no longer shows a valid one.
        self.assertEqual(self.kinds(r), [PRICE_WITHDRAWN])
        self.assertTrue(any("placeholder" in a for a in r.alerts))

    def test_dry_run_style_no_deliver_commits_nothing_reported(self):
        recs = self.recs + [new_record(self.recs[0], 900004, "TESTVIN0000000004")]
        r = self.go(day(1), recs, deliver=None)
        self.assertEqual(self.kinds(r), [NEW])
        r = self.go(day(2))
        self.assertEqual(self.kinds(r), [NEW])

    def test_bootstrap_twice_is_refused(self):
        from car_assistant.run import BaselineExists
        with self.assertRaises(BaselineExists):
            run(self.conn, self.fetcher, self.cfg, day(1), bootstrap=True)



class RareCases(Base):
    """M1.5 (proposal section 8): one test per case."""

    @staticmethod
    def cfp(recs, listing_id, on):
        rec = next(r for r in recs if r["id"] == listing_id)
        rec["vehicle_site_detail"]["call_for_price"] = on
        return rec

    def test_now_priced_when_call_for_price_turns_off(self):
        recs = records()
        rec = self.cfp(recs, 643923, False)                     # 2013 BMW M6, call-for-price in the fixture
        r = self.go(day(1), recs)
        self.assertEqual(self.kinds(r), [NOW_PRICED])
        self.assertEqual(r.events[0].new_price, rec["sell_price"])
        self.assertEqual(self.go(day(2)).events, [])            # told once
        rec["sell_price"] -= 1000
        r = self.go(day(3), recs)
        self.assertEqual(self.kinds(r), [PRICE_DROP])            # drops now measured from the told price

    def test_price_withdrawn_when_call_for_price_turns_on(self):
        recs = records()
        rec = self.cfp(recs, 664658, True)                      # 2022 Tesla Model Y, priced in the fixture
        r = self.go(day(1), recs)
        self.assertEqual(self.kinds(r), [PRICE_WITHDRAWN])
        self.assertEqual(r.events[0].old_price, rec["sell_price"])
        self.assertEqual(self.go(day(2)).events, [])
        self.cfp(recs, 664658, False)
        r = self.go(day(3), recs)
        self.assertEqual(self.kinds(r), [NOW_PRICED])

    def test_price_withdrawn_only_for_cars_she_was_told_about(self):
        added = new_record(self.recs[0], 900005, "TESTVIN0000000005")

        def broken(_):
            raise OSError("down")

        self.go(day(1), self.recs + [added], deliver=broken)    # never told
        added["vehicle_site_detail"]["call_for_price"] = True
        r = self.go(day(2), self.recs + [added])
        self.assertEqual(self.kinds(r), [NEW])                  # first heard of: new, no price
        self.assertIsNone(r.events[0].new_price)

    def test_price_changes_still_reported_during_a_sudden_drop(self):
        recs = records()[:30]
        self.cfp(recs, recs[0]["id"], True)
        r = self.go(day(1), recs)
        self.assertEqual(r.status, "suspicious")
        self.assertEqual(self.kinds(r), [PRICE_WITHDRAWN])

    def test_sold_car_back_on_listing_wins_and_alerts(self):
        gone = self.recs[7]
        rest = [r for r in self.recs if r is not gone]
        self.fetcher.detail_override[slug_for(gone)] = Response(200, detail_html(gone["id"], "2026-12-18"))
        self.go(day(1), rest)
        self.assertEqual(self.kinds(self.go(day(2), rest)), [SOLD])
        r = self.go(day(3), self.recs)
        self.assertEqual(self.kinds(r), [BACK])
        self.assertTrue(any("marked sold but is back" in a for a in r.alerts))


class NoBaselineYet(unittest.TestCase):
    def test_normal_run_without_baseline_is_refused(self):
        from car_assistant.run import NoBaseline
        with self.assertRaises(NoBaseline):
            run(db(), FakeFetcher(records()), cfg(), day(0))


if __name__ == "__main__":
    unittest.main()
