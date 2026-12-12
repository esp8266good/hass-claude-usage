# Claude Usage - Home Assistant Integration

A custom Home Assistant integration that monitors your Claude (Anthropic) subscription usage.

![Claude Usage Screenshot](screenshot.jpg)

## Sensors

- **Session Usage** - Current 5-hour session utilization (%)
- **Session Reset Time** - When the session limit resets
- **Week Usage** - Current 7-day utilization, all models (%)
- **Weekly Reset Time** - When the weekly limit resets
- **Weekly Sonnet Usage** - Current 7-day Sonnet utilization (%)
- **Weekly Sonnet Reset Time** - When the Sonnet weekly limit resets
- **Per-bucket limit sensors (dynamic)** - One sensor per entry in the API's `limits[]` array, created automatically as buckets appear: e.g. **Session Limit Usage**, **Weekly All Models Limit Usage**, **Weekly Fable Limit Usage**. State is the bucket's percent; `resets_at`, `severity`, `is_active`, `kind`, `model`, and `surface` are attributes. New models or surfaces appear as new sensors with no integration update; buckets that disappear from the payload read unavailable (history is preserved). Note: a model rename by Anthropic creates a new sensor (the API exposes no stable model id — `display_name` is the only identifier).
- **Promotional credit sensors (dynamic)** - One sensor per entry in the API's `promo_credits[]` array (e.g. **Claude Duet Promo Credits** for the Duet launch promo's weekly $500). State is dollars used this period; `limit_dollars`, `utilization` (%), `resets_at`, `ends_at` (when the promo itself expires), `program_id`, and `terms_line` are attributes. Promos that end read unavailable.
- **Extra Usage Enabled** - Whether extra usage is enabled
- **Extra Usage** - Extra usage utilization (%)
- **Extra Usage Credits** - Credits consumed this month
- **Extra Usage Limit** - Monthly credit limit
- **Polling Mode** - Current polling profile (`fixed`, `normal`, `active`, `urgent`, or `idle`)
- **Polling Interval** - Current polling interval in seconds

Polling Mode and Polling Interval describe the integration rather than the account, so they are diagnostic entities and sit under the device's diagnostics section instead of beside the usage meters.

## Buttons

- **Refresh Usage** - Poll now. It works during a rate-limit cooldown too: it sends one request, and if that is refused again a new cooldown starts.

## Installation

### HACS (recommended)

1. In HACS, open the three-dot menu → **Custom repositories**, add `https://github.com/esp8266good/hass-claude-usage` as an **Integration**, then install "Claude Usage" from it (the default HACS listing is the upstream `trickv` repository, which lacks the changes in this fork)
2. Restart Home Assistant
3. Go to Settings → Devices & Services → Add Integration → "Claude Usage"
4. Follow the instructions

### Manual

1. Copy `custom_components/hass_claude_usage/` to your HA `custom_components/` directory
2. Restart Home Assistant
3. Add the integration via the UI

## Setup

The integration uses Anthropic's OAuth flow:

1. When adding the integration, you'll be shown an authorization URL
2. Open the URL in your browser and log in to your Anthropic account
3. After authorizing, you'll be redirected to a page with an authorization code
4. Copy the code and paste it into the Home Assistant config flow

The integration asks for a token that lasts one year, so each account needs this
browser login about once a year. Entries set up with an older version hold a
short-lived token; open the entry and choose **Reconfigure** to swap it for a
one-year token.

## Options

- **Adaptive polling** - Automatically changes the polling interval based on recent usage. Enabled by default.
- **Fixed update interval** - How often to poll the usage API when adaptive polling is disabled (default: 300 seconds, min: 60, max: 3600).
- **Polling Speed select** - Immediately overrides adaptive polling with `active` (300 seconds), `normal` (400 seconds), or `idle` (600 seconds). Select `auto` to resume adaptive polling. The selection persists across restarts.

Adaptive polling uses these profiles:

- **urgent** - 90 seconds when usage newly crosses a near-limit threshold, or session usage jumps by at least 5 percentage points.
- **active** - 300 seconds when usage increased since the previous poll.
- **normal** - 400 seconds when usage data exists but has not changed enough to speed up.
- **idle** - 600 seconds after repeated unchanged polls.

Each automatic **urgent** burst is strictly limited to five polls, even when other usage values continue to grow. It then changes to **active** if usage is still growing or **normal** if usage is unchanged. A later threshold crossing or session jump can start a new urgent burst.

Every meter feeds these decisions, including the per-bucket sensors from the API's `limits[]` array. That matters because the flat weekly fields are null on current accounts, so the buckets are the only live weekly signal.

The first poll after a restart only records a baseline and always uses **normal**. There is no previous reading to compare against, so an account sitting still at 92% would otherwise spend an urgent burst learning nothing; if usage really is climbing, the second poll picks it up.

## Dashboard

A pre-built dashboard is included in the `dashboards/` directory. To use it:

1. Go to Settings → Dashboards → Add Dashboard
2. Click the three-dot menu → "Edit Dashboard"
3. Click the three-dot menu again → "Raw configuration editor"
4. Copy the contents of `dashboards/claude_usage.yaml` and paste it
5. Click "Save"

Alternatively, you can manually add the cards to any existing dashboard by referencing the YAML file.

## Rate Limit

I have found Anthropic rate limits the usage API when you hit it too fast; usually a couple of dozen bursts in a minute is enough. The backoff time is around 24 hours, during which you won't be able to see your usage here, in Claude Code, or on https://claude.ai. Adaptive polling is enabled by default to reduce unnecessary requests while still polling faster when usage is changing. When the API returns HTTP 429, the integration stops API requests for at least one hour, honors a longer numeric `Retry-After` value, and preserves the cooldown across Home Assistant restarts. Polling resumes on its own when the cooldown ends; nothing needs clearing or reloading. A restart during a cooldown still loads the integration (sensors read unavailable until the cooldown ends), so **Refresh Usage** is always there to try early.

## Development

### Pre-commit Hook

Install the pre-commit hook to automatically format code before committing:

```bash
pip install pre-commit
pre-commit install
```

This will run black, isort, ruff, and other checks before each commit.

### Manual Formatting

```bash
pip install black isort ruff
black custom_components/hass_claude_usage/
isort custom_components/hass_claude_usage/
ruff check --fix custom_components/hass_claude_usage/
```

## License

MIT License - see [LICENSE](LICENSE) file for details.
