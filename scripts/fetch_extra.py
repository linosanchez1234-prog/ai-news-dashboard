"""Extra free content types for the dashboard. Each fetcher fails soft.

- discussions: Hacker News AI stories from the last 48h (Algolia API, free, no key)
- repos:       new GitHub repos gaining stars fast (GitHub search API; GITHUB_TOKEN raises limits)
- models:      Hugging Face trending models (public API, free)
- podcasts:    latest episodes; feed URLs resolved via Apple's free iTunes Search API,
               audio URLs taken from each feed so episodes play inside the app

Social: X has no free read access (pay per post read since Feb 2026), so it isn't used.
"""
from __future__ import annotations

import concurrent.futures
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

import feedparser
import requests

TIMEOUT = 12
AI_TITLE_RE = re.compile(
    r"\b(ai|a\.i\.|llms?|gpts?|gpt-\d[\w.]*|chatgpt|claude|gemini|openai|anthropic|deepmind|agents?|agentic|"
    r"machine learning|neural|transformer|diffusion|copilot|mistral|llama|deepseek|qwen|inference|rag|mcp|embeddings?)\b",
    re.IGNORECASE,
)


def _get(url, headers=None, params=None):
    r = requests.get(url, headers=headers or {}, params=params, timeout=TIMEOUT)
    r.raise_for_status()
    return r


# --------------------------------------------------------------------------- HN
HN_QUERIES = ["AI", "LLM", "GPT", "Claude", "OpenAI", "Anthropic", "agent", "Gemini", "model"]


def parse_hn(hits: list[dict]) -> list[dict]:
    out = {}
    for h in hits:
        title = (h.get("title") or "").strip()
        if not title or not AI_TITLE_RE.search(title):  # "Airfoil" matched "ai" in the URL; require the title
            continue
        oid = str(h.get("objectID"))
        out[oid] = {
            "id": f"hn:{oid}",
            "title": title,
            "url": h.get("url") or f"https://news.ycombinator.com/item?id={oid}",
            "discussion_url": f"https://news.ycombinator.com/item?id={oid}",
            "points": int(h.get("points") or 0),
            "comments": int(h.get("num_comments") or 0),
            "published": h.get("created_at"),
        }
    return sorted(out.values(), key=lambda x: (x["points"] + 2 * x["comments"]), reverse=True)


def fetch_hn(hours: int = 48, min_points: int = 40, limit: int = 12) -> list[dict]:
    since = int(time.time() - hours * 3600)
    hits = []
    for q in HN_QUERIES:
        r = _get("https://hn.algolia.com/api/v1/search_by_date", params={
            "query": q, "tags": "story", "hitsPerPage": 50,
            "numericFilters": f"created_at_i>{since},points>{min_points}",
        })
        hits.extend(r.json().get("hits", []))
    return parse_hn(hits)[:limit]


# ------------------------------------------------------------------------ GitHub
REPO_TOPICS = ["llm", "ai-agents", "generative-ai", "mcp"]


def looks_spammy(description: str) -> bool:
    """Keyword-stuffed SEO repos repeat phrases ("Oobabooga Webui, Oobabooga Webui Windows, ...")."""
    words = re.findall(r"[a-z0-9]+", (description or "").lower())
    bigrams = Counter(zip(words, words[1:]))
    return not words or any(c >= 2 for c in bigrams.values()) or (description or "").count(",") >= 6


def parse_repos(items: list[dict]) -> list[dict]:
    out = {}
    seen_names = set()
    for it in sorted(items, key=lambda x: int(x.get("stargazers_count") or 0), reverse=True):
        desc = (it.get("description") or "").strip()
        if looks_spammy(desc) or it.get("fork") or it.get("archived"):
            continue
        # Topic tags are self-assigned and gamed; require an AI term in name or description.
        if not AI_TITLE_RE.search(f"{it.get('name', '')} {desc}".replace("-", " ")):
            continue
        name = (it.get("name") or it["full_name"].split("/")[-1]).lower()
        if name in seen_names and it["full_name"] not in out:
            continue  # same repo name under another owner: usually a clone
        seen_names.add(name)
        out[it["full_name"]] = {
            "id": f"gh:{it['full_name']}",
            "title": it["full_name"],
            "url": it.get("html_url"),
            "description": desc[:200],
            "stars": int(it.get("stargazers_count") or 0),
            "language": it.get("language") or "",
            "published": it.get("created_at"),
        }
    return sorted(out.values(), key=lambda x: x["stars"], reverse=True)


def fetch_repos(token: str | None = None, days: int = 14, limit: int = 8) -> list[dict]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    items = []
    for t in REPO_TOPICS:
        r = _get("https://api.github.com/search/repositories", headers=headers, params={
            "q": f"topic:{t} created:>{since} stars:>50", "sort": "stars", "order": "desc", "per_page": 15,
        })
        items.extend(r.json().get("items", []))
    return parse_repos(items)[:limit]


# ------------------------------------------------------------------ Hugging Face
def parse_models(items: list[dict]) -> list[dict]:
    out = []
    for it in items:
        mid = it.get("id") or it.get("modelId")
        if not mid:
            continue
        out.append({
            "id": f"hf:{mid}",
            "title": mid,
            "url": f"https://huggingface.co/{mid}",
            "task": (it.get("pipeline_tag") or "").replace("-", " "),
            "likes": int(it.get("likes") or 0),
            "downloads": int(it.get("downloads") or 0),
            "published": it.get("createdAt"),
        })
    return out


def fetch_models(limit: int = 8) -> list[dict]:
    r = _get("https://huggingface.co/api/models", params={"sort": "trendingScore", "limit": limit})
    return parse_models(r.json())


# ---------------------------------------------------------------------- Podcasts
def pick_itunes_result(results: list[dict], must_match: str) -> dict | None:
    """Search results include lookalikes ("No Prior Auth" for "No Priors"); require a name match."""
    m = must_match.lower()
    for r in results:
        if m in (r.get("collectionName") or "").lower() and r.get("feedUrl"):
            return r
    return None


def parse_episodes(feed_xml: bytes | str, show: dict, artwork: str, limit: int = 2) -> list[dict]:
    parsed = feedparser.parse(feed_xml)
    out = []
    for e in parsed.entries[:limit]:
        audio = next((enc.get("href") or enc.get("url") for enc in e.get("enclosures", [])
                      if str(enc.get("type", "")).startswith("audio")), None)
        if not audio:
            continue
        pub = None
        if e.get("published_parsed"):
            pub = datetime(*e.published_parsed[:6], tzinfo=timezone.utc).isoformat()
        out.append({
            "id": f"pod:{show['name']}:{e.get('id') or e.get('link') or e.get('title')}"[:200],
            "title": (e.get("title") or "").strip(),
            "show": show["name"],
            "bucket": show.get("bucket", ""),
            "url": e.get("link") or audio,
            "audio": audio,
            "duration": str(e.get("itunes_duration") or ""),
            "artwork": artwork,
            "published": pub,
        })
    return out


def fetch_podcasts(shows: list[dict], user_agent: str) -> tuple[list[dict], list[dict]]:
    episodes, failed = [], []

    def one(show):
        r = _get("https://itunes.apple.com/search", params={"term": show["term"], "entity": "podcast", "limit": 5})
        hit = pick_itunes_result(r.json().get("results", []), show["match"])
        if not hit:
            raise ValueError("not found in Apple Podcasts directory")
        feed = _get(hit["feedUrl"], headers={"User-Agent": user_agent})
        return parse_episodes(feed.content, show, hit.get("artworkUrl600") or hit.get("artworkUrl100") or "")

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futures = {ex.submit(one, s): s for s in shows}
        for f in concurrent.futures.as_completed(futures):
            s = futures[f]
            try:
                episodes.extend(f.result())
            except Exception as exc:
                failed.append({"name": f"Podcast: {s['name']}", "detail": str(exc)[:120]})
    episodes.sort(key=lambda e: e.get("published") or "", reverse=True)
    return episodes, failed


# -------------------------------------------------------------------------- all
def fetch_all(config: dict, user_agent: str, token: str | None = None) -> tuple[dict, list[dict]]:
    extras, failed = {}, []
    for key, fn in [("discussions", fetch_hn), ("repos", lambda: fetch_repos(token)), ("models", fetch_models)]:
        try:
            extras[key] = fn()
        except Exception as exc:
            extras[key] = []
            failed.append({"name": {"discussions": "Hacker News", "repos": "GitHub trending", "models": "Hugging Face"}[key],
                           "detail": str(exc)[:120]})
    eps, pod_failed = fetch_podcasts(config.get("podcasts", []), user_agent)
    extras["podcasts"] = eps
    failed.extend(pod_failed)
    return extras, failed
