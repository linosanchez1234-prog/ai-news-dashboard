"""Tests for cross-outlet story clustering (titles/summaries modelled on real 2026-12-02 items)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cluster import build_stories

T = "2026-12-01T20:00:00+00:00"


def art(i, source, title, summary, published=T, url="https://example.com/x", agg=False, authority=30):
    return {"id": f"id{i:02d}xxxxxxxxxx", "source": source, "title": title, "summary": summary, "published": published,
            "url": url, "is_aggregator": agg, "authority_weight": authority, "is_research": False}


def corpus():
    return [
        art(1, "The Verge AI", "Google will allow you to opt out of AI training without losing your search history",
            "Google is rolling out a new setting that lets you block its AI models from training on your search activity."),
        art(2, "Google AI Blog", "We're rolling out a new model training control for Search Services History.",
            "Manage your Google data with a new setting that lets you opt out of AI training while keeping your search history.",
            url="https://blog.google/products/search/training-control", authority=38),
        art(3, "TechCrunch AI", "Amazon releases its first open-weight model, Ergo",
            "Amazon released Ergo, an open-weight model aimed at enterprises that want to run it themselves."),
        art(4, "Wired AI", "Amazon Says Its Open-Weight Ergo AI Model Is the Most Capable to Date",
            "Amazon's Ergo open-weight model is the company's most capable, it says."),
        art(5, "Google DeepMind", "Introducing Gemini 4 Neon", "Gemini 4 Neon is our fastest Gemini model for developers.",
            url="https://deepmind.google/neon"),
        art(6, "Google AI Blog", "Introducing Tool Retrieval in the Gemini API", "Tool retrieval for Gemini API developers.",
            url="https://blog.google/gemini-api"),
        art(7, "Simon Willison", "datasette 1.0a46", "Large CSV imports in Datasette."),
        art(8, "Simon Willison", "Large CSV imports in Datasette (Datasette Advent Day 1)", "Datasette large CSV imports."),
        art(9, "TechCrunch AI", "Meta's Muse Charm is officially on sale", "Meta's Muse Charm wearable goes on sale today."),
        art(10, "The Verge AI", "Muse Charm launches this week", "Meta's Muse Charm wearable launches and goes on sale.",
            published="2026-11-20T10:00:00+00:00"),  # 12 days apart: outside the window
    ]


def test_finds_cross_outlet_stories_and_picks_lab_lead():
    arts = corpus()
    stories = {frozenset(s["members"]): s for s in build_stories(arts)}
    google = frozenset({"id01xxxxxxxxxx", "id02xxxxxxxxxx"})
    amazon = frozenset({"id03xxxxxxxxxx", "id04xxxxxxxxxx"})
    assert google in stories and amazon in stories
    assert stories[google]["lead"] == "id02xxxxxxxxxx"   # official lab post leads
    assert stories[amazon]["coverage"] == 2


def test_rejects_same_outlet_same_company_and_old_items():
    groups = [set(s["members"]) for s in build_stories(corpus())]
    assert not any({"id07xxxxxxxxxx", "id08xxxxxxxxxx"} <= g for g in groups)  # same outlet
    assert not any({"id05xxxxxxxxxx", "id06xxxxxxxxxx"} <= g for g in groups)  # two Google blogs
    assert not any({"id09xxxxxxxxxx", "id10xxxxxxxxxx"} <= g for g in groups)  # outside 72h window


def test_members_get_story_id():
    arts = corpus()
    build_stories(arts)
    assert arts[0].get("story_id") and arts[0]["story_id"] == arts[1]["story_id"]
    assert "story_id" not in arts[6]
