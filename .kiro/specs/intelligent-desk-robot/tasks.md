# Implementation Plan: Intelligent Desk Robot

## Overview

C++ firmware for ESP32-S3 + Python FastAPI local server. Entirely free and open-source — no paid APIs, no subscriptions. LLM via Ollama, STT via Whisper.cpp, TTS via Piper, document parsing via Apache Tika, storage via SQLite + LittleFS.

## Tasks

- [x] 1. Set up ESP32-S3 firmware project and pin definitions
  - Initialize PlatformIO project for ESP32-S3-N16R8 with Arduino framework
  - Create `pins.h` with all GPIO defines from the connection table:
    - SPI display: SCK=12, MOSI=11, MISO=13, DC=8, RST=9, CS=10, T_CS=15, T_IRQ=16
    - I2S shared bus: WS=4, SCK=5, DOUT=7 (amp), DIN=6 (mic)
    - Buttons: TTP223B=1, BTN_TICK=20, BTN_TILE=21
  - Add TFT_eSPI and ESP32 I2S libraries to `platformio.ini`
  - Create `HardwareManager` skeleton with `initializeHardware()`
  - _Requirements: Hardware foundation for all system components_

- [x] 2. Implement display and touch interface
  - [x] 2.1 Configure TFT_eSPI for 2.8" display on SPI (SCK=12, MOSI=11, MISO=13, DC=8, RST=9, CS=10)
    - Set `User_Setup.h` for ILI9341 driver with correct pin mapping
    - Implement `DisplayManager::showPersonalityMenu()`, `showConversation()`, `showError()`, `showListening()`, `showThinking()`
    - _Requirements: 7.1, 2.1_

  - [x] 2.2 Implement resistive touch input (T_CS=15, T_IRQ=16)
    - Configure XPT2046 touch controller on shared SPI bus
    - Implement `DisplayManager::pollTouch()` returning `TouchEvent`
    - Add touch calibration stored in LittleFS
    - _Requirements: 7.1_

  - [ ]* 2.3 Write unit tests for display and touch
    - Test touch coordinate mapping and calibration math
    - Test display state transitions (menu → conversation → error)
    - _Requirements: 7.1_

- [x] 3. Implement I2S audio system (half-duplex)
  - [x] 3.1 Configure INMP441 microphone (WS=4, SCK=5, SD=6)
    - Set up I2S driver in receive mode at 16kHz 16-bit mono
    - Implement `AudioManager::beginMicMode()` and `captureAudio()`
    - Buffer captured PCM into a 4096-byte ring buffer
    - _Requirements: 1.1, 6.1_

  - [x] 3.2 Configure MAX98357A amplifier (LRC=4, BCLK=5, DIN=7)
    - Set up I2S driver in transmit mode at 16kHz 16-bit mono
    - Implement `AudioManager::beginSpeakerMode()` and `playPCM()`
    - Add `setVolume()` via SD pin duty cycle
    - _Requirements: 1.1, 2.2, 2.3, 2.4, 2.5_

  - [x] 3.3 Implement half-duplex I2S switching
    - Implement `switchToMic()` and `switchToSpeaker()` that tear down and reinitialize the I2S peripheral
    - Ensure no simultaneous mic/speaker operation
    - _Requirements: 1.1_

  - [ ]* 3.4 Write property test for audio round-trip
    - **Property 15: Audio Round-Trip Integrity**
    - Capture known tone from mic buffer, send to server STT, verify non-empty transcript
    - **Validates: Requirements 1.1, 6.1**

- [-] 4. Implement LittleFS storage and WiFi
  - [x] 4.1 Initialize LittleFS and implement key-value persistence
    - Implement `HardwareManager::saveToLittleFS()` and `loadFromLittleFS()`
    - Store WiFi credentials, user ID, last session cache, touch calibration
    - _Requirements: 7.2, 7.4_

  - [x] 4.2 Implement WiFi connection and HTTP client
    - Connect to WiFi using stored credentials (fallback to AP config mode)
    - Implement `HardwareManager::httpPost()` using HTTPClient library
    - Add retry logic with exponential backoff and display status
    - _Requirements: 1.2, 1.3, 3.3_

  - [ ]* 4.3 Write unit tests for LittleFS persistence
    - Test save/load round-trip for session cache and credentials
    - Test LittleFS full eviction logic
    - _Requirements: 7.4_

- [x] 5. Set up local Python FastAPI server
  - [x] 5.1 Create FastAPI server skeleton with all endpoint stubs
    - `POST /api/stt`, `POST /api/tts`, `POST /api/chat`
    - `POST /api/document`, `GET/POST /api/profile/{id}`, `GET/POST /api/session/{id}`
    - Add `requirements.txt`: fastapi, uvicorn, python-multipart, requests, hypothesis
    - _Requirements: Server foundation for all AI features_

  - [x] 5.2 Initialize SQLite database with schema
    - Create `users`, `sessions`, `documents` tables as defined in design
    - Implement `LearningManager` CRUD: `get_profile`, `update_profile`, `assess_proficiency`
    - _Requirements: 5.1, 5.2, 5.3, 7.4_

  - [ ]* 5.3 Write property test for SQLite round-trip
    - **Property 12: Data Persistence Round-Trip**
    - For any generated user profile, save then load should return equivalent object
    - **Validates: Requirements 4.5, 7.4**

- [x] 6. Integrate Whisper.cpp STT
  - [x] 6.1 Integrate Whisper.cpp into FastAPI `/api/stt` endpoint
    - Accept raw PCM bytes, write to temp WAV, run `whisper.cpp` binary with `ggml-base.en.bin`
    - Return JSON `{transcript: string}`
    - Handle empty/silent audio gracefully (return empty string, not error)
    - _Requirements: 1.1, 6.1_

  - [ ]* 6.2 Write property test for STT
    - **Property 15: Audio Round-Trip Integrity** (server side)
    - For any non-silent synthetic audio, transcript should be non-empty string
    - **Validates: Requirements 1.1, 6.1**

- [x] 7. Integrate Piper TTS
  - [x] 7.1 Integrate Piper TTS into FastAPI `/api/tts` endpoint
    - Accept `{text, voice}`, run `piper` binary with `en_US-lessac-medium.onnx`
    - Return raw 16kHz 16-bit PCM bytes
    - Fallback: if Piper fails, return 200 with empty audio and `{fallback: true}` flag
    - _Requirements: 1.1, 2.2, 2.3, 2.4, 2.5_

  - [ ]* 7.2 Write unit tests for TTS
    - Test that non-empty text returns non-empty PCM bytes
    - Test fallback behavior when Piper binary is unavailable
    - _Requirements: 1.1_

- [x] 8. Integrate Ollama LLM with personality engine
  - [x] 8.1 Implement `/api/chat` endpoint with Ollama backend
    - Load personality system prompt from `PERSONALITY_PROMPTS` dict
    - Build message history from session JSON, append user message
    - Call `ollama.chat()` with `llama3.2:3b` (or configured model)
    - Return `{reply, corrections, topic_suggestion}`
    - _Requirements: 1.2, 1.3, 2.1, 2.2, 2.3, 2.4, 2.5, 6.2, 6.4_

  - [x] 8.2 Implement personality switching with context preservation
    - On personality change, swap system prompt but keep message history
    - Store updated session JSON to SQLite
    - _Requirements: 2.6, 6.1_

  - [x] 8.3 Write property test for personality consistency
    - **Property 5: Personality-Consistent Behavior**
    - For any personality type, the system prompt in the Ollama request must match the defined template
    - **Validates: Requirements 2.2, 2.3, 2.4, 2.5, 6.3**

  - [x] 8.4 Write property test for context preservation
    - **Property 6: Context Preservation During Transitions**
    - For any session with N messages, switching personality should preserve all N messages in history
    - **Validates: Requirements 2.6, 7.2, 6.1**

- [x] 9. Checkpoint — Core pipeline validation
  - Verify full voice loop: mic capture → STT → Ollama → TTS → speaker playback
  - Verify display shows correct states (listening, thinking, speaking)
  - Verify session saved to SQLite after each exchange
  - Ask the user if questions arise before continuing

- [x] 10. Integrate Apache Tika document processing
  - [x] 10.1 Set up Apache Tika server and implement `/api/document` endpoint
    - Run Tika server jar locally on port 9998 (`java -jar tika-server.jar`)
    - Accept file upload (PDF, DOC, DOCX, TXT), PUT to Tika, return extracted text
    - Store extracted text in `documents` SQLite table
    - _Requirements: 4.1, 4.2, 4.3, 4.5_

  - [x] 10.2 Implement document upload UI on ESP32 display
    - Show document selection screen (Resume / Job Description)
    - Trigger HTTP file upload from LittleFS or via serial transfer
    - Display upload progress and success/error on TFT
    - _Requirements: 4.1, 4.2, 4.4_

  - [x] 10.3 Write property test for document extraction
    - **Property 7: Document Information Extraction**
    - For any synthetic document with known keywords, extracted text should contain those keywords
    - **Validates: Requirements 3.1, 3.2, 4.1, 4.2, 4.3**

- [x] 11. Implement interview preparation system
  - [x] 11.1 Implement interview session flow in `/api/chat`
    - When `session_type == "interview_preparation"`, inject resume + JD text into system prompt
    - Generate opening question based on JD requirements and resume skills
    - _Requirements: 3.3, 3.4_

  - [x] 11.2 Implement interview feedback and session summary
    - At session end, call Ollama with summary prompt over full message history
    - Return structured feedback: strengths, weaknesses, improvement areas
    - Store summary in SQLite session record
    - _Requirements: 3.5, 7.3_

  - [x] 11.3 Write property test for interview question relevance
    - **Property 8: Interview Question Relevance**
    - For any resume+JD pair with known keywords, generated questions should reference at least one keyword from each document
    - **Validates: Requirements 3.3**

  - [x] 11.4 Write property test for session feedback generation
    - **Property 10: Session Feedback Generation**
    - For any completed session with ≥2 exchanges, feedback should be non-empty and reference at least one topic
    - **Validates: Requirements 3.5, 7.3**

- [x] 12. Implement adaptive learning and progress tracking
  - [x] 12.1 Implement proficiency assessment in LearningManager
    - After each session, count corrections, response length, topic diversity
    - Update `proficiency_level` in SQLite (scale 1–5)
    - _Requirements: 5.1, 5.2, 5.3, 1.5_

  - [x] 12.2 Implement adaptive difficulty in chat endpoint
    - Include `proficiency_level` in Ollama system prompt to adjust vocabulary complexity
    - Track recurring error patterns in session JSON
    - _Requirements: 1.2, 5.4, 5.5_

  - [x] 12.3 Write property test for progress management
    - **Property 13: Comprehensive Progress Management**
    - For any session with corrections, proficiency level and session count should be updated in SQLite
    - **Validates: Requirements 1.5, 5.1, 5.2, 5.3, 5.4, 5.5, 7.5**

- [x] 13. Implement error handling and graceful degradation
  - [x] 13.1 Add server-side error handling
    - Ollama unavailable → 503 with actionable message
    - Whisper failure → 200 with `{transcript: "", fallback: true}`
    - Piper failure → 200 with empty audio and `{fallback: true}`
    - Tika failure → 422 with "Try TXT format" suggestion
    - _Requirements: 4.4_

  - [x] 13.2 Add ESP32 error handling and display feedback
    - HTTP timeout → show "Server not responding" on TFT, retry once
    - WiFi lost → show reconnecting animation, retry with backoff
    - STT fallback → show text input prompt on TFT
    - TTS fallback → display text response on TFT without audio
    - _Requirements: 4.4_

  - [x] 13.3 Write property test for error handling clarity
    - **Property 11: Error Handling Clarity**
    - For any simulated server error, the ESP32 display message should be a human-readable string (not an HTTP code)
    - **Validates: Requirements 4.4**

- [x] 14. Final checkpoint — Full system integration
  - Verify all personality modes work end-to-end (voice in → voice out)
  - Verify document upload and interview prep flow
  - Verify session persistence and profile updates in SQLite
  - Verify all error fallbacks display correctly on TFT
  - Ask the user if questions arise

## Notes

- Zero paid services: Ollama (free), Whisper.cpp (free), Piper TTS (free), Apache Tika (free), SQLite (free)
- Server runs on local LAN — no internet required after initial model downloads
- Recommended models: `llama3.2:3b` (fast, low RAM) or `mistral:7b` (better quality, needs 8GB RAM)
- Tasks marked `*` are optional test sub-tasks — can be skipped for faster MVP
- Property tests use Python `hypothesis` library (free, open-source)
- ESP32 unit tests use `Unity` test framework via PlatformIO (free)
