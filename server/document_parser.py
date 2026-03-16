"""
Document parsing via Apache Tika (self-hosted on port 9998).
Requirements: 4.1, 4.2, 4.3, 4.5
"""

import sqlite3
import uuid
import os

import requests

TIKA_URL = os.environ.get("TIKA_URL", "http://localhost:9998/tika")

# Supported MIME types mapped from file extension
SUPPORTED_EXTENSIONS = {".pdf", ".doc", ".docx", ".txt"}


def extract_text(file_bytes: bytes, filename: str) -> str:
    """
    Send *file_bytes* to the local Apache Tika server and return extracted text.

    Requirements 4.1, 4.2, 4.3: Accept PDF/DOC/DOCX/TXT and extract text accurately.
    Requirements 4.4: Raise ValueError with a clear message on failure so the
                      caller can return a 422 with a human-readable suggestion.

    Raises:
        ValueError: if the file extension is unsupported, Tika is unreachable,
                    or Tika returns an error response.
    """
    # Validate extension (Req 4.1, 4.2)
    ext = os.path.splitext(filename)[1].lower() if filename else ""
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file type '{ext}'. "
            f"Please upload a PDF, DOC, DOCX, or TXT file."
        )

    try:
        response = requests.put(
            TIKA_URL,
            data=file_bytes,
            headers={"Accept": "text/plain"},
            timeout=30,
        )
        response.raise_for_status()
        text = response.text.strip()
        if not text:
            raise ValueError(
                "Tika extracted no text from the document. "
                "The file may be empty or image-only — try a TXT version."
            )
        return text
    except requests.exceptions.ConnectionError:
        raise ValueError(
            "Apache Tika server is not running. "
            "Start it with: java -jar tika-server.jar --port 9998"
        )
    except requests.exceptions.Timeout:
        raise ValueError(
            "Apache Tika timed out processing the document. "
            "Try a smaller file or a TXT format."
        )
    except requests.exceptions.HTTPError as exc:
        raise ValueError(
            f"Tika could not read the document (HTTP {exc.response.status_code}). "
            "Try converting to TXT format."
        )


def store_document(
    db: sqlite3.Connection,
    user_id: str,
    filename: str,
    doc_type: str,
    extracted_text: str,
) -> str:
    """
    Insert a document record into the documents table and return its generated ID.
    Requirements: 4.5 — store processed document data for future sessions.
    """
    doc_id = str(uuid.uuid4())
    db.execute(
        """
        INSERT INTO documents (id, user_id, filename, doc_type, extracted_text)
        VALUES (?, ?, ?, ?, ?)
        """,
        (doc_id, user_id, filename, doc_type, extracted_text),
    )
    db.commit()
    return doc_id


def get_document(db: sqlite3.Connection, doc_id: str) -> dict | None:
    """Retrieve a stored document by ID. Returns None if not found."""
    row = db.execute(
        "SELECT * FROM documents WHERE id = ?", (doc_id,)
    ).fetchone()
    return dict(row) if row else None


def get_user_documents(db: sqlite3.Connection, user_id: str) -> list[dict]:
    """Return all documents for a given user, ordered by upload time."""
    rows = db.execute(
        "SELECT * FROM documents WHERE user_id = ? ORDER BY uploaded_at DESC",
        (user_id,),
    ).fetchall()
    return [dict(r) for r in rows]
