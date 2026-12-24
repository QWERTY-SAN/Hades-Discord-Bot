from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


# Keep model selection limited to the Lite models listed with Free Tier pricing.
# This allowlist controls model IDs; Google project billing tier is configured separately.
FREE_TIER_ELIGIBLE_GEMINI_MODELS = frozenset({
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
})


@dataclass(frozen=True, slots=True)
class Settings:
    discord_token: str
    gemini_api_key: str
    groq_api_key: str
    groq_model: str = "llama-3.3-70b-versatile"
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_fallback_models: tuple[str, ...] = ("gemini-3.1-flash-lite",)
    gemini_thinking_level: str = "minimal"
    gemini_model_timeout_seconds: float = 20.0
    bot_prefix: str = "h!"
    strict_aether_topic: bool = True
    emojis_enabled: bool = True
    live_source_refresh: bool = True
    live_source_max_urls: int = 3
    max_history: int = 16
    max_output_tokens: int = 768
    max_input_chars: int = 6000
    knowledge_context_max_chars: int = 9000
    user_cooldown: float = 2.0
    discord_send_interval_seconds: float = 0.35
    discord_channel_send_interval_seconds: float = 1.05
    max_concurrent_requests: int = 3
    max_queue_wait: float = 20.0
    request_timeout: float = 45.0
    max_retries: int = 3
    memory_ttl_seconds: int = 21600
    max_conversations: int = 500
    memory_prune_interval: float = 900.0
    cooldown_prune_interval: float = 3600.0
    media_auto_cooldown_seconds: float = 300.0
    media_gif_cooldown_seconds: float = 300.0
    media_image_cooldown_seconds: float = 300.0
    media_recent_count: int = 6
    media_state_ttl_seconds: float = 7200.0
    web_host: str = "127.0.0.1"
    web_port: int = 10000


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().casefold() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _default_web_host() -> str:
    return "0.0.0.0" if os.getenv("RENDER") else "127.0.0.1"


DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()

_configured_fallback_models = tuple(
    dict.fromkeys(
        item.strip()
        for item in os.getenv(
            "GEMINI_FALLBACK_MODELS",
            "gemini-3.1-flash-lite",
        ).split(",")
        if item.strip() and item.strip() in FREE_TIER_ELIGIBLE_GEMINI_MODELS
    )
)

_configured_history = max(4, _int("MAX_HISTORY", 16))
if _configured_history % 2:
    _configured_history += 1

SETTINGS = Settings(
    discord_token=DISCORD_TOKEN,
    gemini_api_key=GEMINI_API_KEY,
    groq_api_key=GROQ_API_KEY,
    groq_model=os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip() or "llama-3.3-70b-versatile",
    gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite",
    gemini_fallback_models=_configured_fallback_models,
    gemini_thinking_level=os.getenv("GEMINI_THINKING_LEVEL", "minimal").strip().casefold() or "minimal",
    gemini_model_timeout_seconds=min(60.0, max(5.0, _float("GEMINI_MODEL_TIMEOUT_SECONDS", 20.0))),
    bot_prefix=os.getenv("BOT_PREFIX", "h!").strip() or "h!",
    strict_aether_topic=_bool("STRICT_AETHER_TOPIC", True),
    emojis_enabled=_bool("EMOJIS_ENABLED", True),
    live_source_refresh=_bool("LIVE_SOURCE_REFRESH", True),
    live_source_max_urls=min(5, max(1, _int("LIVE_SOURCE_MAX_URLS", 3))),
    max_history=_configured_history,
    max_output_tokens=max(128, _int("MAX_OUTPUT_TOKENS", 768)),
    max_input_chars=max(1000, _int("MAX_INPUT_CHARS", 6000)),
    knowledge_context_max_chars=max(2000, _int("KNOWLEDGE_CONTEXT_MAX_CHARS", 9000)),
    user_cooldown=max(0.0, _float("USER_COOLDOWN", 2.0)),
    discord_send_interval_seconds=min(2.0, max(0.1, _float("DISCORD_SEND_INTERVAL_SECONDS", 0.35))),
    discord_channel_send_interval_seconds=min(3.0, max(0.2, _float("DISCORD_CHANNEL_SEND_INTERVAL_SECONDS", 1.05))),
    max_concurrent_requests=max(1, _int("MAX_CONCURRENT_REQUESTS", 3)),
    max_queue_wait=max(1.0, _float("MAX_QUEUE_WAIT", 20.0)),
    request_timeout=max(5.0, _float("REQUEST_TIMEOUT", 45.0)),
    max_retries=max(0, _int("MAX_RETRIES", 3)),
    memory_ttl_seconds=max(60, _int("MEMORY_TTL_SECONDS", 21600)),
    max_conversations=max(10, _int("MAX_CONVERSATIONS", 500)),
    memory_prune_interval=max(60.0, _float("MEMORY_PRUNE_INTERVAL", 900.0)),
    cooldown_prune_interval=max(60.0, _float("COOLDOWN_PRUNE_INTERVAL", 3600.0)),
    media_auto_cooldown_seconds=max(0.0, _float("AUTO_MEDIA_COOLDOWN_SECONDS", 300.0)),
    media_gif_cooldown_seconds=max(0.0, _float("GIF_COOLDOWN_SECONDS", 300.0)),
    media_image_cooldown_seconds=max(0.0, _float("IMAGE_COOLDOWN_SECONDS", 300.0)),
    media_recent_count=max(1, _int("MEDIA_RECENT_COUNT", 6)),
    media_state_ttl_seconds=max(300.0, _float("MEDIA_STATE_TTL_SECONDS", 7200.0)),
    web_host=os.getenv("WEB_HOST", _default_web_host()).strip() or _default_web_host(),
    web_port=max(1, _int("PORT", _int("WEB_PORT", 10000))),
)


def _is_unconfigured_secret(value: str) -> bool:
    normalized = value.strip().casefold()
    return (
        not normalized
        or normalized.startswith(("your_", "replace_me", "placeholder_"))
        or normalized in {"changeme", "change_me", "paste_key_here"}
    )


def validate_settings() -> None:
    required_secrets = (
        ("DISCORD_TOKEN", SETTINGS.discord_token),
        ("GEMINI_API_KEY", SETTINGS.gemini_api_key),
        ("GROQ_API_KEY", SETTINGS.groq_api_key),
    )
    missing_messages = {
        "DISCORD_TOKEN": "Missing DISCORD_TOKEN environment variable.",
        "GEMINI_API_KEY": "Missing GEMINI_API_KEY environment variable.",
        "GROQ_API_KEY": (
            "Missing GROQ_API_KEY environment variable; Groq is required as the final AI fallback."
        ),
    }
    for name, value in required_secrets:
        if _is_unconfigured_secret(value):
            raise RuntimeError(
                f"{missing_messages[name]} The value is empty or still a placeholder; "
                "set a real value in your local .env file or deployment environment."
            )
    if SETTINGS.gemini_model not in FREE_TIER_ELIGIBLE_GEMINI_MODELS:
        allowed = ", ".join(sorted(FREE_TIER_ELIGIBLE_GEMINI_MODELS))
        raise RuntimeError(f"GEMINI_MODEL must be one of the approved Free Tier Lite models: {allowed}.")
    if SETTINGS.gemini_thinking_level not in {"minimal", "low", "medium", "high"}:
        raise RuntimeError(
            "GEMINI_THINKING_LEVEL must be one of: minimal, low, medium, high."
        )
