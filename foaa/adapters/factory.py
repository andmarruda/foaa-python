"""Build a model adapter by client kind; the only place where provider SDKs get imported lazily."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from foaa.common import FoaaError
from foaa.flowers.common import ModelPort


def create_model(
    client_kind: str,
    *,
    model: str,
    api_key: str | None,
    base_url: str | None = None,
    options: Mapping[str, Any] | None = None,
) -> ModelPort:
    """``client_kind`` is ``"anthropic"`` or ``"openai"`` (any OpenAI-compatible endpoint)."""
    options = dict(options or {})
    if client_kind == "anthropic":
        try:
            from anthropic import AsyncAnthropic  # type: ignore[import-not-found,unused-ignore]
        except ImportError as error:
            raise FoaaError("this model needs `pip install foaa[anthropic]`") from error
        from foaa.adapters.anthropic_messages import AnthropicModel

        return AnthropicModel(AsyncAnthropic(api_key=api_key), model=model, **options)
    if client_kind == "openai":
        try:
            from openai import AsyncOpenAI  # type: ignore[import-not-found,unused-ignore]
        except ImportError as error:
            raise FoaaError("this model needs `pip install foaa[openai]`") from error
        from foaa.adapters.openai_compatible import OpenAICompatibleModel

        client = AsyncOpenAI(api_key=api_key or "not-needed", base_url=base_url)
        return OpenAICompatibleModel(client, model=model, **options)
    raise FoaaError(f"unknown model client {client_kind!r}")
