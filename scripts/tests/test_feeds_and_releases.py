"""Tests for feed configuration, official CLI releases, and prerelease handling."""
from datetime import datetime, timezone
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import fetch_news


def test_prerelease_detection_and_labeling():
    for raw in (
        "rust-v0.175.0-alpha.13",
        "v0.73.0-beta.1",
        "v2.0.0-rc.2",
        "nightly-2026-12-02",
        "Release v0.73.0-preview.2",
    ):
        title, is_pre = fetch_news.format_release_title(raw)
        assert is_pre is True, raw
        assert title.startswith("[Prerelease] "), title

    stable, is_pre_stable = fetch_news.format_release_title("v2.1.335")
    assert is_pre_stable is False
    assert stable == "v2.1.335"


def test_prerelease_demoted_below_stable_in_scoring():
    now_iso = datetime.now(timezone.utc).isoformat()
    stable = {
        "title": "v2.1.335",
        "published": now_iso,
        "authority_weight": 38,
        "is_research": False,
        "is_prerelease": False,
    }
    prerelease = {
        "title": "[Prerelease] rust-v0.175.0-alpha.13",
        "published": now_iso,
        "authority_weight": 38,
        "is_research": False,
        "is_prerelease": True,
    }
    scored = fetch_news.score_articles([prerelease, stable])
    assert scored[0]["title"] == "v2.1.335"
    assert scored[0]["score"] > scored[1]["score"]


def test_feeds_config_contains_fixed_and_official_cli_feeds():
    cfg = fetch_news.load_feeds_config()
    by_name = {f["name"]: f for f in cfg.get("feeds", [])}
    expected = {
        "Hacker News AI": "https://hnrss.org/frontpage?points=100",
        "Ben's Bites": "https://www.bensbites.com/feed",
        "Meta AI Blog": "https://raw.githubusercontent.com/Olshansk/rss-feeds/main/feeds/feed_meta_ai.xml",
        "VentureBeat AI": "https://feeds.feedburner.com/venturebeat/SZYF",
        "OpenAI Codex CLI": "https://github.com/openai/codex/releases.atom",
        "Anthropic Claude Code": "https://github.com/anthropics/claude-code/releases.atom",
        "Google Gemini CLI": "https://github.com/google-gemini/gemini-cli/releases.atom",
        "Google Cloud Gemini Release Notes": "https://docs.cloud.google.com/feeds/gemini-release-notes.xml",
    }
    for name, url in expected.items():
        assert name in by_name, name
        assert by_name[name]["url"] == url
    for official in (
        "OpenAI Codex CLI",
        "Anthropic Claude Code",
        "Google Gemini CLI",
        "Google Cloud Gemini Release Notes",
    ):
        assert by_name[official].get("is_official") is True


def test_fetch_single_feed_tags_official_and_prerelease_atom_entries(monkeypatch):
    atom_xml = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Codex Releases</title>
  <entry>
    <id>tag:github.com,2008:Repository/1/rust-v0.175.0-alpha.13</id>
    <title>rust-v0.175.0-alpha.13</title>
    <link rel="alternate" type="text/html" href="https://github.com/openai/codex/releases/tag/rust-v0.175.0-alpha.13"/>
    <updated>2026-12-02T12:00:00Z</updated>
    <content>Alpha release notes</content>
  </entry>
  <entry>
    <id>tag:github.com,2008:Repository/1/v0.174.0</id>
    <title>v0.174.0</title>
    <link rel="alternate" type="text/html" href="https://github.com/openai/codex/releases/tag/v0.174.0"/>
    <updated>2026-12-01T12:00:00Z</updated>
    <content>Stable release</content>
  </entry>
</feed>"""

    class FakeResp:
        status_code = 200
        content = atom_xml
        headers = {}

    monkeypatch.setattr(fetch_news.requests, "get", lambda *a, **kw: FakeResp())
    feed_cfg = {
        "name": "OpenAI Codex CLI",
        "url": "https://github.com/openai/codex/releases.atom",
        "tier": 2,
        "authority_weight": 38,
        "is_official": True,
    }
    articles, health = fetch_news.fetch_single_feed(feed_cfg, {})
    assert health["result"] == "ok"
    assert len(articles) == 2
    assert articles[0]["is_official"] is True
    assert articles[0]["is_prerelease"] is True
    assert articles[0]["title"].startswith("[Prerelease] ")
    assert articles[1]["is_official"] is True
    assert "is_prerelease" not in articles[1]


def test_is_prerelease_title_edge_cases():
    assert fetch_news.is_prerelease_title("v1.2.0-rc1") is True
    assert fetch_news.is_prerelease_title("Nightly build 20261202") is True
    assert fetch_news.is_prerelease_title("Claude Code v2.1.335") is False
    assert fetch_news.is_prerelease_title("Search and Archive Tools") is False
