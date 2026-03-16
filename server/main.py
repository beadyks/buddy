"""
Intelligent Desk Robot - Local FastAPI Server
Runs entirely on free, open-source software. No paid APIs.
  - LLM:  Ollama (llama3.2:3b or mistral:7b)
  - STT:  Whisper.cpp
  - TTS:  Piper TTS
  - Docs: Apache Tika (self-hosted on port 9998)
  - DB:   SQLite
"""

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import Response
import json
import logging

logger = logging.getLogger(__name__)

from models import ChatRequest, ChatResponse, TTSRequest, ProfileUpdate, SessionSave
from database import init_db, get_db
from learning_manager import LearningManager
import stt
import tts
import llm
import document_parser

app = FastAPI(title="Intelligent Desk Robot Server", version="1.0.0")


@app.on_event("startup")
def startup():
    init_db()


# ---------------------------------------------------------------------------
# STT endpoint
# ---------------------------------------------------------------------------

@app.post("/api/stt")
async def speech_to_text(audio: UploadFile = File(...)):
    """
    Accept raw PCM/WAV audio bytes, return transcribed text via Whisper.cpp.

    Success:  {"transcript": str}
    Fallback: {"transcript": "", "fallback": true}
              (Whisper binary missing, model not found, or transcription error)
    Both cases return HTTP 200 so the ESP32 can handle gracefully.
    Requirements: 4.4
    """
    audio_bytes = await audio.read()
    try:
        transcript = stt.transcribe_audio(audio_bytes)
        return {"transcript": transcript}
    except Exception:
        # Whisper failure — return 200 with empty transcript and fallback flag
        # so the ESP32 can show a text-input prompt instead of crashing
        return {"transcript": "", "fallback": True}


# ---------------------------------------------------------------------------
# TTS endpoint
# ---------------------------------------------------------------------------

@app.post("/api/tts")
async def text_to_speech(request: TTSRequest):
    """
    Accept {text, voice}, return raw 16kHz 16-bit mono PCM bytes via Piper TTS.

    Success:  Content-Type: application/octet-stream  — raw PCM bytes
    Fallback: Content-Type: application/json          — {"fallback": true}
              (Piper binary missing, model not found, or synthesis error)
    Both cases return HTTP 200 so the ESP32 can handle gracefully.
    """
    pcm_bytes, fallback = tts.synthesize_speech(request.text, request.voice)
    if fallback:
        return Response(
            content='{"fallback": true}',
            media_type="application/json",
            status_code=200,
        )
    return Response(content=pcm_bytes, media_type="application/octet-stream")


# ---------------------------------------------------------------------------
# Chat endpoint
# ---------------------------------------------------------------------------

@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    """
    Accept session context + user message, call Ollama, return reply with
    optional corrections and topic suggestions.

    Personality switching (Req 2.6): pass the desired personality on each
    request. The endpoint always uses that personality's system prompt while
    keeping the full message history intact.

    After each exchange, proficiency and session count are updated in SQLite
    when a user_id is provided (Requirements 1.5, 5.1, 5.2, 5.3).
    """
    db = get_db()
    try:
        try:
            reply, corrections, topic_suggestion = llm.generate_reply(
                session_id=request.session_id,
                personality=request.personality,
                message=request.message,
                proficiency_level=request.proficiency_level,
                db=db,
                session_type=request.session_type,
                user_id=request.user_id,
            )
        except llm.OllamaUnavailableError as exc:
            # Ollama not running — return 503 with actionable message (Req 4.4)
            raise HTTPException(
                status_code=503,
                detail=str(exc),
            )

        # Update proficiency and session count after each exchange (Req 1.5, 5.1-5.3)
        updated_profile = None
        if request.user_id:
            lm = LearningManager(db)
            updated_profile = lm.finalize_session(request.user_id, request.session_id)

        return ChatResponse(
            reply=reply,
            corrections=corrections,
            topic_suggestion=topic_suggestion,
            updated_profile=updated_profile,
        )
    finally:
        db.close()


@app.post("/api/session/{session_id}/personality")
async def switch_personality(session_id: str, personality: str):
    """
    Switch the personality for an existing session while preserving message history.
    Requirements: 2.6, 6.1
    """
    db = get_db()
    try:
        llm.switch_personality(session_id, personality, db)
        return {"status": "ok", "personality": personality}
    finally:
        db.close()


@app.post("/api/session/{session_id}/feedback")
async def get_interview_feedback(session_id: str):
    """
    Generate structured interview feedback for a completed session.
    Calls Ollama over the full message history and stores the summary.
    Requirements: 3.5, 7.3
    """
    db = get_db()
    try:
        row = db.execute(
            "SELECT session_type FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Session not found")
        try:
            feedback = llm.generate_interview_feedback(session_id, db)
        except llm.OllamaUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return feedback
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Document endpoint
# ---------------------------------------------------------------------------

@app.post("/api/document")
async def upload_document(
    user_id: str,
    doc_type: str,
    file: UploadFile = File(...),
):
    """
    Accept a file upload (PDF, DOC, DOCX, TXT), extract text via Apache Tika,
    store in SQLite documents table.

    Requirements 4.1, 4.2, 4.3: Accept common formats and extract text.
    Requirements 4.4: Return 422 with a human-readable suggestion on failure.
    Requirements 4.5: Store extracted text in SQLite for future sessions.

    Returns: {"document_id": str, "extracted_text": str}
    """
    file_bytes = await file.read()

    try:
        extracted_text = document_parser.extract_text(file_bytes, file.filename)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    db = get_db()
    try:
        doc_id = document_parser.store_document(
            db=db,
            user_id=user_id,
            filename=file.filename,
            doc_type=doc_type,
            extracted_text=extracted_text,
        )
    finally:
        db.close()

    return {"document_id": doc_id, "extracted_text": extracted_text}


@app.get("/api/document/{user_id}")
async def get_user_documents(user_id: str):
    """Return all documents uploaded by a user."""
    db = get_db()
    try:
        docs = document_parser.get_user_documents(db, user_id)
        return {"documents": docs}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Profile endpoints
# ---------------------------------------------------------------------------

@app.get("/api/profile/{user_id}")
async def get_profile(user_id: str):
    """Return the learning profile for a user."""
    db = get_db()
    try:
        lm = LearningManager(db)
        profile = lm.get_profile(user_id)
        if profile is None:
            raise HTTPException(status_code=404, detail="User not found")
        return profile
    finally:
        db.close()


@app.post("/api/profile/{user_id}")
async def update_profile(user_id: str, update: ProfileUpdate):
    """Create or update the learning profile for a user."""
    db = get_db()
    try:
        lm = LearningManager(db)
        lm.update_profile(user_id, update.model_dump(exclude_none=True))
        return {"status": "ok"}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Session endpoints
# ---------------------------------------------------------------------------

@app.get("/api/session/{session_id}")
async def get_session(session_id: str):
    """Return a session record by ID."""
    db = get_db()
    try:
        row = db.execute(
            "SELECT * FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Session not found")
        return dict(row)
    finally:
        db.close()


@app.post("/api/session/{session_id}")
async def save_session(session_id: str, session: SessionSave):
    """Create or update a session record."""
    db = get_db()
    try:
        db.execute(
            """
            INSERT INTO sessions (id, user_id, personality, session_type, messages, started_at)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(id) DO UPDATE SET
                messages    = excluded.messages,
                personality = excluded.personality,
                ended_at    = CURRENT_TIMESTAMP
            """,
            (
                session_id,
                session.user_id,
                session.personality,
                session.session_type,
                json.dumps(session.messages),
            ),
        )
        db.commit()
        return {"status": "ok"}
    finally:
        db.close()
