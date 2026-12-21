from app.core.config import settings
from app.services.llm import generate_grounded_answer, plan_agent_action


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.status_code = 200

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self.payload


def test_grounded_answer_does_not_force_json_mode(monkeypatch) -> None:
    monkeypatch.setattr(settings, "groq_api_key", "test-key")
    captured: dict = {}

    def fake_post(url, headers, json, timeout):  # noqa: ANN001
        captured.update(json)
        return FakeResponse({
            "model": settings.groq_model,
            "choices": [{"message": {"content": "7 am tomorrow"}}],
        })

    monkeypatch.setattr("app.services.llm.httpx.post", fake_post)
    result = generate_grounded_answer(question="meeting time", context_blocks=["Meeting at 7am."])

    assert result is not None
    assert result.answer == "7 am tomorrow"
    assert "response_format" not in captured


def test_planner_uses_json_mode(monkeypatch) -> None:
    monkeypatch.setattr(settings, "groq_api_key", "test-key")
    monkeypatch.setattr(settings, "agent_llm_planner", True)
    captured: dict = {}

    def fake_post(url, headers, json, timeout):  # noqa: ANN001
        captured.update(json)
        return FakeResponse({
            "model": settings.groq_model,
            "choices": [{"message": {"content": '{"tool":"recent_notes","limit":2}'}}],
        })

    monkeypatch.setattr("app.services.llm.httpx.post", fake_post)
    plan = plan_agent_action(request="show my recent notes")

    assert plan is not None
    assert plan["tool"] == "recent_notes"
    assert captured.get("response_format") == {"type": "json_object"}
