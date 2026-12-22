"""NVIDIA NIM HTTP client (P6.2, design §7.4).

Thin, rate-limited client for the NIM chat-completions endpoint. The
API key comes from the environment via Settings — never code. Any
transport failure raises; the polisher (``nim_polish.py``) owns the
fallback decision, so this module never returns fabricated text.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.ingestion.ratelimit import RateLimiter

# NIM chat-completions endpoint (OpenAI-compatible schema).
_BASE_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
# The design's free-tier model for narrative polish.
_MODEL = "meta/llama-3.1-8b-instruct"
# Empirically safe sustained rate for the free tier.
_CALLS_PER_SECOND = 0.5
# Bounded response size (the narrative is a few paragraphs).
_MAX_TOKENS = 512


class NimHttpClient:
    """Rate-limited NIM chat-completions client."""

    def __init__(self, *, api_key: str, base_url: str = _BASE_URL) -> None:
        """Create the client.

        Args:
            api_key: The NVIDIA NIM API key (from the environment).
            base_url: The endpoint (overridable for tests).
        """
        if not api_key:
            raise ValueError("NIM api_key must be a non-empty string")
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=30.0,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Accept": "application/json",
            },
        )
        self._limiter = RateLimiter(rate_per_second=_CALLS_PER_SECOND)

    async def complete(self, prompt: str) -> dict[str, Any]:
        """Request a polished narrative for ``prompt``.

        Args:
            prompt: The polish prompt (rule-based text + payload).

        Returns:
            The parsed JSON object from the model response.

        Raises:
            Exception: On any transport or schema failure — the polisher
                falls back to the rule-based text on every error path.
        """
        await self._limiter.acquire()
        response = await self._client.post(
            "",
            json={
                "model": _MODEL,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": _MAX_TOKENS,
                "temperature": 0.2,
            },
        )
        if response.status_code != 200:
            raise RuntimeError(f"NIM HTTP {response.status_code}")
        body: dict[str, Any] = response.json()
        content = body["choices"][0]["message"]["content"]
        parsed: dict[str, Any] = json.loads(content)
        return parsed
