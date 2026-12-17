"""Daily detail re-fetch and photo cache (proposal 5.2: photos come only from detail pages).

Photos are saved as the dealership serves them. Resizing to posts.photo_long_edge needs
Pillow, which isn't installed yet; that step lands with the M3 email attachments."""
from __future__ import annotations

import hashlib
from pathlib import Path

from . import hillz
from .fetch import Fetcher, FetchError


def fetch_photos(fetcher: Fetcher, page_url: str, listing_id: int, image_base: str,
                 max_photos: int, photo_dir: str | Path) -> tuple[list[Path], str | None]:
    """(saved photo paths in order, alert or None). Already-cached photos are not downloaded again;
    files for photos no longer on the page are removed."""
    try:
        resp = fetcher.get(page_url)
    except FetchError as e:
        return [], f"detail page fetch failed ({e}); no photos"
    urls = hillz.parse_photos(resp.text, image_base) if resp.status == 200 else None
    if urls is None:
        return [], f"detail page returned {resp.status} without photo data; no photos"
    folder = Path(photo_dir) / str(listing_id)
    folder.mkdir(parents=True, exist_ok=True)
    wanted: list[Path] = []
    failed = 0
    for i, url in enumerate(urls[:max_photos], 1):
        ext = Path(url.split("?")[0]).suffix.lower() or ".jpg"
        path = folder / f"{i:02d}-{hashlib.sha1(url.encode()).hexdigest()[:10]}{ext}"
        if not path.exists():
            try:
                r = fetcher.get(url)
            except FetchError:
                failed += 1
                continue
            if r.status != 200 or not r.content:
                failed += 1
                continue
            path.write_bytes(r.content)
        wanted.append(path)
    for old in folder.iterdir():
        if old not in wanted:
            old.unlink()
    alert = f"{failed} of {min(len(urls), max_photos)} photos failed to download" if failed else None
    if not urls:
        alert = "detail page lists no photos"
    return wanted, alert
