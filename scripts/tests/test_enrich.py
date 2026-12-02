"""Tests for the optional LLM enrichment (no network: response parsing and fallbacks)."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import enrich


def test_parse_keeps_valid_ids_and_trims():
    text = json.dumps({"items": [
        {"id": "a", "why": "W" * 400, "angle": "A"},
        {"id": "zzz", "why": "invented id", "angle": ""},
        {"id": "b", "why": "", "angle": ""},
    ]})
    out = enrich.parse_response(text, {"a", "b"})
    assert set(out) == {"a"} and len(out["a"]["why"]) == 220


def test_bad_json_and_no_token_fail_soft(monkeypatch):
    assert enrich.parse_response("not json", {"a"}) == {}
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert enrich.enrich([{"id": "a", "title": "t", "score": 1}]) == {}


def test_pick_items_excludes_research_and_orders_by_score():
    arts = [{"id": "r", "is_research": True, "score": 99}, {"id": "x", "score": 5}, {"id": "y", "score": 9}]
    assert [a["id"] for a in enrich.pick_items(arts)] == ["y", "x"]


def test_apply_sets_fields():
    arts = [{"id": "a"}, {"id": "b"}]
    enrich.apply(arts, {"a": {"why": "w", "angle": ""}})
    assert arts[0]["why"] == "w" and "angle" not in arts[0] and "why" not in arts[1]
