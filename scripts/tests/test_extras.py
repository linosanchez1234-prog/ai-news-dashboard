"""Tests for extra content parsers (shapes taken from real API responses on 2026-12-02)."""
import os
import sys

import feedparser

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import fetch_extra as fx
from fetch_news import extract_image


def test_hn_requires_ai_in_title_and_dedupes():
    hits = [
        {"objectID": "1", "title": "Airfoil", "url": "https://ciechanow.ski/airfoil/", "points": 2544, "num_comments": 296},
        {"objectID": "2", "title": "An AI agent published a hit piece on me", "url": "https://x.dev/a", "points": 900, "num_comments": 400},
        {"objectID": "2", "title": "An AI agent published a hit piece on me", "url": "https://x.dev/a", "points": 900, "num_comments": 400},
        {"objectID": "3", "title": "Show HN: My Claude workflow", "url": None, "points": 100, "num_comments": 10},
    ]
    out = fx.parse_hn(hits)
    assert [x["id"] for x in out] == ["hn:2", "hn:3"]
    assert out[1]["url"] == "https://news.ycombinator.com/item?id=3"  # Ask/Show HN with no URL


def test_repo_spam_filter():
    assert fx.looks_spammy("Oobabooga Webui, Oobabooga Webui Windows, Oobabooga install")
    assert not fx.looks_spammy("Qwen3-0.6B inference (12 KB), bare-metal bootable")
    repos = fx.parse_repos([
        {"full_name": "a/good", "name": "good", "description": "A training engine for your local LLM", "stargazers_count": 1247, "html_url": "u"},
        {"full_name": "d/KuroCat", "name": "KuroCat", "description": "Free open-source desktop cat pet", "stargazers_count": 2545, "html_url": "u"},
        {"full_name": "e/good", "name": "good", "description": "A training engine for your local LLM", "stargazers_count": 10, "html_url": "u"},
        {"full_name": "b/spam", "description": "Webui Windows, Webui Windows download", "stargazers_count": 5000, "html_url": "u"},
        {"full_name": "c/fork", "description": "Fork of something", "stargazers_count": 9000, "html_url": "u", "fork": True},
    ])
    assert [r["title"] for r in repos] == ["a/good"]


def test_models_parse():
    out = fx.parse_models([{"id": "Amazon-FMR/Ergo", "likes": 1561, "downloads": 3035, "pipeline_tag": "text-generation",
                            "createdAt": "2026-11-23T19:59:25.000Z"}])
    assert out[0]["url"] == "https://huggingface.co/Amazon-FMR/Ergo" and out[0]["task"] == "text generation"


def test_itunes_match_skips_lookalikes():
    results = [{"collectionName": "No Prior Auth", "feedUrl": "x"},
               {"collectionName": "No Priors: Artificial Intelligence | Technology | Startups", "feedUrl": "https://feeds.megaphone.fm/nopriors"}]
    assert fx.pick_itunes_result(results, "no priors")["feedUrl"] == "https://feeds.megaphone.fm/nopriors"
    assert fx.pick_itunes_result(results[:1], "no priors") is None


def test_episodes_need_audio():
    xml = """<?xml version="1.0"?><rss version="2.0"><channel><title>Show</title>
    <item><title>Ep 2</title><link>https://show/2</link><pubDate>Tue, 01 Dec 2026 10:00:00 GMT</pubDate>
      <enclosure url="https://cdn/ep2.mp3" type="audio/mpeg" length="1"/></item>
    <item><title>Video only</title><link>https://show/v</link><enclosure url="https://cdn/v.mp4" type="video/mp4" length="1"/></item>
    </channel></rss>"""
    eps = fx.parse_episodes(xml, {"name": "Show", "bucket": "Build"}, "https://art/600.jpg")
    assert len(eps) == 1 and eps[0]["audio"] == "https://cdn/ep2.mp3" and eps[0]["published"].startswith("2026-12-01")


def test_extract_image_sources():
    xml = """<?xml version="1.0"?><rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel><title>t</title>
    <item><title>a</title><media:thumbnail url="https://img.example.com/a.jpg"/></item>
    <item><title>b</title><description><![CDATA[<img src="https://feeds.feedburner.com/~r/x/1x1.gif"><p>hi</p><img src="https://cdn.example.com/b.png">]]></description></item>
    <item><title>c</title><description>no image</description></item>
    </channel></rss>"""
    e = feedparser.parse(xml).entries
    assert extract_image(e[0], "") == "https://img.example.com/a.jpg"
    assert extract_image(e[1], e[1].summary) == "https://cdn.example.com/b.png"   # tracking pixel skipped
    assert extract_image(e[2], e[2].summary) is None
