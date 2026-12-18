#!/usr/bin/env python3
"""Small web server and Hindsight API bridge for the Lumen study coach."""

from __future__ import annotations

import json
import os
import re
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote


ROOT = Path(__file__).parent
MEMORY_FILE = ROOT / "memories.json"
MEMORY_LOCK = threading.Lock()
HINDSIGHT_URL = os.environ.get("HINDSIGHT_URL", "").rstrip("/")
HINDSIGHT_API_KEY = os.environ.get("HINDSIGHT_API_KEY", "")
BANK_ID = os.environ.get("HINDSIGHT_BANK_ID", "lumen-study-coach")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")


def hindsight_request(path: str, payload: dict) -> dict:
    headers = {"Content-Type": "application/json"}
    if HINDSIGHT_API_KEY:
        headers["Authorization"] = f"Bearer {HINDSIGHT_API_KEY}"
    request = urllib.request.Request(
        f"{HINDSIGHT_URL}{path}",
        data=json.dumps(payload).encode(),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:500]
        raise RuntimeError(f"Hindsight returned HTTP {error.code}: {detail}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise RuntimeError(f"Could not reach Hindsight: {error}") from error


def local_memories() -> list[dict]:
    try:
        return json.loads(MEMORY_FILE.read_text())
    except FileNotFoundError:
        return []


def retain_local(text: str) -> None:
    with MEMORY_LOCK:
        memories = local_memories()
        memories.append(
            {
                "text": text,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        MEMORY_FILE.write_text(json.dumps(memories[-300:], indent=2))


def make_reply(message: str, subject: str, memories: list[str]) -> str:
    lower = message.lower()
    context = " ".join(memories).lower()
    prefers_examples = any(
        word in context for word in ("example", "visual", "analogy", "step-by-step")
    )
    if any(word in lower for word in ("quiz", "test me", "practice")):
        response = (
            f"Let’s practice {subject}. Here’s one to try: explain the core idea in "
            "your own words, then give one example. I’ll use your answer to choose "
            "what we review next."
        )
    elif any(word in lower for word in ("confus", "don't understand", "hard", "stuck")):
        response = (
            f"No problem—let’s make {subject} smaller. Start with the one idea that "
            "feels least clear, and we’ll work through it one step at a time."
        )
    elif prefers_examples:
        response = (
            f"Let’s connect {subject} to an example first, then build the rule from "
            "what you notice. What part would you like to tackle?"
        )
    else:
        response = (
            f"Let’s work on {subject} together. Tell me what you already know, and "
            "I’ll tailor the next explanation to your level."
        )
    if memories:
        response += " I’ve also brought forward what you shared in earlier sessions."
    return response


def ai_reply(message: str, subject: str, memories: list[str]) -> str:
    if not OPENAI_API_KEY:
        return make_reply(message, subject, memories)
    prompt = (
        "You are Lumen, a warm adaptive study coach. Help the student learn actively "
        "with a concise, accurate response. Use recalled learning preferences and "
        "past session notes to personalize your teaching. Never claim a memory that "
        "isn't in the supplied notes.\n\n"
        f"Subject: {subject}\n"
        f"Recalled notes:\n{chr(10).join(memories) if memories else 'No prior notes.'}\n\n"
        f"Student: {message}"
    )
    request = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(
            {
                "model": OPENAI_MODEL,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.6,
                "max_tokens": 250,
            }
        ).encode(),
        headers={
            "Authorization": f"Bearer {OPENAI_API_KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.loads(response.read().decode())
        return data["choices"][0]["message"]["content"].strip()
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:500]
        raise RuntimeError(f"AI provider returned HTTP {error.code}: {detail}") from error
    except (urllib.error.URLError, TimeoutError, KeyError, IndexError, TypeError) as error:
        raise RuntimeError(f"Could not generate a tutor response: {error}") from error


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status: int, value: dict) -> None:
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/api/status":
            connected = False
            if HINDSIGHT_URL:
                try:
                    request = urllib.request.Request(f"{HINDSIGHT_URL}/health")
                    if HINDSIGHT_API_KEY:
                        request.add_header("Authorization", f"Bearer {HINDSIGHT_API_KEY}")
                    with urllib.request.urlopen(request, timeout=3) as response:
                        connected = response.status < 400
                except (urllib.error.URLError, TimeoutError):
                    connected = False
            self.send_json(
                200,
                {
                    "mode": "hindsight" if connected else ("hindsight-unavailable" if HINDSIGHT_URL else "local"),
                    "bank": BANK_ID if connected else None,
                },
            )
            return

        relative = "index.html" if self.path in ("/", "/index.html") else self.path.lstrip("/")
        if re.search(r"(^|/)\.\.(/|$)", relative):
            self.send_error(404)
            return
        path = ROOT / relative
        if not path.is_file():
            self.send_error(404)
            return
        content_types = {
            ".html": "text/html; charset=utf-8",
            ".svg": "image/svg+xml",
            ".js": "text/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
        }
        content_type = content_types.get(path.suffix, "text/plain; charset=utf-8")
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        if self.path != "/api/learn":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 16_000:
                self.send_json(413, {"error": "Message is too long."})
                return
            payload = json.loads(self.rfile.read(length))
            message = str(payload.get("message", "")).strip()
            subject = str(payload.get("subject", "your study topic")).strip()[:100]
            if not message or len(message) > 2_000:
                self.send_json(400, {"error": "Enter a message between 1 and 2,000 characters."})
                return

            if HINDSIGHT_URL:
                bank = quote(BANK_ID, safe="")
                prefix = f"/v1/default/banks/{bank}/memories"
                recalled = hindsight_request(
                    f"{prefix}/recall",
                    {"query": f"{subject}: {message}", "budget": "low", "max_tokens": 500},
                )
                memories = [
                    item.get("text", "")
                    for item in recalled.get("results", [])
                    if isinstance(item, dict) and item.get("text")
                ]
                reply = ai_reply(message, subject, memories)
                hindsight_request(
                    prefix,
                    {
                        "items": [
                            {
                                "content": f"Student said: {message}\nTutor replied: {reply}",
                                "context": "Lumen adaptive study coach",
                                "metadata": {"subject": subject},
                            }
                        ],
                        "async": True,
                    },
                )
                mode = "hindsight"
            else:
                memories = [item["text"] for item in local_memories()[-20:]]
                reply = ai_reply(message, subject, memories)
                retain_local(f"Subject: {subject}. Student said: {message}")
                mode = "local"

            self.send_json(200, {"reply": reply, "memories_used": len(memories), "mode": mode})
        except (ValueError, json.JSONDecodeError):
            self.send_json(400, {"error": "Request body must be valid JSON."})
        except RuntimeError as error:
            self.send_json(502, {"error": str(error)})
        except Exception as error:
            self.send_json(500, {"error": f"Study coach error: {error}"})

    def log_message(self, format: str, *args: object) -> None:
        print(f"[lumen] {self.address_string()} - {format % args}")


if __name__ == "__main__":
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    print(f"Lumen study coach running on http://{host}:{port}")
    ThreadingHTTPServer((host, port), Handler).serve_forever()
