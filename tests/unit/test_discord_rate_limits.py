from __future__ import annotations

import asyncio
from types import SimpleNamespace

import discord
import pytest

from hades_bot.core.discord_rate_limits import DiscordRateLimitGuard
from hades_bot.media.media import HadesMedia


def make_guard(now: list[float], **overrides) -> DiscordRateLimitGuard:
    options = {
        "clock": lambda: now[0],
        "random_value": lambda: 0.5,
    }
    options.update(overrides)
    return DiscordRateLimitGuard(**options)


def test_explicit_retry_after_is_respected_with_small_safety_padding():
    now = [100.0]
    guard = make_guard(now, retry_after_padding_seconds=1.0)

    cooldown, scope = guard.open_circuit(scope="global", retry_after=12.5)

    assert cooldown == pytest.approx(13.5)
    assert scope == "bot-wide"
    assert guard.remaining() == pytest.approx(13.5)


def test_shared_scope_only_blocks_the_affected_channel():
    now = [100.0]
    guard = make_guard(now, retry_after_padding_seconds=1.0)

    cooldown, scope = guard.open_circuit(
        scope="shared",
        retry_after=8.0,
        resource_key="channel:one",
    )

    assert cooldown == pytest.approx(9.0)
    assert scope == "channel-scoped"
    assert guard.remaining("channel:one") == pytest.approx(9.0)
    assert guard.remaining("channel:two") == 0.0
    assert guard.remaining() == 0.0


def test_unknown_scope_is_conservatively_treated_as_bot_wide():
    now = [100.0]
    guard = make_guard(now)

    _, scope = guard.open_circuit(
        scope="not provided",
        retry_after=4.0,
        resource_key="channel:one",
    )

    assert scope == "bot-wide"
    assert guard.remaining("channel:two") > 0


def test_opaque_global_429_uses_exponential_backoff_with_jitter():
    now = [100.0]
    guard = make_guard(
        now,
        global_backoff_base_seconds=60.0,
        global_backoff_max_seconds=900.0,
        jitter_fraction=0.15,
    )

    first, _ = guard.open_circuit(scope="global", retry_after=None)
    assert first == pytest.approx(64.5)

    now[0] += first
    second, _ = guard.open_circuit(scope="global", retry_after=None)
    assert second == pytest.approx(129.0)


def test_success_resets_opaque_backoff_escalation():
    now = [100.0]
    guard = make_guard(now, jitter_fraction=0.0)

    first, _ = guard.open_circuit(scope="global", retry_after=None)
    now[0] += first
    second, _ = guard.open_circuit(scope="global", retry_after=None)
    assert second == pytest.approx(120.0)

    now[0] += second
    guard.record_success("channel:one")
    next_cooldown, _ = guard.open_circuit(scope="global", retry_after=None)
    assert next_cooldown == pytest.approx(60.0)


def test_channel_pacing_is_stricter_than_global_pacing_without_blocking_other_channels():
    now = [100.0]
    guard = make_guard(
        now,
        global_send_interval_seconds=0.35,
        channel_send_interval_seconds=1.0,
    )

    guard.reserve_slot("channel:one")
    now[0] += 0.35

    assert guard.pacing_delay("channel:one") == pytest.approx(0.65)
    assert guard.pacing_delay("channel:two") == 0.0
    assert guard.pacing_delay() == 0.0


def test_shared_scope_without_a_resource_key_falls_back_to_bot_wide():
    now = [100.0]
    guard = make_guard(now)

    _, scope = guard.open_circuit(
        scope="shared",
        retry_after=3.0,
        resource_key=None,
    )

    assert scope == "bot-wide"
    assert guard.remaining("any-channel") > 0


def test_explicit_global_header_overrides_shared_scope():
    now = [100.0]
    guard = make_guard(now)

    _, scope = guard.open_circuit(
        scope="shared",
        retry_after=5.0,
        resource_key="channel:one",
        global_limit="true",
    )

    assert scope == "bot-wide"
    assert guard.remaining("channel:two") > 0


@pytest.mark.parametrize(
    ("method_name", "collection_name"),
    [("send_gif", "gifs"), ("send_image", "images")],
)
def test_media_delivery_propagates_discord_429(method_name, collection_name):
    media = HadesMedia()
    setattr(media, collection_name, ("https://cdn.example/test-media.png",))
    media._key = lambda message: "test-key"
    media._cooldown_ready = lambda *args, **kwargs: True
    media.rng = SimpleNamespace(choice=lambda options: options[0])

    class LimitedChannel:
        async def send(self, **kwargs):
            response = SimpleNamespace(
                status=429,
                reason="Too Many Requests",
                headers={"Retry-After": "4"},
            )
            raise discord.HTTPException(response, "rate limited")

    message = SimpleNamespace(
        guild=None,
        channel=SimpleNamespace(id=10),
        author=SimpleNamespace(id=20),
    )
    with pytest.raises(discord.HTTPException) as raised:
        asyncio.run(getattr(media, method_name)(LimitedChannel(), message))
    assert raised.value.status == 429
