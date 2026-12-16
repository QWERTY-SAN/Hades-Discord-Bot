import asyncio
from pathlib import Path
from types import SimpleNamespace

import discord
import pytest

import hades_bot.bot as bot_module
from hades_bot.core.discord_rate_limits import DiscordRateLimitGuard
from hades_bot.bot import (
    HadesBot,
    _discord_retry_after,
    _reset_failed_login_http_session,
    start_with_discord_rate_limit_backoff,
)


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


def _send_test_bot(**overrides):
    values = {
        "_discord_send_lock": asyncio.Lock(),
        "_discord_send_allowed": lambda action, resource_key=None: True,
        "_discord_rate_limits": SimpleNamespace(record_success=lambda resource_key=None: None),
        "_log_discord_http_failure": lambda action, exc, **kwargs: None,
    }

    async def allow_send_slot(action, *, resource_key=None):
        return values["_discord_send_allowed"](action, resource_key=resource_key)

    values["_wait_for_discord_send_slot"] = allow_send_slot
    values.update(overrides)
    return SimpleNamespace(**values)


def test_safe_reply_does_not_raise_or_retry_after_discord_429():
    calls = []
    errors = []

    class FailingMessage:
        async def reply(self, *args, **kwargs):
            calls.append((args, kwargs))
            raise _rate_limit_error()

    def log_failure(action, exc, **kwargs):
        errors.append((action, exc.status))

    bot = _send_test_bot(_log_discord_http_failure=log_failure)
    sent = asyncio.run(HadesBot.safe_reply(bot, FailingMessage(), "fallback"))

    assert sent is False
    assert len(calls) == 1
    assert errors == [("reply", 429)]


def test_safe_reply_skips_network_when_global_cooldown_is_active():
    calls = []

    class Message:
        async def reply(self, *args, **kwargs):
            calls.append((args, kwargs))

    bot = _send_test_bot(_discord_send_allowed=lambda action, resource_key=None: False)
    sent = asyncio.run(HadesBot.safe_reply(bot, Message(), "do not send"))

    assert sent is False
    assert calls == []


def test_safe_chunk_delivery_does_not_retry_after_discord_429():
    calls = []
    errors = []

    async def failing_send_chunks(message, text, **kwargs):
        calls.append((message, text, kwargs))
        raise _rate_limit_error()

    def log_failure(action, exc, **kwargs):
        errors.append((action, exc.status))

    bot = _send_test_bot(
        send_chunks=failing_send_chunks,
        _log_discord_http_failure=log_failure,
    )
    sent = asyncio.run(
        HadesBot.safe_send_chunks(bot, object(), "generated response")
    )

    assert sent is False
    assert len(calls) == 1
    assert errors == [("chunked reply", 429)]


def test_http_429_opens_shared_send_cooldown(monkeypatch):
    now = [100.0]
    bot = SimpleNamespace(
        _discord_rate_limits=DiscordRateLimitGuard(clock=lambda: now[0])
    )
    dashboard_logs = []
    runtime_errors = []
    monkeypatch.setattr(
        bot_module,
        "record_dashboard_log",
        lambda *args, **kwargs: dashboard_logs.append((args, kwargs)),
    )
    monkeypatch.setattr(
        bot_module,
        "set_runtime_error",
        lambda value: runtime_errors.append(value),
    )
    error = _rate_limit_error()

    HadesBot._log_discord_http_failure(bot, "chunked reply", error)

    assert bot._discord_rate_limits.remaining() > 0
    assert HadesBot._discord_send_allowed(bot, "another reply") is False
    assert dashboard_logs
    assert "paused" in runtime_errors[-1]



def test_retry_after_is_read_from_discord_header_or_json_body():
    header_response = SimpleNamespace(
        status=429,
        reason="Too Many Requests",
        headers={"Retry-After": "12.5"},
    )
    body_response = SimpleNamespace(status=429, reason="Too Many Requests", headers={})

    assert _discord_retry_after(
        discord.HTTPException(header_response, "rate limited")
    ) == 12.5
    assert _discord_retry_after(
        discord.HTTPException(body_response, '{"message":"blocked","retry_after":30}')
    ) == 30.0


def test_startup_429_without_retry_after_does_not_retry(monkeypatch):
    calls = []
    held = []

    class FailingClient:
        def __init__(self):
            self.http = FakeHttpClient()

        async def start(self, token):
            calls.append(token)
            response = SimpleNamespace(
                status=429,
                reason="Too Many Requests",
                headers={},
            )
            raise discord.HTTPException(
                response,
                "You are being blocked from accessing our API temporarily.",
            )

    class ImmediateEvent:
        async def wait(self):
            held.append(True)

    monkeypatch.setattr(bot_module.asyncio, "Event", ImmediateEvent)
    monkeypatch.setattr(bot_module, "record_runtime_metric", lambda *args: None)
    monkeypatch.setattr(bot_module, "update_discord_state", lambda **kwargs: None)
    monkeypatch.setattr(bot_module, "set_runtime_error", lambda *args: None)

    client = FailingClient()
    asyncio.run(start_with_discord_rate_limit_backoff(client, "test-token"))

    assert calls == ["test-token"]
    assert held == [True]
    assert client.http.close_calls == 1
    assert client.http.clear_calls == 1


def test_startup_429_retries_only_after_explicit_retry_after(monkeypatch):
    calls = []
    sleeps = []

    class OnceLimitedClient:
        def __init__(self):
            self.http = FakeHttpClient()

        async def start(self, token):
            calls.append(token)
            if len(calls) == 1:
                response = SimpleNamespace(
                    status=429,
                    reason="Too Many Requests",
                    headers={"Retry-After": "3"},
                )
                raise discord.HTTPException(response, "rate limited")

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr(bot_module.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(bot_module.random, "uniform", lambda low, high: 1.0)
    monkeypatch.setattr(bot_module, "record_runtime_metric", lambda *args: None)
    monkeypatch.setattr(bot_module, "update_discord_state", lambda **kwargs: None)
    monkeypatch.setattr(bot_module, "set_runtime_error", lambda *args: None)

    client = OnceLimitedClient()
    asyncio.run(start_with_discord_rate_limit_backoff(client, "test-token"))

    assert calls == ["test-token", "test-token"]
    assert sleeps == [5.0]
    assert client.http.close_calls == 1
    assert client.http.clear_calls == 1



class FakeHttpClient:
    def __init__(self):
        self.close_calls = 0
        self.clear_calls = 0
        self.connector = object()

    async def close(self):
        self.close_calls += 1

    def clear(self):
        self.clear_calls += 1


def test_failed_login_http_session_is_closed_and_reset():
    http = FakeHttpClient()
    client = SimpleNamespace(http=http)

    asyncio.run(_reset_failed_login_http_session(client))

    assert http.close_calls == 1
    assert http.clear_calls == 1
    assert http.connector is discord.utils.MISSING



def test_discord_send_slot_applies_configured_spacing(monkeypatch):
    now = [100.0]
    sleeps = []

    async def fake_sleep(delay):
        sleeps.append(delay)
        now[0] += delay

    monkeypatch.setattr(bot_module.asyncio, "sleep", fake_sleep)
    bot = SimpleNamespace(
        _discord_rate_limits=DiscordRateLimitGuard(
            global_send_interval_seconds=0.35,
            channel_send_interval_seconds=0.0,
            clock=lambda: now[0],
        ),
        _discord_send_allowed=lambda action, resource_key=None: True,
    )

    first = asyncio.run(HadesBot._wait_for_discord_send_slot(bot, "test"))
    second = asyncio.run(HadesBot._wait_for_discord_send_slot(bot, "test"))

    assert first is True
    assert second is True
    assert len(sleeps) == 1
    assert sleeps[0] == pytest.approx(0.35)


def test_reply_lookup_cache_is_bounded_and_sets_expiry(monkeypatch):
    bot = SimpleNamespace(_reply_lookup_cache={})
    monkeypatch.setattr(bot_module.time, "monotonic", lambda: 100.0)

    HadesBot._cache_reply_lookup(bot, 1, True, ttl_seconds=30)
    assert bot._reply_lookup_cache[1] == (130.0, True)

    for message_id in range(2, 1002):
        HadesBot._cache_reply_lookup(bot, message_id, False)

    assert len(bot._reply_lookup_cache) == 1000
    assert 1 not in bot._reply_lookup_cache


def test_repeat_notice_is_suppressed_during_interval(monkeypatch):
    now = [100.0]
    bot = SimpleNamespace(_cooldown_notice_at={})
    monkeypatch.setattr(bot_module.time, "monotonic", lambda: now[0])

    assert HadesBot._should_send_notice(bot, "cooldown:user", interval_seconds=15) is True
    now[0] += 5
    assert HadesBot._should_send_notice(bot, "cooldown:user", interval_seconds=15) is False
    now[0] += 11
    assert HadesBot._should_send_notice(bot, "cooldown:user", interval_seconds=15) is True
