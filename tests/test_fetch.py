import io
import unittest
import urllib.error

from car_assistant.fetch import FetchError, HttpFetcher, robots_allows, Response


class FakeHTTP:
    """Scripted urlopen: each item is a status code or an exception."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = 0

    def __call__(self, req, timeout):
        self.calls += 1
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        if item >= 400:
            raise urllib.error.HTTPError(req.full_url, item, "err", {}, io.BytesIO(b"error page"))
        return _Resp(item)


class _Resp:
    def __init__(self, status):
        self.status = status
        self.headers = _Headers()

    def read(self):
        return b"ok"

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Headers:
    def get_content_charset(self):
        return "utf-8"


def fetcher(script):
    http = FakeHTTP(script)
    sleeps = []
    clock = iter(range(0, 10_000, 1)).__next__   # each call advances 1 "second"
    f = HttpFetcher("test-agent", min_interval=1.5, retries=3, backoff=2.0, sleep=sleeps.append, clock=clock, opener=http)
    return f, http, sleeps


class Retries(unittest.TestCase):
    def test_success_first_try(self):
        f, http, _ = fetcher([200])
        self.assertEqual(f.get("https://x/cars"), Response(200, "ok", b"ok"))
        self.assertEqual(http.calls, 1)

    def test_4xx_is_never_retried(self):
        f, http, _ = fetcher([404])
        self.assertEqual(f.get("https://x/cars").status, 404)
        self.assertEqual(http.calls, 1)

    def test_5xx_retried_three_times_with_backoff(self):
        f, http, sleeps = fetcher([500, 502, 503, 500])
        self.assertEqual(f.get("https://x/cars").status, 500)
        self.assertEqual(http.calls, 4)
        self.assertEqual([s for s in sleeps if s >= 2], [2.0, 4.0, 8.0])

    def test_5xx_then_success(self):
        f, http, _ = fetcher([503, 200])
        self.assertEqual(f.get("https://x/cars").status, 200)

    def test_network_errors_raise_after_retries(self):
        err = urllib.error.URLError("no route")
        f, http, _ = fetcher([err, err, err, err])
        with self.assertRaises(FetchError):
            f.get("https://x/cars")
        self.assertEqual(http.calls, 4)

    def test_requests_are_spaced(self):
        f, _, sleeps = fetcher([200, 200])
        f.get("https://x/a")
        f.get("https://x/b")
        self.assertTrue(any(0 < s <= 1.5 for s in sleeps))


class Robots(unittest.TestCase):
    class F:
        def __init__(self, resp):
            self.resp = resp

        def get(self, url):
            return self.resp

    def test_missing_robots_allows(self):
        self.assertTrue(robots_allows(self.F(Response(404, "")), "https://x", "ua", ["/cars"])[0])

    def test_disallow_blocks(self):
        ok, note = robots_allows(self.F(Response(200, "User-agent: *\nDisallow: /cars")), "https://x", "ua", ["/cars"])
        self.assertFalse(ok)
        self.assertIn("/cars", note)


if __name__ == "__main__":
    unittest.main()
