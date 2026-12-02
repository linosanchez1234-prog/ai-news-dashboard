"""Tests for the pipeline's live scorer (fetch_news.score_articles)."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fetch_news import score_articles


def art(title, hours_ago=1, authority=30, research=False, covered=()):
    return {
        "title": title,
        "published": (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat(),
        "authority_weight": authority,
        "is_research": research,
        "also_covered_by": list(covered),
    }


def by_title(arts):
    return {a["title"]: a for a in score_articles(arts)}


def test_fresh_news_beats_fresh_research():
    s = by_title([art("paper", 1, authority=35, research=True), art("news", 1, authority=30)])
    assert s["news"]["score"] > s["paper"]["score"]


def test_yesterdays_news_beats_fresh_research():
    s = by_title([art("paper", 1, authority=35, research=True), art("news", 24, authority=30)])
    assert s["news"]["score"] > s["paper"]["score"]


def test_coverage_boosts_and_caps():
    s = by_title([art("solo"), art("covered", covered=["A", "B"]), art("viral", covered=list("ABCDEFG"))])
    assert abs(s["covered"]["score"] - s["solo"]["score"] - 10) < 0.01
    assert abs(s["viral"]["score"] - s["solo"]["score"] - 15) < 0.01


def test_research_never_trending():
    arts = [art(f"p{i}", 1, authority=40, research=True) for i in range(20)] + [art(f"n{i}", 30) for i in range(20)]
    scored = score_articles(arts)
    assert all(a["tier"] == "Standard" for a in scored if a["is_research"])
    assert any(a["tier"] == "Trending" for a in scored if not a["is_research"])
