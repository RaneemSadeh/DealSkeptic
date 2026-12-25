import json

import anthropic
import httpx
import httpx2
import pytest

from dealskeptic.config import Settings
from dealskeptic.llm import ClaudeLLM, LLMError, LLMUnavailable, OllamaLLM
from dealskeptic.models import SearchPlan

GOOD = json.dumps({"questions": ["a", "b"]})


def claude(*answers):
    """A Claude client whose server is a list of (stop_reason, text) answers."""
    seen, queue = [], list(answers)

    def handler(request):
        seen.append(json.loads(request.content))
        stop, text = queue.pop(0)
        return httpx2.Response(
            200,
            json={
                "id": "msg",
                "type": "message",
                "role": "assistant",
                "model": "claude-opus-5-6",
                "stop_reason": stop,
                "stop_sequence": None,
                "usage": {"input_tokens": 1000, "output_tokens": 100},
                "content": [{"type": "text", "text": text}] if text else [],
            },
        )

    http = anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler))
    client = anthropic.AsyncAnthropic(api_key="test", http_client=http)
    return ClaudeLLM(Settings(llm_provider="anthropic", _env_file=None), client), seen


async def test_claude_request_and_cost():
    llm, seen = claude(("end_turn", GOOD))
    assert (await llm.ask("sys", "user", SearchPlan)).questions == ["a", "b"]
    body = seen[0]
    assert body["model"] == "claude-opus-5-6" and body["fallbacks"] == "default"
    assert body["output_config"]["effort"] == "medium"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert "temperature" not in body and "thinking" not in body
    assert llm.usage.cost_usd == pytest.approx(0.006)


@pytest.mark.parametrize("first", [("schema_enforcement_failed", ""), ("refusal", "")])
async def test_claude_asks_once_more(first):
    llm, seen = claude(first, ("end_turn", GOOD))
    await llm.ask("sys", "user", SearchPlan)
    assert len(seen) == 2 and llm.usage.calls == 2


async def test_claude_gives_up_after_two():
    llm, _ = claude(("refusal", ""), ("refusal", ""))
    with pytest.raises(LLMError):
        await llm.ask("sys", "user", SearchPlan)


async def test_ollama_uses_the_schema_and_costs_nothing():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "message": {"content": GOOD},
                "prompt_eval_count": 9,
                "eval_count": 3,
                "done_reason": "stop",
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://x")
    llm = OllamaLLM(Settings(_env_file=None), client)
    await llm.ask("sys", "user", SearchPlan)
    assert seen[0]["format"]["required"] == ["questions"]
    assert llm.usage.cost_usd == 0 and llm.usage.input_tokens == 9


async def test_a_local_answer_that_never_ends_is_asked_again_with_more_freedom():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        done = "length" if len(seen) == 1 else "stop"
        return httpx.Response(200, json={"message": {"content": GOOD}, "done_reason": done})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://x")
    await OllamaLLM(Settings(_env_file=None), client).ask("sys", "user", SearchPlan)
    assert [body["options"]["temperature"] for body in seen] == [0, 0.6]


async def test_a_missing_model_server_stops_the_review():
    def handler(request):
        raise httpx.ConnectError("refused")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://x")
    with pytest.raises(LLMUnavailable, match="ollama serve"):
        await OllamaLLM(Settings(_env_file=None), client).ask("sys", "user", SearchPlan)


async def test_a_model_that_is_not_downloaded_says_what_to_do():
    transport = httpx.MockTransport(lambda request: httpx.Response(404, json={"error": "x"}))
    client = httpx.AsyncClient(transport=transport, base_url="http://x")
    with pytest.raises(LLMUnavailable, match="ollama pull qwen3:4b"):
        await OllamaLLM(Settings(_env_file=None), client).ask("sys", "user", SearchPlan)
