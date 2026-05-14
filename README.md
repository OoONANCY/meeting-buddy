# Anam Recall Avatar Service

FastAPI backend for sending an Anam.ai avatar into Google Meet, Zoom, or Microsoft Teams using Recall.ai meeting bots.

## Approach

This service uses the same integration pattern exposed by Anam's official MCP meeting-avatar tools, but calls the APIs directly:

1. Create a short-lived Anam session token on the server.
2. Build an Anam hosted meet page URL: `https://meet.anam.ai/?token=...`.
3. Create a Recall bot whose `output_media.camera` renders that page.
4. Recall joins the meeting and streams the rendered avatar page as the bot camera/audio.

Direct API calls are cleaner for a backend service than running MCP internally: responses stay typed JSON, errors are explicit, and the service avoids MCP client/runtime coupling.

## Setup

Create a virtual environment and install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Create `.env`:

```bash
cp .env.example .env
```

Set the required values:

```env
ANAM_API_KEY=...
RECALL_API_KEY=...
```

Recall API keys are region-specific. Set `RECALL_API_URL` to match your workspace, for example:

```env
RECALL_API_URL=https://us-west-2.recall.ai/api/v1
```

If you want to `source .env` from your shell for manual `curl` testing, quote values that contain spaces, especially `ANAM_DEFAULT_SYSTEM_PROMPT`.

## Run

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Docker:

```bash
docker compose up --build
```

Optional Recall bot variant:

```env
RECALL_BOT_VARIANT=web_4_core
```

Leave it unset unless you specifically need a larger bot for output-media rendering. Some workspaces are more reliable with Recall's default variant.

Optional Anam meeting behavior for ephemeral personas:

```env
ANAM_WAKE_GATE_ENABLED=true
ANAM_WAKE_PHRASES="hey sia,hey see yeah,a see yeah"
ANAM_SKIP_TURN_TOOL_ID=
ANAM_MAX_SESSION_LENGTH_SECONDS=1800
ANAM_SKIP_GREETING=true
ANAM_SILENCE_BEFORE_SESSION_END_SECONDS=1800
```

`ANAM_SKIP_TURN_TOOL_ID` is optional but recommended for strict silence. Fetch
Anam system tools with `GET /v1/tools`, then use the ID for the `skip_turn`
tool. If you use an existing `persona_id`, configure the wake phrase prompt,
`skip_turn` tool, greeting, and voice detection settings on that persona in
Anam Lab or via the Anam persona API.

Optional web page settings:

```env
CORS_ALLOWED_ORIGINS=
ANAM_WEB_ACCESS_TOKEN=
ANAM_WEB_PERSONA_ID=3859d728-371f-4d5a-a2a1-2739630d59d9
ANAM_WEB_BOT_NAME=Sia
```

The app serves a browser control page at `http://localhost:8000/`. If
`ANAM_WEB_ACCESS_TOKEN` is set, the page must send that value as an
`X-Access-Token` header. The built-in page stores the token in browser local
storage after you enter it.

Set `CORS_ALLOWED_ORIGINS` only when hosting the web page on a separate domain,
for example:

```env
CORS_ALLOWED_ORIGINS=https://your-frontend.example.com
```

For production, set `ANAM_WEB_ACCESS_TOKEN` to a strong random value. Without
it, anyone who can reach the API can create Recall bots.

## API Examples

Health:

```bash
curl http://localhost:8000/health
```

Add an avatar to Google Meet using default Anam avatar/voice/LLM:

```bash
curl -X POST http://localhost:8000/api/v1/meetings/add-avatar \
  -H "Content-Type: application/json" \
  -d '{
    "meeting_url": "https://meet.google.com/abc-defg-hij",
    "bot_name": "Anam Avatar"
  }'
```

Use an existing Anam persona:

```bash
curl -X POST http://localhost:8000/api/v1/meetings/add-avatar \
  -H "Content-Type: application/json" \
  -d '{
    "meeting_url": "https://meet.google.com/abc-defg-hij",
    "persona_id": "your-persona-id",
    "bot_name": "Support Agent"
  }'
```

Use an ephemeral persona configuration:

```bash
curl -X POST http://localhost:8000/api/v1/meetings/add-avatar \
  -H "Content-Type: application/json" \
  -d '{
    "meeting_url": "https://meet.google.com/abc-defg-hij",
    "avatar_id": "30fa96d0-26c4-4e55-94a0-517025942e18",
    "voice_id": "6bfbe25a-979d-40f3-a92b-5394170af54b",
    "llm_id": "7736a22f-2d79-4720-952c-25fdca55ad40",
    "system_prompt": "You are a concise product specialist. Keep responses under 45 words.",
    "bot_name": "Product Agent"
  }'
```

Check status:

```bash
curl http://localhost:8000/api/v1/meetings/BOT_ID/status
```

List active bots tracked by this process:

```bash
curl http://localhost:8000/api/v1/meetings
```

Remove avatar from the meeting:

```bash
curl -X DELETE http://localhost:8000/api/v1/meetings/BOT_ID
```

Join using the web-page endpoint. This endpoint only needs the meeting URL and
uses `ANAM_WEB_PERSONA_ID` / `ANAM_WEB_BOT_NAME` from the server environment:

```bash
curl -X POST http://localhost:8000/api/v1/meetings/join \
  -H "Content-Type: application/json" \
  -d '{
    "meeting_url": "https://meet.google.com/abc-defg-hij"
  }'
```

If `ANAM_WEB_ACCESS_TOKEN` is set:

```bash
curl -X POST http://localhost:8000/api/v1/meetings/join \
  -H "Content-Type: application/json" \
  -H "X-Access-Token: your-token" \
  -d '{
    "meeting_url": "https://meet.google.com/abc-defg-hij"
  }'
```

## Deployment

The included `Dockerfile` runs the FastAPI app and respects the `PORT`
environment variable used by hosts such as Google Cloud Run.

Minimum production environment:

```env
ANAM_API_KEY=...
RECALL_API_KEY=...
RECALL_API_URL=https://your-recall-region.recall.ai/api/v1
MEET_PAGE_URL=https://meet.anam.ai
ANAM_WEB_ACCESS_TOKEN=use-a-strong-random-token
ANAM_WEB_PERSONA_ID=3859d728-371f-4d5a-a2a1-2739630d59d9
ANAM_WEB_BOT_NAME=Sia
```

Deploy the container, open the service URL in a browser, enter the access token
if configured, paste a meeting URL, and click **Join Meeting**. Use **Remove
Bot** to call the backend delete endpoint and ask Recall to leave the meeting.

## Google Meet Notes

The bot may enter the Google Meet waiting room. A host or participant with permission must admit it before the avatar can join and speak.

Some Google Meet bot display names can be controlled by the authenticated meeting account rather than `bot_name`; this is platform behavior from Recall/Google Meet, not this service.

## Operational Notes

Active bot metadata is stored in memory. Use Redis or a database before running multiple API instances.

The service does not store or return Anam session tokens. Tokens are embedded only in the Recall output media URL sent to Recall.

If you add Recall dashboard webhooks later, verify Recall webhook signatures using the workspace verification secret before accepting events.
