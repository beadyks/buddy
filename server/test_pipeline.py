"""
Checkpoint 9 — Core pipeline validation tests.

Verifies:
  1. Full voice loop: STT → chat (Ollama) → TTS → session saved to SQLite
  2. Display state transitions: listening, thinking, speaking
  3. Session persisted to SQLite after each exchange

Uses FastAPI TestClient with real in-memory SQLite.
External binaries (whisper.cpp, piper, ollama) are replaced by env-var
overrides so the tests run without those tools installed.
"""

import json
import os
import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

# ---------------------------------------------------------------------------
# Patch env vars BEFORE importing the app so modules pick them up
# ---------------------------------------------------------------------------
os.environ.setdefault("DB_PATH", ":memory:")

from database import init_db  # noqa: E402
from main import app  # noqa: E402

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    proficiency_level INTEGER DEFAULT 1,
    preferred_personality TEXT DEFAULT 'friend',
    total_sessions INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT,
    personality TEXT,
    session_type TEXT,
    messages TEXT,
    started_at TIMESTAMP,
    ended_at TIMESTAMP
);
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    user_id TEXT,
    filename TEXT,
    doc_type TEXT,
    extracted_text TEXT,
    uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

# Use a named shared-cache URI so the same in-memory DB is reachable from any thread
_TEST_DB_URI = "file:testdb?mode=memory&cache=shared"


def _make_test_conn() -> sqlite3.Connection:
    """Open a connection to the shared in-memory test DB (thread-safe)."""
    conn = sqlite3.connect(_TEST_DB_URI, uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@pytest.fixture()
def db():
    """
    Fresh shared in-memory SQLite DB.
    Uses a named URI so connections from any thread see the same data.
    """
    # Bootstrap the schema via a dedicated connection
    setup_conn = _make_test_conn()
    setup_conn.executescript(_SCHEMA)
    setup_conn.commit()
    # Keep this connection open for the test to query results directly
    yield setup_conn
    # Tear down: drop all tables so the next test starts clean
    setup_conn.executescript(
        "DROP TABLE IF EXISTS documents; DROP TABLE IF EXISTS sessions; DROP TABLE IF EXISTS users;"
    )
    setup_conn.commit()
    setup_conn.close()


@pytest.fixture()
def client(db, monkeypatch):
    """
    TestClient with:
      - get_db() patched to return a new thread-safe connection to the shared in-memory DB
      - _call_ollama patched to return a deterministic reply
      - stt.transcribe_audio patched to return a fixed transcript
      - tts.synthesize_speech patched to return fake PCM bytes
    """
    # Each call to get_db() opens a fresh connection to the shared in-memory URI
    monkeypatch.setattr("main.get_db", _make_test_conn)

    # Patch Ollama so tests don't need the binary
    monkeypatch.setattr(
        "llm._call_ollama",
        lambda system_prompt, history: "Hello! That sounds great. [Correction: use 'went' not 'go']",
    )

    # Patch STT so tests don't need whisper.cpp
    monkeypatch.setattr(
        "stt.transcribe_audio",
        lambda audio_bytes: "I go to the store yesterday",
    )

    # Patch TTS so tests don't need piper
    monkeypatch.setattr(
        "tts.synthesize_speech",
        lambda text, voice="en_US-lessac-medium": (b"\x00\x01" * 100, False),
    )

    with TestClient(app) as c:
        yield c


# ---------------------------------------------------------------------------
# 1. Full voice loop: STT → chat → TTS → session saved to SQLite
# ---------------------------------------------------------------------------

def test_stt_returns_transcript(client):
    """STT endpoint returns a non-empty transcript for non-silent audio."""
    fake_pcm = b"\x10\x20" * 512  # non-silent fake PCM
    resp = client.post(
        "/api/stt",
        files={"audio": ("audio.wav", fake_pcm, "audio/wav")},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "transcript" in data
    assert isinstance(data["transcript"], str)
    assert len(data["transcript"]) > 0


def test_chat_returns_reply_and_corrections(client, db):
    """
    Chat endpoint returns a reply with corrections and persists the session
    to SQLite after the exchange.
    """
    session_id = str(uuid.uuid4())
    resp = client.post(
        "/api/chat",
        json={
            "session_id": session_id,
            "personality": "friend",
            "message": "I go to the store yesterday",
            "proficiency_level": 2,
        },
    )
    assert resp.status_code == 200
    data = resp.json()

    # Reply must be non-empty
    assert data["reply"], "reply should not be empty"

    # Corrections list must be present (may be empty list)
    assert "corrections" in data
    assert isinstance(data["corrections"], list)

    # At least one correction detected from the patched reply
    assert len(data["corrections"]) > 0, "expected at least one correction"

    # Session must be persisted to SQLite
    row = db.execute(
        "SELECT messages, personality FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()
    assert row is not None, "session not saved to SQLite after chat exchange"

    messages = json.loads(row["messages"])
    assert len(messages) == 2, "expected user + assistant messages in history"
    assert messages[0]["role"] == "user"
    assert messages[1]["role"] == "assistant"


def test_tts_returns_pcm_bytes(client):
    """TTS endpoint returns raw PCM bytes for non-empty text."""
    resp = client.post(
        "/api/tts",
        json={"text": "Hello, how are you today?", "voice": "en_US-lessac-medium"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/octet-stream"
    assert len(resp.content) > 0, "TTS should return non-empty PCM bytes"


def test_full_voice_loop(client, db):
    """
    End-to-end voice loop:
      1. POST /api/stt  → transcript
      2. POST /api/chat → reply (session saved to SQLite)
      3. POST /api/tts  → PCM audio
    All three steps succeed and the session is persisted.
    """
    session_id = str(uuid.uuid4())

    # Step 1: STT
    stt_resp = client.post(
        "/api/stt",
        files={"audio": ("audio.wav", b"\x10\x20" * 512, "audio/wav")},
    )
    assert stt_resp.status_code == 200
    transcript = stt_resp.json()["transcript"]
    assert transcript

    # Step 2: Chat
    chat_resp = client.post(
        "/api/chat",
        json={
            "session_id": session_id,
            "personality": "tutor",
            "message": transcript,
            "proficiency_level": 3,
        },
    )
    assert chat_resp.status_code == 200
    reply = chat_resp.json()["reply"]
    assert reply

    # Step 3: TTS
    tts_resp = client.post(
        "/api/tts",
        json={"text": reply},
    )
    assert tts_resp.status_code == 200
    assert len(tts_resp.content) > 0

    # Session persisted
    row = db.execute(
        "SELECT messages FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()
    assert row is not None, "session must be saved to SQLite after full voice loop"


# ---------------------------------------------------------------------------
# 2. Display state transitions
# ---------------------------------------------------------------------------

def test_display_states_on_stt(client):
    """
    STT endpoint responds quickly (no error), implying the device can
    transition to 'listening' → 'thinking' states.
    We verify the endpoint contract that drives those transitions.
    """
    resp = client.post(
        "/api/stt",
        files={"audio": ("audio.wav", b"\x10\x20" * 256, "audio/wav")},
    )
    # 200 → device shows 'thinking'; non-200 → device shows 'error'
    assert resp.status_code == 200
    assert "transcript" in resp.json()


def test_display_state_speaking_via_tts(client):
    """
    TTS endpoint returns PCM bytes, which triggers the 'speaking' display state.
    Verify the endpoint returns octet-stream (not fallback JSON).
    """
    resp = client.post(
        "/api/tts",
        json={"text": "Great job! Keep practising."},
    )
    assert resp.status_code == 200
    # Non-fallback → device plays audio and shows 'speaking'
    assert resp.headers["content-type"] == "application/octet-stream"


def test_display_state_error_on_tts_fallback(client, monkeypatch):
    """
    When Piper is unavailable, TTS returns fallback JSON.
    The device should display the text response instead of playing audio.
    """
    monkeypatch.setattr(
        "tts.synthesize_speech",
        lambda text, voice="en_US-lessac-medium": (b"", True),
    )
    resp = client.post(
        "/api/tts",
        json={"text": "Hello"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.json() == {"fallback": True}


# ---------------------------------------------------------------------------
# 3. Session saved to SQLite after each exchange
# ---------------------------------------------------------------------------

def test_session_saved_after_each_exchange(client, db):
    """
    After each chat exchange the session row in SQLite must contain the
    updated message history including both the user turn and assistant turn.
    """
    session_id = str(uuid.uuid4())

    # First exchange
    client.post(
        "/api/chat",
        json={
            "session_id": session_id,
            "personality": "hr",
            "message": "Tell me about yourself.",
            "proficiency_level": 4,
        },
    )
    row = db.execute(
        "SELECT messages FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()
    assert row is not None
    msgs = json.loads(row["messages"])
    assert len(msgs) == 2  # user + assistant

    # Second exchange — history should grow
    client.post(
        "/api/chat",
        json={
            "session_id": session_id,
            "personality": "hr",
            "message": "What are your strengths?",
            "proficiency_level": 4,
        },
    )
    row = db.execute(
        "SELECT messages FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()
    msgs = json.loads(row["messages"])
    assert len(msgs) == 4  # 2 exchanges × 2 messages each


def test_session_endpoint_save_and_retrieve(client, db):
    """
    POST /api/session/{id} saves a session; GET /api/session/{id} retrieves it.
    """
    session_id = str(uuid.uuid4())
    payload = {
        "user_id": "user-abc",
        "personality": "friend",
        "session_type": "language_practice",
        "messages": [{"role": "user", "content": "Hi!"}],
    }

    save_resp = client.post(f"/api/session/{session_id}", json=payload)
    assert save_resp.status_code == 200
    assert save_resp.json() == {"status": "ok"}

    get_resp = client.get(f"/api/session/{session_id}")
    assert get_resp.status_code == 200
    data = get_resp.json()
    assert data["id"] == session_id
    assert data["personality"] == "friend"
    assert data["session_type"] == "language_practice"
