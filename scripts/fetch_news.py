#!/usr/bin/env python3
"""
AI News Dashboard - Main RSS Fetch Pipeline

Fetches articles from configured RSS feeds, deduplicates, categorizes,
scores, and writes output to docs/data/latest.json with daily archiving.

Usage:
    python scripts/fetch_news.py
"""

import concurrent.futures
import math
import hashlib
import json
import os
import re
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import feedparser
import requests
import yaml
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
FEEDS_CONFIG_PATH = SCRIPT_DIR / "feeds_config.yaml"
STATE_DIR = PROJECT_ROOT / "state"
FEED_HEALTH_PATH = STATE_DIR / "feed_health.json"
OUTPUT_DIR = PROJECT_ROOT / "docs" / "data"
ARCHIVE_DIR = OUTPUT_DIR / "archive"
LATEST_JSON_PATH = OUTPUT_DIR / "latest.json"

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
# Browser UA: some publishers (e.g. VentureBeat) rate-limit or block bot-style agents.
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
MAX_CONCURRENT = 3
FETCH_TIMEOUT = 10  # seconds
ARCHIVE_RETENTION_DAYS = 30
# Some feeds (OpenAI, Hugging Face) ship their entire archive back to 2015.
# Without a cutoff latest.json grew to 3,000+ articles / 3 MB, which is slow on
# a phone or iPad. arXiv posts hundreds of papers a day, so it gets a shorter window.
MAX_AGE_DAYS = 14
MAX_AGE_RESEARCH_DAYS = 3
# arXiv's daily feeds alone carry ~700 same-day papers, which buried the news.
MAX_RESEARCH_ARTICLES = 75
# Research scores at half weight so fresh papers sit below fresh news.
RESEARCH_SCORE_FACTOR = 0.5
SCHEMA_VERSION = 2

# ---------------------------------------------------------------------------
# Ensure scripts/ is on sys.path so sibling module imports resolve.
# This must happen before the stub imports below.
# ---------------------------------------------------------------------------
_SCRIPT_DIR_STR = str(SCRIPT_DIR)
if _SCRIPT_DIR_STR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR_STR)

# ---------------------------------------------------------------------------
# Stub imports for modules that will be implemented separately.
# When dedup.py and categorize.py exist, these will resolve normally.
# Until then, fall back to passthrough stubs.
# ---------------------------------------------------------------------------
try:
    from dedup import deduplicate_articles
except ImportError:
    def deduplicate_articles(articles):
        """Passthrough stub until dedup module is implemented."""
        return articles

try:
    from categorize import categorize_articles
except ImportError:
    def categorize_articles(articles, config):
        """Passthrough stub until categorize module is implemented."""
        return articles


# ===========================================================================
# Config loading
# ===========================================================================

def load_feeds_config():
    """Load and return the feeds configuration from YAML."""
    with open(FEEDS_CONFIG_PATH, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_feed_health():
    """Load feed health state. Returns empty dict if file is missing."""
    if FEED_HEALTH_PATH.exists():
        with open(FEED_HEALTH_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh)
    return {}


def save_feed_health(health):
    """Persist feed health state to disk."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(FEED_HEALTH_PATH, "w", encoding="utf-8") as fh:
        json.dump(health, fh, indent=2, default=str)


# ===========================================================================
# Article ID generation
# ===========================================================================

def _normalize_url(url):
    """Normalize a URL for consistent hashing."""
    parsed = urllib.parse.urlparse(url)
    # Lowercase scheme and host, strip trailing slash, drop fragment
    normalized = urllib.parse.urlunparse((
        parsed.scheme.lower(),
        parsed.netloc.lower(),
        parsed.path.rstrip("/"),
        parsed.params,
        parsed.query,
        "",  # drop fragment
    ))
    return normalized


def generate_article_id(url, source_name=None, title=None):
    """Generate a stable article ID.

    Primary: sha256 of the normalized URL.
    Fallback (no usable URL): sha256 of source_name + lowercase stripped title.
    """
    if url and urllib.parse.urlparse(url).scheme in ("http", "https"):
        return hashlib.sha256(_normalize_url(url).encode("utf-8")).hexdigest()
    # Fallback
    fallback_key = (source_name or "") + (title or "").lower().strip()
    return hashlib.sha256(fallback_key.encode("utf-8")).hexdigest()


# ===========================================================================
# URL validation
# ===========================================================================

def is_valid_article_url(url):
    """Only allow http and https schemes."""
    if not url:
        return False
    parsed = urllib.parse.urlparse(url)
    return parsed.scheme in ("http", "https")


# ===========================================================================
# HTML stripping
# ===========================================================================

def strip_html(text):
    """Remove HTML tags and return plain text using BeautifulSoup."""
    if not text:
        return ""
    return BeautifulSoup(text, "html.parser").get_text(separator=" ", strip=True)


# ===========================================================================
# arXiv helpers
# ===========================================================================

_ARXIV_ID_RE = re.compile(r"(\d{4}\.\d{4,5})")


def extract_arxiv_id(url):
    """Extract arXiv paper ID (e.g. '2601.13383') from a URL."""
    if not url:
        return None
    match = _ARXIV_ID_RE.search(url)
    return match.group(1) if match else None


# ===========================================================================
# Date parsing
# ===========================================================================

def parse_published_date(entry):
    """Return an ISO-8601 string for the entry's published date.

    feedparser provides *_parsed as a time.struct_time.  We convert to
    a timezone-aware datetime in UTC and return the ISO string.
    Falls back to the current UTC time if parsing fails.
    """
    for attr in ("published_parsed", "updated_parsed"):
        struct = getattr(entry, attr, None)
        if struct:
            try:
                dt = datetime(*struct[:6], tzinfo=timezone.utc)
                return dt.isoformat()
            except Exception:
                continue
    return datetime.now(timezone.utc).isoformat()


def apply_story_boost(articles, stories):
    """Coverage is the strongest signal of importance (Techmeme, Google News):
    the lead of a story covered by N independent outlets gets +8*log2(N)."""
    by_id = {a["id"]: a for a in articles}
    for s in stories:
        lead = by_id.get(s["lead"])
        if lead:
            lead["score"] = round(lead.get("score", 0) + 8 * math.log2(max(s["coverage"], 1)), 2)
            lead["coverage"] = s["coverage"]
    articles.sort(key=lambda a: a.get("score", 0), reverse=True)
    return articles


def clean_coverage(articles):
    """Keep only genuine cross-outlet coverage in also_covered_by.

    Dedup records a source as "also covering" a story even when it's the same
    outlet (two Simon Willison posts) or an arXiv paper cross-listed in cs.AI and
    cs.CL. Those inflated the coverage bonus and the "Top stories" ranking.
    """
    for a in articles:
        own = a.get("source", "")
        own_arxiv = own.lower().startswith("arxiv")
        seen, kept = set(), []
        for src in a.get("also_covered_by") or []:
            if src == own or src in seen or (own_arxiv and str(src).lower().startswith("arxiv")):
                continue
            seen.add(src)
            kept.append(src)
        a["also_covered_by"] = kept
    return articles


_IMG_RE = re.compile(r'<img[^>]+src=["\'](https?://[^"\']+)["\']', re.IGNORECASE)
_BAD_IMG_RE = re.compile(r"(pixel|tracking|feedburner|gravatar|emoji|1x1|spacer|\.gif(\?|$))", re.IGNORECASE)


def extract_image(entry, raw_html=""):
    """Best thumbnail for a feed entry: media tags, image enclosures, then the first <img>."""
    candidates = []
    for key in ("media_thumbnail", "media_content"):
        for m in entry.get(key, []) or []:
            url = m.get("url", "")
            if key == "media_content" and m.get("medium") not in (None, "image") and not str(m.get("type", "")).startswith("image"):
                continue
            candidates.append(url)
    for enc in entry.get("enclosures", []) or []:
        if str(enc.get("type", "")).startswith("image"):
            candidates.append(enc.get("href") or enc.get("url", ""))
    contents = " ".join(c.get("value", "") for c in (entry.get("content", []) or []))
    candidates.extend(_IMG_RE.findall(f"{raw_html} {contents}"))
    for url in candidates:
        if url and url.startswith("https://") and not _BAD_IMG_RE.search(url):
            return url[:500]
    return None


def filter_by_age(articles, now=None):
    """Keep news from the last MAX_AGE_DAYS and research from the last MAX_AGE_RESEARCH_DAYS."""
    now = now or datetime.now(timezone.utc)
    kept = []
    for a in articles:
        try:
            published = datetime.fromisoformat(a["published"])
        except (KeyError, TypeError, ValueError):
            kept.append(a)  # unparseable date: keep rather than silently lose it
            continue
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        max_days = MAX_AGE_RESEARCH_DAYS if a.get("is_research") else MAX_AGE_DAYS
        if now - published <= timedelta(days=max_days):
            kept.append(a)

    # Cap research volume, keeping the newest papers.
    research = sorted((a for a in kept if a.get("is_research")),
                      key=lambda a: str(a.get("published", "")), reverse=True)
    drop = {id(a) for a in research[MAX_RESEARCH_ARTICLES:]}
    return [a for a in kept if id(a) not in drop]


_PRERELEASE_RE = re.compile(
    r"(?:^|[\s.\-_v])(?:alpha|beta|rc\d*|nightly|preview)(?:$|[\s.\-_\d])",
    re.IGNORECASE,
)


def is_prerelease_title(title: str) -> bool:
    """Return True if a release title indicates alpha/beta/rc/nightly/preview."""
    return bool(_PRERELEASE_RE.search(title or ""))


def format_release_title(title: str) -> tuple[str, bool]:
    """Label prerelease titles clearly with [Prerelease] so they never masquerade as stable."""
    clean = (title or "").strip()
    if is_prerelease_title(clean):
        if not clean.startswith("[Prerelease]"):
            clean = f"[Prerelease] {clean}"
        return clean, True
    return clean, False


# ===========================================================================
# Single feed fetcher
# ===========================================================================

def fetch_single_feed(feed_cfg, health):
    """Fetch one RSS feed and return a list of article dicts.

    Uses ETag / If-Modified-Since when available in health state.
    Returns (articles, updated_health_entry).
    """
    feed_name = feed_cfg["name"]
    url = feed_cfg["url"]
    health_entry = health.get(feed_name, {})
    articles = []

    headers = {"User-Agent": USER_AGENT}
    etag = health_entry.get("etag")
    last_modified = health_entry.get("last_modified")
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified

    new_health = {
        "url": url,
        "last_checked": datetime.now(timezone.utc).isoformat(),
    }

    try:
        resp = requests.get(url, headers=headers, timeout=FETCH_TIMEOUT)
        new_health["status_code"] = resp.status_code

        if resp.status_code == 304:
            # Unchanged since last run. latest.json is rebuilt from scratch each run,
            # so returning nothing here would drop this source's articles for the day.
            # Re-fetch once without conditional headers instead.
            headers.pop("If-None-Match", None)
            headers.pop("If-Modified-Since", None)
            resp = requests.get(url, headers=headers, timeout=FETCH_TIMEOUT)
            new_health["status_code"] = resp.status_code

        if resp.status_code != 200:
            new_health["result"] = "http_error"
            new_health["error"] = f"HTTP {resp.status_code}"
            return articles, new_health

        # Capture caching headers for next run
        new_health["etag"] = resp.headers.get("ETag", etag)
        new_health["last_modified"] = resp.headers.get("Last-Modified", last_modified)

        parsed = feedparser.parse(resp.content)

        if parsed.bozo and not parsed.entries:
            new_health["result"] = "parse_error"
            new_health["error"] = str(getattr(parsed, "bozo_exception", "Unknown parse error"))
            return articles, new_health

        is_arxiv = feed_cfg.get("is_research", False) and "arxiv" in url.lower()

        for entry in parsed.entries:
            link = getattr(entry, "link", "") or ""
            if not is_valid_article_url(link):
                continue

            title = strip_html(getattr(entry, "title", "") or "")
            if not title:
                continue
            title, is_prerelease = format_release_title(title)

            raw_summary = (getattr(entry, "summary", "") or getattr(entry, "description", "") or "")
            summary = strip_html(raw_summary)

            article = {
                "id": generate_article_id(link, source_name=feed_name, title=title),
                "title": title,
                "url": link,
                "published": parse_published_date(entry),
                "summary": summary,
                "source": feed_name,
                "source_tier": feed_cfg.get("tier", 99),
                "authority_weight": feed_cfg.get("authority_weight", 10),
                "is_research": feed_cfg.get("is_research", False),
                "is_aggregator": feed_cfg.get("is_aggregator", False),
                "section": feed_cfg.get("section", "news"),
            }
            if feed_cfg.get("is_official"):
                article["is_official"] = True
            if is_prerelease:
                article["is_prerelease"] = True
            image = extract_image(entry, raw_summary)
            if image:
                article["image"] = image

            if is_arxiv:
                arxiv_id = extract_arxiv_id(link)
                if arxiv_id:
                    article["arxiv_id"] = arxiv_id

            articles.append(article)

        new_health["result"] = "ok"
        new_health["article_count"] = len(articles)

    except requests.exceptions.Timeout:
        new_health["result"] = "timeout"
        new_health["error"] = f"Timeout after {FETCH_TIMEOUT}s"
    except requests.exceptions.RequestException as exc:
        new_health["result"] = "request_error"
        new_health["error"] = str(exc)
    except Exception as exc:
        new_health["result"] = "unexpected_error"
        new_health["error"] = str(exc)

    return articles, new_health


# ===========================================================================
# Scoring and tiering
# ===========================================================================

def score_articles(articles):
    """Assign a relevance score and tier label to each article.

    Scoring factors:
      - authority_weight from feed config (0-40 range)
      - recency bonus (up to 30 points, linear decay over 48 hours)
      - cross-coverage bonus (+5 per other source covering the story, max 15)
      - research papers count at half weight: arXiv posts hundreds of fresh
        papers a day, and a bonus here used to push them above all news

    Tiers are assigned among news articles only (research is always Standard):
      - Trending  = top 10 %
      - Notable   = top 30 % (but not Trending)
      - Standard  = everything else
    """
    now = datetime.now(timezone.utc)

    for article in articles:
        score = float(article.get("authority_weight", 10))

        # Recency bonus (max 30 pts, linear decay over 48 h)
        try:
            pub = datetime.fromisoformat(article["published"])
            if pub.tzinfo is None:
                pub = pub.replace(tzinfo=timezone.utc)
            age_hours = max(0, (now - pub).total_seconds() / 3600)
            score += max(0, 30 * (1 - age_hours / 48))
        except Exception:
            pass

        if article.get("is_research"):
            score *= RESEARCH_SCORE_FACTOR

        # Stories several outlets picked up rank higher ("Most discussed")
        score += min(15, 5 * len(article.get("also_covered_by") or []))

        if article.get("is_prerelease"):
            score = max(0.0, score - 15.0)

        article["score"] = round(score, 2)

    scored = sorted(articles, key=lambda a: a["score"], reverse=True)
    news = [a for a in scored if not a.get("is_research")]
    top_10_cutoff = max(1, int(len(news) * 0.10))
    top_30_cutoff = max(top_10_cutoff + 1, int(len(news) * 0.30))
    rank = {id(a): i for i, a in enumerate(news)}

    for article in scored:
        idx = rank.get(id(article))
        if idx is None:
            article["tier"] = "Standard"
        elif idx < top_10_cutoff:
            article["tier"] = "Trending"
        elif idx < top_30_cutoff:
            article["tier"] = "Notable"
        else:
            article["tier"] = "Standard"

    return scored


# ===========================================================================
# Output writing
# ===========================================================================

def feed_failures(health):
    """Feeds that errored, or answered but contained no entries at all."""
    failed = []
    for name, h in sorted((health or {}).items()):
        result = h.get("result")
        if result != "ok":
            failed.append({"name": name, "detail": h.get("error") or result or "unknown"})
        elif h.get("article_count", 1) == 0:
            failed.append({"name": name, "detail": "feed returned no entries"})
    return failed


def write_latest_json(articles, health=None, videos=None, videos_failed=None, stories=None, extras=None):
    """Write articles to docs/data/latest.json."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    payload = {
        "schema_version": SCHEMA_VERSION,
        "last_updated": datetime.now(timezone.utc).isoformat(),
        "article_count": len(articles),
        "feeds_failed": feed_failures(health) + list(videos_failed or []),
        "videos": videos or [],
        "stories": stories or [],
        "extras": extras or {},
        "articles": articles,
    }

    with open(LATEST_JSON_PATH, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False, default=str)

    print(f"[output] Wrote {len(articles)} articles to {LATEST_JSON_PATH}")


def write_archive(articles):
    """Write today's archive file to docs/data/archive/YYYY-MM-DD.json."""
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    archive_path = ARCHIVE_DIR / f"{today}.json"

    payload = {
        "schema_version": SCHEMA_VERSION,
        "archived_at": datetime.now(timezone.utc).isoformat(),
        "article_count": len(articles),
        "articles": articles,
    }

    with open(archive_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False, default=str)

    print(f"[archive] Wrote archive to {archive_path}")


def prune_archive():
    """Remove archive files older than ARCHIVE_RETENTION_DAYS."""
    if not ARCHIVE_DIR.exists():
        return

    cutoff = datetime.now(timezone.utc) - timedelta(days=ARCHIVE_RETENTION_DAYS)
    removed = 0

    for fpath in ARCHIVE_DIR.iterdir():
        if not fpath.name.endswith(".json"):
            continue
        date_str = fpath.stem  # e.g. "2025-12-01"
        try:
            file_date = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            if file_date < cutoff:
                fpath.unlink()
                removed += 1
        except ValueError:
            continue

    if removed:
        print(f"[archive] Pruned {removed} archive file(s) older than {ARCHIVE_RETENTION_DAYS} days")


# ===========================================================================
# Main pipeline
# ===========================================================================

def main():
    print("=" * 60)
    print("AI News Dashboard - Feed Fetch Pipeline")
    print(f"Started at {datetime.now(timezone.utc).isoformat()}")
    print("=" * 60)

    # 1. Load config and state
    config = load_feeds_config()
    feeds = config.get("feeds", [])
    health = load_feed_health()

    if not feeds:
        print("[error] No feeds configured in feeds_config.yaml")
        sys.exit(1)

    # 2. Separate regular feeds from conditional catch-all
    regular_feeds = [f for f in feeds if not f.get("backfill_only", False)]
    backfill_feeds = [f for f in feeds if f.get("backfill_only", False)]

    # 3. Fetch regular feeds with bounded concurrency
    all_articles = []
    updated_health = {}

    print(f"\n[fetch] Fetching {len(regular_feeds)} regular feed(s) "
          f"(max {MAX_CONCURRENT} concurrent)...\n")

    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_CONCURRENT) as executor:
        future_to_feed = {
            executor.submit(fetch_single_feed, feed, health): feed
            for feed in regular_feeds
        }

        for future in concurrent.futures.as_completed(future_to_feed):
            feed = future_to_feed[future]
            feed_name = feed["name"]
            try:
                articles, health_entry = future.result()
                updated_health[feed_name] = health_entry
                all_articles.extend(articles)
                status = health_entry.get("result", "unknown")
                count = len(articles)
                print(f"  [{status:>14}] {feed_name}: {count} article(s)")
            except Exception as exc:
                print(f"  [{'error':>14}] {feed_name}: {exc}")
                updated_health[feed_name] = {
                    "url": feed["url"],
                    "last_checked": datetime.now(timezone.utc).isoformat(),
                    "result": "executor_error",
                    "error": str(exc),
                }

    # 4. Conditional catch-all: only if we have fewer than threshold articles
    #    from Tier 1 + Tier 2 sources
    tier_12_count = sum(
        1 for a in all_articles
        if a.get("source_tier") in (1, 2)
    )

    for bf_feed in backfill_feeds:
        threshold = bf_feed.get("min_articles_threshold", 10)
        if tier_12_count < threshold:
            print(f"\n[backfill] Only {tier_12_count} Tier 1+2 articles "
                  f"(< {threshold}), activating {bf_feed['name']}...")
            try:
                bf_articles, bf_health = fetch_single_feed(bf_feed, health)
                updated_health[bf_feed["name"]] = bf_health
                all_articles.extend(bf_articles)
                print(f"  [backfill] {bf_feed['name']}: {len(bf_articles)} article(s)")
            except Exception as exc:
                print(f"  [backfill error] {bf_feed['name']}: {exc}")
                updated_health[bf_feed["name"]] = {
                    "url": bf_feed["url"],
                    "last_checked": datetime.now(timezone.utc).isoformat(),
                    "result": "backfill_error",
                    "error": str(exc),
                }
        else:
            print(f"\n[backfill] {tier_12_count} Tier 1+2 articles "
                  f"(>= {threshold}), skipping {bf_feed['name']}")

    print(f"\n[fetch] Total raw articles: {len(all_articles)}")

    # 4b. Drop old articles (see MAX_AGE_DAYS)
    all_articles = filter_by_age(all_articles)
    print(f"[age] Articles within age window: {len(all_articles)}")

    # 5. Deduplicate
    all_articles = deduplicate_articles(all_articles)
    all_articles = clean_coverage(all_articles)
    print(f"[dedup] Articles after deduplication: {len(all_articles)}")

    # 6. Categorize
    all_articles = categorize_articles(all_articles, config)
    print(f"[categorize] Articles after categorization: {len(all_articles)}")

    # 7. Score and assign tiers
    all_articles = score_articles(all_articles)

    # 7a. Group same-story coverage across outlets; boost the lead by coverage
    stories = []
    try:
        from cluster import build_stories
        stories = build_stories(all_articles)
        apply_story_boost(all_articles, stories)
        print(f"[stories] {len(stories)} multi-source stories")
    except Exception as exc:
        print(f"[stories] skipped: {exc}")
    tier_counts = {}
    for a in all_articles:
        tier_counts[a.get("tier", "Unknown")] = tier_counts.get(a.get("tier", "Unknown"), 0) + 1
    print(f"[score] Tier distribution: {tier_counts}")

    # 7a2. "Why it matters" / "Angle" lines via GitHub Models (free tier, optional)
    try:
        import enrich
        enrich.apply(all_articles, enrich.enrich(all_articles))
    except Exception as exc:
        print(f"[enrich] skipped: {exc}")

    # 7a3. Discussions, trending repos/models, podcasts (free APIs; never break the run)
    extras, extras_failed = {}, []
    try:
        import fetch_extra
        extras, extras_failed = fetch_extra.fetch_all(config, USER_AGENT, os.environ.get("GITHUB_TOKEN"))
        print("[extras] " + ", ".join(f"{k}={len(v)}" for k, v in extras.items()))
    except Exception as exc:
        print(f"[extras] skipped: {exc}")

    # 7b. Videos for the "Watch" section (never allowed to break the news run)
    videos, videos_failed = [], []
    try:
        from fetch_videos import fetch_videos
        videos, videos_failed = fetch_videos(config.get("video_channels", []), USER_AGENT)
        print(f"[videos] {len(videos)} recent video(s), {len(videos_failed)} channel(s) failed")
    except Exception as exc:
        print(f"[videos] skipped: {exc}")

    # 8. Write output
    write_latest_json(all_articles, updated_health, videos, list(videos_failed) + list(extras_failed), stories, extras)
    write_archive(all_articles)

    # 9. Prune old archive files
    prune_archive()

    # 10. Save feed health state
    save_feed_health(updated_health)
    print(f"[health] Saved feed health for {len(updated_health)} feed(s)")

    print(f"\n{'=' * 60}")
    print(f"Pipeline complete. {len(all_articles)} articles written.")
    print(f"{'=' * 60}")


if __name__ == "__main__":
    main()
