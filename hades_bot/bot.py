from __future__ import annotations

import asyncio
import json
import logging
import random
import time

import discord
from discord.ext import commands, tasks

from . import __version__
from .ai.chat import HadesChat
from .ai.gemini_client import AIServiceError, GeminiService, UnsafeModelOutputError
from .config import SETTINGS
from .core.memory import ConversationMemory
from .core.discord_rate_limits import DiscordRateLimitGuard
from .core.scope import is_hades_scope_allowed, scope_block_reason
from .core.utils import CooldownManager, sanitize_model_output, split_message, strip_bot_mentions
from .media.media import HadesMedia
from .web import record_dashboard_log, record_runtime_metric, set_runtime_error, update_discord_state

logger = logging.getLogger("hades-bot")
ALLOWED_MENTIONS = discord.AllowedMentions.none()

SCOPE_FALLBACKS = (
    "Mm. That is not quite a subject I care to entertain, Administrator. Bring me something from Aether Gazer—or simply talk to me.",
    "That topic is not one I intend to pursue, little lamb. Try an Aether Gazer question, or ask me something more personal.",
    "No. That thread leads nowhere interesting for me. Change the subject, and I may surprise you. 🌙",
)
EMPTY_CALL_RESPONSES = (
    "You summoned me, little lamb. Speak. 🌙",
    "Yes, Administrator? 😏",
    "You have my attention. ✨",
    "Go on. 🎭",
    "What is it? 🕯️",
    "I'm listening. 🌙",
)


def _discord_resource_key(message: discord.Message) -> str | None:
    channel_id = getattr(getattr(message, "channel", None), "id", None)
    return str(channel_id) if channel_id is not None else None


class HadesBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(
            command_prefix=SETTINGS.bot_prefix,
            intents=intents,
            help_command=None,
            allowed_mentions=ALLOWED_MENTIONS,
        )
        self.hades_chat = HadesChat(
            GeminiService(),
            ConversationMemory(
                SETTINGS.max_history,
                SETTINGS.memory_ttl_seconds,
                SETTINGS.max_conversations,
            ),
            max_concurrent_requests=SETTINGS.max_concurrent_requests,
        )
        self.cooldowns = CooldownManager(SETTINGS.user_cooldown)
        self.media = HadesMedia()
        self._rng = random.SystemRandom()
        self._discord_send_lock = asyncio.Lock()
        self._discord_rate_limits = DiscordRateLimitGuard(
            global_send_interval_seconds=SETTINGS.discord_send_interval_seconds,
            channel_send_interval_seconds=SETTINGS.discord_channel_send_interval_seconds,
        )
        self._reply_lookup_cache: dict[int, tuple[float, bool]] = {}
        self._cooldown_notice_at: dict[str, float] = {}

    async def setup_hook(self) -> None:
        self.maintenance_loop.start()
        self.cooldown_maintenance_loop.start()

    async def close(self) -> None:
        if self.maintenance_loop.is_running():
            self.maintenance_loop.cancel()
        if self.cooldown_maintenance_loop.is_running():
            self.cooldown_maintenance_loop.cancel()
        await self.media.close()
        await self.hades_chat.close()
        await super().close()

    def conversation_key(self, message: discord.Message) -> str:
        if isinstance(message.channel, (discord.DMChannel, discord.GroupChannel)):
            return f"dm:{message.channel.id}:user:{message.author.id}"
        guild_id = message.guild.id if message.guild else "no-guild"
        return f"guild:{guild_id}:channel:{message.channel.id}:user:{message.author.id}"

    async def send_chunks(
        self,
        message: discord.Message,
        text: str,
        *,
        attach_auto_media: bool = False,
        trigger: str = "mention",
    ) -> bool:
        chunks = split_message(text)
        media_embed = None
        if attach_auto_media and self.media.should_auto_send_media(message, trigger):
            media_embed = self.media.choose_auto_media_embed(message)
        resource_key = _discord_resource_key(message)
        for index, chunk in enumerate(chunks):
            if not await self._wait_for_discord_send_slot(
                "chunked reply", resource_key=resource_key
            ):
                return False
            if index == 0:
                await message.reply(
                    chunk,
                    mention_author=False,
                    allowed_mentions=ALLOWED_MENTIONS,
                    embed=media_embed,
                )
                self.media.record_auto_media_sent(message, media_embed)
            else:
                await message.channel.send(chunk, allowed_mentions=ALLOWED_MENTIONS)
            self._discord_rate_limits.record_success(resource_key)
        return True

    async def _wait_for_discord_send_slot(
        self,
        action: str,
        *,
        resource_key: str | int | None = None,
    ) -> bool:
        """Pace Discord requests globally and per channel while respecting open circuits."""
        if not self._discord_send_allowed(action, resource_key=resource_key):
            return False

        delay = self._discord_rate_limits.pacing_delay(resource_key)
        if delay > 0:
            await asyncio.sleep(delay)

        # Another request may have opened a circuit while this coroutine slept.
        if not self._discord_send_allowed(action, resource_key=resource_key):
            return False
        self._discord_rate_limits.reserve_slot(resource_key)
        return True

    def _discord_send_allowed(
        self,
        action: str,
        *,
        resource_key: str | int | None = None,
    ) -> bool:
        remaining = self._discord_rate_limits.remaining(resource_key)
        if remaining > 0:
            logger.debug(
                "Skipping Discord %s while its rate-limit circuit is active (%.1fs remaining).",
                action,
                remaining,
            )
            return False
        return True

    def _log_discord_http_failure(
        self,
        action: str,
        exc: discord.HTTPException,
        *,
        resource_key: str | int | None = None,
    ) -> None:
        response = getattr(exc, "response", None)
        headers = getattr(response, "headers", {}) or {}
        global_limit = headers.get("X-RateLimit-Global", "not provided")
        scope = headers.get("X-RateLimit-Scope", "not provided")
        via = headers.get("Via", "missing")
        cf_ray = headers.get("CF-RAY", "not provided")
        retry_after = _discord_retry_after(exc) if exc.status == 429 else None

        if exc.status == 429:
            cooldown, circuit_scope = self._discord_rate_limits.open_circuit(
                scope=scope,
                retry_after=retry_after,
                resource_key=resource_key,
                global_limit=global_limit,
            )
            logger.error(
                "Discord API %s rate-limit circuit opened for %.1fs after HTTP 429 "
                "(action=%s, scope=%s, global=%s, retry_after=%s, via=%s, cf-ray=%s). "
                "Requests in this scope will be suppressed during the cooldown.",
                circuit_scope,
                cooldown,
                action,
                scope,
                global_limit,
                retry_after if retry_after is not None else "not provided",
                via,
                cf_ray,
            )
            record_dashboard_log(
                "ERROR",
                f"Discord API returned HTTP 429 during {action}; {circuit_scope} requests paused for {cooldown:.0f}s",
                source="discord",
            )
            set_runtime_error(
                f"Discord API rate limited (HTTP 429); {circuit_scope} requests paused for {cooldown:.0f}s"
            )
            return

        logger.warning(
            "Discord API request failed during %s: HTTP %s "
            "(scope=%s, global=%s, via=%s, cf-ray=%s).",
            action,
            exc.status,
            scope,
            global_limit,
            via,
            cf_ray,
        )
        set_runtime_error(
            f"Discord API request failed during {action} (HTTP {exc.status})"
        )

    async def safe_reply(
        self,
        message: discord.Message,
        content: str | None = None,
        *,
        embed: discord.Embed | None = None,
    ) -> bool:
        """Send one reply through the shared Discord API cooldown gate."""
        resource_key = _discord_resource_key(message)
        async with self._discord_send_lock:
            if not await self._wait_for_discord_send_slot(
                "reply", resource_key=resource_key
            ):
                return False
            try:
                await message.reply(
                    content,
                    mention_author=False,
                    allowed_mentions=ALLOWED_MENTIONS,
                    embed=embed,
                )
                self._discord_rate_limits.record_success(resource_key)
            except discord.HTTPException as exc:
                self._log_discord_http_failure(
                    "reply", exc, resource_key=resource_key
                )
                return False
        return True

    async def safe_send_chunks(
        self,
        message: discord.Message,
        text: str,
        *,
        attach_auto_media: bool = False,
        trigger: str = "mention",
    ) -> bool:
        """Serialize chunk delivery and suppress sends during a Discord 429 cooldown."""
        resource_key = _discord_resource_key(message)
        async with self._discord_send_lock:
            if not self._discord_send_allowed(
                "chunked reply", resource_key=resource_key
            ):
                return False
            try:
                return await self.send_chunks(
                    message,
                    text,
                    attach_auto_media=attach_auto_media,
                    trigger=trigger,
                )
            except discord.HTTPException as exc:
                self._log_discord_http_failure(
                    "chunked reply", exc, resource_key=resource_key
                )
                return False

    async def safe_media_delivery(
        self,
        message: discord.Message,
        media_type: str,
    ) -> bool:
        """Route image/GIF sends through the same global Discord send gate."""
        resource_key = _discord_resource_key(message)
        async with self._discord_send_lock:
            if not await self._wait_for_discord_send_slot(
                f"{media_type} delivery", resource_key=resource_key
            ):
                return False
            try:
                if media_type == "image":
                    sent = await self.media.send_image(message.channel, message)
                elif media_type == "gif":
                    sent = await self.media.send_gif(message.channel, message)
                else:
                    raise ValueError(f"Unsupported media type: {media_type}")
                if sent:
                    self._discord_rate_limits.record_success(resource_key)
                return sent
            except discord.HTTPException as exc:
                self._log_discord_http_failure(
                    f"{media_type} delivery", exc, resource_key=resource_key
                )
                return False

    def _cache_reply_lookup(
        self,
        message_id: int,
        is_hades: bool,
        *,
        ttl_seconds: float = 300.0,
    ) -> None:
        """Cache reply ownership briefly to avoid repeated fetch_message calls."""
        if message_id not in self._reply_lookup_cache and len(self._reply_lookup_cache) >= 1000:
            oldest_id = next(iter(self._reply_lookup_cache))
            self._reply_lookup_cache.pop(oldest_id, None)
        self._reply_lookup_cache[message_id] = (time.monotonic() + ttl_seconds, is_hades)

    def _should_send_notice(self, key: str, *, interval_seconds: float = 15.0) -> bool:
        """Limit repetitive cooldown/overload notices without blocking AI requests."""
        now = time.monotonic()
        previous = self._cooldown_notice_at.get(key)
        if previous is not None and now - previous < interval_seconds:
            return False
        self._cooldown_notice_at[key] = now
        if len(self._cooldown_notice_at) > 1000:
            cutoff = now - 3600.0
            self._cooldown_notice_at = {
                notice_key: touched_at
                for notice_key, touched_at in self._cooldown_notice_at.items()
                if touched_at >= cutoff
            }
        return True

    async def is_reply_to_hades(self, message: discord.Message) -> bool:
        ref = message.reference
        if ref is None or ref.message_id is None or self.user is None:
            return False
        if isinstance(ref.resolved, discord.Message):
            return ref.resolved.author.id == self.user.id

        cached = self._reply_lookup_cache.get(ref.message_id)
        if cached is not None:
            expires_at, is_hades = cached
            if expires_at > time.monotonic():
                return is_hades
            self._reply_lookup_cache.pop(ref.message_id, None)

        resource_key = _discord_resource_key(message)
        try:
            async with self._discord_send_lock:
                if not await self._wait_for_discord_send_slot(
                    "reply lookup", resource_key=resource_key
                ):
                    return False
                referenced = await message.channel.fetch_message(ref.message_id)
                self._discord_rate_limits.record_success(resource_key)
        except discord.HTTPException as exc:
            if exc.status == 429:
                self._log_discord_http_failure(
                    "reply lookup", exc, resource_key=resource_key
                )
            elif exc.status in {403, 404}:
                self._cache_reply_lookup(ref.message_id, False, ttl_seconds=30.0)
            return False

        is_hades = referenced.author.id == self.user.id
        self._cache_reply_lookup(ref.message_id, is_hades)
        return is_hades

    async def handle_ai_message(
        self,
        message: discord.Message,
        content: str,
        trigger: str = "mention",
        *,
        direct_reply: bool = False,
    ) -> None:
        record_runtime_metric("messages_seen")
        if not self._discord_send_allowed(
            "AI request", resource_key=_discord_resource_key(message)
        ):
            if self._should_send_notice("discord-circuit", interval_seconds=30.0):
                record_dashboard_log(
                    "WARNING",
                    "AI request skipped while the Discord API cooldown is active",
                    source="discord",
                )
            return
        content = content.strip()
        if not content:
            response = self._rng.choice(EMPTY_CALL_RESPONSES)
            media_embed = self.media.choose_auto_media_embed(message) if self.media.should_auto_send_media(message, trigger) else None
            if await self.safe_reply(message, response, embed=media_embed):
                self.media.record_auto_media_sent(message, media_embed)
            return

        if len(content) > SETTINGS.max_input_chars:
            await self.safe_reply(
                message,
                f"That's quite a manuscript, little lamb. Keep it under `{SETTINGS.max_input_chars:,}` characters.",
            )
            return

        key = self.conversation_key(message)
        has_history = await self.hades_chat.memory.has_history(key)
        if not is_hades_scope_allowed(
            content, has_history=has_history, direct_reply=direct_reply
        ):
            record_runtime_metric("scope_blocks")
            record_dashboard_log("INFO", "Message handled by the scope guard", source="discord")
            try:
                refusal = await self.hades_chat.scope_refusal(scope_block_reason(content))
            except Exception:
                refusal = self._rng.choice(SCOPE_FALLBACKS)
            await self.safe_send_chunks(message, refusal)
            return

        remaining = await self.cooldowns.try_acquire(key)
        if remaining > 0:
            if self._should_send_notice(f"cooldown:{key}", interval_seconds=15.0):
                await self.safe_reply(
                    message,
                    f"Patience, Administrator. Wait `{remaining:.1f}s`.",
                )
            return

        record_runtime_metric("ai_requests")
        record_dashboard_log("INFO", "AI request accepted", source="discord")
        try:
            # Typing indicators are optional Discord API requests. Avoid making
            # one for every AI message, since a rejected indicator must not block
            # generation or trigger another API request from the error handler.
            reply = await self.hades_chat.ask(key, content)
            reply = sanitize_model_output(reply)
            if not reply:
                record_runtime_metric("ai_failures")
                set_runtime_error("Gemini returned an empty response")
                await self.cooldowns.release(key)
                await self.safe_reply(message, "Tsk. You have my attention. Try that again.")
                return
            delivered = await self.safe_send_chunks(
                message,
                reply,
                attach_auto_media=(trigger in {"mention", "command"}),
                trigger=trigger,
            )
            if not delivered:
                record_runtime_metric("ai_failures")
                return
            record_runtime_metric("ai_successes")
            record_dashboard_log("INFO", "AI response delivered", source="discord")
            set_runtime_error(None)
        except UnsafeModelOutputError:
            record_runtime_metric("ai_failures")
            set_runtime_error("blocked forbidden-topic model output")
            logger.warning("Blocked forbidden-topic model output for %s", key)
            await self.cooldowns.release(key)
            refusal = await self.hades_chat.scope_refusal("an unrelated or forbidden topic")
            await self.safe_send_chunks(message, refusal)
            return
        except discord.HTTPException as exc:
            record_runtime_metric("ai_failures")
            self._log_discord_http_failure("AI message handling", exc)
            await self.cooldowns.release(key)
            return
        except AIServiceError as exc:
            record_runtime_metric("ai_failures")
            set_runtime_error(exc.user_message)
            await self.cooldowns.release(key)
            await self.safe_reply(message, exc.user_message)
        except RuntimeError:
            record_runtime_metric("ai_failures")
            set_runtime_error("response queue full")
            await self.cooldowns.release(key)
            if self._should_send_notice(f"queue:{key}", interval_seconds=15.0):
                await self.safe_reply(message, "The response queue is full. Try again in a moment.")
        except Exception:
            record_runtime_metric("ai_failures")
            set_runtime_error("unexpected AI handling failure")
            await self.cooldowns.release(key)
            logger.exception("Unexpected AI handling failure")
            await self.safe_reply(message, "Something went wrong behind the curtain. Try again in a moment.")

    async def on_ready(self) -> None:
        update_discord_state(ready=True, user=str(self.user) if self.user else None, guild_count=len(self.guilds))
        logger.info("Logged in as %s", self.user)
        await self.change_presence(
            status=discord.Status.online,
            activity=discord.CustomActivity(name=f"{SETTINGS.bot_prefix}help @GitHub"),
        )

    async def on_disconnect(self) -> None:
        update_discord_state(ready=False)
        set_runtime_error("Discord disconnected")

    async def on_resumed(self) -> None:
        update_discord_state(
            ready=True,
            user=str(self.user) if self.user else None,
            guild_count=len(self.guilds),
        )
        logger.info("Discord session resumed")

    @tasks.loop(seconds=SETTINGS.memory_prune_interval)
    async def maintenance_loop(self) -> None:
        try:
            await self.hades_chat.prune_memory()
            await self.media.prune()
        except Exception:
            logger.exception("Maintenance pass failed; the loop will continue.")
            set_runtime_error("maintenance pass failed")

    @maintenance_loop.before_loop
    async def before_maintenance(self) -> None:
        await self.wait_until_ready()

    @tasks.loop(seconds=SETTINGS.cooldown_prune_interval)
    async def cooldown_maintenance_loop(self) -> None:
        try:
            await self.cooldowns.prune()
        except Exception:
            logger.exception("Cooldown cleanup failed; the loop will continue.")
            set_runtime_error("cooldown cleanup failed")

    @cooldown_maintenance_loop.before_loop
    async def before_cooldown_maintenance(self) -> None:
        await self.wait_until_ready()

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot:
            return

        await self.process_commands(message)
        content = message.content or ""
        if content.startswith(SETTINGS.bot_prefix):
            return

        private = isinstance(message.channel, (discord.DMChannel, discord.GroupChannel))
        mentioned = self.user is not None and self.user in message.mentions
        replied = False if private or mentioned else await self.is_reply_to_hades(message)
        if not private and not mentioned and not replied:
            return
        clean_content = content.strip() if private else strip_bot_mentions(content, self.user.id if self.user else 0)
        trigger = "mention" if mentioned else "reply"
        await self.handle_ai_message(message, clean_content, trigger=trigger, direct_reply=replied)

    async def on_command_error(self, ctx: commands.Context, error: commands.CommandError) -> None:
        if isinstance(error, commands.CommandNotFound):
            return
        if isinstance(error, commands.MissingRequiredArgument):
            await bot.safe_reply(ctx.message,f"Use `{SETTINGS.bot_prefix}hades <message>` to talk to me.")
            return
        logger.error("Command error: %s", error)
        await bot.safe_reply(ctx.message,"Something went wrong behind the curtain. Try again shortly.")


bot = HadesBot()


def info_embed(title: str, description: str) -> discord.Embed:
    embed = discord.Embed(title=title, description=description)
    embed.set_footer(text=f"Hades Bot {__version__}")
    return embed


@bot.command(name="hades", aliases=["ask"])
async def hades_command(ctx: commands.Context, *, prompt: str | None = None) -> None:
    if not prompt:
        await bot.safe_reply(ctx.message,f"Usage: `{SETTINGS.bot_prefix}hades <message>`")
        return
    await bot.handle_ai_message(ctx.message, prompt, trigger="command")


@bot.command(name="reset", aliases=["forget", "clear"])
async def reset_command(ctx: commands.Context) -> None:
    key = bot.conversation_key(ctx.message)
    await bot.hades_chat.reset(key)
    await bot.cooldowns.release(key)
    await bot.safe_reply(ctx.message,"*Hades calmly gathers the strings.* There. Your conversation is forgotten. 🪢")


@bot.command(name="clearall", aliases=["resetall"])
async def clear_all_memory_command(ctx: commands.Context) -> None:
    # This clears memory across every server and DM, so only the bot owner may run it.
    if ctx.guild is None:
        await bot.safe_reply(ctx.message,
            "Use this command in a server, not in DMs.",
        )
        return
    if not await bot.is_owner(ctx.author):
        await bot.safe_reply(ctx.message,
            "Only the bot owner may clear Hades's global conversation memory.",
        )
        return

    await bot.hades_chat.memory.clear_all()
    await bot.safe_reply(
        ctx.message,
        "Global conversation memory cleared. Hades's active chat history across all servers and DMs has been erased. "
        "Cooldowns and configuration were not changed.",
    )


@bot.command(name="memory")
async def memory_command(ctx: commands.Context) -> None:
    count = await bot.hades_chat.memory.message_count(bot.conversation_key(ctx.message))
    await bot.safe_reply(ctx.message,f"Your conversation memory: `{count}` message(s).\nExpires after `{SETTINGS.memory_ttl_seconds // 3600}` hour(s).")


@bot.command(name="image", aliases=["hadesimage"])
async def image_command(ctx: commands.Context) -> None:
    if not bot.media.image_configured_count:
        await bot.safe_reply(ctx.message,"The portrait gallery is empty. Configure image URLs in the media library first.")
        return
    remaining = bot.media.cooldown_remaining(ctx.message, "image")
    if remaining > 0:
        await bot.safe_reply(ctx.message,f"The portrait gallery is resting. Try again in `{remaining:.0f}s`.")
        return
    sent = await bot.safe_media_delivery(ctx.message, "image")
    if not sent:
        await bot.safe_reply(ctx.message,"The portrait refused to appear. Check the configured image URLs and try again.")


@bot.command(name="gif", aliases=["hadesgif"])
async def gif_command(ctx: commands.Context) -> None:
    if not bot.media.configured_count:
        await bot.safe_reply(ctx.message,"The performance library is empty. Configure GIF URLs in the media library first.")
        return
    remaining = bot.media.cooldown_remaining(ctx.message, "gif")
    if remaining > 0:
        await bot.safe_reply(ctx.message,f"The curtain needs a brief pause. Try another GIF in `{remaining:.0f}s`.")
        return
    sent = await bot.safe_media_delivery(ctx.message, "gif")
    if not sent:
        await bot.safe_reply(ctx.message,"The performance refused to load. Check the configured GIF URLs and try again.")


@bot.command(name="ping")
async def ping_command(ctx: commands.Context) -> None:
    latency = bot.latency
    latency_text = "unavailable" if latency == float("inf") else f"{round(latency * 1000)}ms"
    await bot.safe_reply(ctx.message,f"The connection is functioning. ⚡ `{latency_text}`.")


@bot.command(name="about")
async def about_command(ctx: commands.Context) -> None:
    await bot.safe_reply(ctx.message,embed=info_embed("🌙 Hades — Aether Gazer AI", f"Character-focused Hades bot.\nVersion: `{__version__}`\nModel: `{SETTINGS.gemini_model}`\nPrefix: `{SETTINGS.bot_prefix}`\nMemory: per-user/per-channel, in-memory\nScope: Aether Gazer / Hades-focused conversation\n\nShe is meant to feel like Hades herself—not a generic assistant. 🎭"))


@bot.command(name="version")
async def version_command(ctx: commands.Context) -> None:
    await bot.safe_reply(ctx.message,embed=info_embed("Hades Bot — Version", f"Version: `{__version__}`\ndiscord.py: `{discord.__version__}`\nGemini model: `{SETTINGS.gemini_model}`"))


@bot.command(name="privacy")
async def privacy_command(ctx: commands.Context) -> None:
    await bot.safe_reply(ctx.message,embed=info_embed("🔒 Privacy", f"• Conversation memory is kept in the bot process and is not written to a local database.\n• Memory expires after `{SETTINGS.memory_ttl_seconds // 3600}` hour(s), or use `{SETTINGS.bot_prefix}reset`.\n• Messages used for AI replies are sent to Google Gemini or Groq, depending on which configured provider handles the request.\n• Do not send passwords, API keys, payment details, or other secrets."))


@bot.command(name="diagnose")
async def diagnose_command(ctx: commands.Context) -> None:
    if ctx.guild and not (ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator):
        await bot.safe_reply(ctx.message,"That information is for those managing the stage. 🎭")
        return
    memory_count = await bot.hades_chat.memory.conversation_count()
    ready = bot.is_ready()
    latency_ms = f"{round(bot.latency * 1000)}ms" if bot.latency < float("inf") else "unavailable"
    discord_state = "OK" if ready else "NOT READY"
    gemini_state = "configured" if SETTINGS.gemini_api_key else "MISSING"
    groq_state = "configured" if SETTINGS.groq_api_key else "MISSING"
    token_state = "configured" if SETTINGS.discord_token else "MISSING"
    description = "\n".join([
        f"Discord connection: `{discord_state}`",
        f"Gemini API key: `{gemini_state}`",
        f"Groq API key: `{groq_state}`",
        f"Discord token: `{token_state}`",
        f"Gemini model: `{SETTINGS.gemini_model}`",
        f"Gemini model hierarchy: `{' → '.join(bot.hades_chat.gemini.model_hierarchy())}`",
        f"Full provider chain: `{' → '.join(bot.hades_chat.gemini.provider_chain())}`",
        f"Last successful model: `{bot.hades_chat.gemini.last_successful_model or 'not yet used'}`",
        f"Successful Gemini model fallbacks: `{bot.hades_chat.gemini.fallback_count}`",
        f"Successful Groq fallbacks: `{bot.hades_chat.gemini.groq_fallback_count}`",
        "Hades scope: `enforced`",
        f"Memory: `{memory_count}` active conversations",
        f"AI requests: `{bot.hades_chat.active_requests}/{SETTINGS.max_concurrent_requests}` active",
        f"Latency: `{latency_ms}`",
        f"Version: `{__version__}`",
        "No live AI provider test request was sent.",
    ])
    await bot.safe_reply(ctx.message,embed=info_embed("🩺 Hades Diagnostics", description))


@bot.command(name="status")
async def status_command(ctx: commands.Context) -> None:
    if ctx.guild and not (ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator):
        await bot.safe_reply(ctx.message,"That information is for those managing the stage. 🎭")
        return
    count = await bot.hades_chat.memory.conversation_count()
    hierarchy = " → ".join(bot.hades_chat.gemini.provider_chain())
    last_model = bot.hades_chat.gemini.last_successful_model or "not yet used"
    status_text = (
        f"Model: `{SETTINGS.gemini_model}`\n"
        f"Provider chain: `{hierarchy}`\n"
        f"Last successful model: `{last_model}`\n"
        f"Gemini fallback successes: `{bot.hades_chat.gemini.fallback_count}`\n"
        f"Groq fallback successes: `{bot.hades_chat.gemini.groq_fallback_count}`\n"
        f"Guilds: `{len(bot.guilds)}`\n"
        f"Memory: `{count}` active conversations\n"
        f"Requests: `{bot.hades_chat.active_requests}/{SETTINGS.max_concurrent_requests}` active\n"
        f"Total AI requests: `{bot.hades_chat.total_requests}`\n"
        f"Auto media: `mention / {SETTINGS.bot_prefix}hades`\n"
        f"GIFs: `{bot.media.configured_count}` external URLs\n"
        f"Images: `{bot.media.image_configured_count}` external URLs\n"
        f"Latency: `{'unavailable' if bot.latency == float('inf') else str(round(bot.latency * 1000)) + 'ms'}`"
    )
    await bot.safe_reply(ctx.message,embed=info_embed("🌙 Hades Status", status_text))


@bot.command(name="hadeshelp", aliases=["help"])
async def help_command(ctx: commands.Context) -> None:
    p = SETTINGS.bot_prefix
    text = (
        f"`{p}hades <message>` — Talk to Hades\n"
        f"`{p}ask <message>` — Same as hades\n"
        f"`{p}reset` / `{p}forget` / `{p}clear` — Clear your conversation\n"
        f"`{p}clearall` / `{p}resetall` — Bot owner: clear all conversation memory globally\n"
        f"`{p}memory` — Show memory count\n"
        f"`{p}gif` — Send a Hades GIF\n"
        f"`{p}image` — Send a Hades image\n"
        f"`{p}ping` — Check latency\n"
        f"`{p}about` / `{p}version` / `{p}privacy` / `{p}diagnose` — Bot information\n"
        f"`{p}status` — Admin/server status\n\n"
        "You can also mention me or reply to one of my messages."
    )
    await bot.safe_reply(ctx.message,embed=info_embed("🌙 Hades — Aether Gazer AI", text))


def _discord_retry_after(exc: discord.HTTPException) -> float | None:
    """Return Discord's explicit retry delay, or None when it gave no guidance."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", {}) or {}

    for header in ("Retry-After", "retry-after", "X-RateLimit-Reset-After"):
        raw_value = headers.get(header)
        if raw_value is not None:
            try:
                delay = float(raw_value)
            except (TypeError, ValueError):
                continue
            if delay > 0:
                return delay

    body = getattr(exc, "text", "")
    if body:
        try:
            payload = json.loads(body)
        except (TypeError, ValueError):
            payload = {}
        if isinstance(payload, dict):
            try:
                delay = float(payload.get("retry_after", 0))
            except (TypeError, ValueError):
                delay = 0
            if delay > 0:
                return delay

    return None


async def _reset_failed_login_http_session(client: HadesBot) -> None:
    """Close the aiohttp session created by a failed login before retrying."""
    try:
        await client.http.close()
    except Exception:
        logger.exception("Could not close the failed Discord login HTTP session.")
    finally:
        # discord.py 2.7.1 recreates its session in static_login. Reset both
        # references so the next attempt gets a fresh session and connector.
        try:
            client.http.clear()
            client.http.connector = discord.utils.MISSING
        except Exception:
            logger.exception("Could not reset the failed Discord login HTTP client.")


async def start_with_discord_rate_limit_backoff(
    client: HadesBot,
    token: str,
) -> None:
    """Keep a valid Retry-After wait; never hammer Discord after an opaque 429."""
    while True:
        try:
            await client.start(token)
            return
        except discord.HTTPException as exc:
            if exc.status != 429:
                raise

            await _reset_failed_login_http_session(client)
            retry_after = _discord_retry_after(exc)
            response = getattr(exc, "response", None)
            headers = getattr(response, "headers", {}) or {}
            scope = headers.get("X-RateLimit-Scope", "not provided")
            global_limit = headers.get("X-RateLimit-Global", "not provided")
            cf_ray = headers.get("CF-RAY", "not provided")

            update_discord_state(ready=False)
            record_dashboard_log(
                "ERROR",
                "Discord login returned HTTP 429; automatic retry policy is checking Discord's Retry-After guidance",
                source="discord",
            )
            set_runtime_error("Discord login rate limited (HTTP 429)")

            if retry_after is None:
                logger.critical(
                    "Discord rejected login with HTTP 429 but supplied no Retry-After "
                    "header or retry_after body field (scope=%s, global=%s, cf-ray=%s). "
                    "This can be a temporary IP-level restriction. Automatic retries "
                    "are disabled; leaving the web dashboard running to avoid a "
                    "Render restart loop. Check for other processes sharing this "
                    "bot token or outbound IP, then restart after the restriction clears.",
                    scope,
                    global_limit,
                    cf_ray,
                )
                await asyncio.Event().wait()
                return

            wait_seconds = max(1.0, retry_after) + random.uniform(1.0, 3.0)
            logger.warning(
                "Discord login rate limited (HTTP 429, scope=%s, global=%s). "
                "Retrying once the supplied Retry-After period elapses (%.2fs).",
                scope,
                global_limit,
                wait_seconds,
            )
            await asyncio.sleep(wait_seconds + 1.0)


def run() -> None:
    async def runner() -> None:
        try:
            await start_with_discord_rate_limit_backoff(bot, SETTINGS.discord_token)
        finally:
            await bot.close()

    asyncio.run(runner())
