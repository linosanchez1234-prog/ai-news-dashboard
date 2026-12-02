"""Group articles that cover the same story, across outlets.

Why not title matching: outlets write different headlines for the same event
("Will Congress hunt Jensen Huang for sport?" vs "The unfolding Jensen Huang
scandal: a timeline"), so title similarity never paired them. Titles plus the
start of the summary share the names and specifics (Jensen Huang, Nvidia,
"opt out of AI training"), and TF-IDF weighting makes those rare terms count
while common words ("AI", "model", "new") count for little.

Pure Python, no model downloads, so it runs free inside GitHub Actions.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone

SIMILARITY_THRESHOLD = 0.21   # tuned on 2026-12-02 feed data
# Newsletters (is_aggregator) bundle several topics per item, so they match
# loosely; require a stronger match before they join a story.
AGGREGATOR_THRESHOLD = 0.28
WINDOW_HOURS = 72             # same story = published within 3 days
SUMMARY_CHARS = 300

STOP = set("""
a an and are as at be been but by can could did do does for from had has have he her his how i if in into is it
its just like may me more most my new no not now of on one or our out over said says she so some than that the
their them then there these they this those to too up us was we were what when where which while who why will with
would you your about after again all also any back because before being both down even first get got here many much
only other own same should still such through under until very via way well yet year years today week day next last
ai artificial intelligence model models company companies people users user using use used tech technology report
reports according announced announces launch launches launched introducing introduces update updates now available
""".split())
# Blogs from the same company are one voice, not independent coverage.
SOURCE_ORG = {"Google DeepMind": "Google", "Google AI Blog": "Google"}


def org(source: str) -> str:
    return SOURCE_ORG.get(source, source)


TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9\-\.]{1,}[a-z0-9]|[a-z0-9]{3,}")


def _parse(ts):
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def tokens(article: dict) -> list[str]:
    title = (article.get("title") or "").lower()
    summary = (article.get("summary") or "")[:SUMMARY_CHARS].lower()
    words = TOKEN_RE.findall(f"{title} {title} {summary}")  # title counted twice
    return [w for w in words if w not in STOP and not w.isdigit()]


def tfidf_vectors(docs: list[list[str]]) -> list[dict[str, float]]:
    n = len(docs)
    df = Counter(t for d in docs for t in set(d))
    vecs = []
    for d in docs:
        tf = Counter(d)
        v = {t: (1 + math.log(c)) * math.log((1 + n) / (1 + df[t])) for t, c in tf.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs.append({t: x / norm for t, x in v.items()})
    return vecs


def cosine(a: dict, b: dict) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(t, 0.0) for t, x in a.items())


def cluster_articles(articles: list[dict], threshold: float = SIMILARITY_THRESHOLD) -> list[list[int]]:
    """Return groups of article indexes (groups of 2+) covering the same story."""
    idx = [i for i, a in enumerate(articles) if not a.get("is_research")]
    times = {i: _parse(articles[i].get("published")) for i in idx}
    vecs = dict(zip(idx, tfidf_vectors([tokens(articles[i]) for i in idx])))

    parent = {i: i for i in idx}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for p, i in enumerate(idx):
        for j in idx[p + 1:]:
            ti, tj = times[i], times[j]
            if ti and tj and abs((ti - tj).total_seconds()) > WINDOW_HOURS * 3600:
                continue
            a, b = articles[i], articles[j]
            if org(a.get("source", "")) == org(b.get("source", "")):
                continue  # same outlet/company is never "coverage"; also stops chains
            bar = AGGREGATOR_THRESHOLD if (a.get("is_aggregator") or b.get("is_aggregator")) else threshold
            if cosine(vecs[i], vecs[j]) >= bar:
                parent[find(i)] = find(j)

    groups = defaultdict(list)
    for i in idx:
        groups[find(i)].append(i)
    return [sorted(g) for g in groups.values() if len(g) > 1]


def build_stories(articles: list[dict], official_domains=("openai.com", "anthropic.com", "deepmind.google", "blog.google")):
    """Annotate articles with story ids; return story records for multi-source groups.

    Lead article: an official lab post if present (primary source), else the
    highest-authority outlet, else the earliest. Coverage = distinct sources.
    """
    def is_official(a):
        return any(d in (a.get("url") or "") for d in official_domains)

    stories = []
    for g in cluster_articles(articles):
        members = [articles[i] for i in g]
        sources = sorted({m.get("source", "") for m in members})
        if len({org(s) for s in sources}) < 2:
            continue  # same outlet twice isn't "coverage"
        lead = sorted(members, key=lambda m: (not is_official(m), -(m.get("authority_weight") or 0), m.get("published", "")))[0]
        sid = f"s-{lead['id'][:12]}"
        for m in members:
            m["story_id"] = sid
        stories.append({
            "id": sid,
            "lead": lead["id"],
            "members": [m["id"] for m in sorted(members, key=lambda m: m.get("published", ""))],
            "sources": sources,
            "coverage": len({org(s) for s in sources}),
        })
    stories.sort(key=lambda s: -s["coverage"])
    return stories
