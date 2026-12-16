from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
media = (ROOT / "hades_bot" / "media" / "media.py").read_text(encoding="utf-8")
bot = (ROOT / "hades_bot" / "bot.py").read_text(encoding="utf-8")

assert "AUTO_MEDIA_COOLDOWN_SECONDS = SETTINGS.media_auto_cooldown_seconds" in media
assert "def should_auto_send_media" in media
assert 'trigger not in {"mention", "command"}' in media
assert "def record_auto_media_sent" in media
assert "def cooldown_remaining" in media
assert "async def send_auto_media" not in media
assert 'kind = self.rng.choice(("gif", "image"))' in media
assert "should_auto_send_gif(message, trigger)" not in bot
assert "should_auto_send_image(message, trigger)" not in bot
assert bot.count("should_auto_send_media(message, trigger)") == 2
assert "choose_auto_media_embed(message)" in bot
assert 'attach_auto_media=(trigger in {"mention", "command"})' in bot
assert "trigger=trigger" in bot

print("Media smoke checks passed")

assert "message.author.id" in media
