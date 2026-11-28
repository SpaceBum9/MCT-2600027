#!/usr/bin/env python3
"""Local tests for themed headline fetch (dedupe, window widening, empty fallback)."""
from __future__ import annotations

import sys
import types
from datetime import datetime, timezone
from pathlib import Path

# The author module imports feedparser and requests at load time.
fake_fp = types.ModuleType("feedparser")
fake_fp.USER_AGENT = ""
fake_fp.parse = lambda url: types.SimpleNamespace(entries=[])
sys.modules.setdefault("feedparser", fake_fp)
sys.modules.setdefault("requests", types.ModuleType("requests"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import author  # noqa: E402


def entry(title, link="https://news.example/x", published=None, outlet="Blatt"):
    src = types.SimpleNamespace(get=lambda k, d="": outlet if k == "title" else d, title=outlet)
    st = published.timetuple() if published else None
    return types.SimpleNamespace(title=title, link=link, source=src, published_parsed=st, updated_parsed=st)


def test_dedupe_and_limit():
    items = [
        entry("Fall in Berlin - Blatt", "https://a", datetime(2026, 11, 28, 10, tzinfo=timezone.utc)),
        entry("Fall in Berlin – Anderes Blatt", "https://b", datetime(2026, 11, 28, 9, tzinfo=timezone.utc)),
        entry("Bericht aus Wien - Blatt", "https://c", datetime(2026, 11, 28, 8, tzinfo=timezone.utc)),
    ]
    merged = author.merge_entries([author.parse_entry(x) for x in items])
    assert len(merged) == 2
    assert merged[0]["title"].startswith("Fall in Berlin")
    assert len(author.public_items(merged)) == 2
    assert len(author.public_items(merged * 10)) == 8


def test_widen_then_enough():
    calls = []

    def parse(url):
        calls.append(url)
        if "when%3A1d" in url or "when:1d" in url:
            return types.SimpleNamespace(entries=[])
        pubs = datetime(2026, 11, 27, 12, tzinfo=timezone.utc)
        return types.SimpleNamespace(entries=[
            entry(f"Meldung {i} - Blatt", f"https://n/{i}", pubs) for i in range(6)
        ])

    got = author.fetch_world_entries(parse=parse)
    assert len(got) == 6
    assert any("when%3A2d" in u or "when:2d" in u for u in calls)


def test_empty_never_raises():
    def parse(url):
        return types.SimpleNamespace(entries=[])

    got = author.fetch_world_entries(parse=parse)
    assert got == []
    assert "keine aktuellen" in author.format_impulses(got)
    text = author.ensure_support_line("Kurzer Text ohne Nummer.")
    assert "116 016" in text


if __name__ == "__main__":
    test_dedupe_and_limit()
    test_widen_then_enough()
    test_empty_never_raises()
    print("test_author ok")
