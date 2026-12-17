"""Polite HTTP fetching: one request at a time, minimum spacing, retries only on 5xx and network errors."""
from __future__ import annotations

import socket
import time
import urllib.error
import urllib.request
import urllib.robotparser
from dataclasses import dataclass
from typing import Callable, Protocol


@dataclass
class Response:
    status: int
    text: str
    content: bytes = b""


class FetchError(Exception):
    """The request failed at the network level after all retries."""


class Fetcher(Protocol):
    def get(self, url: str) -> Response: ...


class HttpFetcher:
    def __init__(
        self,
        user_agent: str,
        min_interval: float = 1.5,
        retries: int = 3,
        backoff: float = 2.0,
        timeout: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        opener: Callable = urllib.request.urlopen,
    ):
        self.user_agent = user_agent
        self.min_interval = min_interval
        self.retries = retries
        self.backoff = backoff
        self.timeout = timeout
        self._sleep = sleep
        self._clock = clock
        self._open = opener
        self._last: float | None = None

    def _space(self) -> None:
        if self._last is not None:
            wait = self.min_interval - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)

    def _once(self, url: str) -> tuple[int | None, bytes, str, Exception | None]:
        self._space()
        req = urllib.request.Request(url, headers={"User-Agent": self.user_agent, "Accept": "text/html,image/*,*/*"})
        try:
            with self._open(req, timeout=self.timeout) as r:
                return r.status, r.read(), r.headers.get_content_charset() or "utf-8", None
        except urllib.error.HTTPError as e:
            return e.code, e.read(), "utf-8", None
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
            return None, b"", "utf-8", e
        finally:
            self._last = self._clock()

    def get(self, url: str) -> Response:
        """Text and raw bytes; photos use .content."""
        attempt = 0
        while True:
            status, body, charset, err = self._once(url)
            if status is not None and status < 500:
                return Response(status, body.decode(charset, errors="replace"), body)  # success or 4xx: never retried
            attempt += 1
            if attempt > self.retries:
                if status is None:
                    raise FetchError(f"{url}: {err}")
                return Response(status, body.decode(charset, errors="replace"), body)
            self._sleep(self.backoff ** attempt)


def robots_allows(fetcher: Fetcher, base: str, user_agent: str, paths: list[str]) -> tuple[bool, str]:
    """Check robots.txt. A missing robots.txt (404) allows everything."""
    try:
        resp = fetcher.get(f"{base}/robots.txt")
    except FetchError as e:
        return True, f"robots.txt unreachable ({e}); proceeding"
    if resp.status == 404:
        return True, "no robots.txt"
    if resp.status != 200:
        return True, f"robots.txt returned {resp.status}; proceeding"
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(resp.text.splitlines())
    blocked = [p for p in paths if not rp.can_fetch(user_agent, f"{base}{p}")]
    if blocked:
        return False, f"robots.txt disallows {', '.join(blocked)}"
    return True, "robots.txt allows the pages we use"
