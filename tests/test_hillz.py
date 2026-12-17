import re
import unittest
from pathlib import Path

from car_assistant import hillz
from tests.helpers import FIXTURES, LISTING_FIXTURE, listing_html, records


class ParseListingRealFixture(unittest.TestCase):
    """The real Motor One listing saved during M0.5 (2026-12-17)."""

    @classmethod
    def setUpClass(cls):
        cls.cars = hillz.parse_listing(LISTING_FIXTURE.read_text(encoding="utf-8"))
        cls.by_id = {c.listing_id: c for c in cls.cars}

    def test_all_50_cars_with_slug(self):
        self.assertEqual(len(self.cars), 50)
        self.assertTrue(all(c.slug and c.slug.startswith("/cars/used/") for c in self.cars))
        self.assertEqual(self.by_id[664658].slug, "/cars/used/2022-tesla-modely-664658")

    def test_only_the_import_alphard_lacks_a_vin(self):
        # The 2008 Toyota Alphard (presumably a Japanese import) has no VIN; identity falls back to listing id.
        self.assertEqual([c.listing_id for c in self.cars if not c.vin], [661711])

    def test_call_for_price_cars_get_no_price(self):
        cfp = [c for c in self.cars if c.call_for_price]
        self.assertEqual(sorted(c.listing_id for c in cfp), [643923, 655222])
        self.assertTrue(all(c.price is None for c in cfp))

    def test_odometer_units(self):
        self.assertEqual(self.by_id[590383].odometer_unit, "mi")   # 1975 Ford renders "27,695 MI"
        self.assertEqual(self.by_id[664658].odometer_unit, "km")
        self.assertEqual(self.by_id[664658].odometer, 44210)

    def test_stock_numbers_are_strings(self):
        self.assertEqual(self.by_id[664658].stock_no, "576161")
        self.assertEqual(self.by_id[185493].stock_no, "M180241")


class ParseListingAbnormal(unittest.TestCase):
    def test_no_next_data(self):
        with self.assertRaises(hillz.PageAbnormal):
            hillz.parse_listing("<html>maintenance</html>")

    def test_count_mismatch_is_abnormal(self):
        html = listing_html(records()).replace('"vehiclesCount": 50', '"vehiclesCount": 51')
        with self.assertRaisesRegex(hillz.PageAbnormal, "vehiclesCount"):
            hillz.parse_listing(html)

    def test_zero_cars_is_abnormal(self):
        with self.assertRaisesRegex(hillz.PageAbnormal, "0 cars"):
            hillz.parse_listing(listing_html([]))

    def test_missing_key_is_abnormal(self):
        html = listing_html(records()).replace("vehiclesData3", "vehiclesDataX")
        with self.assertRaisesRegex(hillz.PageAbnormal, "required key"):
            hillz.parse_listing(html)


class ParseDetail(unittest.TestCase):
    def test_real_detail_page(self):
        d = hillz.parse_detail((FIXTURES / "motorone_detail_664658.html").read_text(encoding="utf-8"))
        self.assertEqual(d["id"], 664658)
        self.assertFalse(hillz.sold_evidence(d, 664658))

    def test_404_page_is_not_evidence(self):
        d = hillz.parse_detail((FIXTURES / "motorone_404.html").read_text(encoding="utf-8"))
        self.assertIsNone(d)
        self.assertFalse(hillz.sold_evidence(d, 664658))

    def test_sold_date_on_the_right_car_is_evidence(self):
        self.assertTrue(hillz.sold_evidence({"id": 1, "sold_date": "2026-12-18"}, 1))
        self.assertFalse(hillz.sold_evidence({"id": 2, "sold_date": "2026-12-18"}, 1))


class ForbiddenField(unittest.TestCase):
    def test_code_never_reads_the_feature_catalogue(self):
        """Proposal 7.3: the listing's per-car feature catalogue is generic and must never be read."""
        forbidden = "more" + "_option"
        src = Path(__file__).parent.parent / "car_assistant"
        offenders = [p.name for p in src.rglob("*.py") if re.search(forbidden, p.read_text(encoding="utf-8"))]
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
