"""M2 acceptance tests (proposal section 8) and the post rules in 7.3, 7.4 and 7.6."""
import copy
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from car_assistant import compliance, hillz
from car_assistant.claims import scan
from car_assistant.fetch import Response
from car_assistant.photos import fetch_photos
from car_assistant.posts import Builder
from car_assistant.run import DELISTED, NEW, run
from car_assistant.vehicle import build_car, load_templates, split_title
from tests.helpers import LISTING_FIXTURE, FakeFetcher, cfg, day, db, new_record, records, slug_for

LISTINGS = {l.listing_id: l for l in hillz.parse_listing(LISTING_FIXTURE.read_text(encoding="utf-8"))}
TESLA, ALPHARD, SMART, QX60, M6 = 664658, 661711, 555136, 639664, 643923
TODAY = date(2026, 12, 18)


class PostCase(unittest.TestCase):
    def setUp(self):
        self.cfg = cfg()
        self.b = Builder(self.cfg, None, photos=False)

    def car(self, listing_id, **changes):
        lst = LISTINGS[listing_id]
        facts = {**copy.deepcopy(lst.facts), **changes}
        return build_car(listing_id, lst.slug, facts, self.b.mapper, self.cfg)

    def post(self, car, alerts=None):
        return self.b.post(car, None, TODAY, alerts if alerts is not None else [], with_photos=False)


class FactsOnRealCars(PostCase):
    """Section 8: facts checked line by line on 3 real cars (values read off the saved listing)."""

    def test_tesla(self):
        p = self.post(self.car(TESLA))
        # Lei's target layout (2026-12-17), apart from the rotating lead-in
        self.assertEqual(p.xhs_title, "2022 特斯拉 Model Y 双电机")
        self.assertEqual(p.xhs_body.splitlines()[2:], [
            "车型：2022 Tesla Model Y", "里程：44,210 公里", "颜色：外观灰色，内饰黑色", "变速箱：自动挡",
            "驱动：全轮驱动（AWD）", "产权状态：Clean（非 Rebuilt / Salvage）", "车行亮点：Long Range AWD · 双电机", "",
            "价格：$47,694（含 $699 doc fee）+ 税和牌照费", "库存编号 576161 · VIN 7SAYGDEE0NF576161",
            "Motor One Auto Sales · Dealer # 41711", "128-8571 Alexandra Rd, Richmond, BC V6X 1C3", "私信咨询"])
        self.assertEqual(p.xhs_tags, "#温哥华二手车 #温哥华买车 #列治文 #大温 #电车 #新能源车 #特斯拉 #四驱")
        self.assertEqual(p.mp_title, "2022 Tesla Model Y · 44,210 km")
        for line in ("Colour: Gray exterior, Black interior", "Drivetrain: AWD", "Title status: Clean",
                     "Dealer highlights: Long Range AWD · DUAL MOTOR",
                     "Price: $47,694 (incl. $699 doc fee) + tax & licensing",
                     "Details: https://motorone.ca/cars/used/2022-tesla-modely-664658"):
            self.assertIn(line, p.mp_body.splitlines())
        self.assertTrue(any("不代表没有出过事故" in n for n in p.notes))   # for her, outside the post

    def test_xiaohongshu_copy_has_no_links_and_a_short_title(self):
        for lid, lst in LISTINGS.items():
            p = self.post(build_car(lid, lst.slug, lst.facts, self.b.mapper, self.cfg))
            for text in (p.xhs_title, p.xhs_body, p.xhs_tags):
                self.assertNotIn("http", text, lst.facts["model"])
                self.assertNotIn("www.", text)
            self.assertLessEqual(len(p.xhs_title), 20, p.xhs_title)
            self.assertNotIn("万", p.xhs_title)                         # no price band

    def test_alphard_without_vin(self):
        p = self.post(self.car(ALPHARD))
        self.assertNotIn("VIN", p.xhs)                               # no VIN in the data
        self.assertIn("库存编号 46968\nMotor One Auto Sales · Dealer # 41711", p.xhs_body)
        self.assertNotIn("驱动", p.xhs)                               # drivetrain field empty: line gone
        self.assertIn("价格：$9,694（含 $699 doc fee）+ 税和牌照费", p.xhs)    # Under $10k on the total
        self.assertIn("Dealer highlights: Twin Sunroofs · Dual Power Sliding Doors", p.marketplace)

    def test_rebuilt_smart_shows_title_status(self):
        # The website hides this car's title status; the post must show it (7.3).
        self.assertFalse(LISTINGS[SMART].facts["title_status"] is None)
        p = self.post(self.car(SMART))
        self.assertIn("产权状态：Rebuilt（曾被保险公司判定为全损，修复后通过检验、重新登记上路）", p.xhs)
        self.assertIn("Title status: Rebuilt", p.marketplace)

    def test_no_unmapped_values_in_current_stock(self):
        for lid, lst in LISTINGS.items():
            self.post(build_car(lid, lst.slug, lst.facts, self.b.mapper, self.cfg))
        self.assertEqual(sorted(self.b.mapper.unmapped), [])


class RequiredAndOptional(PostCase):
    def test_empty_required_field_leaves_car_out(self):
        for change in ({"make": ""}, {"model": ""}, {"year": 0}, {"odometer": 0}, {"odometer": None},
                       {"stock_no": "", "vin_shown": False}, {"sell_price": 1}):
            with self.subTest(change):
                self.assertTrue(compliance.problems(self.car(TESLA, **change), self.cfg))

    def test_shown_vin_stands_in_for_an_empty_stock_number(self):
        car = self.car(TESLA, stock_no="")
        self.assertEqual(compliance.problems(car, self.cfg), [])
        self.assertIn("VIN 7SAYGDEE0NF576161", self.post(car).xhs)

    def test_hidden_vin_is_never_printed(self):
        p = self.post(self.car(TESLA, vin_shown=False))
        self.assertNotIn("7SAYGDEE0NF576161", p.xhs + p.marketplace)

    def test_null_optional_field_drops_its_line(self):
        p = self.post(self.car(TESLA, exterior_colour=None, drivetrain=None, title_status=None, carfax_link=None))
        self.assertIn("颜色：内饰黑色", p.xhs)
        self.assertIn("Colour: Black interior", p.marketplace)
        for gone in ("驱动", "Drivetrain", "产权状态", "Title status", "Carfax", "None", "：\n"):
            self.assertNotIn(gone, p.xhs + p.marketplace)

    def test_rebuilt_text_with_empty_or_clean_title_status_leaves_car_out(self):
        for status in (None, "Clean"):
            car = self.car(TESLA, title_status=status, description="Great car. Rebuilt in 2021.")
            self.assertTrue(any("rebuilt" in p.lower() for p in compliance.problems(car, self.cfg)))
        self.assertEqual(compliance.problems(self.car(SMART), self.cfg), [])   # says Rebuilt: fine

    def test_price_on_request_car_has_no_price_anywhere_in_the_post(self):
        p = self.post(self.car(M6))
        self.assertNotIn("$", p.xhs + p.marketplace)
        self.assertEqual(p.xhs_title, "大温 2013 宝马 M6")
        self.assertIn("价格请咨询", p.replies["available"]["zh"])
        self.assertIn("Please ask for the price", p.replies["available"]["en"])

    def test_miles_never_shown_as_km(self):
        p = self.post(self.car(590383))
        self.assertIn("里程：27,695 英里", p.xhs)
        self.assertIn("1975 Ford LTD Brougham · 27,695 mi", p.marketplace)

    def test_transmission_fields_disagreeing_drop_the_line(self):
        car = self.car(QX60)   # real data: Transmission.name Automatic, transmission Manual
        self.assertIsNone(car.transmission)
        self.assertTrue(any("transmission fields disagree" in a for a in car.alerts))
        self.assertNotIn("Transmission", self.post(car).marketplace)

    def test_drivetrain_field_saying_automatic_is_empty(self):
        self.assertIsNone(self.car(TESLA, drivetrain="automatic").drivetrain)


class Contact(PostCase):
    def test_call_contact_is_shown_when_set(self):
        self.cfg["salesperson"]["phone_text"] = "672-000-0001"
        self.assertEqual(self.b.contact_en([]), "Message me here · Text/WhatsApp: 672-000-0001")
        self.cfg["call_contact"] = {"name": "Alex", "phone": "604-000-0002"}
        p = self.post(self.car(TESLA))
        self.assertIn("Text/WhatsApp: 672-000-0001 · Call: Alex 604-000-0002", p.mp_body)
        self.assertNotIn("604-000-0002", p.xhs_body)                  # Xiaohongshu: DM only


class Replies(PostCase):
    def test_car_without_carfax_gets_the_fallback_reply(self):
        r = self.post(self.car(ALPHARD)).replies["carfax"]   # real: no Carfax link
        self.assertNotIn("http", r["zh"] + r["en"])
        self.assertIn("查一下", r["zh"])

    def test_finance_reply_uses_link_only_when_configured(self):
        self.assertNotIn("http", self.post(self.car(TESLA)).replies["finance"]["en"])
        self.cfg["dealer"]["finance_url"] = "https://motorone.ca/forms/finance"
        self.assertIn("https://motorone.ca/forms/finance", self.post(self.car(TESLA)).replies["finance"]["en"])

    def test_available_reply_uses_the_total(self):
        self.assertIn("$47,694", self.post(self.car(TESLA)).replies["available"]["en"])

    def test_gone_reply_suggests_similar_cars_and_never_says_sold_without_evidence(self):
        cars = [self.car(lid) for lid in LISTINGS]
        r = self.b.gone_reply(self.car(TESLA), DELISTED, cars).reply
        self.assertIn("no longer available", r["en"])
        self.assertNotIn("sold", r["en"].lower())
        self.assertIn("2023 Tesla Model 3", r["en"])      # same category (Electric)
        r = self.b.gone_reply(self.car(TESLA), DELISTED, []).reply
        self.assertIn("What kind of car", r["en"])         # nothing similar: fallback

    def test_every_reply_has_three_versions(self):
        for name, entry in {**self.b.t["replies"]["per_vehicle"], **self.b.t["replies"]["general"]}.items():
            for key in ("zh", "en", "en_meaning"):
                self.assertIn(key, entry, name)


class TitleParsing(unittest.TestCase):
    def test_parsing_rules(self):
        cases = [
            # year, make, model, trim -> name, trim, segments
            (2016, "MINI", "2016 MINI Cooper S Paceman ALL4 | Factory John Cooper Works Package | 62,970 km", "|",
             "Cooper S Paceman ALL4", None, ["Factory John Cooper Works Package", "62,970 km"]),
            (2008, "Chevrolet", "2008 Chevrolet Equinox LS", "2008 Chevrolet Equinox LS|LOW KM-ONLY 128064 KM | 3.4L V6",
             "Equinox LS", None, ["LOW KM-ONLY 128064 KM", "3.4L V6"]),
            (2008, "TOYOTA", "2008 Toyota Alphard 2.4L", "v Twin Sunroofs | Dual Power Sliding Doors",
             "Alphard 2.4L", "Twin Sunroofs", ["Dual Power Sliding Doors"]),
            (2020, "BMW", "3-Series", "330i xDrive Sedan North America|M PACKAGE|HUD",
             "3-Series", "330i xDrive Sedan North America", ["M PACKAGE", "HUD"]),
            (2019, "Mercedes Benz", "2019 Mercedes-Benz GLC 300", None, "GLC 300", None, []),
        ]
        for year, make, model, trim, name, head, segs in cases:
            with self.subTest(model):
                self.assertEqual(split_title(year, make, model, trim), (name, head, segs))

    def test_makes_are_normalized(self):
        b = Builder(cfg(), None, photos=False)
        self.assertEqual(b.mapper.make("TOYOTA"), "Toyota")
        self.assertEqual(b.mapper.make("Mercedes Benz"), "Mercedes-Benz")
        self.assertEqual(b.mapper.make("KAWASAKI"), "Kawasaki")

    def test_suffix_mismatch_is_dropped_and_alerted(self):
        t = PostCase(); t.setUp()
        car = t.car(608129, odometer=60000)              # Porsche suffix says 57,619 KM
        self.assertNotIn("57,619 KM", car.segments)
        self.assertTrue(any("57619 km" in a for a in car.alerts))
        self.assertEqual(t.car(608129).alerts, [])        # real data agrees

    def test_no_reported_accidents_is_copied_verbatim(self):
        t = PostCase(); t.setUp()
        car = next(t.car(l) for l in LISTINGS if "No Reported Accidents" in (LISTINGS[l].facts["trim"] or ""))
        self.assertEqual(car.no_accident, "No Reported Accidents")
        p = t.post(car)
        self.assertIn("无报告事故", p.xhs)
        self.assertNotIn("#无事故", p.xhs)
        self.assertNotIn("无事故 ", p.xhs.splitlines()[0])


class PriceLine(PostCase):
    def test_styles_and_band(self):
        car = self.car(TESLA)
        self.cfg["dealer"]["price_style"] = "plus_fees"
        self.assertEqual(compliance.price_line(car, self.cfg, "en"), "$46,995 + $699 doc fee + tax & licensing")
        self.assertEqual(compliance.price_band_zh(9999), "1万以下")
        self.assertEqual(compliance.price_band_zh(10698), "1–2万")
        self.assertEqual(compliance.price_band_zh(150000), "10万以上")

    def test_9999_car_is_not_under_10k(self):
        self.assertEqual(self.b.category(self.car(ALPHARD, sell_price=9999)), "General")
        self.assertEqual(self.b.category(self.car(ALPHARD)), "Under $10k")

    def test_motorcycle_gets_general(self):
        moto = next(l for l in LISTINGS if LISTINGS[l].facts["body"] == "Motorcycle")
        self.assertEqual(self.b.category(self.car(moto)), "General")

    def test_doc_fee_and_finance_price_checks(self):
        facts = [copy.deepcopy(l.facts) for l in LISTINGS.values()]
        self.assertEqual(compliance.listing_alerts(facts, self.cfg), [])
        facts[0]["description"] = "Doc Fee: $799"
        facts[1]["special_price"] = 39995
        alerts = compliance.listing_alerts(facts, self.cfg)
        self.assertTrue(any("$799" in a for a in alerts))
        self.assertTrue(any("special_price" in a for a in alerts))
        for f in facts:
            f["description"] = "No fee mentioned."
        self.assertTrue(any("template changed" in a for a in compliance.listing_alerts(facts, self.cfg)))


class Templates(PostCase):
    def test_leadin_library_makes_no_claims(self):
        """Section 7.3: the lead-in library is scanned against claims.yaml; the allow-list blanks only the idiom."""
        t = self.b.t
        backing = {"electric": {"fuel_type": "Electric"}}   # the category itself backs "electric"
        hits = []
        for group, lines in t["leadins"].items():
            if group == "allow_idioms":
                continue
            for line in lines:
                for lang in ("zh", "en"):
                    h = scan(line[lang], t["claims"], backing.get(group), t["leadins"]["allow_idioms"])
                    if h:
                        hits.append((group, line[lang], h))
        self.assertEqual(hits, [])

    @unittest.skipUnless(__import__("car_assistant.claims", fromlist=["HAS_T2S"]).HAS_T2S, "OpenCC not installed")
    def test_traditional_chinese_claims_are_caught(self):
        hits = {name for name, _ in scan("車況完美，無事故", self.b.t["claims"])}
        self.assertIn("condition", hits)
        self.assertIn("accident", hits)

    def test_allow_list_never_hides_the_rest_of_the_line(self):
        t = self.b.t
        self.assertTrue(scan("一家人用车，车况完美", t["claims"], None, t["leadins"]["allow_idioms"]))

    def test_whitelisting_a_never_tag_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("mapping", "hashtags", "replies", "leadins", "claims"):
                (Path(d) / f"{name}.yaml").write_text((Path("templates") / f"{name}.yaml").read_text(encoding="utf-8"),
                                                      encoding="utf-8")
            h = Path(d) / "hashtags.yaml"
            h.write_text(h.read_text(encoding="utf-8").replace('"#大温"', '"#低里程"', 1), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "never"):
                load_templates(d)

    def test_unmapped_value_stays_english_and_is_reported(self):
        p = self.post(self.car(TESLA, exterior_colour="Teal"))
        self.assertIn("外观Teal", p.xhs)
        self.assertIn(("colour", "Teal"), self.b.mapper.unmapped)

    def test_leadin_rotation_avoids_back_to_back_repeats(self):
        car = self.car(TESLA)
        first, _ = self.b.leadin(car, "Electric", None, TODAY)
        for d in range(10):
            pick, _ = self.b.leadin(car, "Electric", first, date(2026, 12, 18 + d))
            self.assertNotEqual(pick, first)

    def test_hashtag_cap_keeps_data_tags(self):
        tags = self.b.hashtags(self.car(TESLA), "Electric")
        self.assertLessEqual(len(tags), self.b.t["hashtags"]["max_tags"])
        self.assertIn("#四驱", tags)


class RunIntegration(unittest.TestCase):
    def setUp(self):
        self.cfg = cfg()
        self.conn = db()
        self.recs = records()
        self.fetcher = FakeFetcher(self.recs)
        self.b = Builder(self.cfg, None, photos=False)
        run(self.conn, self.fetcher, self.cfg, day(0), bootstrap=True)

    def go(self, when, recs=None, deliver=lambda r: None):
        if recs is not None:
            self.fetcher.set(recs)
        return run(self.conn, self.fetcher, self.cfg, when, deliver=deliver, build=self.b)

    def test_car_failing_compliance_is_left_out_and_stays_pending(self):
        bad = new_record(self.recs[0], 900010, "TESTVIN0000000010")
        bad["Vehicle"]["make"] = ""
        r = self.go(day(1), self.recs + [bad])
        self.assertEqual(r.events, [])
        self.assertTrue(any("left out of the email" in a and "make" in a for a in r.alerts))
        bad["Vehicle"]["make"] = self.recs[0]["Vehicle"]["make"]           # dealership fixes it
        r = self.go(day(2), self.recs + [bad])
        self.assertEqual([e.kind for e in r.events], [NEW])
        self.assertIsNotNone(r.events[0].post)

    def test_leadin_is_remembered_after_delivery(self):
        added = new_record(self.recs[0], 900011, "TESTVIN0000000011")
        r = self.go(day(1), self.recs + [added])
        saved = self.conn.execute("SELECT last_leadin FROM vehicles WHERE listing_id = 900011").fetchone()[0]
        self.assertEqual(saved, r.events[0].post.leadin_id)

    def test_delisted_car_gets_a_gone_reply(self):
        gone = self.recs[0]
        rest = [r for r in self.recs if r is not gone]
        self.go(day(1), rest)
        r = self.go(day(2), rest)
        self.assertEqual([e.kind for e in r.events], [DELISTED])
        self.assertIn("no longer available", r.events[0].post.reply["en"])

    def test_m1_database_gains_the_new_columns(self):
        import sqlite3
        from car_assistant import store
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "old.db"
            old = sqlite3.connect(path)
            old.executescript(store.SCHEMA.replace("    facts_json TEXT,               -- latest whitelisted listing fields (hillz._facts), for posts\n", "")
                              .replace(",\n    last_leadin TEXT               -- lead-in last sent for this car, to avoid back-to-back repeats", ""))
            old.close()
            cols = {r[1] for r in store.connect(path).execute("PRAGMA table_info(vehicles)")}
            self.assertTrue({"facts_json", "last_leadin"} <= cols)


class Photos(unittest.TestCase):
    def detail(self, n):
        media = [{"order": i, "visible": 1, "media_type": 1, "media_src": f"/dealer/p{i}.jpg"} for i in range(n, 0, -1)]
        media.append({"order": 99, "visible": 0, "media_type": 1, "media_src": "/dealer/hidden.jpg"})
        nd = {"props": {"pageProps": {"data": {"id": 1}, "data2": media}}}
        return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(nd)}</script>'

    def test_download_order_cache_and_cleanup(self):
        pages = {"https://x/car": self.detail(4)}
        calls = []

        class F:
            def get(self, url):
                calls.append(url)
                if url in pages:
                    return Response(200, pages[url])
                return Response(200, "", b"\xff\xd8jpeg" + url.encode())

        with tempfile.TemporaryDirectory() as d:
            paths, alert = fetch_photos(F(), "https://x/car", 1, "https://cdn", 3, d)
            self.assertIsNone(alert)
            self.assertEqual([p.name[:2] for p in paths], ["01", "02", "03"])
            self.assertEqual(calls[1:], ["https://cdn/dealer/p1.jpg", "https://cdn/dealer/p2.jpg", "https://cdn/dealer/p3.jpg"])
            calls.clear()
            fetch_photos(F(), "https://x/car", 1, "https://cdn", 3, d)
            self.assertEqual(calls, ["https://x/car"])                    # cached: only the page again
            pages["https://x/car"] = self.detail(2)
            paths, _ = fetch_photos(F(), "https://x/car", 1, "https://cdn", 3, d)
            self.assertEqual(len(list((Path(d) / "1").iterdir())), 2)     # photo 3 gone from the site: removed

    def test_404_detail_page_means_no_photos_and_an_alert(self):
        class F:
            def get(self, url):
                return Response(404, "")
        with tempfile.TemporaryDirectory() as d:
            paths, alert = fetch_photos(F(), "https://x/car", 1, "https://cdn", 9, d)
        self.assertEqual(paths, [])
        self.assertIn("404", alert)


if __name__ == "__main__":
    unittest.main()
