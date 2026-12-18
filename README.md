# Lumen — an adaptive study coach with Hindsight

Lumen is a runnable hackathon demo of a study buddy that carries learning preferences between sessions. It recalls relevant memories before responding and writes each new exchange back to Hindsight.

## Run locally

```bash
python3 server.py
```

Open [http://localhost:8000](http://localhost:8000). Without Hindsight settings, Lumen runs in local demo mode and stores memories in `memories.json` and the browser's local storage.

## Connect Hindsight

Set the Hindsight API endpoint and (if required) a bearer token before starting the server:

```bash
export HINDSIGHT_URL="http://localhost:8888"
export HINDSIGHT_API_KEY="your-api-token"
export HINDSIGHT_BANK_ID="lumen-study-coach"
export OPENAI_API_KEY="your-model-api-key"
export OPENAI_MODEL="gpt-4o-mini"
python3 server.py
```

`HINDSIGHT_API_KEY` is optional for deployments that don't require authentication. The server calls Hindsight's recall endpoint before each response and retains the new conversation via the memories endpoint. When `OPENAI_API_KEY` is configured, recalled notes are included in a server-side model request to generate the tutor response. Without it, a small deterministic tutor response keeps the memory loop runnable without model credentials. Credentials stay on the server and are never sent to the browser.

## Try the memory loop

1. Ask the tutor for an example-first explanation, or share a preference such as “I learn best with real-world examples.”
2. Send another message; Lumen recalls the prior learning context before replying.
3. Refresh the page to see the conversation persist in the browser. With Hindsight configured, the memory itself is retained in the selected bank.

The UI displays local demo memory when no Hindsight service is configured, and reports Hindsight request failures rather than silently pretending a memory was saved.
