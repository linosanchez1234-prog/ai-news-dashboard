"""Tests for coverage cleanup and the failed-feed list."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fetch_news import clean_coverage, feed_failures


def test_self_and_arxiv_crosslist_dropped():
    arts = clean_coverage([
        {"source": "Simon Willison", "also_covered_by": ["Simon Willison"]},
        {"source": "arXiv cs.CL", "also_covered_by": ["arXiv cs.AI"]},
        {"source": "The Verge AI", "also_covered_by": ["TechCrunch AI", "TechCrunch AI", "The Verge AI"]},
        {"source": "Wired AI"},
    ])
    assert [a["also_covered_by"] for a in arts] == [[], [], ["TechCrunch AI"], []]


def test_feed_failures():
    health = {
        "OK": {"result": "ok", "article_count": 12},
        "Empty": {"result": "ok", "article_count": 0},
        "Dead": {"result": "http_error", "error": "HTTP 404"},
        "Slow": {"result": "timeout", "error": "Timeout after 10s"},
    }
    assert feed_failures(health) == [
        {"name": "Dead", "detail": "HTTP 404"},
        {"name": "Empty", "detail": "feed returned no entries"},
        {"name": "Slow", "detail": "Timeout after 10s"},
    ]
    assert feed_failures(None) == []
