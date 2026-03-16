"""
Property-based tests for adaptive learning and progress tracking.
Feature: intelligent-desk-robot

Uses Hypothesis (free, open-source) with a real in-memory SQLite database.
No mocks — tests validate real logic in learning_manager.py.

Run with:
    pytest server/test_learning_properties.py -v
"""

import json
import sqlite3
import uuid

from hypothesis import given, settings
from hypothesis import strategies as st

from learning_manager import LearningManager, _extract_interactions

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

CORRECTION_PATTERN = "[Correction: use 'went' not 'go']"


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


def seed_session(db: sqlite3.Connection, session_id: str, user_id: str, messages: list) -> None:
    """Insert a session row with the given messages JSON."""
    db.execute(
        """
        INSERT INTO sessions (id, user_id, personality, session_type, messages, started_at)
        VALUES (?, ?, 'friend', 'language_practice', ?, CURRENT_TIMESTAMP)
        """,
        (session_id, user_id, json.dumps(messages)),
    )
    db.commit()


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# A single correction annotation embedded in an assistant message
correction_text_st = st.text(min_size=3, max_size=50, alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd", "Zs")))

# Assistant message with 0–3 corrections
def assistant_msg_st(num_corrections: int = 0):
    base = st.text(min_size=5, max_size=100)
    if num_corrections == 0:
        return base.map(lambda t: {"role": "assistant", "content": t})
    corrections = " ".join(f"[Correction: error {i}]" for i in range(num_corrections))
    return base.map(lambda t: {"role": "assistant", "content": f"{t} {corrections}"})

user_msg_st = st.text(min_size=1, max_size=200).map(
    lambda t: {"role": "user", "content": t}
)

# A conversation: pairs of (user, assistant) messages, at least 2 exchanges
def conversation_st(min_exchanges: int = 2, max_exchanges: int = 6):
    return st.integers(min_value=min_exchanges, max_value=max_exchanges).flatmap(
        lambda n: st.tuples(
            *[user_msg_st for _ in range(n)],
            *[assistant_msg_st(num_corrections=1) for _ in range(n)],
        ).map(lambda parts: _interleave(list(parts[:n]), list(parts[n:])))
    )


def _interleave(users: list, assistants: list) -> list:
    result = []
    for u, a in zip(users, assistants):
        result.append(u)
        result.append(a)
    return result


# ---------------------------------------------------------------------------
# Property 13: Comprehensive Progress Management
# Feature: intelligent-desk-robot, Property 13: Comprehensive Progress Management
# Validates: Requirements 1.5, 5.1, 5.2, 5.3, 5.4, 5.5, 7.5
# ---------------------------------------------------------------------------

@given(messages=conversation_st(min_exchanges=2, max_exchanges=6))
@settings(max_examples=100)
def test_finalize_session_updates_proficiency_and_session_count(messages):
    """
    Feature: intelligent-desk-robot, Property 13: Comprehensive Progress Management

    For any session with corrections, calling finalize_session should:
      1. Update proficiency_level in SQLite (value in 1–5)
      2. Increment total_sessions by 1

    Validates: Requirements 1.5, 5.1, 5.2, 5.3, 5.4, 5.5, 7.5
    """
    db = make_db()
    user_id = str(uuid.uuid4())
    session_id = str(uuid.uuid4())

    # Seed the session
    seed_session(db, session_id, user_id, messages)

    lm = LearningManager(db)

    # Capture state before
    profile_before = lm.get_profile(user_id)
    sessions_before = profile_before["total_sessions"] if profile_before else 0

    # Finalize
    updated = lm.finalize_session(user_id, session_id)

    # proficiency_level must be in valid range
    assert 1 <= updated["proficiency_level"] <= 5, (
        f"proficiency_level {updated['proficiency_level']} out of range [1, 5]"
    )

    # total_sessions must have incremented by exactly 1
    assert updated["total_sessions"] == sessions_before + 1, (
        f"total_sessions should be {sessions_before + 1}, got {updated['total_sessions']}"
    )


@given(messages=conversation_st(min_exchanges=2, max_exchanges=6))
@settings(max_examples=100)
def test_finalize_session_is_idempotent_on_session_count(messages):
    """
    Feature: intelligent-desk-robot, Property 13: Comprehensive Progress Management (idempotence)

    Calling finalize_session twice for two different sessions should increment
    total_sessions by 2 (each call counts once).

    Validates: Requirements 5.1, 5.2
    """
    db = make_db()
    user_id = str(uuid.uuid4())
    session_id_1 = str(uuid.uuid4())
    session_id_2 = str(uuid.uuid4())

    seed_session(db, session_id_1, user_id, messages)
    seed_session(db, session_id_2, user_id, messages)

    lm = LearningManager(db)
    lm.finalize_session(user_id, session_id_1)
    updated = lm.finalize_session(user_id, session_id_2)

    assert updated["total_sessions"] == 2, (
        f"Expected total_sessions=2 after two sessions, got {updated['total_sessions']}"
    )
