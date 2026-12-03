"""Add "Why it matters", "Angle", and canonical tags to top stories.

Fallback chain:
1. GEMINI_API_KEY -> Gemini 2.5 Flash REST API (15s timeout), guided by editorial_guide.md
2. GITHUB_TOKEN   -> GitHub Models chat completions
3. Deterministic  -> Rule-based fallback using keyword taxonomy (never crashes)
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import requests

GEMINI_ENDPOINT = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "gemini-2.5-flash:generateContent"
)
GEMINI_TIMEOUT = 15

GITHUB_ENDPOINT = "https://models.github.ai/inference/chat/completions"
GITHUB_MODEL = os.environ.get("NEWS_LLM_MODEL", "openai/gpt-4o-mini")
GITHUB_TIMEOUT = 60

MAX_ITEMS = 15
EDITORIAL_GUIDE_PATH = Path(__file__).resolve().parent.parent / "editorial_guide.md"

CANONICAL_TAGS: tuple[str, ...] = (
    "Agents & CLI",
    "Models & APIs",
    "SMB & Ops Workflows",
    "Pricing & Research",
    "Voice & Media",
    "Open Weights",
    "Evals & Benchmarks",
)
_CANONICAL_SET = frozenset(CANONICAL_TAGS)
_CANONICAL_BY_LOWER = {t.lower(): t for t in CANONICAL_TAGS}

DEFAULT_EDITORIAL_GUIDE = (
    "Prioritize shipped AI capabilities, APIs, open weights, and agent/CLI tools useful for "
    "fast-turnaround SMB workflows. Write in plain everyday English and translate jargon."
)

SYSTEM = (
    "You brief a solo operator building $0-upfront, fast-turnaround AI workflows for small and "
    "mid-sized businesses. Be concrete, plain-English, and hype-free."
)

_TAG_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Agents & CLI", re.compile(r"\b(agents?|agentic|cli|codex|claude code|gemini cli|mcp|sdk|tool use|copilot)\b", re.I)),
    ("Open Weights", re.compile(r"\b(open[- ]weights?|open[- ]source|llama|qwen|mistral|deepseek|gemma|hugging ?face|gguf|weights)\b", re.I)),
    ("Voice & Media", re.compile(r"\b(voice|audio|speech|video|image|tts|asr|multimodal|realtime|live translate)\b", re.I)),
    ("Pricing & Research", re.compile(r"\b(pricing|price|cost|token|margin|research|brief|survey|market|report)\b", re.I)),
    ("SMB & Ops Workflows", re.compile(r"\b(workflow|ops|operations|automation|lead|invoice|support|customer|crm|sheet|email|smb)\b", re.I)),
    ("Evals & Benchmarks", re.compile(r"\b(evals?|benchmarks?|swe-bench|mmlu|leaderboard|accuracy|latency)\b", re.I)),
    ("Models & APIs", re.compile(r"\b(api|model|gpt|claude|gemini|context caching|inference|reasoning|release)\b", re.I)),
)


def load_editorial_guide(path: Path | str | None = None) -> str:
    """Load editorial_guide.md if present, falling back to a concise default."""
    target = Path(path) if path is not None else EDITORIAL_GUIDE_PATH
    try:
        text = target.read_text(encoding="utf-8").strip()
        return text or DEFAULT_EDITORIAL_GUIDE
    except OSError:
        return DEFAULT_EDITORIAL_GUIDE


def validate_tags(raw_tags: object) -> list[str]:
    """Keep 1-2 valid canonical tags in order; drop unrecognized values."""
    if isinstance(raw_tags, str):
        candidates = [part.strip() for part in raw_tags.split(",")]
    elif isinstance(raw_tags, list):
        candidates = [str(part).strip() for part in raw_tags]
    else:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for c in candidates:
        canonical = _CANONICAL_BY_LOWER.get(c.lower())
        if canonical and canonical not in seen:
            seen.add(canonical)
            out.append(canonical)
        if len(out) >= 2:
            break
    return out


def pick_items(articles: list[dict], limit: int = MAX_ITEMS) -> list[dict]:
    """Top non-research items by score: these are what Top stories and Labs show."""
    pool = [a for a in articles if not a.get("is_research")]
    pool.sort(key=lambda a: a.get("score", 0), reverse=True)
    return pool[:limit]


def build_prompt(items: list[dict], editorial_guide: str | None = None) -> str:
    guide = (editorial_guide if editorial_guide is not None else load_editorial_guide()).strip()
    tag_list = ", ".join(CANONICAL_TAGS)
    instructions = (
        f"Editorial Guide:\n{guide}\n\n"
        "For each item, write:\n"
        '- "why": one plain-English sentence, max 22 words, on what changed and why it matters practically. Facts only.\n'
        '- "angle": one sentence, max 22 words, on a practical SMB/ops workflow or packaging angle (or "" if none).\n'
        f'- "tags": 1 to 2 tags chosen ONLY from [{tag_list}].\n'
        'Return JSON: {"items": [{"id": "...", "why": "...", "angle": "...", "tags": ["..."]}]}. Use only the ids given.'
    )
    lines = []
    for a in items:
        summary = (a.get("summary") or "").replace("\n", " ")[:400]
        lines.append(json.dumps({"id": a["id"], "source": a.get("source"), "title": a.get("title"), "summary": summary}))
    return instructions + "\n\nItems:\n" + "\n".join(lines)


def _strip_json_fence(text: str) -> str:
    s = (text or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    return s.strip()


def parse_response(text: str, valid_ids: set[str]) -> dict[str, dict]:
    try:
        data = json.loads(_strip_json_fence(text))
    except (TypeError, ValueError):
        return {}
    out: dict[str, dict] = {}
    for it in data.get("items", []) if isinstance(data, dict) else []:
        if not isinstance(it, dict) or it.get("id") not in valid_ids:
            continue
        why = str(it.get("why") or "").strip()[:220]
        angle = str(it.get("angle") or "").strip()[:220]
        tags = validate_tags(it.get("tags"))
        if why or angle or tags:
            entry: dict = {"why": why, "angle": angle}
            if tags:
                entry["tags"] = tags
            out[it["id"]] = entry
    return out


def deterministic_enrich(items: list[dict]) -> dict[str, dict]:
    """Rule-based zero-network fallback returning plain-English why, angle, and 1-2 tags."""
    out: dict[str, dict] = {}
    for a in items:
        aid = a.get("id")
        if not aid:
            continue
        title = str(a.get("title") or "").strip()
        summary = str(a.get("summary") or "").strip()
        hay = f"{title} {summary}"
        tags = [tag for tag, pat in _TAG_RULES if pat.search(hay)][:2]
        if not tags:
            tags = ["Models & APIs"]
        first_sentence = re.split(r"(?<=[.!?])\s+", summary)[0].strip() if summary else ""
        why = (first_sentence or title)[:220]
        if "Agents & CLI" in tags:
            angle = "Speeds up repeatable CLI and tool-driven workflow delivery."
        elif "Open Weights" in tags:
            angle = "Supports low-cost local or private model deployment."
        elif "SMB & Ops Workflows" in tags or "Pricing & Research" in tags:
            angle = "Directly applicable to fast-turnaround client ops or research briefs."
        else:
            angle = ""
        out[aid] = {"why": why, "angle": angle, "tags": tags}
    return out


def _call_gemini_flash(prompt: str, api_key: str) -> str:
    resp = requests.post(
        GEMINI_ENDPOINT,
        params={"key": api_key},
        headers={"Content-Type": "application/json"},
        json={
            "systemInstruction": {"parts": [{"text": SYSTEM}]},
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
            },
        },
        timeout=GEMINI_TIMEOUT,
    )
    resp.raise_for_status()
    payload = resp.json()
    return payload["candidates"][0]["content"]["parts"][0]["text"]


def _call_github_models(prompt: str, token: str) -> str:
    resp = requests.post(
        GITHUB_ENDPOINT,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={
            "model": GITHUB_MODEL,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
        },
        timeout=GITHUB_TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def enrich(
    articles: list[dict],
    token: str | None = None,
    gemini_api_key: str | None = None,
) -> dict[str, dict]:
    items = pick_items(articles)
    if not items:
        return {}
    valid_ids = {a["id"] for a in items}
    prompt = build_prompt(items)

    gemini_key = gemini_api_key if gemini_api_key is not None else os.environ.get("GEMINI_API_KEY")
    if gemini_key:
        try:
            text = _call_gemini_flash(prompt, gemini_key)
            result = parse_response(text, valid_ids)
            if result:
                print(f"[enrich] {len(result)} item(s) annotated with gemini-2.5-flash")
                return result
        except Exception as exc:
            print(f"[enrich] gemini-2.5-flash failed, falling back: {str(exc)[:160]}")

    gh_token = token if token is not None else os.environ.get("GITHUB_TOKEN")
    if gh_token:
        try:
            text = _call_github_models(prompt, gh_token)
            result = parse_response(text, valid_ids)
            if result:
                print(f"[enrich] {len(result)} item(s) annotated with {GITHUB_MODEL}")
                return result
        except Exception as exc:
            print(f"[enrich] github models failed, falling back: {str(exc)[:160]}")

    result = deterministic_enrich(items)
    print(f"[enrich] {len(result)} item(s) annotated with deterministic fallback")
    return result


def apply(articles: list[dict], notes: dict[str, dict]) -> None:
    for a in articles:
        n = notes.get(a["id"])
        if n:
            if n.get("why"):
                a["why"] = n["why"]
            if n.get("angle"):
                a["angle"] = n["angle"]
            if n.get("tags"):
                a["tags"] = n["tags"]
