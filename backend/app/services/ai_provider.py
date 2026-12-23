"""Async Gemini AI provider client and protocol abstraction.

Security rules:
- API keys are passed via the ``x-goog-api-key`` HTTP header, never in URLs.
- Errors and logs never include API keys, raw secrets, or sensitive payloads.
- Unconfigured or unreachable providers fail closed with
  ``ServiceUnavailableError`` (translated to HTTP 503); no fake/mocked
  production fallback is ever used.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Protocol

import httpx

from app.core.config import Settings, get_settings
from app.services.errors import ServiceUnavailableError

logger = logging.getLogger(__name__)

_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"


class AIProvider(Protocol):
    """Protocol implemented by real and test AI text/JSON providers."""

    async def generate_text(
        self,
        *,
        model: str,
        system_instruction: str,
        prompt: str,
        timeout_seconds: float,
    ) -> str: ...

    async def generate_json(
        self,
        *,
        model: str,
        system_instruction: str,
        prompt: str,
        timeout_seconds: float,
    ) -> dict[str, Any]: ...


class GeminiAIProvider:
    """Async REST client for Google Gemini ``generateContent``."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            kwargs: dict[str, Any] = {}
            if self._transport is not None:
                kwargs["transport"] = self._transport
            self._client = httpx.AsyncClient(**kwargs)
        return self._client

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    def _require_api_key(self) -> str:
        if self._settings.ai_provider.lower() != "gemini":
            raise ServiceUnavailableError("AI provider is not configured")
        api_key = self._settings.effective_ai_api_key()
        if not api_key:
            raise ServiceUnavailableError("AI provider is not configured")
        return api_key

    async def _call_gemini(
        self,
        *,
        model: str,
        system_instruction: str,
        prompt: str,
        timeout_seconds: float,
        response_mime_type: str | None = None,
    ) -> str:
        api_key = self._require_api_key()
        url = f"{_GEMINI_BASE_URL}/{model}:generateContent"
        generation_config: dict[str, Any] = {"temperature": 0.2}
        if response_mime_type is not None:
            generation_config["responseMimeType"] = response_mime_type

        body = {
            "systemInstruction": {"parts": [{"text": system_instruction}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": generation_config,
        }
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        }
        client = self._get_client()
        max_attempts = 2 if timeout_seconds >= 2.0 else 1
        last_exc: Exception | None = None
        response: httpx.Response | None = None

        for attempt in range(max_attempts):
            try:
                response = await asyncio.wait_for(
                    client.post(url, json=body, headers=headers, timeout=timeout_seconds),
                    timeout=timeout_seconds + 0.5,
                )
            except (asyncio.TimeoutError, httpx.TimeoutException) as exc:
                logger.warning("Gemini request timed out (model=%s).", model)
                last_exc = ServiceUnavailableError("AI provider timed out")
                last_exc.__cause__ = exc
                response = None
            except httpx.HTTPError as exc:
                logger.warning("Gemini transport error (%s).", type(exc).__name__)
                last_exc = ServiceUnavailableError("AI provider unavailable")
                last_exc.__cause__ = exc
                response = None
            else:
                if response.status_code == 200:
                    break
                logger.warning(
                    "Gemini returned non-200 status (%d) for model=%s.",
                    response.status_code,
                    model,
                )
                last_exc = ServiceUnavailableError("AI provider unavailable")
                if response.status_code not in (429, 502, 503, 504):
                    raise last_exc

            if attempt + 1 < max_attempts:
                await asyncio.sleep(0.25)

        if response is None or response.status_code != 200:
            raise last_exc or ServiceUnavailableError("AI provider unavailable")

        try:
            data = response.json()
            candidates = data.get("candidates") or []
            parts = candidates[0]["content"]["parts"]
            text = "".join(str(p.get("text", "")) for p in parts).strip()
        except Exception as exc:
            logger.warning("Gemini returned malformed payload (%s).", type(exc).__name__)
            raise ServiceUnavailableError("AI provider returned invalid response") from exc

        if not text:
            raise ServiceUnavailableError("AI provider returned empty response")
        return text

    async def generate_text(
        self,
        *,
        model: str,
        system_instruction: str,
        prompt: str,
        timeout_seconds: float,
    ) -> str:
        return await self._call_gemini(
            model=model,
            system_instruction=system_instruction,
            prompt=prompt,
            timeout_seconds=timeout_seconds,
        )

    async def generate_json(
        self,
        *,
        model: str,
        system_instruction: str,
        prompt: str,
        timeout_seconds: float,
    ) -> dict[str, Any]:
        raw = await self._call_gemini(
            model=model,
            system_instruction=system_instruction,
            prompt=prompt,
            timeout_seconds=timeout_seconds,
            response_mime_type="application/json",
        )
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            logger.warning("Gemini returned invalid JSON for structured response.")
            raise ServiceUnavailableError("AI provider returned invalid JSON") from exc
        if not isinstance(parsed, dict):
            raise ServiceUnavailableError("AI provider returned unexpected JSON shape")
        return parsed
