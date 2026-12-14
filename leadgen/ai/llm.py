"""Claude API helpers shared by extraction, presence checks, scoring and drafting."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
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


def model() -> str:
    return settings().get("ai", {}).get("model", "claude-opus-5-5")


def effort() -> str:
    return settings().get("ai", {}).get("effort", "low")


@contextmanager
def api_errors() -> Iterator[None]:
    """Turn SDK exceptions into AIError with a message fit for the lead's activity log."""
    try:
        yield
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


def ask(system: str, prompt: str, schema: type[T], max_tokens: int = 4000) -> T:
    with api_errors():
        resp = _client().beta.messages.parse(
            model=model(),
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_format=schema,
            output_config={"effort": effort()},
            # If the model declines, the API retries on a fallback model in the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    if resp.stop_reason == "refusal":
        raise AIError("Claude declined this request")
    if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
        raise AIError(f"No structured output (stop_reason={resp.stop_reason})")
    return resp.parsed_output
