import json
from collections.abc import AsyncIterator

import httpx

from app.core.config import Settings
from app.providers.base import ChatProvider


class OpenAICompatibleChatProvider(ChatProvider):
    """适配 OpenAI 兼容协议的 /v1/chat/completions 接口。"""

    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        model: str = "gpt-4o-mini",
        headers: dict[str, str] | None = None,
        timeout: float = 60.0,
    ):
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout
        self._headers = {"Content-Type": "application/json", **(headers or {})}
        if api_key:
            self._headers["Authorization"] = f"Bearer {api_key}"

    async def chat(self, messages: list[dict], **opts) -> str:
        payload = {"model": self._model, "messages": messages, **opts}
        async with httpx.AsyncClient(timeout=self._timeout, headers=self._headers) as client:
            response = await client.post(f"{self._base_url}/chat/completions", json=payload)
            response.raise_for_status()
            data = response.json()
        return data["choices"][0]["message"]["content"]

    async def chat_stream(self, messages: list[dict], **opts) -> AsyncIterator[str]:
        payload = {
            "model": self._model,
            "messages": messages,
            "stream": True,
            **opts,
        }
        async with httpx.AsyncClient(
            timeout=self._timeout, headers=self._headers
        ) as client:
            async with client.stream(
                "POST", f"{self._base_url}/chat/completions", json=payload
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    payload_text = line[6:]
                    if payload_text == "[DONE]":
                        break
                    try:
                        data = json.loads(payload_text)
                    except json.JSONDecodeError:
                        continue
                    delta = data["choices"][0].get("delta", {})
                    chunk = delta.get("content")
                    if chunk:
                        yield chunk


def build_chat_provider(settings: Settings) -> ChatProvider:
    name = settings.provider.chat_provider.lower()
    if name == "mock":
        from app.providers.base import MockChatProvider

        return MockChatProvider()
    if name == "openai_compatible":
        if not settings.provider.base_url:
            raise ValueError("openai_compatible chat provider 必须配置 base_url")
        return OpenAICompatibleChatProvider(
            base_url=settings.provider.base_url,
            api_key=settings.provider.api_key,
            model=settings.provider.chat_model,
            headers=settings.provider.headers,
            timeout=settings.provider.timeout,
        )
    raise ValueError(f"未支持的 chat provider: {name}")
