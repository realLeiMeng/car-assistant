"""External heartbeat (healthchecks.io style): GET <url> on success, <url>/fail on failure.

If the VM, the network or Gmail is down, no alert email can go out; the heartbeat service
notices the missing ping and tells Lei on its own channel (proposal 6, risks)."""
from __future__ import annotations

import urllib.request


def ping(url: str, ok: bool, opener=urllib.request.urlopen, timeout: float = 15) -> str | None:
    """Returns an error message instead of raising: a heartbeat problem must not break the run."""
    if not url:
        return None
    target = url.rstrip("/") + ("" if ok else "/fail")
    try:
        with opener(urllib.request.Request(target, headers={"User-Agent": "car-assistant"}), timeout=timeout) as r:
            r.read()
        return None
    except Exception as e:  # noqa: BLE001
        return f"heartbeat ping failed: {e}"
