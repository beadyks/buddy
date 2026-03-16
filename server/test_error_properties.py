"""
Property-based tests for error handling clarity.
Feature: intelligent-desk-robot

Property 11: Error Handling Clarity
For any simulated server error, the ESP32 display message should be a
human-readable string (not an HTTP status code).

Run with:
    pytest server/test_error_properties.py -v

Validates: Requirements 4.4
"""

import json
import os
import sqlite3
import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

os.environ.setdefault("DB_PATH", ":memory:")

from main import app
import llm
import document_parser as dp
import stt as stt_module

# ---------------------------------------------------------------------------
# DB fixture
# ---------------------------------------------------------------------------

def make_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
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
    )
    conn.commit()
    return conn


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# HTTP status codes that should NEVER appear as the display message
HTTP_STATUS_CODES = {str(c) for c in range(100, 600)}

def _looks_like_raw_http_code(msg: str) -> bool:
    """Return True if msg is just a bare HTTP status code (e.g. '503', '422')."""
    return msg.strip() in HTTP_STATUS_CODES


def _is_human_readable(msg: str) -> bool:
    """
    A message is human-readable if:
    - It is a non-empty string
    - It is NOT a bare HTTP status code
    - It contains at least one alphabetic character
    """
    if not msg or not isinstance(msg, str):
        return False
    if _looks_like_raw_http_code(msg):
        return False
    return any(c.isalpha() for c in msg)


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

personality_st = st.sampled_from(["friend", "girlfriend", "hr", "tutor"])
proficiency_st = st.integers(min_value=1, max_value=5)
session_id_st  = st.uuids().map(str)
message_st     = st.text(min_size=1, max_size=200,
                          alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd", "Zs")))

# ---------------------------------------------------------------------------
# Property 11: Error Handling Clarity — Ollama unavailable → 503 detail
# Feature: intelligent-desk-robot, Property 11: Error Handling Clarity
# Validates: Requirements 4.4
# ---------------------------------------------------------------------------

@given(
    personality=personality_st,
    proficiency_level=proficiency_st,
    session_id=session_id_st,
    message=message_st,
)
@settings(max_examples=100)
def test_ollama_unavailable_returns_human_readable_503(
    personality, proficiency_level, session_id, message
):
    """
    Feature: intelligent-desk-robot, Property 11: Error Handling Clarity

    For any chat request when Ollama is unavailable, the server should return
    HTTP 503 with a human-readable detail message (not a bare status code).
    The ESP32 reads this detail field to display on the TFT.

    Validates: Requirements 4.4
    """
    db = make_db()

    def raise_unavailable(system_prompt, history):
        raise llm.OllamaUnavailableError(
            "LLM service unavailable — run `ollama serve` and try again."
        )

    with patch("main.get_db", side_effect=lambda: db), \
         patch("llm._call_ollama", side_effect=raise_unavailable):
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post(
                "/api/chat",
                json={
                    "session_id": session_id,
                    "personality": personality,
                    "message": message,
                    "proficiency_level": proficiency_level,
                },
            )
        assert resp.status_code == 503, (
            f"Expected 503 when Ollama unavailable, got {resp.status_code}"
        )
        detail = resp.json().get("detail", "")
        assert _is_human_readable(detail), (
            f"Error detail is not human-readable: {detail!r}"
        )
        assert not _looks_like_raw_http_code(detail), (
            f"Error detail looks like a raw HTTP code: {detail!r}"
        )
    db.close()


# ---------------------------------------------------------------------------
# Property 11: Error Handling Clarity — Tika failure → 422 with suggestion
# Validates: Requirements 4.4
# ---------------------------------------------------------------------------

@given(
    filename=st.sampled_from(["resume.pdf", "cv.docx", "job.doc", "notes.txt"]),
)
@settings(max_examples=50)
def test_tika_failure_returns_human_readable_422(filename):
    """
    Feature: intelligent-desk-robot, Property 11: Error Handling Clarity

    For any document upload when Tika fails, the server should return HTTP 422
    with a human-readable detail message that suggests trying TXT format.

    Validates: Requirements 4.4
    """
    db = make_db()

    def raise_tika_error(file_bytes, fname):
        raise ValueError(
            "Tika could not read the document. Try converting to TXT format."
        )

    with patch("main.get_db", side_effect=lambda: db), \
         patch("document_parser.extract_text", side_effect=raise_tika_error):
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post(
                "/api/document",
                params={"user_id": "user-test", "doc_type": "resume"},
                files={"file": (filename, b"fake content", "application/octet-stream")},
            )
        assert resp.status_code == 422, (
            f"Expected 422 for Tika failure, got {resp.status_code}"
        )
        detail = resp.json().get("detail", "")
        assert _is_human_readable(detail), (
            f"422 detail is not human-readable: {detail!r}"
        )
        assert not _looks_like_raw_http_code(detail), (
            f"422 detail looks like a raw HTTP code: {detail!r}"
        )
    db.close()


# ---------------------------------------------------------------------------
# Property 11: Error Handling Clarity — STT fallback returns 200 with flag
# Validates: Requirements 4.4
# ---------------------------------------------------------------------------

@given(
    audio_size=st.integers(min_value=0, max_value=1024),
)
@settings(max_examples=50)
def test_stt_fallback_returns_200_with_flag(audio_size):
    """
    Feature: intelligent-desk-robot, Property 11: Error Handling Clarity

    For any STT failure, the server should return HTTP 200 with
    {"transcript": "", "fallback": true} so the ESP32 can show a
    human-readable text-input prompt rather than an error screen.

    Validates: Requirements 4.4
    """
    def raise_stt_error(audio_bytes):
        raise RuntimeError("Whisper binary not found")

    with patch("stt.transcribe_audio", side_effect=raise_stt_error):
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post(
                "/api/stt",
                files={"audio": ("audio.wav", b"\x00" * audio_size, "audio/wav")},
            )
        assert resp.status_code == 200, (
            f"STT fallback should return 200, got {resp.status_code}"
        )
        data = resp.json()
        assert data.get("fallback") is True, (
            f"STT fallback response missing 'fallback: true': {data}"
        )
        assert data.get("transcript") == "", (
            f"STT fallback transcript should be empty string: {data}"
        )
