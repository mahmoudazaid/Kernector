"""Minimal OpenRouter chat client with no LangChain/LangGraph imports."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

import httpx


@dataclass(frozen=True, slots=True)
class ChatMessage:
    role: str
    content: str


class OpenRouterChat:
    """LangChain-free chat completion via OpenRouter HTTP API."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str = "https://openrouter.ai/api/v1",
        timeout_s: float = 120.0,
    ) -> None:
        if not api_key.strip():
            raise ValueError("api_key is required")
        if not model.strip():
            raise ValueError("model is required")
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s

    def complete(
        self,
        messages: Sequence[ChatMessage | Mapping[str, str]],
        *,
        temperature: float = 0.0,
    ) -> str:
        payload_messages = []
        for message in messages:
            if isinstance(message, ChatMessage):
                payload_messages.append(
                    {"role": message.role, "content": message.content}
                )
            else:
                payload_messages.append(
                    {"role": message["role"], "content": message["content"]}
                )
        response = httpx.post(
            f"{self._base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self._model,
                "messages": payload_messages,
                "temperature": temperature,
            },
            timeout=self._timeout_s,
        )
        response.raise_for_status()
        body: dict[str, Any] = response.json()
        return str(body["choices"][0]["message"]["content"])


def parse_judge_json(raw: str) -> dict[str, Any]:
    """Parse a Judge JSON object from model text."""
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(
            line for line in lines if not line.strip().startswith("```")
        ).strip()
    return json.loads(text)
