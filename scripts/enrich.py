"""Add "Why it matters" and "Angle" lines to the day's top stories with a free LLM.

Uses GitHub Models from inside GitHub Actions: the workflow grants
`permissions: models: read` and passes GITHUB_TOKEN. Free tier is rate limited
(roughly 150 requests/day for small models), and this makes ONE batched request
per run. Any failure (no token, rate limit, bad JSON) returns {} and the
dashboard simply shows no extra lines.

Format borrowed from Axios Smart Brevity ("What's new" / "Why it matters"),
plus a lens for this reader: building and selling productized AI services.
"""
from __future__ import annotations

import json
import os

import requests

ENDPOINT = "https://models.github.ai/inference/chat/completions"
MODEL = os.environ.get("NEWS_LLM_MODEL", "openai/gpt-4o-mini")
MAX_ITEMS = 15
TIMEOUT = 60

SYSTEM = (
    "You brief a founder who builds and sells productized AI services (fixed-scope, "
    "fixed-price offers to businesses). Be concrete and hype-free. No marketing words."
)
INSTRUCTIONS = """For each item, write:
- "why": one sentence, max 22 words, on why this matters to the AI industry. Facts only, from the item.
- "angle": one sentence, max 22 words, on what it means for someone building or selling AI services
  (a new capability to package, a buyer need, a pricing or distribution shift). If there is no real
  angle, return "" rather than inventing one.
Return JSON: {"items": [{"id": "...", "why": "...", "angle": "..."}]}. Use only the ids given."""


def pick_items(articles: list[dict], limit: int = MAX_ITEMS) -> list[dict]:
    """Top non-research items by score: these are what Top stories and Labs show."""
    pool = [a for a in articles if not a.get("is_research")]
    pool.sort(key=lambda a: a.get("score", 0), reverse=True)
    return pool[:limit]


def build_prompt(items: list[dict]) -> str:
    lines = []
    for a in items:
        summary = (a.get("summary") or "").replace("\n", " ")[:400]
        lines.append(json.dumps({"id": a["id"], "source": a.get("source"), "title": a.get("title"), "summary": summary}))
    return INSTRUCTIONS + "\n\nItems:\n" + "\n".join(lines)


def parse_response(text: str, valid_ids: set[str]) -> dict[str, dict]:
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {}
    out = {}
    for it in data.get("items", []) if isinstance(data, dict) else []:
        if not isinstance(it, dict) or it.get("id") not in valid_ids:
            continue
        why = str(it.get("why") or "").strip()[:220]
        angle = str(it.get("angle") or "").strip()[:220]
        if why or angle:
            out[it["id"]] = {"why": why, "angle": angle}
    return out


def enrich(articles: list[dict], token: str | None = None) -> dict[str, dict]:
    token = token or os.environ.get("GITHUB_TOKEN")
    if not token:
        print("[enrich] no GITHUB_TOKEN; skipping")
        return {}
    items = pick_items(articles)
    if not items:
        return {}
    try:
        resp = requests.post(
            ENDPOINT,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={
                "model": MODEL,
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": build_prompt(items)}],
            },
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        text = resp.json()["choices"][0]["message"]["content"]
    except Exception as exc:
        print(f"[enrich] skipped: {str(exc)[:160]}")
        return {}
    result = parse_response(text, {a["id"] for a in items})
    print(f"[enrich] {len(result)} item(s) annotated with {MODEL}")
    return result


def apply(articles: list[dict], notes: dict[str, dict]) -> None:
    for a in articles:
        n = notes.get(a["id"])
        if n:
            if n.get("why"):
                a["why"] = n["why"]
            if n.get("angle"):
                a["angle"] = n["angle"]
