"""Fetch recent videos from curated YouTube channels and rank them.

Uses YouTube's free public channel feeds:
    https://www.youtube.com/feeds/videos.xml?channel_id=UC...
Each entry includes a view count (media:statistics), which we use for ranking.

Ranking: raw views would always favour the biggest channel, so each video is
compared with its own channel's normal. A video doing 3x what that channel's
mature videos usually get is what that audience found unusually valuable.

    outperformance = views / (channel_baseline * maturity)

channel_baseline = median views of the channel's videos older than 7 days
maturity         = min(1, sqrt(age_days / 7)), so a 1-day-old video isn't
                   judged against a full week of views. This curve is a
                   heuristic, not a measured growth model.
"""
from __future__ import annotations

import concurrent.futures
import math
import re
import statistics
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import requests

FEED_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={}"
WINDOW_DAYS = 14
MATURE_DAYS = 7
# Far above a channel's normal is usually paid promotion (e.g. a 30M-view brand
# film on a channel whose videos usually get 400k), not audience-chosen value.
MAX_OUTPERFORMANCE = 25
# Broad channels (topic_filter: true in the config) must match one of these,
# so e.g. YC's "How To Build A Jet Engine" doesn't make the cut.
TOPIC_RE = re.compile(
    r"\b(ai|a\.i\.|agents?|agentic|llms?|gpt|claude|gemini|openai|anthropic|automat\w*|"
    r"startups?|founders?|saas|business|sell\w*|sales|pricing|price|customers?|clients?|"
    r"offers?|revenue|growth|marketing|leads?|agency|service|productiz\w*|bootstrap\w*|mrr|arr)\b",
    re.IGNORECASE,
)
TIMEOUT = 10
NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
}


def parse_feed(xml_text: str) -> list[dict]:
    """Parse a YouTube channel feed into a list of raw video dicts."""
    root = ET.fromstring(xml_text)
    videos = []
    for e in root.findall("atom:entry", NS):
        vid = e.findtext("yt:videoId", default="", namespaces=NS)
        title = (e.findtext("atom:title", default="", namespaces=NS) or "").strip()
        link_el = e.find("atom:link", NS)
        link = link_el.get("href") if link_el is not None else f"https://www.youtube.com/watch?v={vid}"
        group = e.find("media:group", NS)
        desc, thumb, views = "", "", 0
        if group is not None:
            desc = (group.findtext("media:description", default="", namespaces=NS) or "").strip()
            t = group.find("media:thumbnail", NS)
            thumb = t.get("url", "") if t is not None else ""
            s = group.find("media:community/media:statistics", NS)
            try:
                views = int(s.get("views", 0)) if s is not None else 0
            except ValueError:
                views = 0
        if not vid or not title:
            continue
        videos.append({
            "id": vid,
            "title": title,
            "url": link,
            "published": e.findtext("atom:published", default="", namespaces=NS),
            "views": views,
            "thumbnail": thumb,
            "description": desc[:300],
        })
    return videos


def is_short(v: dict) -> bool:
    text = f"{v['title']} {v['description']}".lower()
    return "/shorts/" in v["url"] or "#shorts" in text or "#short " in text


def _age_days(published: str, now: datetime) -> float | None:
    try:
        dt = datetime.fromisoformat(published.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (now - dt).total_seconds() / 86400


def rank_channel(videos: list[dict], channel: dict, now: datetime) -> list[dict]:
    """Return this channel's recent, non-Short videos with an outperformance score."""
    long_form = [v for v in videos if not is_short(v)]
    aged = [(v, _age_days(v["published"], now)) for v in long_form]
    aged = [(v, a) for v, a in aged if a is not None]

    mature = [v["views"] for v, a in aged if a >= MATURE_DAYS and v["views"] > 0]
    pool = mature if len(mature) >= 3 else [v["views"] for v, _ in aged if v["views"] > 0]
    baseline = statistics.median(pool) if pool else 0

    out = []
    for v, age in aged:
        if age > WINDOW_DAYS or age < 0:
            continue
        # Title only: broad channels' boilerplate descriptions always mention startups.
        if channel.get("topic_filter") and not TOPIC_RE.search(v["title"]):
            continue
        maturity = min(1.0, math.sqrt(max(age, 0.5) / MATURE_DAYS))
        score = v["views"] / (baseline * maturity) if baseline else 0.0
        if score > MAX_OUTPERFORMANCE:
            continue
        out.append({
            **v,
            "channel": channel["name"],
            "bucket": channel.get("bucket", "Build"),
            "outperformance": round(score, 2),
            "channel_baseline": int(baseline),
        })
    return out


def fetch_channel(channel: dict, user_agent: str) -> list[dict]:
    resp = requests.get(FEED_URL.format(channel["channel_id"]), headers={"User-Agent": user_agent}, timeout=TIMEOUT)
    resp.raise_for_status()
    return parse_feed(resp.text)


def fetch_videos(channels: list[dict], user_agent: str, now: datetime | None = None):
    """Fetch and rank all channels. Returns (videos sorted best-first, failed list)."""
    now = now or datetime.now(timezone.utc)
    videos, failed = [], []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futures = {ex.submit(fetch_channel, ch, user_agent): ch for ch in channels}
        for fut in concurrent.futures.as_completed(futures):
            ch = futures[fut]
            try:
                raw = fut.result()
                if not raw:
                    failed.append({"name": f"YouTube: {ch['name']}", "detail": "feed returned no entries"})
                    continue
                videos.extend(rank_channel(raw, ch, now))
            except Exception as exc:  # one dead channel must never break the news run
                failed.append({"name": f"YouTube: {ch['name']}", "detail": str(exc)[:120]})
    videos.sort(key=lambda v: v["outperformance"], reverse=True)
    return videos, sorted(failed, key=lambda f: f["name"])
