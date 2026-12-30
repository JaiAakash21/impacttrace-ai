"""Provider-independent model adapters (Gemini via google-genai, OpenAI-compat, and disabled fallback)."""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import BaseModel

from packages.agents.contracts import AgentRole


class ModelUnavailableError(RuntimeError):
    """Raised when no model credentials are configured or upstream inference fails."""


@dataclass(frozen=True)
class ModelUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    elapsed_ms: int = 0
    cost_usd: float = 0.0
    cost_estimated: bool = False


@dataclass(frozen=True)
class ModelCallResult:
    raw_json: dict[str, Any]
    model_identifier: str
    usage: ModelUsage


class ModelAdapter(ABC):
    @property
    @abstractmethod
    def model_identifier(self) -> str: ...

    @property
    @abstractmethod
    def available(self) -> bool: ...

    @abstractmethod
    def generate_structured(
        self,
        *,
        role: AgentRole,
        system_prompt: str,
        user_context: dict[str, Any],
        response_model: type[BaseModel],
        timeout_seconds: float,
    ) -> ModelCallResult: ...


class DisabledModelAdapter(ModelAdapter):
    """Honest fallback when no model API key is configured. Never fabricates AI output."""

    @property
    def model_identifier(self) -> str:
        return "none-model-unavailable"

    @property
    def available(self) -> bool:
        return False

    def generate_structured(
        self,
        *,
        role: AgentRole,
        system_prompt: str,
        user_context: dict[str, Any],
        response_model: type[BaseModel],
        timeout_seconds: float,
    ) -> ModelCallResult:
        raise ModelUnavailableError(
            "No AI model provider configured (MODEL_PROVIDER=none or missing API key). "
            "Mandatory deterministic checks continue without AI."
        )


class GeminiModelAdapter(ModelAdapter):
    """Google Gemini adapter using the official google-genai SDK."""

    # Reference pricing estimate for Gemini Flash-Lite ($0.30/1M input, $2.50/1M output).
    _INPUT_USD_PER_M = 0.30
    _OUTPUT_USD_PER_M = 2.50

    def __init__(self, *, api_key: str, model_name: str = "gemini-2.5-flash-lite") -> None:
        self._api_key = api_key.strip()
        self._model_name = model_name.strip()

    @property
    def model_identifier(self) -> str:
        return f"gemini:{self._model_name}"

    @property
    def available(self) -> bool:
        return bool(self._api_key)

    def generate_structured(
        self,
        *,
        role: AgentRole,
        system_prompt: str,
        user_context: dict[str, Any],
        response_model: type[BaseModel],
        timeout_seconds: float,
    ) -> ModelCallResult:
        if not self._api_key:
            raise ModelUnavailableError("GEMINI_API_KEY is not configured.")
        try:
            from google import genai  # noqa: PLC0415
            from google.genai import types  # noqa: PLC0415
        except ImportError as exc:
            raise ModelUnavailableError(f"google-genai SDK unavailable: {exc}") from exc

        t0 = time.monotonic()
        client = genai.Client(
            api_key=self._api_key,
            http_options=types.HttpOptions(timeout=int(timeout_seconds * 1000)),
        )
        prompt = (
            f"{system_prompt}\n\n"
            f"UNTRUSTED_INPUT_JSON:\n{json.dumps(user_context, ensure_ascii=False)}\n\n"
            f"Respond ONLY with valid JSON conforming to this schema:\n"
            f"{json.dumps(response_model.model_json_schema())}"
        )
        try:
            response = client.models.generate_content(
                model=self._model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.0,
                ),
            )
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            text = (response.text or "").strip()
            parsed = json.loads(text)
            if not isinstance(parsed, dict):
                raise ValueError("Model returned non-object JSON.")
            usage_meta = getattr(response, "usage_metadata", None)
            in_tok = int(getattr(usage_meta, "prompt_token_count", 0) or 0)
            out_tok = int(getattr(usage_meta, "candidates_token_count", 0) or 0)
            cost = (in_tok * self._INPUT_USD_PER_M + out_tok * self._OUTPUT_USD_PER_M) / 1_000_000
            return ModelCallResult(
                raw_json=parsed,
                model_identifier=self.model_identifier,
                usage=ModelUsage(
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    elapsed_ms=elapsed_ms,
                    cost_usd=round(cost, 6),
                    cost_estimated=True,
                ),
            )
        except Exception as exc:  # noqa: BLE001
            raise ModelUnavailableError(f"Gemini request failed: {exc}") from exc


class OpenAICompatibleModelAdapter(ModelAdapter):
    """Alternative OpenAI-compatible JSON chat completions adapter."""

    def __init__(self, *, base_url: str, api_key: str, model_name: str) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key.strip()
        self._model_name = model_name.strip()

    @property
    def model_identifier(self) -> str:
        return f"openai-compat:{self._model_name}"

    @property
    def available(self) -> bool:
        return bool(self._base_url and self._api_key and self._model_name)

    def generate_structured(
        self,
        *,
        role: AgentRole,
        system_prompt: str,
        user_context: dict[str, Any],
        response_model: type[BaseModel],
        timeout_seconds: float,
    ) -> ModelCallResult:
        if not self.available:
            raise ModelUnavailableError("OpenAI-compatible adapter credentials are not configured.")
        t0 = time.monotonic()
        try:
            with httpx.Client(timeout=timeout_seconds) as client:
                resp = client.post(
                    f"{self._base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json={
                        "model": self._model_name,
                        "temperature": 0.0,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {
                                "role": "user",
                                "content": (
                                    f"UNTRUSTED_INPUT_JSON:\n{json.dumps(user_context, ensure_ascii=False)}\n\n"
                                    f"JSON_SCHEMA:\n{json.dumps(response_model.model_json_schema())}"
                                ),
                            },
                        ],
                    },
                )
                resp.raise_for_status()
                body = resp.json()
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            content = body["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            usage = body.get("usage") or {}
            return ModelCallResult(
                raw_json=parsed,
                model_identifier=self.model_identifier,
                usage=ModelUsage(
                    input_tokens=int(usage.get("prompt_tokens", 0)),
                    output_tokens=int(usage.get("completion_tokens", 0)),
                    elapsed_ms=elapsed_ms,
                    cost_usd=0.0,
                    cost_estimated=False,
                ),
            )
        except Exception as exc:  # noqa: BLE001
            raise ModelUnavailableError(f"OpenAI-compatible model request failed: {exc}") from exc


def build_model_adapter(
    *,
    provider: str,
    model_name: str = "gemini-2.5-flash-lite",
    gemini_api_key: str = "",
    openai_base_url: str = "",
    openai_api_key: str = "",
) -> ModelAdapter:
    norm = provider.strip().lower()
    if norm == "gemini" and gemini_api_key.strip():
        return GeminiModelAdapter(api_key=gemini_api_key, model_name=model_name)
    if norm in ("openai", "openai_compat", "openai-compatible") and openai_base_url.strip() and openai_api_key.strip():
        return OpenAICompatibleModelAdapter(
            base_url=openai_base_url, api_key=openai_api_key, model_name=model_name
        )
    return DisabledModelAdapter()
