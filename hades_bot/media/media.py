from __future__ import annotations

import random
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

import discord

from ..config import SETTINGS
from ..web import record_runtime_metric
from .gifs import HADES_GIF_URLS
from .images import HADES_IMAGE_URLS

AUTO_MEDIA_COOLDOWN_SECONDS = SETTINGS.media_auto_cooldown_seconds
GIF_COOLDOWN_SECONDS = SETTINGS.media_gif_cooldown_seconds
IMAGE_COOLDOWN_SECONDS = SETTINGS.media_image_cooldown_seconds
RECENT_COUNT = SETTINGS.media_recent_count
STATE_TTL_SECONDS = SETTINGS.media_state_ttl_seconds


class HadesMedia:
    def __init__(self) -> None:
        self.rng = random.SystemRandom()
        self.gifs = tuple(self._valid_urls(HADES_GIF_URLS))
        self.images = tuple(self._valid_urls(HADES_IMAGE_URLS))
        self._last_auto: dict[str, float] = {}
        self._last_gif: dict[str, float] = {}
        self._last_image: dict[str, float] = {}
        self._recent_gif: dict[str, deque[str]] = defaultdict(lambda: deque(maxlen=RECENT_COUNT))
        self._recent_image: dict[str, deque[str]] = defaultdict(lambda: deque(maxlen=RECENT_COUNT))

    @staticmethod
    def _valid_urls(urls: list[str]) -> list[str]:
        """Keep only unique, well-formed web URLs suitable for Discord embeds."""
        output: list[str] = []
        seen: set[str] = set()
        for raw_url in urls:
            url = str(raw_url).strip()
            if not url or any(char.isspace() for char in url) or url in seen:
                continue
            try:
                parsed = urlparse(url)
                valid = (
                    parsed.scheme in {"http", "https"}
                    and bool(parsed.hostname)
                    and parsed.username is None
                    and parsed.password is None
                )
            except ValueError:
                valid = False
            if valid:
                output.append(url)
                seen.add(url)
        return output

    @property
    def configured_count(self) -> int:
        return len(self.gifs)

    @property
    def image_configured_count(self) -> int:
        return len(self.images)

    def _key(self, message: discord.Message) -> str:
        guild = message.guild.id if message.guild else "dm"
        user = message.author.id if getattr(message, "author", None) else "unknown-user"
        return f"{guild}:{message.channel.id}:user:{user}"

    def _cooldown_ready(self, store: dict[str, float], key: str, cooldown: float, *, force: bool) -> bool:
        if force or key not in store:
            return True
        stamp = store[key]
        return (time.monotonic() - stamp) >= cooldown

    def cooldown_remaining(self, message: discord.Message, media_kind: str) -> float:
        """Return the remaining cooldown for auto, GIF, or image media."""
        stores = {
            "auto": (self._last_auto, AUTO_MEDIA_COOLDOWN_SECONDS),
            "gif": (self._last_gif, GIF_COOLDOWN_SECONDS),
            "image": (self._last_image, IMAGE_COOLDOWN_SECONDS),
        }
        if media_kind not in stores:
            raise ValueError("media_kind must be 'auto', 'gif', or 'image'")
        store, cooldown = stores[media_kind]
        key = self._key(message)
        if key not in store:
            return 0.0
        elapsed = time.monotonic() - store[key]
        return max(0.0, cooldown - elapsed)

    @staticmethod
    def _fresh_options(urls: tuple[str, ...], recent: deque[str]) -> list[str]:
        if not urls:
            return []
        recent_set = set(recent)
        return [url for url in urls if url not in recent_set] or list(urls)

    def should_auto_send_media(self, message: discord.Message, trigger: str) -> bool:
        # Commands and mentions are deliberate prompts. Plain replies to Hades
        # remain media-free to avoid making every short follow-up visually noisy.
        if trigger not in {"mention", "command"} or not (self.gifs or self.images):
            return False
        return self._cooldown_ready(
            self._last_auto,
            self._key(message),
            AUTO_MEDIA_COOLDOWN_SECONDS,
            force=False,
        )

    def choose_auto_media_embed(self, message: discord.Message) -> discord.Embed | None:
        key = self._key(message)
        gif_options = self._fresh_options(self.gifs, self._recent_gif[key])
        image_options = self._fresh_options(self.images, self._recent_image[key])
        if not gif_options and not image_options:
            return None

        if gif_options and image_options:
            kind = self.rng.choice(("gif", "image"))
            options = gif_options if kind == "gif" else image_options
            url = self.rng.choice(options)
        elif gif_options:
            kind, url = "gif", self.rng.choice(gif_options)
        else:
            kind, url = "image", self.rng.choice(image_options)
        embed = discord.Embed()
        embed.set_image(url=url)
        return embed

    def record_auto_media_sent(self, message: discord.Message, embed: discord.Embed | None) -> None:
        """Commit cooldown/history only after Discord accepted the response."""
        if embed is None:
            return
        image = getattr(embed, "image", None)
        url = str(getattr(image, "url", "") or "")
        if not url:
            return
        key = self._key(message)
        if url in self.gifs:
            self._recent_gif[key].append(url)
        elif url in self.images:
            self._recent_image[key].append(url)
        else:
            return
        self._last_auto[key] = time.monotonic()
        record_runtime_metric("media_sent")

    async def send_gif(self, channel, message: discord.Message, *, force: bool = False) -> bool:
        if not self.gifs:
            return False
        key = self._key(message)
        if not self._cooldown_ready(self._last_gif, key, GIF_COOLDOWN_SECONDS, force=force):
            return False
        recent = self._recent_gif[key]
        options = self._fresh_options(self.gifs, recent)
        url = self.rng.choice(options)
        try:
            await channel.send(embed=discord.Embed().set_image(url=url))
        except discord.HTTPException as exc:
            if exc.status == 429:
                raise
            return False
        recent.append(url)
        self._last_gif[key] = time.monotonic()
        record_runtime_metric("media_sent")
        return True

    async def send_image(self, channel, message: discord.Message, *, force: bool = False) -> bool:
        if not self.images:
            return False
        key = self._key(message)
        if not self._cooldown_ready(self._last_image, key, IMAGE_COOLDOWN_SECONDS, force=force):
            return False
        recent = self._recent_image[key]
        options = self._fresh_options(self.images, recent)
        url = self.rng.choice(options)
        try:
            await channel.send(embed=discord.Embed().set_image(url=url))
        except discord.HTTPException as exc:
            if exc.status == 429:
                raise
            return False
        recent.append(url)
        self._last_image[key] = time.monotonic()
        record_runtime_metric("media_sent")
        return True

    async def prune(self) -> int:
        now = time.monotonic()
        removed = 0
        for store in (self._last_auto, self._last_gif, self._last_image):
            for key, stamp in list(store.items()):
                if now - stamp >= STATE_TTL_SECONDS:
                    store.pop(key, None)
                    removed += 1

        live_keys = set(self._last_auto) | set(self._last_gif) | set(self._last_image)
        for store in (self._recent_gif, self._recent_image):
            for key in list(store):
                if key not in live_keys:
                    store.pop(key, None)
                    removed += 1
        return removed

    async def close(self) -> None:
        return None
