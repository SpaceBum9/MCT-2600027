#!/usr/bin/env python3
"""
Autor von der Welt — themed RSS → Gemini briefing → MCT ATM envelope → public page.
Secrets and the web-app URL stay in the environment. Never committed.

2026-11-28: each run publishes the briefing on the Welt-Signal page
(date in Europe/Berlin, text, watermark / trace id, source headlines with links).
Publishing authenticates with the workflow's OIDC identity token; no shared secret is stored.

2026-11-28 (evening): the briefing is about violence against women and femicides
(Germany/DACH first, then major international reports).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

import feedparser
import requests

NODE = os.getenv("MCT_NODE", "AUTOR_VON_DER_WELT")
MODEL = os.getenv("MCT_GEMINI_MODEL", "gemini-2.5-flash")
PUBLISH_URL = os.getenv("WELT_SIGNAL_PUBLISH_URL", "https://bilo2026.com/welt-signal/ingest")
PUBLISH_AUDIENCE = os.getenv("WELT_SIGNAL_AUDIENCE", "https://bilo2026.com/welt-signal")
TITLE = "Welt-Signal: Gewalt gegen Frauen"
SUPPORT_LINE = (
    "Hilfetelefon Gewalt gegen Frauen 116 016 "
    "(24/7, kostenlos, anonym, in vielen Sprachen). Im Notfall 110."
)
FOCUS = "gewalt-gegen-frauen"
MAX_ITEMS = 8
MIN_ITEMS = 5
GN_BASE = "https://news.google.com/rss/search"
GN_PARAMS = {"hl": "de", "gl": "DE", "ceid": "DE:de"}
DEFAULT_QUERIES = (
    'Femizid OR Femizide OR "Gewalt gegen Frauen" OR "häusliche Gewalt" OR "sexualisierte Gewalt"',
    'femicide OR "violence against women" OR "gender-based violence"',
)
TIME_WINDOWS = ("1d", "2d", "7d", "")  # empty = no when: limiter
feedparser.USER_AGENT = "Welt-Signal/1.0 (+https://bilo2026.com/welt-signal)"

# Kept as a documented default for MCT_RSS_URL. An explicit env value still
# overrides the query list and is fetched first; if it is empty, the queries run.
RSS_FEED_URL = os.getenv(
    "MCT_RSS_URL",
    GN_BASE
    + "?"
    + urlencode({**GN_PARAMS, "q": DEFAULT_QUERIES[0] + " when:2d"}, quote_via=quote),
)

QUIET_DAY_TEXT = (
    f"**{TITLE}**\n\n"
    "Heute liegen in den ausgewerteten Meldungen keine neuen Berichte "
    "zu Gewalt gegen Frauen oder Femiziden vor. Das bedeutet nicht, "
    "dass es keine Fälle gibt.\n\n"
    f"{SUPPORT_LINE}"
)

PROMPT = """
Du schreibst das tägliche '{title}'.

Aufgabe: Fasse die folgenden aktuellen Schlagzeilen zu einem sachlichen Kurzbericht auf Deutsch zusammen (höchstens 200 Wörter). Der Titel lautet '{title}'.

Regeln:
- Schreibe nüchtern, respektvoll und faktisch. Keine Sensationssprache, keine grafischen Details.
- Nenne keine Opfer namentlich.
- Verwende das Wort 'Femizid' nur, wenn aus der Meldung hervorgeht, dass eine Frau getötet wurde, weil sie eine Frau ist. Sonst neutrale Formulierung (Tötung, tödliche Gewalt).
- Erfinde keine Fakten, die über die Schlagzeilen hinausgehen. Wenn etwas unklar ist, sag das.
- Schwerpunkt: Deutschland und der deutschsprachige Raum, danach wichtige internationale Meldungen.
- Schließe immer mit genau dieser Hilfszeile: {support}

Impulse:
{news_data}
""".strip()


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def berlin_date() -> str:
    return datetime.now(ZoneInfo("Europe/Berlin")).strftime("%Y-%m-%d")


def search_url(query: str, window: str = "") -> str:
    q = f"{query} when:{window}" if window else query
    return GN_BASE + "?" + urlencode({**GN_PARAMS, "q": q}, quote_via=quote)


def _outlet(entry: Any) -> str:
    src = getattr(entry, "source", None)
    if src is None:
        return ""
    if hasattr(src, "get"):
        return str(src.get("title", "") or "")
    return str(getattr(src, "title", "") or "")


def _published(entry: Any) -> datetime | None:
    for attr in ("published_parsed", "updated_parsed"):
        t = getattr(entry, attr, None)
        if t:
            try:
                return datetime(*t[:6], tzinfo=timezone.utc)
            except (TypeError, ValueError):
                continue
    return None


def parse_entry(entry: Any) -> dict[str, Any] | None:
    title = str(getattr(entry, "title", "") or "").strip()
    url = str(getattr(entry, "link", "") or "").strip()
    if not title:
        return None
    return {
        "title": title,
        "url": url,
        "outlet": _outlet(entry),
        "published": _published(entry),
    }


def entry_key(item: dict[str, Any]) -> str:
    title = re.sub(r"\s+[-–|]\s+.*$", "", item["title"]).casefold()
    title = re.sub(r"\s+", " ", title).strip()
    return title or item.get("url", "")


def fetch_feed(url: str, parse=feedparser.parse) -> list[dict[str, Any]]:
    feed = parse(url)
    out: list[dict[str, Any]] = []
    for raw in getattr(feed, "entries", []) or []:
        item = parse_entry(raw)
        if item:
            out.append(item)
    return out


def merge_entries(*groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for group in groups:
        for item in group:
            key = entry_key(item)
            if key not in seen:
                seen[key] = item
    ranked = sorted(
        seen.values(),
        key=lambda e: e.get("published") or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    return ranked


def public_items(items: list[dict[str, Any]], limit: int = MAX_ITEMS) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for item in items[:limit]:
        out.append(
            {
                "title": item["title"],
                "url": item.get("url", ""),
                "outlet": item.get("outlet", ""),
            }
        )
    return out


def fetch_world_entries(parse=feedparser.parse) -> list[dict[str, str]]:
    """Fetch, merge and dedupe themed headlines. Never raises on an empty feed."""
    collected: list[dict[str, Any]] = []
    override = os.getenv("MCT_RSS_URL", "").strip()
    if override:
        collected = merge_entries(collected, fetch_feed(override, parse=parse))
        if len(collected) >= MIN_ITEMS:
            return public_items(collected)

    raw_queries = os.getenv("MCT_RSS_QUERIES", "").strip()
    queries = (
        tuple(q.strip() for q in raw_queries.split("\n") if q.strip())
        if raw_queries
        else DEFAULT_QUERIES
    )

    for window in TIME_WINDOWS:
        batch: list[dict[str, Any]] = []
        for query in queries:
            batch.extend(fetch_feed(search_url(query, window), parse=parse))
        collected = merge_entries(collected, batch)
        if len(collected) >= MIN_ITEMS:
            break
    return public_items(collected)


def format_impulses(entries: list[dict[str, str]]) -> str:
    if not entries:
        return "(keine aktuellen Schlagzeilen in den ausgewerteten Quellen)"
    return "\n".join(f"- {e['title']}: {e['url']}" for e in entries)


def fetch_latest_world_signal() -> str:
    return format_impulses(fetch_world_entries())


def ensure_support_line(text: str) -> str:
    if "116 016" in text:
        return text.rstrip()
    return text.rstrip() + "\n\n" + SUPPORT_LINE


def write_world_article(news_data: str, api_key: str) -> str:
    from google import genai

    client = genai.Client(api_key=api_key)
    prompt = PROMPT.format(title=TITLE, support=SUPPORT_LINE, news_data=news_data)
    response = client.models.generate_content(model=MODEL, contents=prompt)
    text = (response.text or "").strip()
    if not text:
        raise RuntimeError("Gemini returned empty briefing")
    return ensure_support_line(text)


def stamp_envelope(title: str, article_text: str, news_data: str) -> dict[str, Any]:
    utc = utc_now()
    body = {
        "atm": "MCT_ATM",
        "grade": "GOLD",
        "payload_type": "AUTHOR_SIGNAL",
        "node": NODE,
        "title": title,
        "content": article_text,
        "phase_angle": 0.0,
        "utc": utc,
        "source": "themed:gewalt-gegen-frauen",
        "impulse": news_data,
    }
    digest = hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    body["watermark"] = "wm_" + digest[:32]
    body["trace_id"] = body["watermark"]
    return body


def dispatch_to_workspace(payload: dict[str, Any]) -> dict[str, Any]:
    url = os.getenv("MCT_TELEMETRY_URL", "").strip()
    if not url or "YOUR_DEPLOYMENT_ID" in url:
        return {
            "status": "skipped",
            "reason": "no_url",
            "claims_external_delivery": False,
        }

    body = dict(payload)
    token = os.getenv("MCT_WEBHOOK_TOKEN", "").strip()
    if token:
        body["token"] = token

    res = requests.post(
        url,
        data=json.dumps(body, separators=(",", ":")),
        headers={"Content-Type": "application/json"},
        timeout=20,
        allow_redirects=True,
    )
    parsed: Any
    try:
        parsed = res.json()
    except ValueError:
        parsed = res.text[:500]
    ok = 200 <= res.status_code < 300
    return {
        "status": "SUCCESS" if ok else "ERROR",
        "http_status": res.status_code,
        "body": parsed,
        "claims_external_delivery": ok,
    }


def publish_public(payload: dict[str, Any], entries: list[dict[str, str]]) -> dict[str, Any]:
    """POST the briefing to the public Welt-Signal page. Token is never printed."""
    if os.getenv("WELT_SIGNAL_PUBLISH", "1") == "0":
        return {"status": "skipped", "reason": "disabled"}
    req_url = os.getenv("ACTIONS_ID_TOKEN_REQUEST_URL", "").strip()
    req_tok = os.getenv("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "").strip()
    if not req_tok or not req_url:
        return {"status": "skipped", "reason": "no_oidc"}

    idr = requests.get(
        f"{req_url}&audience={quote(PUBLISH_AUDIENCE, safe='')}",
        headers={"Authorization": f"Bearer {req_tok}"},
        timeout=20,
    )
    idr.raise_for_status()
    id_token = idr.json()["value"]

    body = {
        "date": berlin_date(),
        "title": payload["title"],
        "text": payload["content"],
        "watermark": payload["watermark"],
        "trace_id": payload["trace_id"],
        "grade": payload["grade"],
        "generated_at": payload["utc"],
        "model": MODEL,
        "focus": FOCUS,
        "sources": entries,
    }
    res = requests.post(
        PUBLISH_URL,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": f"Bearer {id_token}",
        },
        timeout=30,
    )
    try:
        parsed: Any = res.json()
    except ValueError:
        parsed = res.text[:300]
    ok = 200 <= res.status_code < 300
    return {"status": "SUCCESS" if ok else "ERROR", "http_status": res.status_code, "body": parsed}


def main() -> int:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("author: GEMINI_API_KEY missing", file=sys.stderr)
        return 2

    print("Fetching world signals...")
    entries = fetch_world_entries()
    raw_news = format_impulses(entries)
    print(f"Headlines: {len(entries)}")

    if entries:
        print("Drafting article...")
        article = write_world_article(raw_news, api_key)
    else:
        print("No headlines after widening the window; publishing the quiet-day note.")
        article = QUIET_DAY_TEXT

    payload = stamp_envelope(TITLE, article, raw_news)
    print(json.dumps({"watermark": payload["watermark"], "utc": payload["utc"], "headlines": len(entries)}, indent=2))
    print(article)

    print("Publishing to Workspace...")
    result = dispatch_to_workspace(payload)
    print("Google Workspace Sync Result:", json.dumps(result, ensure_ascii=False))

    print("Publishing to the public Welt-Signal page...")
    public = publish_public(payload, entries)
    print("Welt-Signal page result:", json.dumps(public, ensure_ascii=False))

    ok = result.get("status") in {"SUCCESS", "skipped"} and public.get("status") in {"SUCCESS", "skipped"}
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
