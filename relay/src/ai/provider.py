"""AI model provider abstraction with OpenRouter and deterministic Mock implementations."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import httpx

from src.core.config import get_settings
from src.core.exceptions import PermanentStepError, TransientStepError
from src.core.rate_limiter import TokenBucketRateLimiter

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL | re.IGNORECASE)


@dataclass
class AIResponse:
    """Structured response from an AI provider."""

    raw_text: str
    tokens_prompt: int = 0
    tokens_completion: int = 0


def extract_json_text(raw: str) -> str:
    """Strip optional markdown code fences around JSON responses."""
    text = raw.strip()
    match = _CODE_FENCE_RE.match(text)
    if match:
        return match.group(1).strip()
    return text


class AIProvider(ABC):
    """Abstract interface for LLM providers."""

    @abstractmethod
    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        response_schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
    ) -> AIResponse:
        """Execute a chat completion and return raw text + token usage."""


class OpenRouterProvider(AIProvider):
    """OpenRouter Chat Completions adapter with rate limiting and timeouts."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float | None = None,
        rate_limiter: TokenBucketRateLimiter | None = None,
    ) -> None:
        settings = get_settings()
        self.api_key = api_key if api_key is not None else settings.openrouter_api_key
        self.base_url = (base_url or settings.openrouter_base_url).rstrip("/")
        self.model = model or settings.openrouter_model
        self.timeout = timeout_seconds or settings.ai_timeout_seconds
        self.rate_limiter = rate_limiter or TokenBucketRateLimiter(settings.ai_rate_limit_rpm)

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        response_schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
    ) -> AIResponse:
        if not self.api_key:
            raise PermanentStepError(
                "OPENROUTER_API_KEY is not configured. Set it in .env or use AI_PROVIDER_MODE=mock for testing."
            )

        if not self.rate_limiter.acquire("openrouter", timeout=self.timeout):
            raise TransientStepError("Outbound AI rate limit exceeded while waiting for OpenRouter quota.")

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": 1024,
        }
        if response_schema is not None and not (self.model.endswith(":free") or self.model == "openrouter/free"):
            payload["response_format"] = {"type": "json_object"}

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/relay-ai-workflow-orchestrator",
            "X-Title": "Relay AI Workflow Orchestrator",
        }

        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(f"{self.base_url}/chat/completions", json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise TransientStepError(f"OpenRouter request timed out after {self.timeout}s.") from exc
        except httpx.RequestError as exc:
            raise TransientStepError(f"OpenRouter network error: {exc}") from exc

        if resp.status_code == 429 or resp.status_code >= 500:
            raise TransientStepError(f"OpenRouter transient error HTTP {resp.status_code}: {resp.text[:300]}")
        if resp.status_code >= 400:
            raise PermanentStepError(f"OpenRouter client error HTTP {resp.status_code}: {resp.text[:300]}")

        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise TransientStepError("OpenRouter returned empty choices.")
        content = choices[0].get("message", {}).get("content", "")
        usage = data.get("usage") or {}
        return AIResponse(
            raw_text=content,
            tokens_prompt=int(usage.get("prompt_tokens", 0)),
            tokens_completion=int(usage.get("completion_tokens", 0)),
        )


class MockAIProvider(AIProvider):
    """Deterministic fake AI provider for unit/integration tests and offline demos."""

    def __init__(self, responses: list[str | Exception] | None = None) -> None:
        self._responses: list[str | Exception] = list(responses or [])
        self.calls: list[list[dict[str, str]]] = []

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        response_schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
    ) -> AIResponse:
        self.calls.append(messages)
        if self._responses:
            nxt = self._responses.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return AIResponse(raw_text=nxt, tokens_prompt=42, tokens_completion=24)

        # Heuristic fallback for support triage / general JSON prompts
        last_user = "\n".join(m["content"] for m in messages if m["role"] == "user").lower()
        if "refund" in last_user or "money back" in last_user:
            category = "refund_request"
            priority = "high" if "urgent" in last_user or "override" in last_user else "medium"
            summary = "Customer requested a refund for their order."
        elif "cracked" in last_user or "broken" in last_user or "disappointed" in last_user:
            category = "complaint"
            priority = "medium"
            summary = "Customer reported a damaged or defective item."
        else:
            category = "question"
            priority = "low"
            summary = "Customer asked a general product question."

        return AIResponse(
            raw_text=json.dumps({"category": category, "priority": priority, "summary": summary}),
            tokens_prompt=50,
            tokens_completion=25,
        )


def build_ai_provider() -> AIProvider:
    """Factory returning the configured AI provider."""
    settings = get_settings()
    if settings.ai_provider_mode.lower() == "mock":
        return MockAIProvider()
    return OpenRouterProvider()
