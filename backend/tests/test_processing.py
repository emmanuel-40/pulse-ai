import types

import pytest

from app.services.processing import analyze_content


def _note() -> types.SimpleNamespace:
    return types.SimpleNamespace(
        id="note-1",
        title="Team sync",
        content="Discuss the roadmap. Send the draft by Friday. Plan the launch.",
        source_type="text",
    )


def test_analyze_content_falls_back_to_local_rules_in_dev(monkeypatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setattr("app.services.processing.analyze_note", lambda *args, **kwargs: None)

    result = analyze_content(_note())

    assert result["summary"]
    assert result["model_version"] == "local-rules-v1"


def test_analyze_content_raises_in_production_when_no_model(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr("app.services.processing.analyze_note", lambda *args, **kwargs: None)

    with pytest.raises(RuntimeError, match="Note analysis unavailable"):
        analyze_content(_note())


def test_analyze_content_raises_in_production_on_empty_summary(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")

    def fake_analyze_note(*args, **kwargs):
        return {"action_items": [], "keywords": [], "category": "general", "model_version": "x"}

    monkeypatch.setattr("app.services.processing.analyze_note", fake_analyze_note)

    with pytest.raises(RuntimeError, match="empty summary"):
        analyze_content(_note())
