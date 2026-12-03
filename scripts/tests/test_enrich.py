"""Tests for editorial enrichment (Gemini Flash, GitHub Models fallback, deterministic mode)."""
import json
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import enrich


def test_load_editorial_guide_reads_repo_file_and_falls_back(tmp_path):
    guide = enrich.load_editorial_guide()
    assert "Target Signal" in guide
    assert "plain, everyday English" in guide
    missing = enrich.load_editorial_guide(tmp_path / "missing.md")
    assert missing == enrich.DEFAULT_EDITORIAL_GUIDE


def test_parse_keeps_valid_ids_trims_and_validates_canonical_tags():
    text = json.dumps({"items": [
        {
            "id": "a",
            "why": "W" * 400,
            "angle": "A",
            "tags": ["agents & cli", "Invented Tag", "SMB & Ops Workflows", "Open Weights"],
        },
        {"id": "zzz", "why": "invented id", "angle": "", "tags": ["Models & APIs"]},
        {"id": "b", "why": "", "angle": "", "tags": []},
    ]})
    out = enrich.parse_response(text, {"a", "b"})
    assert set(out) == {"a"}
    assert len(out["a"]["why"]) == 220
    assert out["a"]["tags"] == ["Agents & CLI", "SMB & Ops Workflows"]


def test_parse_strips_json_markdown_fences():
    fenced = '```json\n{"items":[{"id":"a","why":"Plain summary.","angle":"","tags":["Open Weights"]}]}\n```'
    out = enrich.parse_response(fenced, {"a"})
    assert out == {"a": {"why": "Plain summary.", "angle": "", "tags": ["Open Weights"]}}


def test_bad_json_and_deterministic_fallback(monkeypatch):
    assert enrich.parse_response("not json", {"a"}) == {}
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    out = enrich.enrich([
        {
            "id": "a",
            "title": "New CLI agent tool release",
            "summary": "Ships faster workflow automation for small teams.",
            "score": 10,
        }
    ])
    assert "a" in out
    assert out["a"]["tags"][0] in enrich.CANONICAL_TAGS
    assert out["a"]["why"]


def test_fallback_chain_gemini_to_github_to_deterministic(monkeypatch):
    articles = [{"id": "a", "title": "Open weights Llama release", "summary": "Runs locally.", "score": 10}]
    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    monkeypatch.setenv("GITHUB_TOKEN", "gh-tok")

    def fake_gemini(prompt, api_key):
        assert api_key == "g-key"
        assert "Target Signal" in prompt
        return json.dumps({"items": [{"id": "a", "why": "Lower local inference cost.", "angle": "Private ops.", "tags": ["Open Weights"]}]})

    with mock.patch.object(enrich, "_call_gemini_flash", side_effect=fake_gemini):
        res = enrich.enrich(articles)
    assert res["a"]["tags"] == ["Open Weights"]
    assert res["a"]["why"] == "Lower local inference cost."

    with (
        mock.patch.object(enrich, "_call_gemini_flash", side_effect=RuntimeError("rate limit")),
        mock.patch.object(
            enrich,
            "_call_github_models",
            return_value=json.dumps({"items": [{"id": "a", "why": "GH fallback.", "angle": "", "tags": ["Models & APIs"]}]}),
        ),
    ):
        res2 = enrich.enrich(articles)
    assert res2["a"]["why"] == "GH fallback."

    with (
        mock.patch.object(enrich, "_call_gemini_flash", side_effect=RuntimeError("down")),
        mock.patch.object(enrich, "_call_github_models", side_effect=RuntimeError("down")),
    ):
        res3 = enrich.enrich(articles)
    assert "Open Weights" in res3["a"]["tags"]


def test_pick_items_excludes_research_and_orders_by_score():
    arts = [{"id": "r", "is_research": True, "score": 99}, {"id": "x", "score": 5}, {"id": "y", "score": 9}]
    assert [a["id"] for a in enrich.pick_items(arts)] == ["y", "x"]


def test_apply_sets_fields_including_tags():
    arts = [{"id": "a"}, {"id": "b"}]
    enrich.apply(arts, {"a": {"why": "w", "angle": "", "tags": ["Agents & CLI"]}})
    assert arts[0]["why"] == "w"
    assert "angle" not in arts[0]
    assert arts[0]["tags"] == ["Agents & CLI"]
    assert "why" not in arts[1]


def test_validate_tags_handles_string_and_caps_at_two():
    assert enrich.validate_tags("Open Weights, Voice & Media, Models & APIs") == [
        "Open Weights",
        "Voice & Media",
    ]
    assert enrich.validate_tags("Unknown Tag") == []


def test_deterministic_enrich_assigns_tags_across_categories():
    items = [
        {"id": "v1", "title": "New voice audio ASR model", "summary": "Faster speech synthesis."},
        {"id": "p1", "title": "Token pricing cut for research brief workflows", "summary": "Lower cost."},
    ]
    out = enrich.deterministic_enrich(items)
    assert "Voice & Media" in out["v1"]["tags"]
    assert "Pricing & Research" in out["p1"]["tags"]
