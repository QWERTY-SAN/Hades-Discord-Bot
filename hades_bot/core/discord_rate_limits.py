from __future__ import annotations

import random
import time
from collections.abc import Callable


class DiscordRateLimitGuard:
    """Process-local pacing and adaptive circuit-breaker state for Discord requests."""

    def __init__(
        self,
        *,
        global_send_interval_seconds: float = 0.35,
        channel_send_interval_seconds: float = 1.05,
        global_backoff_base_seconds: float = 60.0,
        global_backoff_max_seconds: float = 900.0,
        channel_backoff_base_seconds: float = 5.0,
        channel_backoff_max_seconds: float = 120.0,
        retry_after_padding_seconds: float = 1.0,
        jitter_fraction: float = 0.15,
        max_tracked_resources: int = 1000,
        clock: Callable[[], float] | None = None,
        random_value: Callable[[], float] | None = None,
    ) -> None:
        self.global_send_interval_seconds = max(0.0, global_send_interval_seconds)
        self.channel_send_interval_seconds = max(0.0, channel_send_interval_seconds)
        self.global_backoff_base_seconds = max(1.0, global_backoff_base_seconds)
        self.global_backoff_max_seconds = max(
            self.global_backoff_base_seconds, global_backoff_max_seconds
        )
        self.channel_backoff_base_seconds = max(1.0, channel_backoff_base_seconds)
        self.channel_backoff_max_seconds = max(
            self.channel_backoff_base_seconds, channel_backoff_max_seconds
        )
        self.retry_after_padding_seconds = max(0.0, retry_after_padding_seconds)
        self.jitter_fraction = max(0.0, min(0.5, jitter_fraction))
        self.max_tracked_resources = max(50, max_tracked_resources)
        self._clock = clock or time.monotonic
        self._random_value = random_value or random.random

        self._global_blocked_until = 0.0
        self._global_429_streak = 0
        self._resource_blocked_until: dict[str, float] = {}
        self._resource_429_streak: dict[str, int] = {}
        self._next_global_send_at = 0.0
        self._next_resource_send_at: dict[str, float] = {}

    @staticmethod
    def _key(resource_key: str | int | None) -> str | None:
        if resource_key is None:
            return None
        value = str(resource_key).strip()
        return value or None

    def remaining(self, resource_key: str | int | None = None) -> float:
        key = self._key(resource_key)
        blocked_until = self._global_blocked_until
        if key is not None:
            blocked_until = max(
                blocked_until,
                self._resource_blocked_until.get(key, 0.0),
            )
        return max(0.0, blocked_until - self._clock())

    def pacing_delay(self, resource_key: str | int | None = None) -> float:
        key = self._key(resource_key)
        next_send_at = self._next_global_send_at
        if key is not None:
            next_send_at = max(
                next_send_at,
                self._next_resource_send_at.get(key, 0.0),
            )
        return max(0.0, next_send_at - self._clock())

    def reserve_slot(self, resource_key: str | int | None = None) -> None:
        key = self._key(resource_key)
        now = self._clock()
        self._next_global_send_at = now + self.global_send_interval_seconds
        if key is not None:
            self._next_resource_send_at[key] = now + self.channel_send_interval_seconds
        self._prune_resources(now)

    def record_success(self, resource_key: str | int | None = None) -> None:
        """A successful request resets the relevant opaque-429 escalation streak."""
        self._global_429_streak = 0
        key = self._key(resource_key)
        if key is not None:
            self._resource_429_streak.pop(key, None)
            self._resource_blocked_until.pop(key, None)

    def open_circuit(
        self,
        *,
        scope: str | None,
        retry_after: float | None,
        resource_key: str | int | None = None,
        global_limit: str | bool | None = None,
    ) -> tuple[float, str]:
        """Isolate explicit shared-scope limits; conservatively treat others as global."""
        key = self._key(resource_key)
        explicit_global = str(global_limit or "").strip().casefold() in {"true", "1", "yes"}
        is_channel_scope = (
            (scope or "").strip().casefold() == "shared"
            and key is not None
            and not explicit_global
        )
        now = self._clock()

        if is_channel_scope:
            streak = self._resource_429_streak.get(key, 0) + 1
            self._resource_429_streak[key] = streak
            base = self.channel_backoff_base_seconds
            cap = self.channel_backoff_max_seconds
            previous_until = self._resource_blocked_until.get(key, 0.0)
        else:
            self._global_429_streak += 1
            streak = self._global_429_streak
            base = self.global_backoff_base_seconds
            cap = self.global_backoff_max_seconds
            previous_until = self._global_blocked_until

        if retry_after is not None and retry_after > 0:
            cooldown = float(retry_after) + self.retry_after_padding_seconds
        else:
            backoff = min(cap, base * (2 ** min(streak - 1, 12)))
            jitter = max(0.0, min(1.0, float(self._random_value())))
            cooldown = min(cap, backoff * (1.0 + jitter * self.jitter_fraction))

        blocked_until = max(previous_until, now + cooldown)
        if is_channel_scope:
            self._resource_blocked_until[key] = blocked_until
            circuit_scope = "channel-scoped"
        else:
            self._global_blocked_until = blocked_until
            circuit_scope = "bot-wide"

        self._prune_resources(now)
        return max(0.0, blocked_until - now), circuit_scope

    def _prune_resources(self, now: float) -> None:
        if len(self._resource_blocked_until) > self.max_tracked_resources:
            expired = [
                key for key, deadline in self._resource_blocked_until.items()
                if deadline <= now
            ]
            for key in expired:
                self._resource_blocked_until.pop(key, None)
                self._resource_429_streak.pop(key, None)

        if len(self._resource_blocked_until) > self.max_tracked_resources:
            excess = len(self._resource_blocked_until) - self.max_tracked_resources
            oldest = sorted(
                self._resource_blocked_until,
                key=self._resource_blocked_until.get,
            )[:excess]
            for key in oldest:
                self._resource_blocked_until.pop(key, None)
                self._resource_429_streak.pop(key, None)

        if len(self._next_resource_send_at) > self.max_tracked_resources:
            expired = [
                key for key, deadline in self._next_resource_send_at.items()
                if deadline <= now
            ]
            for key in expired:
                self._next_resource_send_at.pop(key, None)

        if len(self._next_resource_send_at) > self.max_tracked_resources:
            excess = len(self._next_resource_send_at) - self.max_tracked_resources
            oldest = sorted(
                self._next_resource_send_at,
                key=self._next_resource_send_at.get,
            )[:excess]
            for key in oldest:
                self._next_resource_send_at.pop(key, None)
