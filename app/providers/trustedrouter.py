"""TrustedRouter's OpenAI-compatible chat-model adapter."""

from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI

DEFAULT_BASE_URL = "https://api.trustedrouter.com/v1"


@dataclass(frozen=True)
class TrustedRouterProvider:
    """Build a chat model from explicit TrustedRouter connection settings."""

    api_key: str
    model: str
    max_tokens: int
    timeout_seconds: float
    base_url: str = DEFAULT_BASE_URL

    def build_chat_model(self) -> BaseChatModel:
        params = {
            "model": self.model,
            "api_key": self.api_key,
            "base_url": self.base_url,
            "max_tokens": self.max_tokens,
            "timeout": self.timeout_seconds,
            # TrustedRouter reads X-Title as the name of the calling app.
            "default_headers": {"X-Title": "e2e-healer"},
            "max_retries": 0,  # tenacity in app/llm.py is the only retry layer
        }
        return ChatOpenAI(**params)
