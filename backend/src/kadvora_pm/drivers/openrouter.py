"""Direct OpenRouter HTTP streaming driver (subclass of OpenAICompatDriver)."""

from __future__ import annotations

from .openai_compat import OpenAICompatDriver

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_URL = f"{OPENROUTER_BASE_URL}/chat/completions"


class OpenRouterDriver(OpenAICompatDriver):
    def __init__(
        self,
        *,
        base_url: str = OPENROUTER_BASE_URL,
        api_key_env: str = "OPENROUTER_API_KEY",
        default_model: str = "deepseek/deepseek-v4.1-flash-1214",
    ) -> None:
        super().__init__(
            provider_id="openrouter",
            display_name="OpenRouter",
            base_url=base_url,
            api_key_env=api_key_env,
            default_model=default_model,
            extra_headers={
                "HTTP-Referer": "http://127.0.0.1:4310",
                "X-Title": "Kadvora Project Manager",
            },
        )
