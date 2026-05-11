# Recall-HeyGenVideoAgent

This repository now uses the LiveKit-based meeting agent in [livekit-anam-grok-agent](./livekit-anam-grok-agent/).

## Active project

- [livekit-anam-grok-agent/README.md](./livekit-anam-grok-agent/README.md) contains setup, testing, deployment, and migration notes.

## Current scope

- Recall.ai joins external Google Meet, Zoom, and Teams meetings.
- LiveKit hosts the agent session and media routing.
- Anam publishes the lifelike avatar into the LiveKit room.
- xAI Grok handles reasoning and tool use.
- ChromaDB stores the local knowledge base for retrieval.

## Repo layout

- `livekit-anam-grok-agent/`: active implementation
- `identity/`: avatar assets
- `knowledge_base/`: legacy top-level KB placeholder
- `notes/`: meeting notes and transcripts
