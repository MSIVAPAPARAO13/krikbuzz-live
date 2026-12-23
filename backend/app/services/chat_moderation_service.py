"""AI-powered fan chat moderation service with strict fail-closed semantics.

Security & safety guarantees:
- Evaluates incoming text before persistence or broadcast.
- Normalizes and strictly validates provider JSON output (`decision` must be
  explicitly `"allowed"` or `"blocked"`).
- Any timeout, network failure, unconfigured key, or malformed response raises
  ``ServiceUnavailableError`` (HTTP 503) so unmoderated messages are never
  accepted.
- Never logs raw user message content, API keys, or raw provider traces.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Literal

from app.core.config import Settings, get_settings
from app.services.ai_provider import AIProvider, GeminiAIProvider
from app.services.errors import ServiceUnavailableError

logger = logging.getLogger(__name__)

_SYSTEM_INSTRUCTION = (
    "You are a strict live sports chat moderator for a cricket match community. "
    "Evaluate whether the user message is safe to publish. "
    "Block harassment, hate speech, threats, profanity/abusive language, "
    "targeted personal attacks, spam/phishing/malicious links, or clearly "
    "inappropriate content. Allow normal enthusiastic cricket fan banter and "
    "match reactions. Respond ONLY with JSON: "
    '{"decision": "allowed" | "blocked", "reason": "<short category>"}.'
)


@dataclass(frozen=True)
class ModerationDecision:
    status: Literal["allowed", "blocked"]
    reason: str | None = None


class ChatModerationService:
    """Evaluates chat messages through the configured AI provider."""

    def __init__(
        self,
        provider: AIProvider | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._provider = provider or GeminiAIProvider(self._settings)

    async def moderate(self, text: str) -> ModerationDecision:
        """Return an allowed/blocked decision or fail closed with ServiceUnavailableError."""
        try:
            payload = await self._provider.generate_json(
                model=self._settings.ai_moderation_model,
                system_instruction=_SYSTEM_INSTRUCTION,
                prompt=f"Evaluate this fan chat message:\n{text}",
                timeout_seconds=self._settings.ai_timeout_seconds,
            )
        except ServiceUnavailableError:
            raise
        except Exception as exc:
            logger.warning(
                "Chat moderation failed closed (%s).", type(exc).__name__
            )
            raise ServiceUnavailableError("moderation service unavailable") from exc

        if not isinstance(payload, dict):
            raise ServiceUnavailableError("moderation returned invalid response")

        raw_decision = payload.get("decision")
        if not isinstance(raw_decision, str):
            raise ServiceUnavailableError("moderation returned invalid decision")

        normalized = raw_decision.strip().lower()
        if normalized == "allowed":
            return ModerationDecision(status="allowed", reason=None)
        if normalized == "blocked":
            raw_reason = payload.get("reason")
            reason = (
                str(raw_reason).strip()[:120]
                if isinstance(raw_reason, str) and raw_reason.strip()
                else "message rejected by moderation"
            )
            return ModerationDecision(status="blocked", reason=reason)

        logger.warning("Moderation returned unexpected decision token.")
        raise ServiceUnavailableError("moderation returned invalid decision")
