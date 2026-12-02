"""Tests for the YouTube video fetcher and ranking."""
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fetch_videos import parse_feed, rank_channel

NOW = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)
FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "youtube_feed.xml")
CH = {"name": "Test", "bucket": "Sell", "channel_id": "UCx"}


def load():
    return parse_feed(open(FIXTURE, encoding="utf-8").read())


def test_parse_fields():
    v = {x["id"]: x for x in load()}
    assert v["brk"]["views"] == 50000
    assert v["brk"]["thumbnail"].endswith("/brk/hqdefault.jpg")
    assert v["brk"]["url"] == "https://www.youtube.com/watch?v=brk"


def test_ranking_window_shorts_and_baseline():
    ranked = {x["id"]: x for x in rank_channel(load(), CH, NOW)}
    assert set(ranked) == {"brk", "meh", "new"}       # >14 days and Shorts excluded
    assert ranked["brk"]["channel_baseline"] == 10000  # median of mature videos
    assert ranked["brk"]["outperformance"] > 5          # 50k vs 10k normal
    assert ranked["brk"]["outperformance"] > ranked["meh"]["outperformance"]
    assert ranked["brk"]["bucket"] == "Sell"


def test_young_video_not_penalised_for_age():
    ranked = {x["id"]: x for x in rank_channel(load(), CH, NOW)}
    # 1.5k views at ~7 hours old is judged against a partial baseline, not a full week
    assert ranked["new"]["outperformance"] > 1500 / 10000


def test_promoted_outlier_dropped():
    vids = load()
    vids.append({**vids[3], "id": "ad", "title": "Brand film", "views": 900000})  # 90x normal
    assert "ad" not in {x["id"] for x in rank_channel(vids, CH, NOW)}


def test_topic_filter_for_broad_channels():
    vids = load()
    vids.append({**vids[3], "id": "jet", "title": "How To Build A Jet Engine From Scratch", "description": "YC startups and founders"})
    broad = {**CH, "topic_filter": True}
    ids = {x["id"] for x in rank_channel(vids, broad, NOW)}
    assert "jet" not in ids and "brk" in ids          # "pricing an AI service" passes
    assert "jet" in {x["id"] for x in rank_channel(vids, CH, NOW)}  # unfiltered channel keeps it
