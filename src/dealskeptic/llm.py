"""One small interface over two language models: Claude (API) or a local model (Ollama).

Every call returns an object that matches a schema, so agents never parse free text.
"""

import asyncio
import time
from typing import TypeVar

import anthropic
import httpx
from pydantic import BaseModel, ValidationError

from .config import Settings, get_settings
from .models import Usage

T = TypeVar("T", bound=BaseModel)

# US dollars per million tokens (input, output).
PRICES = {
    "claude-opus-5-6": (4.0, 20.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-6": (2.0, 10.0),
    "claude-haiku-5-5": (0.1, 0.5),
}


class LLMError(RuntimeError):
    """The model gave no usable answer. The team carries on and says what it could not check."""


class LLMUnavailable(RuntimeError):
    """The model cannot be reached at all, so the review must stop."""


class LLM:
    """Base class: counts usage and limits how many calls run at once."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.usage = Usage()
        self._slots = asyncio.Semaphore(settings.concurrency)

    async def ask(self, system: str, user: str, schema: type[T], careful: bool = False) -> T:
        """Ask once, and once more if the answer does not fit the schema.

        careful=True lets a local model reason before it answers. Claude always does.
        """
        async with self._slots:
            started = time.perf_counter()
            try:
                for attempt in (1, 2):
                    try:
                        return await self._call(system, user, schema, careful, attempt)
                    except (ValidationError, LLMError) as error:
                        if attempt == 2:
                            raise LLMError(f"No usable answer: {error}") from error
                raise AssertionError("unreachable")
            finally:
                self.usage.seconds += time.perf_counter() - started

    async def _call(
        self, system: str, user: str, schema: type[T], careful: bool, attempt: int
    ) -> T:
        raise NotImplementedError

    def _count(self, model: str, tokens_in: int, tokens_out: int) -> None:
        price_in, price_out = PRICES.get(model, (0.0, 0.0))
        self.usage.calls += 1
        self.usage.input_tokens += tokens_in
        self.usage.output_tokens += tokens_out
        self.usage.cost_usd += (tokens_in * price_in + tokens_out * price_out) / 1e6

    async def close(self) -> None:
        pass


class ClaudeLLM(LLM):
    def __init__(self, settings: Settings, client: anthropic.AsyncAnthropic | None = None):
        super().__init__(settings)
        # Reads ANTHROPIC_API_KEY, or a saved `ant auth login` profile.
        self.client = client or anthropic.AsyncAnthropic()

    async def _call(
        self, system: str, user: str, schema: type[T], careful: bool, attempt: int
    ) -> T:
        response = await self.client.beta.messages.parse(
            model=self.settings.anthropic_model,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=schema,
            output_config={"effort": self.settings.anthropic_effort},
            # If a safety classifier declines, the API retries on another Claude model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        self._count(response.model, response.usage.input_tokens, response.usage.output_tokens)
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            raise LLMError(f"Claude stopped with {response.stop_reason!r}")
        return response.parsed_output

    async def close(self) -> None:
        await self.client.close()


class OllamaLLM(LLM):
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        super().__init__(settings)
        self.client = client or httpx.AsyncClient(base_url=settings.ollama_url, timeout=600)

    async def _call(
        self, system: str, user: str, schema: type[T], careful: bool, attempt: int
    ) -> T:
        careful = careful and self.settings.ollama_reasoning
        options = {
            # At 0 the same question always gets the same answer, so a retry needs some freedom
            # to get out of a loop.
            "temperature": 0 if attempt == 1 else 0.6,
            "seed": 7,
            "num_ctx": self.settings.ollama_context,
            "num_predict": 3000 if careful else 1500,
        }
        if self.settings.ollama_gpu_layers is not None:
            options["num_gpu"] = self.settings.ollama_gpu_layers
        try:
            response = await self.client.post(
                "/api/chat",
                json={
                    "model": self.settings.ollama_model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    "format": schema.model_json_schema(),
                    "think": careful,
                    "stream": False,
                    "keep_alive": "30m",
                    "options": options,
                },
            )
            if response.status_code == 404:
                name = self.settings.ollama_model
                raise LLMUnavailable(f"The model is not downloaded. Run: ollama pull {name}")
            response.raise_for_status()
        except httpx.TimeoutException as error:
            raise LLMError("The local model took too long") from error
        except httpx.ConnectError as error:
            raise LLMUnavailable("Ollama is not running. Start it with: ollama serve") from error
        data = response.json()
        self._count("local", data.get("prompt_eval_count", 0), data.get("eval_count", 0))
        if data.get("done_reason") == "length":
            raise LLMError("The local model ran out of space before finishing its answer")
        return schema.model_validate_json(data["message"]["content"])

    async def close(self) -> None:
        await self.client.aclose()


def create_llm(settings: Settings | None = None) -> LLM:
    settings = settings or get_settings()
    return ClaudeLLM(settings) if settings.llm_provider == "anthropic" else OllamaLLM(settings)
