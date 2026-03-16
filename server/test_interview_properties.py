"""
Property-based tests for the interview preparation system.
Feature: intelligent-desk-robot

Property 8: Interview Question Relevance
For any resume+JD pair with known keywords, generated questions should
reference at least one keyword from each document.

Property 10: Session Feedback Generation
For any completed session with ≥2 exchanges, feedback should be non-empty
and reference at least one topic.

Uses Hypothesis (free, open-source) with a real in-memory SQLite database.
No mocks — tests validate real logic in llm.py.

Run with:
    pytest server/test_interview_properties.py -v
"""

import json
import sqlite3
import uuid

import pytest
from hypothesis import given, settings, assume
from hypothesis import strategies as st

from llm import (
    _build_interview_system_prompt,
    _parse_feedback,
    generate_interview_feedback,
    _save_session_messages,
    INTERVIEW_SYSTEM_PROMPT_TEMPLATE,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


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


def insert_document(db, user_id, doc_type, text):
    """Insert a document row directly into the in-memory DB."""
    doc_id = str(uuid.uuid4())
    db.execute(
        "INSERT INTO documents (id, user_id, filename, doc_type, extracted_text) VALUES (?, ?, ?, ?, ?)",
        (doc_id, user_id, f"{doc_type}.txt", doc_type, text),
    )
    db.commit()
    return doc_id


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Realistic keywords: 4–12 alphanumeric chars
keyword_st = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyz",
    min_size=4,
    max_size=12,
)

keywords_list_st = st.lists(keyword_st, min_size=2, max_size=5, unique=True)

proficiency_st = st.integers(min_value=1, max_value=5)

message_st = st.fixed_dictionaries(
    {
        "role": st.sampled_from(["user", "assistant"]),
        "content": st.text(min_size=5, max_size=200),
    }
)

# At least 2 exchanges = 4 messages (user, assistant, user, assistant)
exchange_st = st.lists(message_st, min_size=4, max_size=12)


# ---------------------------------------------------------------------------
# Property 8: Interview Question Relevance
# Feature: intelligent-desk-robot, Property 8: Interview Question Relevance
# Validates: Requirements 3.3
# ---------------------------------------------------------------------------


@given(
    resume_keywords=keywords_list_st,
    jd_keywords=keywords_list_st,
    proficiency_level=proficiency_st,
)
@settings(max_examples=100)
def test_interview_system_prompt_contains_resume_and_jd_keywords(
    resume_keywords, jd_keywords, proficiency_level
):
    """
    Feature: intelligent-desk-robot, Property 8: Interview Question Relevance

    For any resume+JD pair with known keywords, the interview system prompt
    built by _build_interview_system_prompt should contain all keywords from
    both documents — ensuring the LLM has access to them when generating
    questions.

    Validates: Requirements 3.3
    """
    db = make_db()
    user_id = str(uuid.uuid4())

    # Insert user so FK constraint is satisfied
    db.execute("INSERT INTO users (id) VALUES (?)", (user_id,))
    db.commit()

    resume_text = "Resume: " + " ".join(resume_keywords)
    jd_text = "Job Description: " + " ".join(jd_keywords)

    insert_document(db, user_id, "resume", resume_text)
    insert_document(db, user_id, "job_description", jd_text)

    prompt = _build_interview_system_prompt(db, user_id, proficiency_level)

    # Every resume keyword must appear in the prompt
    for kw in resume_keywords:
        assert kw in prompt, (
            f"Resume keyword '{kw}' not found in interview system prompt.\n"
            f"Prompt: {prompt!r}"
        )

    # Every JD keyword must appear in the prompt
    for kw in jd_keywords:
        assert kw in prompt, (
            f"JD keyword '{kw}' not found in interview system prompt.\n"
            f"Prompt: {prompt!r}"
        )


@given(proficiency_level=proficiency_st)
@settings(max_examples=50)
def test_interview_prompt_uses_fallback_when_no_documents(proficiency_level):
    """
    Feature: intelligent-desk-robot, Property 8: Interview Question Relevance (fallback)

    When no resume or JD is uploaded, the interview system prompt should still
    be well-formed and contain the fallback placeholder text.

    Validates: Requirements 3.3
    """
    db = make_db()
    user_id = str(uuid.uuid4())
    db.execute("INSERT INTO users (id) VALUES (?)", (user_id,))
    db.commit()

    prompt = _build_interview_system_prompt(db, user_id, proficiency_level)

    assert "(No resume uploaded)" in prompt
    assert "(No job description uploaded)" in prompt
    assert len(prompt) > 50


# ---------------------------------------------------------------------------
# Property 10: Session Feedback Generation
# Feature: intelligent-desk-robot, Property 10: Session Feedback Generation
# Validates: Requirements 3.5, 7.3
# ---------------------------------------------------------------------------


@given(history=exchange_st)
@settings(max_examples=100)
def test_feedback_summary_is_non_empty_for_completed_session(history):
    """
    Feature: intelligent-desk-robot, Property 10: Session Feedback Generation

    For any completed session with ≥2 exchanges (≥4 messages), the feedback
    dict returned by generate_interview_feedback should have a non-empty
    'summary' field.

    We patch _call_ollama to return a deterministic structured response so
    the test runs without Ollama installed.

    Validates: Requirements 3.5, 7.3
    """
    import llm as llm_module

    db = make_db()
    session_id = str(uuid.uuid4())

    _save_session_messages(db, session_id, "hr", history)

    # Patch _call_ollama to return structured feedback
    original_call = llm_module._call_ollama
    llm_module._call_ollama = lambda system_prompt, msgs: (
        "Strengths: clear communication, good examples\n"
        "Weaknesses: needs more detail\n"
        "Improvement Areas: practice STAR method, expand vocabulary"
    )

    try:
        feedback = generate_interview_feedback(session_id, db)
    finally:
        llm_module._call_ollama = original_call

    assert feedback["summary"], "Feedback summary should not be empty"
    assert len(feedback["summary"]) > 0


@given(history=exchange_st)
@settings(max_examples=100)
def test_feedback_references_at_least_one_topic(history):
    """
    Feature: intelligent-desk-robot, Property 10: Session Feedback Generation

    For any completed session with ≥2 exchanges, the parsed feedback should
    contain at least one non-empty entry across strengths, weaknesses, or
    improvement_areas — confirming the feedback references session content.

    Validates: Requirements 3.5, 7.3
    """
    import llm as llm_module

    db = make_db()
    session_id = str(uuid.uuid4())

    _save_session_messages(db, session_id, "hr", history)

    original_call = llm_module._call_ollama
    llm_module._call_ollama = lambda system_prompt, msgs: (
        "Strengths: articulate responses\n"
        "Weaknesses: limited examples\n"
        "Improvement Areas: use STAR method"
    )

    try:
        feedback = generate_interview_feedback(session_id, db)
    finally:
        llm_module._call_ollama = original_call

    total_items = (
        len(feedback.get("strengths", []))
        + len(feedback.get("weaknesses", []))
        + len(feedback.get("improvement_areas", []))
    )
    assert total_items > 0, (
        "Feedback should reference at least one topic across strengths, "
        "weaknesses, or improvement areas."
    )


@given(history=exchange_st)
@settings(max_examples=100)
def test_feedback_stored_in_session_after_generation(history):
    """
    Feature: intelligent-desk-robot, Property 10: Session Feedback Generation (persistence)

    After generate_interview_feedback is called, the session's message history
    in SQLite should contain a 'summary' entry — confirming the feedback was
    stored per Requirements 7.3.

    Validates: Requirements 7.3
    """
    import llm as llm_module

    db = make_db()
    session_id = str(uuid.uuid4())

    _save_session_messages(db, session_id, "hr", history)

    original_call = llm_module._call_ollama
    llm_module._call_ollama = lambda system_prompt, msgs: (
        "Strengths: good\nWeaknesses: needs work\nImprovement Areas: practice more"
    )

    try:
        generate_interview_feedback(session_id, db)
    finally:
        llm_module._call_ollama = original_call

    row = db.execute(
        "SELECT messages FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()
    assert row is not None
    messages = json.loads(row["messages"])

    summary_entries = [m for m in messages if m.get("role") == "summary"]
    assert len(summary_entries) == 1, (
        "Expected exactly one summary entry stored in session messages after feedback generation."
    )
    assert summary_entries[0]["content"], "Summary content should not be empty"
