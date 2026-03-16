"""
LearningManager — CRUD operations for user learning profiles.
Implements Requirements 5.1, 5.2, 5.3, 7.4, 1.5.
"""

import json
import re
import sqlite3
from typing import Optional


class LearningManager:
    def __init__(self, db: sqlite3.Connection):
        self._db = db

    # ------------------------------------------------------------------
    # Profile CRUD
    # ------------------------------------------------------------------

    def get_profile(self, user_id: str) -> Optional[dict]:
        """
        Return the learning profile for *user_id*, or None if not found.
        Requirements: 5.1, 7.4
        """
        row = self._db.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        return dict(row) if row else None

    def update_profile(self, user_id: str, data: dict) -> None:
        """
        Create or update the learning profile for *user_id*.
        *data* may contain any subset of the users table columns.
        Requirements: 5.2, 7.4
        """
        existing = self.get_profile(user_id)

        if existing is None:
            # Insert a new row with defaults, then apply the supplied data
            self._db.execute(
                "INSERT INTO users (id) VALUES (?)", (user_id,)
            )
            self._db.commit()

        if not data:
            return

        # Build a safe SET clause from the supplied keys
        allowed_columns = {
            "proficiency_level",
            "preferred_personality",
            "total_sessions",
        }
        updates = {k: v for k, v in data.items() if k in allowed_columns}
        if not updates:
            return

        set_clause = ", ".join(f"{col} = ?" for col in updates)
        values = list(updates.values()) + [user_id]
        self._db.execute(
            f"UPDATE users SET {set_clause} WHERE id = ?", values
        )
        self._db.commit()

    # ------------------------------------------------------------------
    # Proficiency assessment
    # ------------------------------------------------------------------

    def assess_proficiency(self, interactions: list) -> int:
        """
        Estimate a proficiency level (1–5) from a list of interaction dicts.

        Each interaction dict may contain:
          - "corrections": int  — number of grammar corrections in that turn
          - "response_length": int — character length of the user's response
          - "topics": list[str] — topics discussed

        Scoring heuristic (simple, deterministic, no external calls):
          - Base score starts at 3 (INTERMEDIATE)
          - Deduct 1 point if average corrections per turn > 2
          - Add 1 point if average response length > 200 chars
          - Add 1 point if unique topic count > 5
          - Clamp result to [1, 5]

        Requirements: 5.3
        """
        if not interactions:
            return 1  # BEGINNER by default

        total_corrections = sum(i.get("corrections", 0) for i in interactions)
        total_length = sum(i.get("response_length", 0) for i in interactions)
        all_topics: set = set()
        for i in interactions:
            all_topics.update(i.get("topics", []))

        n = len(interactions)
        avg_corrections = total_corrections / n
        avg_length = total_length / n

        score = 3
        if avg_corrections > 2:
            score -= 1
        if avg_length > 200:
            score += 1
        if len(all_topics) > 5:
            score += 1

        return max(1, min(5, score))

    # ------------------------------------------------------------------
    # Session finalisation — called after each session ends
    # ------------------------------------------------------------------

    def finalize_session(self, user_id: str, session_id: str) -> dict:
        """
        After a session ends, derive interactions from the stored message
        history, assess proficiency, and update the user's profile in SQLite.

        Returns the updated profile dict.
        Requirements: 1.5, 5.1, 5.2, 5.3
        """
        # Ensure the user row exists
        existing = self.get_profile(user_id)
        if existing is None:
            self._db.execute("INSERT INTO users (id) VALUES (?)", (user_id,))
            self._db.commit()
            existing = self.get_profile(user_id)

        # Load session messages
        row = self._db.execute(
            "SELECT messages FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        messages: list[dict] = []
        if row and row["messages"]:
            try:
                messages = json.loads(row["messages"])
            except (json.JSONDecodeError, TypeError):
                messages = []

        # Build interaction list from assistant turns
        interactions = _extract_interactions(messages)

        # Assess new proficiency level
        new_level = self.assess_proficiency(interactions)

        # Increment session count and update proficiency
        current_sessions = existing.get("total_sessions", 0) or 0
        self._db.execute(
            "UPDATE users SET proficiency_level = ?, total_sessions = ? WHERE id = ?",
            (new_level, current_sessions + 1, user_id),
        )
        self._db.commit()

        return self.get_profile(user_id)

    # ------------------------------------------------------------------
    # Recommendations
    # ------------------------------------------------------------------

    def get_recommendations(self, user_id: str) -> list:
        """
        Return a list of practice recommendation strings based on the
        user's current proficiency level.
        Requirements: 5.4, 5.5
        """
        profile = self.get_profile(user_id)
        if profile is None:
            return ["Start your first session to get personalised recommendations."]

        level = profile.get("proficiency_level", 1)
        recommendations = {
            1: [
                "Practice basic greetings and introductions.",
                "Focus on present-tense sentences.",
                "Try 10-minute daily sessions.",
            ],
            2: [
                "Expand vocabulary with common everyday topics.",
                "Practice past-tense storytelling.",
                "Aim for 15-minute sessions.",
            ],
            3: [
                "Discuss current events and opinions.",
                "Work on conditional sentences.",
                "Try 20-minute sessions with the Tutor personality.",
            ],
            4: [
                "Debate complex topics with the HR personality.",
                "Focus on idiomatic expressions.",
                "Aim for 30-minute sessions.",
            ],
            5: [
                "Maintain fluency with advanced interview simulations.",
                "Explore nuanced vocabulary and register switching.",
                "Challenge yourself with 45-minute sessions.",
            ],
        }
        return recommendations.get(level, recommendations[1])


# ---------------------------------------------------------------------------
# Module-level helper
# ---------------------------------------------------------------------------

def _extract_interactions(messages: list[dict]) -> list[dict]:
    """
    Convert a flat message history into a list of interaction dicts suitable
    for `assess_proficiency`.

    Each interaction corresponds to one assistant turn and captures:
      - corrections: number of [Correction: ...] annotations in that turn
      - response_length: character length of the *user* message that preceded it
      - topics: simple keyword extraction from the assistant reply

    Requirements: 5.3
    """
    interactions: list[dict] = []
    for i, msg in enumerate(messages):
        if msg.get("role") != "assistant":
            continue

        content = msg.get("content", "")

        # Count corrections in this assistant turn
        corrections = len(re.findall(r"\[Correction:", content))

        # Response length = length of the preceding user message (if any)
        response_length = 0
        if i > 0 and messages[i - 1].get("role") == "user":
            response_length = len(messages[i - 1].get("content", ""))

        # Naive topic extraction: unique capitalised words (≥4 chars) as proxy
        topics = list({
            w.strip(".,!?;:")
            for w in content.split()
            if len(w) >= 4 and w[0].isupper()
        })

        interactions.append({
            "corrections": corrections,
            "response_length": response_length,
            "topics": topics,
        })

    return interactions
