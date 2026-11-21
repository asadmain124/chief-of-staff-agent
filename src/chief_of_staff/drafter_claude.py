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

    def draft(self, role: Role, item: Item, slots: list[dict] | None = None) -> dict:
        import anthropic

        system, user = build_prompt(role, item, slots)
        try:
            response = self._client.beta.messages.create(
                model=self.model, max_tokens=16000, system=system,
                output_config={"effort": "medium"},
                betas=[FALLBACK_BETA], fallbacks="default",
                messages=[{"role": "user", "content": user}],
            )
        except anthropic.AuthenticationError as e:
            raise DraftError("the API key was rejected") from e
        except anthropic.NotFoundError as e:
            raise DraftError("model not found") from e
        except anthropic.RateLimitError as e:
            raise DraftError("rate limited; try again later") from e
        except anthropic.APIStatusError as e:
            raise DraftError(f"model API error {e.status_code}") from e
        except anthropic.APIConnectionError as e:
            raise DraftError("could not reach the model API") from e
        if response.stop_reason == "refusal":
            raise DraftError("the model declined to draft this reply")
        if response.stop_reason == "max_tokens":
            raise DraftError("draft was cut off")
        body = "".join(b.text for b in response.content if b.type == "text").strip()
        if not body:
            raise DraftError("empty draft")
        return {"text": body} if item.channel == "chat" else {"body": body}
