"""Claim scanning with templates/claims.yaml (proposal 7.5). Used by the lead-in library
test now, and by the M2.5 AI reference drafts later."""
from __future__ import annotations

import functools
import re
import shutil
import subprocess
import unicodedata

try:  # traditional -> simplified: the Python binding if present (pip), else the opencc tool (apt)
    import opencc  # type: ignore

    _T2S = opencc.OpenCC("t2s").convert
except Exception:  # noqa: BLE001
    _T2S = None
    if shutil.which("opencc"):
        def _T2S(text: str) -> str:  # noqa: N802
            out = subprocess.run(["opencc", "-c", "t2s.json"], input=text, capture_output=True,
                                 text=True, timeout=10, check=True).stdout
            return out[:-1] if out.endswith("\n") and not text.endswith("\n") else out

HAS_T2S = _T2S is not None


@functools.lru_cache(maxsize=4096)
def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    if _T2S is not None:
        text = _T2S(text)
    return text.lower()


def _blank(text: str, phrases) -> str:
    """Replace each phrase with same-length filler, so positions stay put and only the phrase goes."""
    for p in phrases or []:
        p = normalize(p)
        text = text.replace(p, "\0" * len(p))
    return text


def _backed(rule, facts: dict) -> bool:
    if not rule:
        return False
    value = facts.get(rule["field"])
    if value is None:
        return False
    if "values" in rule:
        return value in rule["values"]
    if "min" in rule:
        return isinstance(value, (int, float)) and value >= rule["min"]
    if "regex" in rule:
        return bool(re.search(rule["regex"], str(value), re.I))
    return False


def scan(text: str, claims: dict, facts: dict | None = None, allow: list[str] | None = None) -> list[tuple[str, str]]:
    """Unbacked claims in text, as (claim name, matched text). Patterns compile with re.ASCII so
    \\b works between Chinese and Latin text."""
    facts = facts or {}
    t = _blank(normalize(text), allow)
    hits = []
    for c in claims["claims"]:
        tc = _blank(t, c.get("except"))
        for m in re.finditer(c["pattern"], tc, re.ASCII):
            if not _backed(c.get("backed_by"), facts):
                hits.append((c["name"], m.group()))
    acc = claims["accident"]
    if not _backed(acc.get("marked_by"), facts):
        hits += [("accident", m.group()) for m in re.finditer(acc["topic"], t, re.ASCII)]
    return hits
