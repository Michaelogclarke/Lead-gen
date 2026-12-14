"""One structured-output call helper shared by extraction, scoring and drafting."""

from __future__ import annotations

from functools import lru_cache
from typing import TypeVar

import anthropic
from pydantic import BaseModel

from leadgen.config import settings

T = TypeVar("T", bound=BaseModel)


class AIError(RuntimeError):
    pass


@lru_cache
def _client() -> anthropic.Anthropic:
    # Picks up ANTHROPIC_API_KEY or an `ant auth login` profile.
    return anthropic.Anthropic()


def ask(system: str, prompt: str, schema: type[T], max_tokens: int = 4000) -> T:
    cfg = settings().get("ai", {})
    try:
        resp = _client().beta.messages.parse(
            model=cfg.get("model", "claude-opus-5-5"),
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_format=schema,
            output_config={"effort": cfg.get("effort", "low")},
            # If the model declines, the API retries on a fallback model in the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except TypeError as e:
        if "authentication" not in str(e).lower():
            raise
        raise AIError("No Claude API credentials: set ANTHROPIC_API_KEY in .env or run `ant auth login`") from e
    except anthropic.AuthenticationError as e:
        raise AIError("Claude API credentials missing or invalid: set ANTHROPIC_API_KEY or run `ant auth login`") from e
    except anthropic.RateLimitError as e:
        raise AIError("Claude API rate limit hit, try again shortly") from e
    except anthropic.APIStatusError as e:
        raise AIError(f"Claude API error {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise AIError("Could not reach the Claude API") from e

    if resp.stop_reason == "refusal":
        raise AIError("Claude declined this request")
    if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
        raise AIError(f"No structured output (stop_reason={resp.stop_reason})")
    return resp.parsed_output
