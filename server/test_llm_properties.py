"""
Property-based tests for the LLM / personality engine.
Feature: intelligent-desk-robot

Uses Hypothesis (free, open-source) with a real in-memory SQLite database.
No mocks — tests validate real logic in llm.py.

Run with:
    pytest server/test_llm_properties.py -v
"""

import json
import sqlite3
import uuid

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from database import init_db
from llm import (
    PERSONALITY_PROMPTS,
    _build_system_prompt,
    _load_session_messages,
    _save_session_messages,
    switch_personality,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

PERSONALITIES = list(PERSONALITY_PROMPTS.keys())  # ["friend", "girlfriend", "hr", "tutor"]


def make_db() -> sqlite3.Connection:
    """Create a fresh in-memory SQLite DB with the full schema."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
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
# Strategies
# ---------------------------------------------------------------------------

personality_st = st.sampled_from(PERSONALITIES)
proficiency_st = st.integers(min_value=1, max_value=5)

message_st = st.fixed_dictionaries(
    {
        "role": st.sampled_from(["user", "assistant"]),
        "content": st.text(min_size=1, max_size=200),
    }
)

# A list of 0–10 alternating messages (realistic conversation history)
history_st = st.lists(message_st, min_size=0, max_size=10)


# ---------------------------------------------------------------------------
# Property 5: Personality-Consistent Behavior
# Feature: intelligent-desk-robot, Property 5: Personality-Consistent Behavior
# Validates: Requirements 2.2, 2.3, 2.4, 2.5, 6.3
# ---------------------------------------------------------------------------

@given(personality=personality_st, proficiency_level=proficiency_st)
@settings(max_examples=100)
def test_personality_system_prompt_matches_template(personality, proficiency_level):
    """
    Feature: intelligent-desk-robot, Property 5: Personality-Consistent Behavior

    For any personality type and proficiency level, the system prompt built by
    _build_system_prompt must start with the exact template defined in
    PERSONALITY_PROMPTS[personality].

    Validates: Requirements 2.2, 2.3, 2.4, 2.5, 6.3
    """
    system_prompt = _build_system_prompt(personality, proficiency_level)

    expected_template = PERSONALITY_PROMPTS[personality]
    assert system_prompt.startswith(expected_template), (
        f"System prompt for '{personality}' does not start with the defined template.\n"
        f"Expected prefix: {expected_template!r}\n"
        f"Got: {system_prompt!r}"
    )


@given(personality=personality_st, proficiency_level=proficiency_st)
@settings(max_examples=100)
def test_personality_prompt_contains_proficiency(personality, proficiency_level):
    """
    Feature: intelligent-desk-robot, Property 5: Personality-Consistent Behavior (proficiency)

    For any personality and proficiency level, the system prompt must embed
    the proficiency level so the LLM can adapt complexity (Req 1.2).

    Validates: Requirements 1.2, 2.2, 2.3, 2.4, 2.5
    """
    system_prompt = _build_system_prompt(personality, proficiency_level)
    assert str(proficiency_level) in system_prompt, (
        f"Proficiency level {proficiency_level} not found in system prompt: {system_prompt!r}"
    )


# ---------------------------------------------------------------------------
# Property 6: Context Preservation During Transitions
# Feature: intelligent-desk-robot, Property 6: Context Preservation During Transitions
# Validates: Requirements 2.6, 7.2, 6.1
# ---------------------------------------------------------------------------

@given(
    history=history_st,
    old_personality=personality_st,
    new_personality=personality_st,
)
@settings(max_examples=100)
def test_personality_switch_preserves_message_history(
    history, old_personality, new_personality
):
    """
    Feature: intelligent-desk-robot, Property 6: Context Preservation During Transitions

    For any session with N messages, switching personality should preserve all
    N messages in the stored history — only the personality column changes.

    Validates: Requirements 2.6, 7.2, 6.1
    """
    db = make_db()
    session_id = str(uuid.uuid4())

    # Seed the session with the initial personality and history
    _save_session_messages(db, session_id, old_personality, history)

    # Switch personality (context must be preserved)
    switch_personality(session_id, new_personality, db)

    # Verify: message history is unchanged
    loaded = _load_session_messages(db, session_id)
    assert loaded == history, (
        f"Message history changed after personality switch.\n"
        f"Before: {history}\nAfter: {loaded}"
    )

    # Verify: personality column was updated
    row = db.execute(
        "SELECT personality FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()
    assert row is not None
    assert row["personality"] == new_personality, (
        f"Personality not updated. Expected {new_personality!r}, got {row['personality']!r}"
    )


@given(history=history_st, personality=personality_st)
@settings(max_examples=100)
def test_save_then_load_round_trip(history, personality):
    """
    Feature: intelligent-desk-robot, Property 6: Context Preservation During Transitions (round-trip)

    For any message history saved to SQLite, loading it back should return
    an equivalent list.

    Validates: Requirements 2.6, 7.2
    """
    db = make_db()
    session_id = str(uuid.uuid4())

    _save_session_messages(db, session_id, personality, history)
    loaded = _load_session_messages(db, session_id)

    assert loaded == history, (
        f"Round-trip failed.\nSaved: {history}\nLoaded: {loaded}"
    )
