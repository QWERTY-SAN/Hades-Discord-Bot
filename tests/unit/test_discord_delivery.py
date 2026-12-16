import asyncio
from pathlib import Path
from types import SimpleNamespace

import discord

from hades_bot.bot import HadesBot


ROOT = Path(__file__).resolve().parents[2]


def _rate_limit_error() -> discord.HTTPException:
    response = SimpleNamespace(
        status=429,
        reason="Too Many Requests",
        headers={
            "X-RateLimit-Global": "true",
            "Retry-After": "2",
        },
    )
    return discord.HTTPException(response, "temporarily blocked")


def test_ai_handler_does_not_request_a_typing_indicator():
    source = (ROOT / "hades_bot" / "bot.py").read_text(encoding="utf-8")

    assert "message.channel.typing()" not in source
    assert "reply = await self.hades_chat.ask(key, content)" in source


def test_safe_reply_does_not_raise_or_retry_after_discord_429():
    calls = []
    errors = []

    class FailingMessage:
        async def reply(self, *args, **kwargs):
            calls.append((args, kwargs))
            raise _rate_limit_error()

    def log_failure(action, exc):
        errors.append((action, exc.status))

    bot = SimpleNamespace(_log_discord_http_failure=log_failure)
    sent = asyncio.run(HadesBot.safe_reply(bot, FailingMessage(), "fallback"))

    assert sent is False
    assert len(calls) == 1
    assert errors == [("reply", 429)]


def test_safe_chunk_delivery_does_not_retry_after_discord_429():
    calls = []
    errors = []

    async def failing_send_chunks(message, text, **kwargs):
        calls.append((message, text, kwargs))
        raise _rate_limit_error()

    def log_failure(action, exc):
        errors.append((action, exc.status))

    bot = SimpleNamespace(
        send_chunks=failing_send_chunks,
        _log_discord_http_failure=log_failure,
    )
    sent = asyncio.run(
        HadesBot.safe_send_chunks(bot, object(), "generated response")
    )

    assert sent is False
    assert len(calls) == 1
    assert errors == [("chunked reply", 429)]
