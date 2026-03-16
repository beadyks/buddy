"""
SQLite database initialisation and connection helper.
"""

import sqlite3
import os

DB_PATH = os.environ.get("DB_PATH", "robot.db")


def get_db() -> sqlite3.Connection:
    """Return a new SQLite connection with row_factory set."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    """Create all tables if they do not already exist."""
    conn = get_db()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id                   TEXT PRIMARY KEY,
                proficiency_level    INTEGER DEFAULT 1,
                preferred_personality TEXT DEFAULT 'friend',
                total_sessions       INTEGER DEFAULT 0,
                created_at           TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS sessions (
                id           TEXT PRIMARY KEY,
                user_id      TEXT,
                personality  TEXT,
                session_type TEXT,
                messages     TEXT,   -- JSON array of message objects
                started_at   TIMESTAMP,
                ended_at     TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS documents (
                id             TEXT PRIMARY KEY,
                user_id        TEXT,
                filename       TEXT,
                doc_type       TEXT,   -- 'resume' | 'job_description'
                extracted_text TEXT,
                uploaded_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id)
            );
            """
        )
        conn.commit()
    finally:
        conn.close()
