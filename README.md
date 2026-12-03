# garmin-mcp

A read-only [Model Context Protocol](https://modelcontextprotocol.io) server that gives
Claude athlete-focused access to Garmin Connect data — readiness, sleep, workouts, lap
splits, weekly load and fitness predictions.

Python · FastMCP · stdio transport · ~480 lines of source.

---

## What it is

A single local Python process that speaks MCP over stdin/stdout. Claude Desktop spawns
it as a child process and talks down the pipe. It exposes six tools shaped around
**athlete questions, not Garmin endpoints**.

Three things it deliberately is *not*:

- **Not a Garmin product.** Garmin does not run an MCP server. `python-garminconnect`
  is an ordinary library calling a reverse-engineered, unofficial endpoint set.
- **Not a web service.** No HTTP listener, no port, no container.
- **Not write-capable.** Every tool is a read. Nothing here can modify, upload or
  delete anything in your Garmin account.

## Architecture

```
Claude Desktop  (MCP host + client)
      |  MCP over stdio  (JSON-RPC: tools/list, tools/call)
garmin-mcp      (FastMCP server — one local Python process)
      |  plain Python function calls
python-garminconnect  (login, OAuth token refresh, endpoint wrappers)
      |  HTTPS + OAuth bearer tokens
Garmin Connect cloud
```

## The six tools

| Tool | Params | Returns |
|---|---|---|
| `get_readiness_snapshot` | `day` | Readiness score + level + feedback, recovery hours, acute load, HRV vs balanced baseline, body battery, resting HR, stress, steps |
| `get_sleep_summary` | `day` | Sleep score, total, deep/light/REM/awake, overnight HRV, resting HR |
| `get_recent_activities` | `limit` (1–20), `activity_type` | Per workout: id, name, type, start, distance, duration, pace *or* speed, avg/max HR, elevation, calories, training effect |
| `get_activity_breakdown` | `activity_id` | Per-lap distance/duration/pace/HR (capped at 60) and time + % in each HR zone |
| `get_weekly_training_summary` | `weeks` (1–12) | Monday-start weeks, newest first: sessions, distance, duration, elevation, avg HR, sport mix, % distance change vs previous week |
| `get_fitness_and_race_predictions` | none | VO₂ max, training-status phrase, predicted 5K / 10K / half / marathon |

`get_readiness_snapshot` fans out to **four** Garmin endpoints and returns one object.
A naive design would expose twelve one-to-one endpoint wrappers and force the model
into four sequential round-trips.

## Setup

```bash
# 1. Install
uv sync

# 2. Authenticate once (email, password, MFA if enabled)
uv run garmin-mcp-login
ls ~/.garminconnect        # oauth1_token.json, oauth2_token.json

# 3. Verify with the MCP Inspector before wiring into Claude
npx @modelcontextprotocol/inspector uv run garmin-mcp
```

### Register with Claude Desktop

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%/Claude/claude_desktop_config.json`

```json
{
  "mcpServers": {
    "garmin": {
      "command": "uv",
      "args": ["run", "--directory", "/ABSOLUTE/PATH/TO/garmin-mcp", "garmin-mcp"]
    }
  }
}
```

Restart Claude Desktop fully — it only reads this file at launch. The path must be
absolute: the subprocess does not inherit your shell's working directory.

## Tests

```bash
python -m unittest discover -s tests -v
```

24 tests, zero mocks, zero credentials, instant. Because `utils.py` is pure, the tests
just assert on dicts. The network layer is intentionally untested — it is ~40 lines of
delegation to a third-party library, and mocking it would test the mock.

One test sweeps every summariser against malformed payloads (`None`, `[]`, `""`,
present-but-null keys, the wrong list-vs-dict wrapper) and asserts none of them raise.
Against an undocumented API that is the failure mode that actually bites.

## Benchmarks

```bash
uv run python benchmarks/measure.py
uv run python benchmarks/measure.py --activity-id 1234567890
```

Fetches each endpoint, persists the raw capture to `benchmarks/raw/`, runs it through
its summariser, and reports bytes and tokens before and after. Byte figures are exact;
token figures use tiktoken's `cl100k_base` as a labelled proxy, because Claude's
tokenizer is not published.

## Design decisions

| Decision | Why |
|---|---|
| Separate login binary | Server never handles a password; MFA gets a real TTY |
| Lazy singleton client | Fast startup, one auth for the whole process lifetime |
| All logging to stderr | stdout is the JSON-RPC channel — a `print` corrupts the stream |
| Per-section error capture | One dead endpoint degrades one field, not the whole tool |
| Auth errors re-raised | "Logged out" is global and must not masquerade as missing data |
| Clamped `limit` / `weeks` | Models ask for absurd numbers; the server decides the ceiling |
| Dependency upper bounds | `mcp` 2.x renames FastMCP; `garminconnect` wraps an unofficial API |
| Pure `utils.py` | Mock-free tests, trivial benchmarking, reusable outside MCP |
| Tools shaped around questions | One call answers "can I train today?" instead of four |
| `compact()` everywhere | Absent beats null — nulls invite hallucination |
| `first_item()` / `as_list()` | The unofficial API wraps collections inconsistently; the quirk is handled in two places, not sprinkled through eleven summarisers |

## Known risks

1. The Garmin API is unofficial and can change without notice — the upper-bounded
   dependency and the `or {}` defensive chains are the mitigation.
2. Tokens expire; the server surfaces a clear "run `garmin-mcp-login` again" message
   rather than failing silently.
3. The client is cached for the process lifetime, so a token that expires mid-session
   needs a Claude Desktop restart.
4. `~/.garminconnect` holds live OAuth tokens — treat it like a credential file and
   never commit it.

## Project layout

```
garmin-mcp/
├── pyproject.toml          # deps, console entry points, hatchling build
├── README.md
├── src/garmin_mcp/
│   ├── client.py           # token loading + lazy singleton client
│   ├── login.py            # one-time interactive login, MFA, token dump
│   ├── server.py           # FastMCP app: the six tools
│   └── utils.py            # pure summarise/format helpers — no network
├── tests/test_utils.py
└── benchmarks/measure.py
```

Over half the source is pure functions in `utils.py`. The I/O surface is tiny and the
logic-heavy part is network-free — which is exactly why the test file needs no mocks,
no fixtures and no credentials.

---

**The transferable lesson.** An MCP server is not an API proxy. Its job is to shape a
machine-oriented API into question-shaped tools and token-efficient answers. The thin
I/O layer is the boring part; the summarisation layer — pure, tested, measured — is the
product.
