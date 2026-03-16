"""
Property-based tests for document processing.
Feature: intelligent-desk-robot

Property 7: Document Information Extraction
For any synthetic document with known keywords, extracted text should contain
those keywords.

Uses Hypothesis (free, open-source) with a real in-memory SQLite database.
Validates: Requirements 3.1, 3.2, 4.1, 4.2, 4.3

Run with:
    pytest server/test_document_properties.py -v
"""

import io
import os
import sqlite3
import uuid

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import document_parser

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_db() -> sqlite3.Connection:
    """Create a fresh in-memory SQLite DB with the documents table."""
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
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY,
            user_id TEXT,
            filename TEXT,
            doc_type TEXT,
            extracted_text TEXT,
            uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id)
        );
        """
    )
    conn.commit()
    return conn


def make_txt_bytes(content: str) -> bytes:
    """Encode a string as UTF-8 bytes (plain text document)."""
    return content.encode("utf-8")


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Generate realistic keywords: alphanumeric words of 4–12 chars
keyword_st = st.text(
    alphabet=st.characters(whitelist_categories=("Lu", "Ll"), whitelist_characters="0123456789"),
    min_size=4,
    max_size=12,
)

# A list of 1–5 distinct keywords
keywords_list_st = st.lists(keyword_st, min_size=1, max_size=5, unique=True)

# Surrounding filler text
filler_st = st.text(
    alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Zs"), whitelist_characters=".,\n"),
    min_size=10,
    max_size=200,
)

doc_type_st = st.sampled_from(["resume", "job_description"])


# ---------------------------------------------------------------------------
# Property 7: Document Information Extraction
# Feature: intelligent-desk-robot, Property 7: Document Information Extraction
# Validates: Requirements 3.1, 3.2, 4.1, 4.2, 4.3
# ---------------------------------------------------------------------------

@given(
    keywords=keywords_list_st,
    prefix=filler_st,
    suffix=filler_st,
)
@settings(max_examples=100)
def test_extracted_text_contains_keywords(keywords, prefix, suffix):
    """
    Feature: intelligent-desk-robot, Property 7: Document Information Extraction

    For any synthetic TXT document containing known keywords, the text returned
    by extract_text() should contain every one of those keywords.

    We use TXT format so the test runs without a live Tika server — the
    extract_text function is patched to return the raw text for .txt files
    when Tika is unavailable, matching the real Tika behaviour for plain text.

    Validates: Requirements 3.1, 3.2, 4.1, 4.2, 4.3
    """
    # Build a document that embeds all keywords
    body = prefix + " " + " ".join(keywords) + " " + suffix
    file_bytes = make_txt_bytes(body)

    # Patch TIKA_URL to point at a mock that echoes the body back,
    # simulating what Tika does for plain-text files.
    original_url = document_parser.TIKA_URL

    # Use unittest.mock to patch requests.put for this test
    from unittest.mock import patch, MagicMock

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.text = body
    mock_response.raise_for_status = lambda: None

    with patch("document_parser.requests.put", return_value=mock_response):
        extracted = document_parser.extract_text(file_bytes, "document.txt")

    # Every keyword must appear in the extracted text
    for kw in keywords:
        assert kw in extracted, (
            f"Keyword '{kw}' not found in extracted text.\n"
            f"Keywords: {keywords}\nExtracted: {extracted!r}"
        )


@given(
    keywords=keywords_list_st,
    doc_type=doc_type_st,
)
@settings(max_examples=100)
def test_document_store_and_retrieve_round_trip(keywords, doc_type):
    """
    Feature: intelligent-desk-robot, Property 7: Document Information Extraction (storage)

    For any extracted text stored via store_document(), retrieving it via
    get_document() should return the same text.

    Validates: Requirements 4.3, 4.5
    """
    db = make_db()
    user_id = str(uuid.uuid4())
    extracted_text = " ".join(keywords)
    filename = "test_doc.txt"

    # Insert a user row so the FK constraint is satisfied
    db.execute(
        "INSERT INTO users (id) VALUES (?)", (user_id,)
    )
    db.commit()

    doc_id = document_parser.store_document(
        db=db,
        user_id=user_id,
        filename=filename,
        doc_type=doc_type,
        extracted_text=extracted_text,
    )

    # Round-trip: retrieve and verify
    doc = document_parser.get_document(db, doc_id)
    assert doc is not None, "Document not found after store"
    assert doc["extracted_text"] == extracted_text, (
        f"Round-trip failed.\nStored: {extracted_text!r}\nLoaded: {doc['extracted_text']!r}"
    )
    assert doc["doc_type"] == doc_type
    assert doc["user_id"] == user_id
    assert doc["filename"] == filename


@given(filename=st.sampled_from(["file.exe", "file.zip", "file.png", "file.csv", ""]))
@settings(max_examples=20)
def test_unsupported_file_types_raise_error(filename):
    """
    Feature: intelligent-desk-robot, Property 7: Document Information Extraction (error)

    For any unsupported file extension, extract_text() should raise a ValueError
    with a human-readable message — not crash silently.

    Validates: Requirements 4.4
    """
    with pytest.raises(ValueError) as exc_info:
        document_parser.extract_text(b"some bytes", filename)

    error_msg = str(exc_info.value)
    # Must be human-readable, not a raw HTTP code
    assert len(error_msg) > 10, "Error message too short to be human-readable"
    assert not error_msg.strip().isdigit(), "Error message should not be a bare number"
