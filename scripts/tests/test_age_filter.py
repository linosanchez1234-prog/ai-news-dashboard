"""Tests for the article age window."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fetch_news import MAX_AGE_DAYS, MAX_AGE_RESEARCH_DAYS, filter_by_age

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


def art(days_ago, is_research=False, published=None):
    return {
        "title": f"{days_ago}d",
        "published": published if published is not None else (NOW - timedelta(days=days_ago)).isoformat(),
        "is_research": is_research,
    }


def test_news_window():
    kept = filter_by_age([art(1), art(MAX_AGE_DAYS - 1), art(MAX_AGE_DAYS + 1), art(3650)], now=NOW)
    assert [a["title"] for a in kept] == ["1d", f"{MAX_AGE_DAYS - 1}d"]


def test_research_has_shorter_window():
    kept = filter_by_age([art(1, True), art(MAX_AGE_RESEARCH_DAYS + 1, True)], now=NOW)
    assert [a["title"] for a in kept] == ["1d"]


def test_unparseable_and_naive_dates():
    naive = (NOW - timedelta(days=1)).replace(tzinfo=None).isoformat()
    kept = filter_by_age([art(0, published="not a date"), art(0, published=naive)], now=NOW)
    assert len(kept) == 2


def test_research_count_cap():
    from fetch_news import MAX_RESEARCH_ARTICLES
    papers = [art(0, True, published=(NOW - timedelta(minutes=i)).isoformat()) for i in range(MAX_RESEARCH_ARTICLES + 20)]
    kept = filter_by_age(papers + [art(1)], now=NOW)
    assert sum(a["is_research"] for a in kept) == MAX_RESEARCH_ARTICLES
    assert any(not a["is_research"] for a in kept)  # news untouched
    assert kept[0]["published"] == papers[0]["published"]  # newest kept
