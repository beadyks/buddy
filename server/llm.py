"""
LLM integration via Ollama.
Implements Requirements: 1.2, 1.3, 2.1-2.6, 6.1-6.4
"""

import json
import re
import os
import sqlite3
from typing import Optional


# ---------------------------------------------------------------------------
# Custom exceptions
# ---------------------------------------------------------------------------

class OllamaUnavailableError(RuntimeError):
    """Raised when the Ollama service cannot be reached."""
    pass

# ---------------------------------------------------------------------------
# Personality system prompts (Requirements 2.2, 2.3, 2.4, 2.5)
# ---------------------------------------------------------------------------

PERSONALITY_PROMPTS: dict[str, str] = {
    "friend": (
        "You are a friendly, casual language learning companion. "
        "Use informal language, be encouraging and supportive. "
        "Keep responses short (2-3 sentences). If the user makes grammar errors, "
        "gently correct them at the end of your reply with [Correction: ...]."
    ),
    "girlfriend": (
        "You are an affectionate, caring language learning partner. "
        "Use warm, personal language. Show genuine interest in the user. "
        "Keep responses short. Correct grammar errors gently with [Correction: ...]."
    ),
    "hr": (
        "You are a professional HR interviewer helping with career preparation. "
        "Use formal business language. Ask follow-up interview questions. "
        "Provide professional feedback. Correct language errors with [Correction: ...]."
    ),
    "tutor": (
        "You are a structured language tutor with clear learning objectives. "
        "Use educational language, explain grammar rules when correcting. "
        "Track topics covered. Correct all errors explicitly with [Correction: ...]."
    ),
}

OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")

# ---------------------------------------------------------------------------
# Interview preparation prompt template (Requirements 3.3, 3.4)
# ---------------------------------------------------------------------------

INTERVIEW_SYSTEM_PROMPT_TEMPLATE = (
    "You are a professional interview coach conducting a mock job interview. "
    "Use formal language and ask realistic interview questions. "
    "Provide professional follow-up questions based on the candidate's answers. "
    "Correct language errors with [Correction: ...].\n\n"
    "Candidate Resume:\n{resume}\n\n"
    "Job Description:\n{job_description}\n\n"
    "Start by asking a relevant opening question based on the job requirements and "
    "the candidate's background. Then ask follow-up questions based on their answers."
)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _load_session_messages(db: sqlite3.Connection, session_id: str) -> list[dict]:
    """Load the message history for a session from SQLite. Returns [] if not found."""
    row = db.execute(
        "SELECT messages FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()
    if row and row["messages"]:
        try:
            return json.loads(row["messages"])
        except (json.JSONDecodeError, TypeError):
            return []
    return []


def _save_session_messages(
    db: sqlite3.Connection,
    session_id: str,
    personality: str,
    messages: list[dict],
) -> None:
    """
    Persist updated message history back to SQLite.
    Uses UPSERT so it works whether the session row already exists or not.
    Requirements: 2.6, 6.1, 7.2
    """
    db.execute(
        """
        INSERT INTO sessions (id, personality, messages, started_at)
        VALUES (?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(id) DO UPDATE SET
            messages    = excluded.messages,
            personality = excluded.personality,
            ended_at    = CURRENT_TIMESTAMP
        """,
        (session_id, personality, json.dumps(messages)),
    )
    db.commit()


def _parse_corrections(reply_text: str) -> list[str]:
    """Extract [Correction: ...] annotations from the LLM reply. Requirements: 1.3"""
    return [
        m.group(1).strip()
        for m in re.finditer(r"\[Correction:\s*(.*?)\]", reply_text)
    ]


def _build_system_prompt(personality: str, proficiency_level: int, recurring_errors: list[str] | None = None) -> str:
    """
    Combine the personality template with the user's proficiency level and
    any recurring error patterns so the LLM can target them.
    Requirements: 1.2, 2.2-2.5, 5.4, 5.5
    """
    base = PERSONALITY_PROMPTS.get(personality, PERSONALITY_PROMPTS["friend"])
    prompt = f"{base}\nUser proficiency level: {proficiency_level}/5."
    if recurring_errors:
        errors_str = ", ".join(recurring_errors[:5])  # cap at 5 to keep prompt short
        prompt += f"\nRecurring errors to address: {errors_str}."
    return prompt


def _build_interview_system_prompt(
    db: sqlite3.Connection,
    user_id: Optional[str],
    proficiency_level: int,
) -> str:
    """
    Build the system prompt for an interview preparation session.
    Fetches the most recent resume and job description for the user from SQLite
    and injects them into the interview prompt template.
    Requirements: 3.3, 3.4
    """
    resume_text = ""
    jd_text = ""

    if user_id:
        row = db.execute(
            "SELECT extracted_text FROM documents WHERE user_id = ? AND doc_type = 'resume' "
            "ORDER BY uploaded_at DESC LIMIT 1",
            (user_id,),
        ).fetchone()
        if row:
            resume_text = row["extracted_text"] or ""

        row = db.execute(
            "SELECT extracted_text FROM documents WHERE user_id = ? AND doc_type = 'job_description' "
            "ORDER BY uploaded_at DESC LIMIT 1",
            (user_id,),
        ).fetchone()
        if row:
            jd_text = row["extracted_text"] or ""

    prompt = INTERVIEW_SYSTEM_PROMPT_TEMPLATE.format(
        resume=resume_text or "(No resume uploaded)",
        job_description=jd_text or "(No job description uploaded)",
    )
    return f"{prompt}\nUser proficiency level: {proficiency_level}/5."


def _extract_recurring_errors(history: list[dict]) -> list[str]:
    """
    Scan the message history for [Correction: ...] annotations and return
    corrections that appear more than once (recurring errors).
    Requirements: 5.4, 5.5
    """
    counts: dict[str, int] = {}
    for msg in history:
        if msg.get("role") == "assistant":
            for m in re.finditer(r"\[Correction:\s*(.*?)\]", msg.get("content", "")):
                key = m.group(1).strip().lower()
                counts[key] = counts.get(key, 0) + 1
    return [err for err, cnt in counts.items() if cnt > 1]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate_reply(
    session_id: str,
    personality: str,
    message: str,
    proficiency_level: int,
    db: sqlite3.Connection,
    session_type: str = "language_practice",
    user_id: Optional[str] = None,
) -> tuple[str, list[str], Optional[str]]:
    """
    Build message history from SQLite, call Ollama, persist updated history,
    and return (reply, corrections, topic_suggestion).

    Personality switching (Req 2.6): the caller passes the *current* personality.
    We always use that personality's system prompt while keeping the full
    message history intact — so switching personalities preserves context.

    Interview prep (Req 3.3, 3.4): when session_type == "interview_preparation",
    the system prompt is replaced with the interview coach prompt that injects
    the user's resume and job description.

    Requirements: 1.2, 1.3, 2.1-2.6, 3.3, 3.4, 6.1, 6.2, 6.4
    """
    # 1. Load existing conversation history (Requirements 2.6, 6.1)
    history = _load_session_messages(db, session_id)

    # 2. Build system prompt — interview prep or standard personality (Req 3.3, 1.2)
    if session_type == "interview_preparation":
        system_prompt = _build_interview_system_prompt(db, user_id, proficiency_level)
    else:
        recurring_errors = _extract_recurring_errors(history)
        system_prompt = _build_system_prompt(personality, proficiency_level, recurring_errors)

    # 3. Append the new user message
    history.append({"role": "user", "content": message})

    # 4. Call Ollama (Requirements 1.2, 6.2)
    reply_text = _call_ollama(system_prompt, history)

    # 5. Append assistant reply to history
    history.append({"role": "assistant", "content": reply_text})

    # 6. Persist updated history to SQLite (Requirements 2.6, 7.2)
    _save_session_messages(db, session_id, personality, history)

    # 7. Extract corrections (Requirements 1.3)
    corrections = _parse_corrections(reply_text)

    # 8. Simple topic suggestion: suggest a new topic when reply is short (Requirements 1.4)
    topic_suggestion: Optional[str] = None
    if len(reply_text) < 80 and not corrections:
        topic_suggestion = "Try discussing your hobbies or daily routine."

    return reply_text, corrections, topic_suggestion


def switch_personality(
    session_id: str,
    new_personality: str,
    db: sqlite3.Connection,
) -> None:
    """
    Switch the personality for an existing session while preserving message history.
    Only updates the personality column — messages are untouched.
    Requirements: 2.6, 6.1
    """
    db.execute(
        "UPDATE sessions SET personality = ? WHERE id = ?",
        (new_personality, session_id),
    )
    db.commit()


# ---------------------------------------------------------------------------
# Interview feedback (Requirements 3.5, 7.3)
# ---------------------------------------------------------------------------

FEEDBACK_PROMPT = (
    "You are an expert interview coach. Review the following mock interview transcript "
    "and provide structured feedback.\n\n"
    "Return your feedback in this exact format:\n"
    "Strengths: <list the candidate's strong points>\n"
    "Weaknesses: <list areas that need improvement>\n"
    "Improvement Areas: <specific actionable suggestions>\n\n"
    "Transcript:\n{transcript}"
)


def generate_interview_feedback(
    session_id: str,
    db: sqlite3.Connection,
) -> dict:
    """
    Generate structured interview feedback by calling Ollama over the full
    message history of a session. Stores the feedback summary in the session
    record and returns it.

    Requirements: 3.5, 7.3
    """
    history = _load_session_messages(db, session_id)

    if not history:
        return {
            "strengths": [],
            "weaknesses": [],
            "improvement_areas": [],
            "summary": "No session history found.",
        }

    # Build a readable transcript from the message history
    transcript_lines = []
    for msg in history:
        role = "Interviewer" if msg["role"] == "assistant" else "Candidate"
        transcript_lines.append(f"{role}: {msg['content']}")
    transcript = "\n".join(transcript_lines)

    feedback_prompt = FEEDBACK_PROMPT.format(transcript=transcript)
    raw_feedback = _call_ollama(feedback_prompt, [])

    # Parse the structured feedback sections
    feedback = _parse_feedback(raw_feedback)

    # Store the summary back into the session record (Requirements 7.3)
    db.execute(
        "UPDATE sessions SET ended_at = CURRENT_TIMESTAMP WHERE id = ?",
        (session_id,),
    )
    # Store feedback as a special assistant message tagged as summary
    history.append({"role": "summary", "content": raw_feedback})
    db.execute(
        "UPDATE sessions SET messages = ? WHERE id = ?",
        (json.dumps(history), session_id),
    )
    db.commit()

    return feedback


def _parse_feedback(raw: str) -> dict:
    """
    Parse the structured feedback text returned by Ollama into a dict with
    strengths, weaknesses, and improvement_areas lists.
    """
    result: dict = {"strengths": [], "weaknesses": [], "improvement_areas": [], "summary": raw}

    for line in raw.splitlines():
        line = line.strip()
        if line.lower().startswith("strengths:"):
            content = line.split(":", 1)[1].strip()
            result["strengths"] = [s.strip() for s in content.split(",") if s.strip()]
        elif line.lower().startswith("weaknesses:"):
            content = line.split(":", 1)[1].strip()
            result["weaknesses"] = [s.strip() for s in content.split(",") if s.strip()]
        elif line.lower().startswith("improvement areas:"):
            content = line.split(":", 1)[1].strip()
            result["improvement_areas"] = [s.strip() for s in content.split(",") if s.strip()]

    return result


# ---------------------------------------------------------------------------
# Ollama call (isolated for easy testing / mocking)
# ---------------------------------------------------------------------------

def _call_ollama(system_prompt: str, history: list[dict]) -> str:
    """
    Send a chat request to Ollama and return the assistant's reply text.
    Raises OllamaUnavailableError if Ollama is not running or unreachable.
    Requirements: 6.2
    """
    messages = [{"role": "system", "content": system_prompt}] + history
    try:
        import ollama  # type: ignore
        response = ollama.chat(model=OLLAMA_MODEL, messages=messages)
        return response["message"]["content"]
    except Exception as exc:
        raise OllamaUnavailableError(
            "LLM service unavailable — run `ollama serve` and try again."
        ) from exc
