# Hades Discord Bot

An in-character Discord chatbot for **Hades from Aether Gazer**, powered by the Gemini Developer API. Hades supports Aether Gazer lore/gameplay questions and bounded everyday conversation while retaining her character and topic boundaries.

**Current release: 2.7.3**

## AI provider fallback order

Hades uses this exact provider order:

| Priority | Provider/model | When it is used |
|---|---|---|
| 1 — Primary | `gemini-3.5-flash-lite` | Normal responses |
| 2 — Fallback | `gemini-3.1-flash-lite` | If the primary Gemini model fails with a retryable error, timeout, rate limit, or unavailable-model error |
| 3 — Final fallback | Groq `llama-3.3-70b-versatile` | If both Gemini model attempts fail, or Gemini credentials are rejected |

Groq is required as the final fallback. `GROQ_API_KEY` must be set locally and in Render; startup validation fails clearly if it is missing. Groq is attempted after the Gemini model hierarchy, not before Gemini 3.1. If the Gemini credential itself is rejected, the bot skips repeating the same credential failure and proceeds directly to Groq.

Google lists both Gemini Lite models with **Free Tier** token pricing in its [Gemini API pricing table](https://ai.google.dev/gemini-api/docs/pricing). The bot's configuration allowlist rejects other primary model IDs and filters fallback entries that are not approved. Groq has its own separate model and account limits.

**Model choice does not set the Google project's billing tier.** To keep Gemini API usage at $0, use an API key belonging to a project on Gemini API Free Tier and remain within the project's free quotas. The same model IDs are billed at Paid Tier rates when used through a paid-tier project. Review the current [pricing and free-tier terms](https://ai.google.dev/gemini-api/docs/pricing) in Google AI Studio before using the bot.

The bot uses URL Context for configured live-source lookups; Google currently lists URL Context as free of charge. Model availability, quotas, and tool support can change, so consult Google's current documentation rather than treating free access as guaranteed indefinitely.

### Environment model settings

Keep these values in your local `.env` file or Render environment settings:

```env
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_FALLBACK_MODELS=gemini-3.1-flash-lite
GEMINI_MODEL_TIMEOUT_SECONDS=20
GEMINI_THINKING_LEVEL=minimal
GROQ_MODEL=llama-3.3-70b-versatile
# Required final fallback; set your secret in .env / Render, never commit a real key.
GROQ_API_KEY=your_groq_api_key
```

Do not put `DISCORD_TOKEN`, `GEMINI_API_KEY`, or `GROQ_API_KEY` in source control. Render should store all three as secret environment variables. The approved model names are enforced at startup/configuration; they do not override the billing plan or quota attached to the Google project.

---

## Recent updates

The current release is **2.7.3**. Hades now recognizes playful vocal requests such as "Can u say ara-ara?" and handles clipped gameplay follow-ups such as "Can be pierced though for tanky gears" as continuations rather than reflexively refusing them. Food-choice banter, model failover, and Free Tier billing caveats are also documented. The complete release-by-release history—including earlier conversation, fan-service, memory, media, knowledge, safety, and deployment changes—is preserved in [Full version history](#full-version-history).

## Bot overview

A modular Discord AI bot that roleplays as Hades from *Aether Gazer* using Gemini.

## Run locally on Windows

1. Install **Python 3.11**.
2. Download or clone this repository.
3. Double-click **`run_local.bat`** from the repository folder.

On first launch, the script creates a `.venv`, installs the required packages, copies `.env.example` to `.env`, and opens the new file in Notepad. Add your real `DISCORD_TOKEN`, `GEMINI_API_KEY`, and `GROQ_API_KEY`, save the file, and press Enter in the launcher. It checks that the required values are not still placeholders before starting the bot. Later launches reuse the environment and start Hades directly.

The dashboard is available at **http://127.0.0.1:10000/** while the bot is running. Press **Ctrl+C** in the launcher window to stop it. Keep `.env` private; it is ignored by Git.


## What is improved in this version

### Hades character grounding
- Expanded Hades reference data with identity, affiliation, Gen-Zone, element, Divine Grace, interests, companions, Access Key, Aether Codes, and other stable character details.
- Added source-aware knowledge handling so stable character facts are separated from dated gameplay recommendations.
- Added Hades-specific terminology including Astral Council, Omorfies, Oneiroi, Dance Partner, Dance Duo, and related concepts.
- Updated the persona to align with Hades' documented interests in puppetry, theater, art, and her relationship with Mintha and Leuce.
- Hades remains Hades instead of becoming a generic assistant.

### Reference sources
The bot stores reference metadata for:
- Aether Gazer Wiki (Miraheze): https://aethergazer.miraheze.org/wiki/Main_Page
- Aether Gazer Wiki (Fandom): https://aether-gazer.fandom.com/wiki/Aether_Gazer_Wiki
- Mimir.cat: https://mimir.cat/
- Hades profile: https://mimir.cat/puppet-master/profile
- Hades guide: https://mimir.cat/puppet-master/guides
- Hades voice reference: https://mimir.cat/puppet-master/voice

Mimir's profile and reference pages are treated as structured game data. Dated guide recommendations are explicitly labeled as dated rather than being presented as a live meta.

### Expanded Aether Gazer knowledge
The bot now includes a local, source-aware reference layer for:
- Gaea, Idealbild, Source Layer, Sephirah Zones, Visbanes, Division Nine and key organizations.
- Modifiers, Gen-Zones, Access Keys, Functors, Sigils, Aether Codes, Modified Mode, Zero Time, Modifier Sync, Warp Skills, and Support Modules.
- Shifted Stars, Shifting Flowers, Swigs, Ain Soph Coins and other resource vocabulary.
- Daily, weekly and monthly Shifted Star farming concepts without pretending a fixed live income total is permanent.
- Key characters including Odin, Heimdall, Shu, Poseidon, Tsukuyomi, Skuld, Gengchen, Lingguang, Izanami, and Hera.

Gameplay totals, banner advice, tier lists and balance recommendations remain version-sensitive. The knowledge layer tells Hades to treat those as dated unless fresh source data is available.

### Normal conversation improvements
Normal conversation is treated as a first-class use case while keeping the bot's Aether Gazer scope intact.

Food conversation is recognized specifically. Hades can react to messages such as "I'm hungry", "what food do you like?", "this looks delicious", "I'm craving ramen", or "what should we eat?" as natural social chat. She can express an in-character preference without claiming it is confirmed canon. Recipes, ingredient lists, and cooking instructions remain blocked, so this does not make her a general cooking assistant.
- Common short replies such as "thanks", "same", "fair enough", "you too", "really?", and "no way" are recognized as conversation instead of unrelated questions.
- Everyday personal statements such as being tired, getting home, waking up, missing someone, or having nothing to do can continue the conversation naturally.
- Simple personal-choice prompts such as "what should I do tonight?" are allowed without turning Hades into a general-purpose assistant.
- Casual turns no longer receive a large lore-retrieval block unless the current message actually calls for Aether Gazer knowledge.
- Hades is instructed to react to the user's actual message, avoid automatic lectures/advice, keep simple replies short, and avoid ending every message with a question.

### Scope
The bot is intentionally narrow.

Allowed:
- Aether Gazer
- Hades and her lore
- Aether Gazer characters, organizations, terminology and gameplay
- Direct personal/social conversation with the Administrator
- Casual food conversation, hunger/cravings, food preferences, and meal invitations
- Puppetry, theater, art, and Hades' own interests

Blocked:
- F1 / Formula One / motorsports and sports
- Other video games
- Programming, coding, computing and technical work
- Politics, news and finance
- General entertainment/media
- Homework and other specialist work
- Unrelated factual questions
- Recipes, ingredient lists, and cooking instructions

Scope decisions are deterministic, but refusal wording is generated dynamically in Hades' persona and the blocked subject is not discussed in the refusal.

### Fan-service behavior

The bot includes a narrow, dynamic fan-service layer for playful admiration and affectionate banter. Examples include compliments, exaggerated requests such as "step on me," light romance, hugs/kisses/headpats, and requests for attention. Responses are generated in Hades' persona rather than selected from fixed replies. The behavior is intentionally non-explicit and does not turn unrelated conversation into flirting.

### Emojis
`EMOJIS_ENABLED=true` enables contextual Hades-style emoji use. The expanded palette covers puppetry/art (🎭🪡🧵🪆), signature atmosphere (🌙✨🖤🎀), teasing/flirtation (😏👀💜🌹💋), comfort (🫶💜🌷), celebration (🎉🌟🥂), and food/tea (🍰☕🫖). Hades usually uses 0-2 emojis; serious, detailed, code-heavy, or already-emoji replies are not decorated automatically.

### Expanded social interaction

Hades' strict topic scope now recognizes more Hades-directed social cues without turning her into a general-purpose assistant. This includes date invitations, shared meals, scent/perfume/whiff requests, close-proximity affection, playful "hard to get" banter, and contextual follow-ups such as "how did you know?". These cues remain dynamic Gemini-generated interactions; they are not predefined responses.

### Expanded fan-service

Fan-service now covers more than direct compliments or "step on me" prompts. Detection includes captivated/mesmerized language, theatrical devotion, playful jealousy, additional affection cues, voice/presence compliments, and attention-focused flirting. These are classification cues for Gemini—not a fixed response bank—and Hades is instructed to vary between teasing, graceful acceptance, mock authority, warmth, challenge, and restrained flirtation.

### Hades images

Standalone Hades images are configured separately from GIFs in `hades_bot/media/images.py`:

```python
HADES_IMAGE_URLS = [
    "https://i.imgur.com/uNBcXQg.jpeg",
    "https://i.imgur.com/gQN3GNb.jpeg",
]
```

### GIFs
Edit:

```text
hades_bot/media/gifs.py
```

Example:

```python
HADES_GIF_URLS = [
    "https://example.com/hades1.gif",
    "https://example.com/hades2.gif",
]
```

GIF URLs are not stored in `.env` and are not uploaded back to Discord. The bot uses the original external URL as an embed image, so the raw URL is not posted as message content. Image URLs are handled separately in `hades_bot/media/images.py`. Automatic media is attached to Hades' normal response embed rather than sent as a second message. Media state is pruned periodically so long-running Render instances do not accumulate stale per-user/channel entries. When both media types are configured, automatic selection chooses the type evenly before choosing a recent-URL-safe item.

### Endgame, events, and service lifecycle knowledge
The local knowledge layer also covers:
- Recurring Dream, Hazard Zone, Dimensional Variable, Iterative Testing, Past Grudges, and Causality Survey.
- M.E.O.W., M.E.O.W. Chips, Support Modules, Sigil Collection, Battle Sweep, and other late-game progression.
- Temporary version events, anniversary/seasonal events, minigames, reward campaigns, reruns, and event shops.
- Daily/weekly/monthly Shifted Star farming concepts, with version-sensitive totals kept separate from stable terminology.
- EoU vs EOS terminology, the Global V5.2 final-content plan, the planned Companion Server, and future-preservation uncertainty.

Lifecycle and event data is stored as a dated snapshot. Hades is instructed not to present old event schedules, reward totals, team tiers, or service plans as timeless facts.

### Current reference snapshots
- Mimir Hades profile: last update September 1, 2026.
- Mimir Global Teams: last update September 28, 2026.
- Knowledge snapshot: October 4, 2026.

### Commands

```text
h!hades <message>
h!ask <message>
h!reset
h!forget
h!clear
h!memory
h!gif
h!hadesgif
h!ping
h!about
h!version
h!privacy
h!status
h!diagnose
h!hadeshelp
h!help
```

You can also mention Hades, DM her, or reply directly to one of her messages.

### Environment
Copy `.env.example` for local development. Render should contain the same configuration values, with the actual `DISCORD_TOKEN` and `GEMINI_API_KEY` stored as secrets.

```env
DISCORD_TOKEN=your_discord_bot_token
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_FALLBACK_MODELS=gemini-3.1-flash-lite
GEMINI_THINKING_LEVEL=minimal
GEMINI_MODEL_TIMEOUT_SECONDS=20
BOT_PREFIX=h!
STRICT_AETHER_TOPIC=true
EMOJIS_ENABLED=true
LIVE_SOURCE_REFRESH=true
LIVE_SOURCE_MAX_URLS=3
MAX_HISTORY=16
MEMORY_TTL_SECONDS=21600
MAX_CONVERSATIONS=500
MAX_OUTPUT_TOKENS=768
MAX_INPUT_CHARS=6000
USER_COOLDOWN=2.0
MAX_CONCURRENT_REQUESTS=3
MAX_QUEUE_WAIT=20
REQUEST_TIMEOUT=45
MAX_RETRIES=3
MEMORY_PRUNE_INTERVAL=900
COOLDOWN_PRUNE_INTERVAL=3600
```

### Separate AI provider modules

Provider-specific code is separated under `hades_bot/ai/providers/`:

- `gemini.py` owns the Google SDK client, Gemini request timeouts, and the retry without URL Context when that optional tool is rejected.
- `groq.py` owns the Groq SDK client and converts the conversation into Groq's chat-message format.
- `router.py` owns the ordered fallback chain, empty-response handling, failover counters, and orderly shutdown of both clients.
- `gemini_client.py` builds Hades's shared prompt/context and delegates the request to the router. Its historical filename is retained to avoid breaking imports.

The default order is **Gemini 3.5 Flash-Lite → Gemini 3.1 Flash-Lite → Groq**. Both Gemini attempts share the Google client because they use the same SDK and API key; model selection is still attempted separately. Groq has its own client and error path. All providers receive the same Hades persona and conversation history, so fallback does not switch to a generic assistant persona.

If the request includes Gemini URL Context instructions, the router sends Groq the alternate prompt that omits that tool-specific instruction. Groq is not told that it fetched URLs it cannot access. Gemini authentication errors skip a redundant second Gemini attempt and route directly to Groq. Empty responses are treated as failed attempts rather than being returned to the user.

`h!diagnose` and `h!status` report the configured chain, last successful model, and provider-specific fallback counts without making a live test request. The counts show prior successes, not a guarantee that a provider is currently reachable.

`GEMINI_MODEL_TIMEOUT_SECONDS=20` bounds each Gemini and Groq model attempt, and Gemini SDK retries are capped so transient failures can move to the next attempt.

A Gemini outage and a Discord gateway disconnect are separate failure domains. Model failover helps responses survive Gemini errors; it cannot fix a Discord/network outage. discord.py reconnects the gateway, while repeated heartbeat failures should prompt a check for blocked synchronous work, CPU saturation, or unstable network connectivity.

### Web dashboard

The built-in read-only web dashboard is served by the same process as the Discord bot—no extra web framework, frontend build step, or separate hosting service is required.

- Local: open `http://127.0.0.1:10000/` after running `python main.py`.
- Render: open your service's root URL.
- Overview: Discord connection, guild count, runtime uptime, message/AI metrics, and configured Gemini → Groq provider order.
- Diagnostics: runtime metadata, recent reported error, and links to the `/health`, `/ready`, and `/api/status` endpoints.
- Commands: copy common `h!` commands to your clipboard.

The dashboard refreshes runtime data every 15 seconds. It is deliberately read-only; it does not change bot settings or send Discord messages. API keys and Discord tokens are never rendered in the UI. The existing `/health` endpoint remains the Render health check, and `/ready` remains the Discord readiness check.

### Render

The Blueprint uses Render's After CI Checks Pass deployment mode (`checksPass`), so a commit is deployed only after the GitHub Actions checks succeed. Render retains an existing service's auto-deploy setting until the Blueprint is synced, so sync the Blueprint once after changing `render.yaml`.

Build command:

```text
pip install -r requirements.txt
```

Start command:

```text
python main.py
```

Health check:

```text
/health
```

Readiness check:

```text
/ready
```

Enable Discord **Message Content Intent** for prefix commands.

### Tests

CI runs the complete smoke suite plus pytest-style regression tests for conversation behavior, fan-service detection, memory, persona contracts, scope boundaries, compilation, media, and Render startup configuration.

## Endgame knowledge

The knowledge layer includes recurring and late-game systems: Recurring Dream, Hazard Zone, Dimensional Variable, Iterative Testing, Past Grudges, Causality Survey, Sigil Collection, Battle Sweep, Support Modules, and M.E.O.W. progression. Exact schedules, reward totals, difficulty thresholds, and meta recommendations are treated as version-sensitive rather than hard-coded.

## Service lifecycle knowledge

The bot has a dated Aether Gazer service-lifecycle snapshot. It distinguishes EoU (end of updates/content) from immediate EOS and treats future dates/options as plans unless an official notice changes them.

As of 2026-10-04, CN has already ended new content after V5.2 (2026-07-23) and entered its Companion Server phase. Global is still scheduled to receive content through V5.2 on 2026-12-01, after which it is planned to continue through a Companion Server with a planned horizon of 2031-09 and a reassessment around 2031-03.

## Aether Gazer knowledge layer

The bot includes structured reference data covering Hades, world/lore, regions and organizations, named historical events, combat resources and systems, endgame modes, version events, Shifted Star routines, Support Modules, M.E.O.W., Opponent Intel, Achievements, scans/economy, side content, and the service lifecycle.

The knowledge layer distinguishes stable lore from dated gameplay data. It does not claim live access to banners, rotations, rewards, or current meta.

The Scan/Gacha material is knowledge-only. It explains Aether Gazer's acquisition systems, vouchers, pity/guarantee concepts, and version-sensitive rules; it does not add a gacha command.

## Additional improvements

- Knowledge retrieval now scores multiple relevant Aether Gazer anchors instead of taking only the first few exact matches.
- Follow-up questions can reuse the most recent user turns when selecting lore/gameplay context.
- Scope matching distinguishes hard unrelated topics from generic words that can legitimately appear in Aether Gazer lore (for example, a character liking horse racing or the game's Music Dossier).
- GIF cooldown/history state is periodically pruned.
- Forbidden model output releases the user's cooldown instead of consuming it.
- Hades' current profile snapshot includes her named outfits, Heart Link reference, Access Key synergy and current chips.
- Ancient Shadow and Crisis Analysis are represented as version-sensitive event/challenge content.

## Code organization

The runtime is split by responsibility rather than kept in one large script: Discord routing lives in `hades_bot/bot.py`; AI and persona logic in `hades_bot/ai/`; memory, scope, and conversation utilities in `hades_bot/core/`; lore retrieval in `hades_bot/knowledge/`; and media handling in `hades_bot/media/`. Structured game facts stay under `data/aether_gazer/`. See the [architecture guide](docs/architecture.md) for the full layout.

## Automatic media

When Hades is mentioned **or** the Administrator uses `h!hades <message>` / `h!ask <message>`, the bot may randomly attach **one** automatic media type: a GIF **or** an image. It never sends both from the same automatic trigger. Plain replies to Hades stay media-free, keeping short follow-ups less noisy. The GIF and image libraries remain separate, and automatic media uses a shared per-user/channel cooldown. The selected media is placed inside the same embed as Hades' response, so no second media message is sent. The manual `h!gif` and `h!image` commands use their own configured cooldowns. Recent-media history, metrics, and automatic cooldowns are recorded only after a successful Discord send.

---

## Documentation

The detailed release-by-release history lives in [`CHANGELOG.md`](CHANGELOG.md), keeping the main README focused on setup and current behavior.

- [Documentation index](docs/README.md) — where to find guides.
- [Architecture](docs/architecture.md) — request flow, package responsibilities, and testing layout.
- [Deployment and troubleshooting](docs/deployment.md) — Render setup and local Windows/Linux instructions.
- [Knowledge data](docs/knowledge.md) — the structured Aether Gazer reference layer.
- [Fan-service behavior](docs/fanservice.md) — Hades's contextual roleplay rules.
- [Conversation improvements](docs/CONVERSATION_IMPROVEMENTS.md) — behavior and regression notes.
