# garmin-cli

**Agent-first CLI for Garmin Connect.** Every command emits a consistent JSON
envelope designed to be consumed programmatically — by AI agents, shell
pipelines, or other tools — without screen-scraping or fragile text parsing.

- JSON envelope: `{"ok":true,"data":...}` or `{"ok":false,"error":{...}}`
- Meaningful exit codes (0 = success, 1 = internal error, 2 = usage, 3 = auth,
  4 = API/failure)
- TOON output available with `--format toon` for human-friendly tables; `--format json-pretty` for indented JSON
- Unified date-spec across all commands (`today`, `yesterday`, `-7d`, `+7d`,
  `start:end`, `YYYY-MM-DD`, `YYYY-MM-DD:YYYY-MM-DD`)
- Optional `--full` flag to return raw Garmin API payloads instead of slim
  projections
- Bundled [Claude Code skill](skills/garmin-connect/SKILL.md) — teaches AI
  agents how to use this CLI, versioned in lockstep with it
- Full Connect API surface via the `garminconnect` library: activities with
  coaching analysis, health metrics (sleep, HRV, stress, Body Battery,
  respiration, SpO2, VO2max, HR zones, race predictions), workouts with
  scheduling, calendar events (races), and challenge join/leave — several of
  these are not available through Garmin's official Personal API at all

## Setup

```bash
uv sync
export GARMIN_EMAIL=you@example.com
export GARMIN_PASSWORD=your-password
uv run garmin auth login        # prompts for MFA if enabled; caches token
```

Credentials are sourced from the `GARMIN_EMAIL` and `GARMIN_PASSWORD`
environment variables. The authenticated session token is cached and reused on
subsequent calls.

### Token store

The CLI shares its token store with the
[Garmin Workout Pipeline MCP server](https://github.com/cluffa/Garmin-Workout-Pipeline),
so a single login works for both tools. The store is resolved in this order:

1. `$GARMINTOKENS`, when set — explicit override.
2. `~/.garmin-workout-pipeline/tokens` — the MCP server's token store (default).
   Authenticate through either tool and the other reuses the same session.
3. `~/.garmin-cli/` — legacy CLI-only location, used only when it already holds
   a token and the MCP store does not.

## Global Options

| Option | Default | Description |
|--------|---------|-------------|
| `--format` | `json` | Output format: `json` (compact), `json-pretty` (indented), or `toon` (tabular) |
| `--full` | — | Return raw Garmin API payloads instead of slim projections |

Place global options **before** the sub-command:

```bash
uv run garmin --format toon activity list
uv run garmin --full stats summary today
```

## One-Call Discovery

```bash
uv run garmin capabilities
```

Lists every registered command (name + help text) alongside the workout JSON
schema — everything an agent needs to discover the interface in a single call.

## Commands

### `auth` — Authentication

| Command | Description |
|---------|-------------|
| `auth login` | Authenticate with `GARMIN_EMAIL`/`GARMIN_PASSWORD`; prompts for MFA |
| `auth status` | Check whether a valid cached token exists |
| `auth logout` | Delete the cached token |

### `workout` — Create and manage workouts

| Command | Description |
|---------|-------------|
| `workout validate --json '<spec>'` | Dry-run: validate and translate a spec without uploading |
| `workout validate --file spec.json` | Same, from a JSON file |
| `workout validate` | Same, read JSON from stdin |
| `workout create --json '<spec>'` | Validate, upload, and (if `date` set) schedule workouts |
| `workout list` | List saved workouts |
| `workout get <id>` | Get one workout by ID |
| `workout delete <id>` | Delete a workout |
| `workout schedule <id> <date>` | Schedule an existing workout to a date |
| `workout unschedule <id>` | Remove a scheduled workout |
| `workout scheduled <range>` | List scheduled workouts for a date or range |
| `workout schema` | Print the workout JSON schema |

**Workout spec format** (JSON):

```json
{
  "workouts": [
    {
      "name": "Wk1 Tue",
      "sport": "running",
      "date": "2026-07-21",
      "notes": "cruise intervals at one-hour effort",
      "steps": [
        {"type": "warmup", "duration": {"time": "10min"}, "note": "easy Z1–Z2"},
        {
          "repeat": 5,
          "steps": [
            {"type": "interval", "duration": {"distance": "1km"}, "target": {"pace": ["4:00/km", "3:50/km"]}, "note": "one-hour effort"},
            {"type": "recovery", "duration": {"time": "2min"}}
          ]
        },
        {"type": "cooldown", "duration": {"time": "10min"}}
      ]
    }
  ]
}
```

- **Step types:** `warmup`, `interval`, `recovery`, `cooldown`
- **Duration:** `time` (`"10min"`, `"45s"`) or `distance` (`"1km"`, `"400m"`, `"1mi"`)
- **Target:** optional `pace` (running), `speed`, `power` (cycling), or `hr`
- **Note:** optional per-step `note` — free text shown as the step's note on the watch
- **Notes:** optional per-workout `notes` — free text set as the workout description
- **Repeat groups:** `{"repeat": N, "steps": [...]}` for intervals
- **Date:** optional; when present, `create` also schedules the workout
- **Batch:** a single spec can include multiple workouts; partial failures report
  individually

**Input sources** (for `validate` and `create`):

| Source | Example |
|--------|---------|
| `--json '<spec>'` | Inline JSON string |
| `--file spec.json` | Path to JSON file |
| stdin | Pipe or heredoc |

Provide exactly one source; `UsageError` is raised otherwise.

### `activity` — Retrieve activities

| Command | Description |
|---------|-------------|
| `activity list` | Recent activities (slim; use `--full` for raw) |
| `activity list --limit 50 --type running` | Filtered list |
| `activity list --range -30d:today --miles` | Activities in a date range; slim fields are snake_case (`id`, `type`, `start_local`, `duration_s`, `distance_mi`, `te_label`, `hr_zones_s`, …) |
| `activity get <id>` | One activity's details (slim; includes `rpe`/`feel` self-eval when recorded) |
| `activity get <id> --samples` | Details plus the time-series samples as named columns |
| `activity workout <id>` | The structured workout run during the activity (plan steps + targets) |
| `activity analyze <id> [--miles]` | Coaching analysis from the FIT file: plan vs execution per step, rep stats, even splits, aerobic drift, time in zones |
| `activity download <id> --format-file tcx` | Download TCX, GPX, or FIT file |
| `activity download <id> --format-file gpx --out race.gpx` | Download with custom output path |
| `activity splits <id>` | Display lap/split data with mile paces, HR, and split type labels |

Note: `activity download` uses `--format-file` (values: `tcx`, `gpx`, `fit`) instead of `--format` because
`--format` is the reserved global `json`/`json-pretty`/`toon` option. Use `--out <path>` to specify the output file
(defaults to `<id>.<format>` in the working directory).

### `health` — Health/wellness data

| Command | Description |
|---------|-------------|
| `health steps [range]` | Daily steps over a date or range |
| `health heart-rate [range]` | Heart-rate data over a date or range |
| `health sleep [range]` | Sleep data over a date or range |
| `health body-battery [range]` | Body Battery over a date or range |
| `health hrv [range]` | HRV data over a date or range |
| `health stress [range]` | Stress data over a date or range |
| `health weight [range]` | Weigh-ins over a date or range |
| `health weekly-steps [date] [--weeks N]` | Weekly step aggregates (default 52 weeks) in one request |
| `health weekly-stress [date] [--weeks N]` | Weekly stress aggregates (default 52 weeks) in one request |
| `health respiration [range]` | Respiration rate summary (avg waking/sleep, high/low) |
| `health spo2 [range]` | Blood-oxygen summary (avg, lowest, latest, sleep avg) |
| `health resting-hr [range]` | Daily resting heart rate (one request for the range) |
| `health vo2max [range]` | VO2max estimates per day (running + cycling) |
| `health hr-zones` | Configured HR zones per sport profile, as explicit low/high bands |
| `health settings` | User profile settings (units, formats, time zone) |

### Range fetching and request cost

Every `health` command accepts a range, but they do not all cost the same.

`steps`, `body-battery`, `weight`, `weekly-steps`, `weekly-stress`,
`resting-hr`, and `vo2max` map to range-capable Garmin endpoints: **one
request covers the whole span**, and the payload is returned as the API
shapes it.

`heart-rate`, `sleep`, `hrv`, `stress`, `respiration`, and `spo2` — plus
`stats readiness`, `stats training-status`, `stats endurance`, and
`stats hill-score` — have no upstream range endpoint, so a range is
**one request per day**. The loop lives in the CLI rather than in the caller,
which keeps the request count identical but collapses N results into one
JSON array. For these commands:

- A **single date** returns that day's payload directly, unchanged from
  before ranges existed.
- A **range** returns an array of `{"date": "YYYY-MM-DD", "data": {...}}`,
  ascending, one entry per day inclusive.

```bash
uv run garmin health hrv -30d:today | jq '.data[] | {date, avg: .data.weeklyAvg}'
```

Days Garmin has no data for return `"data": null`. A day whose request fails
returns `"data": null` and an `"error"` string, leaving the rest of the range
intact; the command only fails outright (exit 4) when every day failed.

Ranges are capped at **366 days**, since each day is a separate request to an
undocumented API. Exceeding the cap is a usage error; `--max-days` raises it
deliberately.

### `stats` — Summaries and training status

| Command | Description |
|---------|-------------|
| `stats summary [date]` | Daily user summary (steps, distance, HR, floors, calories, intensity minutes, avg SpO₂, avg respiration, stress, Body Battery) |
| `stats training-status [range]` | Training status (load, load ratio, HRV, focus) over a date or range |
| `stats readiness [range]` | Training readiness score over a date or range |
| `stats records` | Personal records |
| `stats progress <start> <end>` | Progress summary between two dates |
| `stats weekly` | Weekly running volume: total miles, previous week, 4-week avg, longest run, run count |
| `stats race-predictions` | Garmin's race predictions (5K/10K/half/marathon) — Connect API only; the official Personal API 404s these |
| `stats endurance [range]` | Endurance score |
| `stats hill-score [range]` | Hill score |
| `stats lactate-threshold` | Latest running lactate threshold |

### `event` — Calendar events (races)

| Command | Description |
|---------|-------------|
| `event list [--range A:B]` | Calendar events, optionally within a date range |
| `event get <id>` | One event |
| `event create --name N --date D [--type running] [--start HH:MM --tz Zone] [--distance 5 --unit kilometer] [--duration 8:00:00] [--goal-time 25:00] [--location L] [--primary]` | Create an event (stored PRIVATE by Garmin); `--duration` sets a time-based race target instead of a distance |
| `event delete <id>` | Delete an event |

### `ciq` — Connect IQ developer tools

Talks to Garmin's Connect IQ *developer* services (SDK Manager auth,
device definitions, SDK releases) — separate from the Connect APIs above.
The token file is shared with the SDK Manager:
`~/.Garmin/ConnectIQ/token.json`.

The `ciq portal` subgroup covers the developer *portal*
(apps.garmin.com) — listing store apps and publishing new versions
headlessly. Garmin issues no API token for the portal, so it uses the
portal's own session-cookie endpoints: a third Garmin credential,
stored at `~/.Garmin/ConnectIQ/portal_cookie.txt` (or the
`CIQ_PORTAL_COOKIES` env var). The `session` cookie is harvested from a
signed-in browser session and lasts ~15 days.

| Command | Description |
|---------|-------------|
| `ciq auth status` | CIQ login state and token expiries (never token values) |
| `ciq auth exchange --from-url <url>` | Exchange the SSO service ticket from the SDK Manager login redirect for a token |
| `ciq auth refresh` | Renew the access token with the stored refresh token |
| `ciq devices` | List downloadable device definitions (deduped by product, with part numbers) |
| `ciq device-download <product>...` | Download device definitions into `~/.Garmin/ConnectIQ/Devices/` |
| `ciq device-download --manifest manifest.xml` | Download every product a manifest declares |
| `ciq sdks` | List SDK releases, marking installed/current |
| `ciq sdk-download <version> [--set-current]` | Download an SDK into `~/.Garmin/ConnectIQ/Sdks/` |
| `ciq portal status` | Portal cookie state plus a live developer/apps check |
| `ciq portal set-cookie` | Store the portal `session` cookie (secure prompt, never printed) |
| `ciq portal clear-cookie` | Delete the stored portal cookie |
| `ciq portal apps` | List the developer's store apps |
| `ciq portal upload --iq <file> --version <x.y.z> (--app <title> \| --app-id <id>) [--dry-run]` | Validate and publish a new app version through the portal |

### `api` — Raw Connect API access

| Command | Description |
|---------|-------------|
| `api get <path> [--param k=v]` | GET any Connect API path |
| `api post <path> --json '<body>'` | POST with a JSON body |
| `api put <path> --json '<body>'` | PUT with a JSON body |
| `api delete <path>` | DELETE any path |

### `badge` — Badges and challenges

| Command | Description |
|---------|-------------|
| `badge earned [--limit N]` | Recently earned badges (newest first) |
| `badge in-progress` | Badges currently in progress |
| `badge available [--start N] [--limit N]` | Available badge challenges |
| `badge adhoc [--start N] [--limit N]` | Ad-hoc challenges |
| `badge challenges [--start N] [--limit N]` | Completed badge challenges |
| `badge joined [--limit N]` | Badge challenges joined, not yet completed |
| `badge virtual [--limit N]` | Virtual challenges (expeditions) in progress |
| `badge virtual-available [--limit N]` | Expeditions available to join (one active per group) |
| `badge join <uuid>` | Join a challenge (web app's optIn endpoint) |
| `badge leave <uuid>` | Leave a challenge (optOut endpoint) |

### `device` — Devices and sync state

Garmin exposes no server-side force-sync (syncs are initiated by the device or the phone app), so this group reports sync state instead.

| Command | Description |
|---------|-------------|
| `device list` | Registered devices: id, name, serial, firmware, registration date, status |
| `device status` | Last sync timestamp, last-used device (last upload/download), and the pending downlink queue (messages waiting for the next sync, counted by type) |

### `capabilities` — Agent discovery

```bash
uv run garmin capabilities
```

Returns the full command tree + workout JSON schema in a single call. Designed
for agents to discover the available interface without prior knowledge.

## Date Specifications

All date parameters accept:

| Format | Example | Description |
|--------|---------|-------------|
| `YYYY-MM-DD` | `2026-07-21` | Absolute date |
| `today` | — | Current date |
| `yesterday` | — | Current date minus 1 day |
| `-7d` | — | N days ago |
| `+7d` | — | N days from now |
| `start:end` | `-7d:today` | Date range (two date specs separated by `:`) |
| `YYYY-MM-DD:YYYY-MM-DD` | `2026-07-01:2026-07-31` | Absolute range |

## Output Format

### JSON (default)

Compact JSON with no extra whitespace:

```json
{"ok":true,"data":{"results":[{"index":0,"name":"Wk1 Tue"}]}}
```

Error envelopes use stderr and non-zero exit codes:

```json
{"ok":false,"error":{"type":"auth","message":"no cached token"}}
```

### JSON-Pretty

Pass `--format json-pretty` for indented, human-readable JSON:

```bash
uv run garmin --format json-pretty activity list
```

```json
{
  "ok": true,
  "data": [
    {
      "activityName": "Morning Run",
      "startTimeLocal": "2026-07-20 07:30:00",
      "duration": 1800.0
    }
  ]
}
```

### TOON

Pass `--format toon` for compact tabular output (uses `python-toon`):

```bash
uv run garmin --format toon workout validate --json '...'
```

### Slim Projections

By default, commands return slim projections of the data (key fields only).
Pass `--full` to return the complete Garmin API payload:

```bash
uv run garmin --full stats summary today
```

## Exit Codes

| Code | Meaning | JSON envelope |
|------|---------|---------------|
| 0 | Success | `{"ok":true,"data":...}` |
| 1 | Internal error | `{"ok":false,"error":{"type":"internal",...}}` |
| 2 | Usage error | `{"ok":false,"error":{"type":"usage",...}}` |
| 3 | Auth error | `{"ok":false,"error":{"type":"auth",...}}` |
| 4 | API error / partial failure | `{"ok":false,"error":{"type":"api",...}}` |

## Design Philosophy

This CLI was designed from the ground up for **agent-driven consumption**:

1. **Structured envelopes** — every command outputs `{"ok":true,"data":...}` or
   `{"ok":false,"error":{...}}` — no human-formatted text that needs parsing.
2. **Exit codes** — 0 (success), 1 (internal), 2 (usage), 3 (auth), 4 (API).
   Agents check code + envelope to determine next action.
3. **Error types** — errors carry a `type` field (`auth`, `usage`, `api`,
   `internal`) so agents can branch on the class of failure.
4. **Discovery** — `capabilities` returns the full command tree + JSON schema in
   one call. An agent can bootstrap without reading a manual.
5. **Batch semantics** — `workout create` accepts multiple workouts in a single
   call. Individual results surface `ok`/`error` per entry; the top-level
   envelope reflects overall success.
6. **No hidden state** — auth state is filesystem-cached; every command sends
   explicit HTTP requests to Garmin. No daemons, no databases, no surprise
   state.
7. **Single binary** — `uv sync` + environment variables + `uv run garmin`.
   Nothing to install globally.

## Claude Code Skill

A Claude Code skill ships with this repo at
[`skills/garmin-connect/SKILL.md`](skills/garmin-connect/SKILL.md). It
documents every command, flag, date spec, exit code, and common recipe so an
agent can drive the CLI without trial and error.

Install it by linking the skill directory into your skills path:

```bash
ln -s "$PWD/skills/garmin-connect" ~/.claude/skills/garmin-connect
```

The skill lives here rather than in its own repo so that a change to a flag
or output shape and the doc update land in the same commit. Its `version`
frontmatter tracks `project.version` in `pyproject.toml`.

## Development

```bash
uv sync --dev
uv run pytest -v
```
