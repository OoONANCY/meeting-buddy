# LiveKit + Anam + Grok Meeting Agent

This folder replaces the existing direct Anam embed flow with a LiveKit-centered architecture that keeps Recall.ai for external meeting join while moving the agent brain, tools, retrieval, and reasoning into your own worker.

## Architecture

1. Your backend receives a Zoom, Google Meet, or Teams link.
2. `utils/trigger_agent.py` creates an ephemeral LiveKit room and dispatches the LiveKit worker.
3. Your backend creates a Recall bot with `output_media.camera.kind = "webpage"` pointing to `bridge.html`.
4. `bridge.html` connects to the LiveKit room, publishes Recall's meeting audio into LiveKit, and renders the avatar's remote audio/video.
5. `agent.py` runs the conversational agent with:
   - xAI Grok Voice Agent API for the default realtime voice path
   - optional Deepgram + Grok + TTS pipeline fallback
   - Anam for the lip-synced avatar
   - Chroma + sentence-transformers for local RAG
6. The avatar video/audio comes back through Recall into the external meeting.

## Folder layout

```text
livekit-anam-grok-agent/
├── agent.py
├── bridge.html
├── requirements.txt
├── .env.example
├── docker-compose.yml
├── README.md
├── knowledge_base/
├── tools/
└── utils/
```

## 30-minute setup

### 1. Install dependencies

Using `uv`:

```bash
cd livekit-anam-grok-agent
uv venv
source .venv/bin/activate
uv pip install -r requirements.txt
```

Using `pip`:

```bash
cd livekit-anam-grok-agent
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
```

Fill in:

- `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`
- `ANAM_API_KEY`, `ANAM_AVATAR_ID`
- `XAI_API_KEY`
- `VOICE_MODE=xai_realtime` for the lowest-latency xAI voice path
- `DEEPGRAM_API_KEY` only if you use `VOICE_MODE=pipeline`
- `VOICE_PROVIDER=xai` or `VOICE_PROVIDER=elevenlabs` only if you use `VOICE_MODE=pipeline`
- `ELEVEN_API_KEY` and `ELEVENLABS_VOICE_ID` if you use ElevenLabs
- `RECALL_API_KEY`
- `RECALL_REGION=ap-northeast-1`
- `BRIDGE_BASE_URL` pointing to a public HTTPS URL serving `bridge.html`

### 3. Add knowledge base files

Copy `.txt`, `.md`, and `.pdf` files into [knowledge_base](./knowledge_base). The current project KB folder is already mirrored here.

### 4. Ingest the knowledge base

```bash
python utils/kb_ingest.py --kb-dir knowledge_base --persist-dir .chroma --force
```

### 5. Serve `bridge.html`

Any static host works. For local smoke tests:

```bash
python3 -m http.server 8080
```

Then set:

```bash
BRIDGE_BASE_URL=https://your-public-host/bridge.html
```

### 6. Run the LiveKit worker

Local dev:

```bash
python agent.py dev
```

Production worker:

```bash
python agent.py start
```

### 7. Launch a meeting

```bash
python utils/trigger_agent.py \
  --meeting-url "https://meet.google.com/abc-defg-hij" \
  --bot-name "Meeting Assistant" \
  --meeting-title "Customer sync"
```

That prints:

- the ephemeral `room_name`
- the signed `bridge_url`
- the Recall payload snippet

## Recall integration

This is the exact shape to use in your Recall create-bot call:

```python
from utils.trigger_agent import launch

launch_result = await launch(
    meeting_url=meeting_url,
    bot_name="Meeting Assistant",
    meeting_title="Customer sync",
)

recall_payload = {
    "meeting_url": meeting_url,
    "bot_name": "Meeting Assistant",
    "output_media": {
        "camera": {
            "kind": "webpage",
            "config": {
                "url": launch_result.bridge_url,
            },
        },
    },
    "variant": {
        "zoom": "web_4_core",
        "google_meet": "web_4_core",
        "microsoft_teams": "web_4_core",
    },
}
```

If you want the helper to create the Recall bot too:

```bash
python utils/trigger_agent.py \
  --meeting-url "https://zoom.us/j/123456789" \
  --meeting-title "Exec review" \
  --create-recall-bot
```

## Agent behavior

`agent.py` does four important things:

1. Loads the meeting metadata passed in via LiveKit dispatch.
2. Ingests the local knowledge base into Chroma if the collection is empty.
3. Starts a LiveKit `AgentSession` with xAI realtime voice by default, or a configurable STT/LLM/TTS fallback when `VOICE_MODE=pipeline`.
4. Starts an Anam `AvatarSession` so the speech output is published as a lip-synced avatar track.

### Voice stability

The agent speaks through this chain:

```text
Default:
Meeting audio -> xAI realtime voice model -> Anam data-stream input -> Anam avatar audio/video -> bridge page -> Recall meeting

Fallback pipeline:
Meeting audio -> Deepgram STT -> Grok responses LLM -> TTS audio -> Anam data-stream input -> Anam avatar audio/video -> bridge page -> Recall meeting
```

For the most natural xAI-only conversation, use `VOICE_MODE=xai_realtime`. This avoids the separate STT -> LLM -> TTS cascade and lets Grok Voice Agent API handle speech, latency, and turn detection in one realtime stream. The fallback xAI TTS path still buffers text to sentence-sized chunks before sending it to xAI.

Useful tuning knobs:

```bash
VOICE_MODE=xai_realtime
XAI_REALTIME_MODEL=grok-voice-fast-1.0
XAI_REALTIME_VOICE=Ara
XAI_REALTIME_VAD_THRESHOLD=0.55
XAI_REALTIME_SILENCE_DURATION_MS=350
XAI_REALTIME_INTERRUPT_RESPONSE=false
```

Fallback pipeline knobs:

```bash
VOICE_MODE=pipeline
VOICE_PROVIDER=xai
XAI_TTS_VOICE=ara
XAI_TTS_TOKENIZER=sentence
XAI_TTS_MIN_SENTENCE_CHARS=36
```

Recall Output Media should use at least `web_4_core` for this bridge:

```bash
RECALL_OUTPUT_MEDIA_VARIANT=web_4_core
```

### Built-in tools

- `search_knowledge_base(query)` returns ranked semantic matches with source metadata.
- `create_meeting_note(summary, action_items, title=None)` writes a Markdown note into `meeting_notes/`.

## Bridge page behavior

`bridge.html` is intentionally minimal:

- connects to the LiveKit room using a short-lived token
- captures Recall's meeting audio through `getUserMedia()`
- publishes that audio into LiveKit as `meeting-audio`
- subscribes to the avatar's remote video/audio tracks
- renders the avatar full-screen for Recall to stream into the meeting
- retries on disconnect with exponential backoff
- enables browser echo cancellation and noise suppression by default so avatar audio is less likely to be fed back into the agent

Bridge audio capture can be overridden with query parameters:

```text
?echoCancellation=0&noiseSuppression=0&autoGainControl=1
```

No custom meeting UI is introduced.

## Deployment notes

### LiveKit

- Use LiveKit Cloud for room lifecycle and agent dispatch.
- Keep `empty_timeout` short for ephemeral rooms. `trigger_agent.py` defaults to 10 minutes.
- Pin one worker deployment per region close to Recall and Anam for latency.

### Static bridge hosting

- Serve `bridge.html` behind HTTPS.
- Use a stable URL. The per-meeting auth should be in the signed LiveKit token, not in the path.
- Keep bridge tokens short-lived and scoped to a single room.

### Concurrency and reliability

- Start with one avatar session per worker process until you have measured Anam concurrency limits.
- Keep `max_participants` low in ephemeral rooms.
- Emit Recall webhooks and LiveKit logs into the same observability stack.
- Plan for realistic end-to-end latency around 2 to 4 seconds.
- If the avatar fails, the bridge still stays connected; add a voice-only fallback in your backend if needed.

### Cost controls

- Use short room TTLs.
- Reuse the Chroma index across meetings.
- Track xAI token usage, Anam session minutes, Deepgram audio minutes, and Recall bot minutes separately.

## Suggested production wiring

Recommended sequence in your existing backend:

1. Receive external meeting URL.
2. Call `launch()` from `utils/trigger_agent.py`.
3. Store `room_name`, `dispatch_id`, and Recall bot ID together.
4. Create the Recall bot using the returned `bridge_url`.
5. Listen for Recall bot status webhooks.
6. On meeting end, delete the room and persist notes/transcripts.

## Testing checklist

1. Run the worker locally.
2. Open the generated `bridge_url` in a browser and confirm the page connects to LiveKit.
3. Confirm the browser publishes an audio track named `meeting-audio`.
4. Confirm the avatar video appears once the agent speaks.
5. Create a Recall bot pointed at the same `bridge_url`.
6. Join a real Meet or Zoom and verify two-way conversation.
7. Ask a KB-specific question and confirm `search_knowledge_base` is used.
8. Ask the assistant to save a note and confirm a file appears in `meeting_notes/`.

## Migration checklist

Use this to replace the current `pikastreaming_videomeeting.py` flow:

1. Keep Recall.ai for meeting join and meeting lifecycle.
2. Stop creating direct Anam output media pages per meeting.
3. Host `livekit-anam-grok-agent/bridge.html` at a stable HTTPS URL.
4. Replace the old join path with `utils/trigger_agent.launch()`.
5. Update Recall bot creation to use `output_media.camera.kind = "webpage"`.
6. Move your meeting intelligence into `agent.py` tools and prompts.
7. Copy any real KB documents into `livekit-anam-grok-agent/knowledge_base/`.
8. Migrate post-call note generation into `create_meeting_note` or keep your existing post-processing pipeline.
9. Add cleanup logic for Recall bot completion, LiveKit room deletion, and note persistence.
10. Run one real external-meeting test per provider: Meet, Zoom, Teams.
