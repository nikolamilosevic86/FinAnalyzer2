"""Optional NVIDIA NIM narrative polish (P6.2, design §7.4).

The rule-based narrative (P6.1) is the product; NIM polish is a strictly
optional layer behind ``NARRATIVE_LLM_ENABLED`` (default **off**):

- Flag off → zero network calls, the rule-based text is returned
  verbatim (the client is never even constructed).
- Flag on → the polish runs only when an API key is configured (from
  the environment, never code); **any** failure — 429, timeout, schema
  violation, ungrounded numbers, banned phrasing — falls back to the
  rule-based text. The polish is never load-bearing.
- Applied results carry ``polish_label`` = "AI-polished (NVIDIA NIM),
  not financial advice" so the UI can surface the provenance.

Batch discipline: the design limits polish to the nightly top-100; the
client is rate-limited and the caller decides scheduling.
"""

from __future__ import annotations

import re
from typing import Any, Protocol

from app.core.config import Settings
from app.nlp.narrative import validate_grounding

# The provenance label applied to polished narratives (design §7.4).
POLISH_LABEL = "AI-polished (NVIDIA NIM), not financial advice"

# Banned phrasing — same contract as the rule-based engine.
_BANNED_PATTERNS: tuple[str, ...] = (
    "will rise",
    "will fall",
    "will increase",
    "will decrease",
    "buy now",
    "sell now",
    "guaranteed",
    "you should buy",
    "you should sell",
    "strong buy recommendation",
    "is a buy",
    "is a sell",
)

# Required fields in a NIM response for the polish to be applicable.
_REQUIRED_FIELDS = ("short_term", "long_term")

_NUMBER_PATTERN = re.compile(r"\d+(?:\.\d+)?")


class NimClient(Protocol):
    """The NIM completion client interface (injectable for tests)."""

    async def complete(self, prompt: str) -> dict[str, Any]:
        """Return the polished narrative fields for the prompt."""
        ...


def _is_clean(text: str, payload: dict[str, Any]) -> bool:
    """Whether the text is grounded and free of banned phrasing."""
    lowered = text.lower()
    if any(pattern in lowered for pattern in _BANNED_PATTERNS):
        return False
    try:
        validate_grounding(text, payload)
    except ValueError:
        return False
    return True


class NimPolisher:
    """Lazy NIM client holder — no client (and no network) until used."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: NimClient | None = None

    def _resolve_client(self) -> NimClient | None:
        """The NIM client when the flag is on and a key is configured."""
        if not self._settings.narrative_llm_enabled:
            return None
        if self._settings.nim_api_key is None:
            return None
        if self._client is None:
            from app.nlp.nim_client import NimHttpClient

            self._client = NimHttpClient(api_key=self._settings.nim_api_key.get_secret_value())
        return self._client


async def polish_narrative(
    rule_based: dict[str, Any],
    payload: dict[str, Any],
    *,
    settings: Settings,
    client: NimClient | None = None,
) -> dict[str, Any]:
    """Apply optional NIM polish to a rule-based narrative.

    Args:
        rule_based: The P6.1 rule-based narrative (the fallback and the
            base for grounding checks).
        payload: The structured scoring payload (grounding reference).
        settings: Application settings (flag + API key).
        client: Injectable NIM client (tests); built lazily when omitted.

    Returns:
        The polished narrative with ``polish_label`` when the polish was
        applicable and passed every check; otherwise the rule-based
        narrative unchanged (no label — it is not AI-polished).
    """
    polisher = NimPolisher(settings)
    # The flag gates everything — even an injected client (tests assert
    # zero calls with the flag off).
    if not settings.narrative_llm_enabled:
        return rule_based
    if settings.nim_api_key is None:
        return rule_based
    resolved = client if client is not None else polisher._resolve_client()
    if resolved is None:
        return rule_based

    try:
        polished = await resolved.complete(_prompt(rule_based, payload))
    except Exception:  # noqa: BLE001 — any failure falls back (429, timeout, …)
        return rule_based

    if not isinstance(polished, dict) or not all(
        field in polished and isinstance(polished[field], str) for field in _REQUIRED_FIELDS
    ):
        return rule_based

    # Every text field must be grounded and free of banned phrasing.
    texts_to_check = [str(polished["short_term"]), str(polished["long_term"])]
    for field in ("strengths", "risks"):
        value = polished.get(field)
        if isinstance(value, list):
            texts_to_check.extend(str(item) for item in value)
        elif value is not None:
            texts_to_check.append(str(value))
    if not all(_is_clean(text, payload) for text in texts_to_check):
        return rule_based

    result = dict(rule_based)
    result["short_term"] = str(polished["short_term"])
    result["long_term"] = str(polished["long_term"])
    if isinstance(polished.get("strengths"), list):
        result["strengths"] = [str(item) for item in polished["strengths"]]
    if isinstance(polished.get("risks"), list):
        result["risks"] = [str(item) for item in polished["risks"]]
    result["polish_label"] = POLISH_LABEL
    return result


def _prompt(rule_based: dict[str, Any], payload: dict[str, Any]) -> str:
    """The polish prompt: the rule-based text plus the grounding payload."""
    import json

    return (
        "Rewrite the following investment-analysis summary in clearer plain "
        "language. Rules: keep every number exactly as given; do not add "
        "numbers; do not predict or advise; keep the same section structure.\n\n"
        f"Payload: {json.dumps(payload, default=str)}\n\n"
        f"Narrative: {json.dumps(rule_based, default=str)}"
    )
