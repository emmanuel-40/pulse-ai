import pytest

from schemas import AnalyzeRequest
from service import analyze_text


def test_analyze_extracts_summary_actions_keywords_and_category() -> None:
    result = analyze_text(
        AnalyzeRequest(
            title="Sprint planning",
            content=(
                "Team meeting about the launch plan.\n"
                "We agreed to ship the landing page on Friday.\n"
                "- John will fix the login bug.\n"
                "- Sara should prepare the demo.\n"
                "Follow up with support after release."
            ),
        )
    )

    assert result.summary
    assert "John will fix the login bug." in result.action_items
    assert "Sara should prepare the demo." in result.action_items
    assert result.category == "meeting"
    assert any(k in result.keywords for k in ["launch", "landing", "meeting", "friday"])
    # With trained artifacts present this is ft-sum/ft-transformer; without them
    # the service safely falls back to rules.
    assert result.model_version.startswith(("ft-sum:", "rules-sum"))


def test_analyze_handles_short_note() -> None:
    result = analyze_text(AnalyzeRequest(content="Buy milk tomorrow"))

    assert result.summary == "Buy milk tomorrow"
    assert result.category == "personal"


def test_analyze_raises_in_production_without_summarizer(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr("service.summarize_with_groq", lambda content: None)

    with pytest.raises(RuntimeError, match="No summarizer"):
        analyze_text(
            AnalyzeRequest(content="This note has enough words to pass the summarizer gate " * 2)
        )
