"""Drafts replies with Claude through the official Anthropic SDK (optional extra: pip install '.[claude]')."""
from __future__ import annotations

from .llm import DraftError, build_prompt
from .roles import Role
from .router import Item

DEFAULT_MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"

__all__ = ["ClaudeDrafter", "DraftError", "DEFAULT_MODEL"]


class ClaudeDrafter:
    def __init__(self, model: str = DEFAULT_MODEL, client=None, api_key: str | None = None):
        if client is None:
            try:
                import anthropic
            except ImportError:
                raise DraftError("the Anthropic package is not installed; reinstall with the 'claude' extra") from None
            # With no key given, the SDK resolves ANTHROPIC_API_KEY or an `ant auth login` profile.
            client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
        self._client, self.model = client, model or DEFAULT_MODEL

    @staticmethod
    def _translate(e: Exception) -> DraftError:
        """Map SDK errors to a plain message. Works without the SDK installed (a client was injected)."""
        try:
            import anthropic
        except ImportError:
            return DraftError(f"model request failed ({type(e).__name__})")
        if isinstance(e, anthropic.AuthenticationError):
            return DraftError("the API key was rejected")
        if isinstance(e, anthropic.NotFoundError):
            return DraftError("model not found")
        if isinstance(e, anthropic.RateLimitError):
            return DraftError("rate limited; try again later")
        if isinstance(e, anthropic.APIStatusError):
            return DraftError(f"model API error {e.status_code}")
        if isinstance(e, anthropic.APIConnectionError):
            return DraftError("could not reach the model API")
        return DraftError(f"model request failed ({type(e).__name__})")

    def draft(self, role: Role, item: Item, slots: list[dict] | None = None) -> dict:
        system, user = build_prompt(role, item, slots)
        try:
            response = self._client.beta.messages.create(
                model=self.model, max_tokens=16000, system=system,
                output_config={"effort": "medium"},
                betas=[FALLBACK_BETA], fallbacks="default",
                messages=[{"role": "user", "content": user}],
            )
        except Exception as e:
            raise self._translate(e) from e
        if response.stop_reason == "refusal":
            raise DraftError("the model declined to draft this reply")
        if response.stop_reason == "max_tokens":
            raise DraftError("draft was cut off")
        body = "".join(b.text for b in response.content if b.type == "text").strip()
        if not body:
            raise DraftError("empty draft")
        return {"text": body} if item.channel == "chat" else {"body": body}
