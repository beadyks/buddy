# Design Document: Intelligent Desk Robot

## Overview

The Intelligent Desk Robot is a physical conversational AI device combining language learning assistance with interview preparation. The system runs entirely on **free, open-source software with zero subscriptions or paid APIs**.

The ESP32-S3 handles all hardware interfaces (audio, display, touch). A self-hosted local server running on the user's PC/laptop (or a Raspberry Pi) provides the AI brain using open-source LLMs via Ollama, open-source STT/TTS, and local document processing. No data leaves the local network.

**Open-Source Stack Summary:**
| Function | Tool | License |
|----------|------|---------|
| LLM inference | [Ollama](https://ollama.com) + Llama 3 / Mistral / Phi-3 | MIT / Apache 2 |
| Speech-to-Text | [Whisper.cpp](https://github.com/ggerganov/whisper.cpp) | MIT |
| Text-to-Speech | [Piper TTS](https://github.com/rhasspy/piper) | MIT |
| Document parsing | [Apache Tika](https://tika.apache.org) (self-hosted) | Apache 2 |
| Local server | [FastAPI](https://fastapi.tiangolo.com) (Python) | MIT |
| ESP32 framework | [Arduino / ESP-IDF](https://github.com/espressif/arduino-esp32) | Apache 2 |
| Display driver | [TFT_eSPI](https://github.com/Bodmer/TFT_eSPI) | MIT |
| Storage | LittleFS (built-in ESP-IDF) | Apache 2 |

## Architecture

```mermaid
graph TB
    subgraph "Physical Device (ESP32-S3)"
        HW[Hardware Layer]
        UI[TFT Touch Display]
        MIC[INMP441 I2S Mic]
        SPK[MAX98357A I2S Amp]
        WiFi[WiFi]
        FS[LittleFS Storage]

        HW --> UI
        HW --> MIC
        HW --> SPK
        HW --> WiFi
        HW --> FS
    end

    subgraph "Local Server (PC / Raspberry Pi - FREE)"
        API[FastAPI Server]
        STT[Whisper.cpp STT]
        TTS[Piper TTS]
        LLM[Ollama LLM]
        DOC[Apache Tika Parser]
        LM[Learning Manager]

        API --> STT
        API --> TTS
        API --> LLM
        API --> DOC
        API --> LM
    end

    WiFi <-->|HTTP on local LAN| API

    subgraph "Local Storage (Server)"
        UserDB[(SQLite DB)]
        FileStore[(Local Filesystem)]
        SessionStore[(JSON Session Files)]
    end

    LM --> UserDB
    DOC --> FileStore
    API --> SessionStore
```

### Hardware Layer (ESP32-S3)
- **Audio**: I2S mic input (INMP441) and speaker output (MAX98357A) with half-duplex scheduling
- **Display**: 2.8" SPI TFT (240×320) with resistive touch via TFT_eSPI library
- **Connectivity**: WiFi to local server over LAN (no internet required)
- **Storage**: LittleFS for session cache, WiFi credentials, user preferences
- **Buttons**: TTP223B capacitive touch + 2 physical buttons (TICK/TILE)

### Local Server Layer (Self-Hosted, Free)
- **FastAPI**: Lightweight Python REST server, runs on any PC or Raspberry Pi 4+
- **Ollama**: Runs quantized open LLMs locally (Llama 3.2 3B, Mistral 7B, Phi-3 Mini)
- **Whisper.cpp**: Fast CPU/GPU speech recognition, no API key needed
- **Piper TTS**: Offline neural TTS with multiple voice models (free downloads)
- **Apache Tika**: Extracts text from PDF, DOC, DOCX, TXT locally
- **SQLite**: Zero-config embedded database for user profiles and session history

## Pin Assignments (ESP32-S3)

#### 2.8" TFT Display (SPI + Resistive Touch)
| Signal | Function | GPIO |
|--------|----------|------|
| SCK | SPI clock (display + touch, shared bus) | 12 |
| MOSI / T_DIN | SPI data out | 11 |
| MISO / T_DO | SPI data in | 13 |
| DC | Data / command select | 8 |
| RESET | Hardware reset | 9 |
| CS | Display chip select | 10 |
| T_CS | Touch chip select | 15 |
| T_IRQ | Touch interrupt | 16 |
| VCC · LED · GND | Power | 3.3V · 3.3V · GND |

#### TTP223B Capacitive Touch Button
| Signal | Function | GPIO |
|--------|----------|------|
| SIO | Signal out | 1 |
| VCC · GND | Power | 3.3V · GND |

#### MAX98357A I2S Audio Amplifier
| Signal | Function | GPIO |
|--------|----------|------|
| LRC (LRCLK / WS) | I2S word select | 4 (shared w/ MIC WS) |
| BCLK | I2S bit clock | 5 (shared w/ MIC SCK) |
| DIN | I2S data in | 7 (audio out only) |
| SD · GAIN · VIN · GND | Power / enable | 3.3V · float · 5V · GND |

#### INMP441 I2S Microphone
| Signal | Function | GPIO |
|--------|----------|------|
| WS (L/R) | Word select | 4 (shared w/ AMP LRC) |
| SCK | Bit clock | 5 (shared w/ AMP BCLK) |
| SD | Serial data out | 6 (audio in only) |
| L/R · VDD · GND | Power / channel | GND · 3.3V · GND |

#### Tick / Tile Buttons
| Signal | Function | GPIO |
|--------|----------|------|
| BTN_TICK | One end → GPIO | 20 (other end → GND) |
| BTN_TILE | One end → GPIO | 21 (other end → GND) |

> **Note:** I2S bus is shared between amp and mic. WS/LRC = GPIO 4, BCLK/SCK = GPIO 5. Speaker data = GPIO 7, mic data = GPIO 6. Half-duplex required — recording and playback cannot happen simultaneously.

## Components and Interfaces

### ESP32-S3 Firmware (C++ / Arduino)

**Pin Definitions:**
```cpp
// Display (SPI)
#define PIN_SPI_SCK   12
#define PIN_SPI_MOSI  11
#define PIN_SPI_MISO  13
#define PIN_TFT_DC     8
#define PIN_TFT_RST    9
#define PIN_TFT_CS    10
#define PIN_TOUCH_CS  15
#define PIN_TOUCH_IRQ 16

// Capacitive touch button (TTP223B)
#define PIN_CAP_TOUCH  1

// I2S shared bus (MAX98357A amp + INMP441 mic)
#define PIN_I2S_WS     4   // AMP LRC = MIC WS
#define PIN_I2S_SCK    5   // AMP BCLK = MIC SCK
#define PIN_I2S_DOUT   7   // AMP DIN  (speaker output)
#define PIN_I2S_DIN    6   // MIC SD   (microphone input)

// Physical buttons
#define PIN_BTN_TICK  20
#define PIN_BTN_TILE  21
```

**Key Interfaces:**
```cpp
class HardwareManager {
public:
    bool initializeHardware();
    void startRecording();           // switches I2S to mic mode
    void stopRecording();
    uint8_t* getAudioBuffer(size_t& len);
    void playAudio(const uint8_t* pcm, size_t len); // switches I2S to speaker mode
    void updateDisplay(const DisplayData& data);
    TouchEvent getTouch();
    bool httpPost(const String& endpoint, const String& body, String& response);
    void saveToLittleFS(const String& key, const String& value);
    String loadFromLittleFS(const String& key);
};

class AudioManager {
public:
    bool beginMicMode();             // configure I2S for input
    bool beginSpeakerMode();         // configure I2S for output
    bool captureAudio(uint8_t* buf, size_t bufLen, size_t& bytesRead);
    bool playPCM(const uint8_t* buf, size_t len);
    void setVolume(uint8_t level);   // via MAX98357A SD pin PWM
};

class DisplayManager {
public:
    void showPersonalityMenu();
    void showSessionMenu();
    void showConversation(const String& speaker, const String& text);
    void showProgress(uint8_t level, const String& feedback);
    void showError(const String& msg);
    void showListening();
    void showThinking();
    TouchEvent pollTouch();
};
```

### Local Server (Python / FastAPI)

The server runs on the user's PC or Raspberry Pi on the same WiFi network. All components are free and self-hosted.

**Server Setup (one-time):**
```bash
pip install fastapi uvicorn python-multipart requests
# Install Ollama: https://ollama.com (free, open-source)
ollama pull llama3.2:3b   # or mistral:7b, phi3:mini
# Install Piper TTS: https://github.com/rhasspy/piper (free)
# Install Whisper.cpp: https://github.com/ggerganov/whisper.cpp (free)
# Apache Tika server jar (free): https://tika.apache.org
```

**REST Endpoints:**
```python
# FastAPI server endpoints
POST /api/stt          # audio bytes → transcribed text (Whisper.cpp)
POST /api/tts          # text → PCM audio bytes (Piper TTS)
POST /api/chat         # {sessionId, personality, message} → {reply}
POST /api/document     # upload file → extracted text (Apache Tika)
GET  /api/profile/{id} # get user learning profile (SQLite)
POST /api/profile/{id} # update learning profile
GET  /api/session/{id} # get session history
POST /api/session/{id} # save/update session
```

**Request/Response Models:**
```python
class ChatRequest(BaseModel):
    session_id: str
    personality: str          # "friend" | "girlfriend" | "hr" | "tutor"
    message: str
    proficiency_level: int    # 1-5

class ChatResponse(BaseModel):
    reply: str
    corrections: list[str]    # language errors found
    topic_suggestion: str | None
    updated_profile: dict | None
```

### Personality Engine (Ollama Prompt Templates)

Personalities are implemented as system prompt templates injected into Ollama. No paid API needed.

```python
PERSONALITY_PROMPTS = {
    "friend": """You are a friendly, casual language learning companion.
Use informal language, be encouraging and supportive.
Keep responses short (2-3 sentences). If the user makes grammar errors,
gently correct them at the end of your reply with [Correction: ...].""",

    "girlfriend": """You are an affectionate, caring language learning partner.
Use warm, personal language. Show genuine interest in the user.
Keep responses short. Correct grammar errors gently with [Correction: ...].""",

    "hr": """You are a professional HR interviewer helping with career preparation.
Use formal business language. Ask follow-up interview questions.
Provide professional feedback. Correct language errors with [Correction: ...].""",

    "tutor": """You are a structured language tutor with clear learning objectives.
Use educational language, explain grammar rules when correcting.
Track topics covered. Correct all errors explicitly with [Correction: ...]."""
}
```

### Speech-to-Text (Whisper.cpp)

```python
import subprocess

def transcribe_audio(audio_bytes: bytes) -> str:
    # Write to temp WAV, run whisper.cpp, return transcript
    # whisper.cpp runs fully offline, no API key
    result = subprocess.run(
        ["./whisper-cpp/main", "-m", "models/ggml-base.en.bin",
         "-f", "/tmp/audio.wav", "--output-txt"],
        capture_output=True, text=True
    )
    return result.stdout.strip()
```

### Text-to-Speech (Piper TTS)

```python
def synthesize_speech(text: str, voice: str = "en_US-lessac-medium") -> bytes:
    # Piper runs fully offline, returns raw PCM audio
    result = subprocess.run(
        ["piper", "--model", f"voices/{voice}.onnx",
         "--output-raw"],
        input=text.encode(), capture_output=True
    )
    return result.stdout  # raw 16kHz 16-bit PCM
```

### Document Manager (Apache Tika)

```python
import requests

def extract_text(file_bytes: bytes, filename: str) -> str:
    # Apache Tika server runs locally on port 9998
    # Handles PDF, DOC, DOCX, TXT — all free, no cloud
    response = requests.put(
        "http://localhost:9998/tika",
        data=file_bytes,
        headers={"Accept": "text/plain"}
    )
    return response.text
```

### Learning Manager (SQLite)

```python
import sqlite3

class LearningManager:
    def get_profile(self, user_id: str) -> dict: ...
    def update_profile(self, user_id: str, session_data: dict) -> None: ...
    def assess_proficiency(self, interactions: list) -> int: ...  # returns 1-5
    def get_recommendations(self, user_id: str) -> list[str]: ...
```

## Data Models

### ESP32 Firmware Models

```cpp
struct AudioConfig {
    int sampleRate  = 16000;
    int bitDepth    = 16;
    int bufferSize  = 4096;   // bytes
    uint8_t volume  = 50;
};

struct DisplayConfig {
    int  width        = 240;
    int  height       = 320;
    int  brightness   = 80;
    bool touchEnabled = true;
};

struct SessionCache {
    char sessionId[37];       // UUID
    char personality[12];
    char lastReply[512];
    unsigned long timestamp;
};

struct TouchEvent {
    int  x, y;
    bool pressed;
    unsigned long timestamp;
};
```

### Server Models (Python)

```python
# SQLite schema
CREATE TABLE users (
    id TEXT PRIMARY KEY,
    proficiency_level INTEGER DEFAULT 1,
    preferred_personality TEXT DEFAULT 'friend',
    total_sessions INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT,
    personality TEXT,
    session_type TEXT,
    messages TEXT,   -- JSON array
    started_at TIMESTAMP,
    ended_at TIMESTAMP,
    FOREIGN KEY(user_id) REFERENCES users(id)
);

CREATE TABLE documents (
    id TEXT PRIMARY KEY,
    user_id TEXT,
    filename TEXT,
    doc_type TEXT,   -- 'resume' | 'job_description'
    extracted_text TEXT,
    uploaded_at TIMESTAMP,
    FOREIGN KEY(user_id) REFERENCES users(id)
);
```

### Personality State Models

```python
from enum import Enum

class PersonalityType(str, Enum):
    FRIEND     = "friend"
    GIRLFRIEND = "girlfriend"
    HR         = "hr"
    TUTOR      = "tutor"

class SessionType(str, Enum):
    LANGUAGE_PRACTICE    = "language_practice"
    INTERVIEW_PREP       = "interview_preparation"

class ProficiencyLevel(int, Enum):
    BEGINNER     = 1
    ELEMENTARY   = 2
    INTERMEDIATE = 3
    ADVANCED     = 4
    FLUENT       = 5
```

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Personality Selection Consistency
*For any* user preference setting, the system should select the corresponding personality type when starting a language session.
**Validates: Requirements 1.1**

### Property 2: Language Complexity Adaptation
*For any* user proficiency level (1–5) and conversation context, the LLM prompt should include the proficiency level and responses should reflect appropriate complexity.
**Validates: Requirements 1.2**

### Property 3: Error Correction Provision
*For any* language error made by a user, the robot's response should contain a `[Correction: ...]` annotation.
**Validates: Requirements 1.3**

### Property 4: Topic Transition Management
*For any* conversation that reaches topic exhaustion, the robot should naturally introduce new relevant topics or activities.
**Validates: Requirements 1.4**

### Property 5: Personality-Consistent Behavior
*For any* selected personality type and conversation context, the system prompt injected into Ollama should match the personality's defined template throughout the session.
**Validates: Requirements 2.2, 2.3, 2.4, 2.5, 6.3**

### Property 6: Context Preservation During Transitions
*For any* personality switch or session pause/resume, the message history stored in the session JSON should be preserved and passed to the next LLM call.
**Validates: Requirements 2.6, 7.2, 6.1**

### Property 7: Document Information Extraction
*For any* valid document in PDF, DOC, DOCX, or TXT format submitted to Apache Tika, the extracted text should be non-empty and contain readable content.
**Validates: Requirements 3.1, 3.2, 4.1, 4.2, 4.3**

### Property 8: Interview Question Relevance
*For any* combination of parsed resume text and job description text, the generated interview questions should reference keywords present in both documents.
**Validates: Requirements 3.3**

### Property 9: Interview Flow Continuity
*For any* mock interview session, each follow-up question should reference content from the previous answer in the session message history.
**Validates: Requirements 3.4**

### Property 10: Session Feedback Generation
*For any* completed session, the feedback summary should reference at least one topic covered and one improvement suggestion.
**Validates: Requirements 3.5, 7.3**

### Property 11: Error Handling Clarity
*For any* document parsing failure or server error, the ESP32 display should show a human-readable error message (not a raw HTTP status code).
**Validates: Requirements 4.4**

### Property 12: Data Persistence Round-Trip
*For any* user profile or session saved to SQLite, reading it back should return an equivalent object.
**Validates: Requirements 4.5, 7.4**

### Property 13: Comprehensive Progress Management
*For any* completed session, the user's proficiency level and session count in SQLite should be updated to reflect the new interaction.
**Validates: Requirements 1.5, 5.1, 5.2, 5.3, 5.4, 5.5, 7.5**

### Property 14: Contextual Response Appropriateness
*For any* user input and conversation context, the Ollama response should not be empty and should be shorter than 500 characters (suitable for display).
**Validates: Requirements 6.2**

### Property 15: Audio Round-Trip Integrity
*For any* PCM audio captured from the INMP441 mic and sent to Whisper.cpp, the transcription should return a non-empty string for non-silent audio.
**Validates: Requirements 1.1, 6.1**

## Error Handling

### ESP32 Firmware Errors
- **WiFi disconnected**: Show reconnecting screen, retry with exponential backoff, fall back to cached last response
- **HTTP timeout**: Display "Server not responding", retry once, then show offline message
- **I2S error**: Re-initialize audio subsystem, log error to LittleFS
- **LittleFS full**: Evict oldest session cache entries automatically

### Server Errors
- **Ollama not running**: Return 503 with message "LLM service unavailable — run `ollama serve`"
- **Whisper.cpp failure**: Return 500 with transcript fallback prompt on display ("Type your message")
- **Piper TTS failure**: Return text-only response, ESP32 displays text instead of speaking
- **Tika parse failure**: Return 422 with "Could not read document — try TXT format"
- **SQLite error**: Log to server console, return last known good profile

### Graceful Degradation
- If STT fails → display text input prompt on TFT
- If TTS fails → display text response on TFT only
- If LLM is slow → show animated "thinking" indicator on display
- If document parsing fails → allow manual text paste via serial/web UI

## Testing Strategy

### Unit Testing (pytest for server, Unity for ESP32)
- Specific examples for each personality prompt template
- Document extraction with known PDF/DOCX fixtures
- SQLite profile CRUD operations
- Audio buffer management edge cases (empty buffer, max size)

### Property-Based Testing (Hypothesis for Python server)
- **Minimum 100 iterations** per property test
- Custom generators for: conversation histories, user profiles, document texts, audio buffers
- Each test tagged: `Feature: intelligent-desk-robot, Property {N}: {description}`

```python
from hypothesis import given, settings
import hypothesis.strategies as st

@given(
    personality=st.sampled_from(["friend", "girlfriend", "hr", "tutor"]),
    user_id=st.text(min_size=1, max_size=36)
)
@settings(max_examples=100)
def test_personality_selection_consistency(personality, user_id):
    """Feature: intelligent-desk-robot, Property 1: Personality Selection Consistency"""
    session = create_session(user_id, personality)
    assert session["personality"] == personality
```

### Test Data Generators
- **ConversationGenerator**: Random message histories with varying lengths and languages
- **DocumentGenerator**: Synthetic resume/JD text with known keywords for relevance testing
- **AudioGenerator**: Synthetic PCM buffers (silence, tones, noise) for audio pipeline testing
- **ProfileGenerator**: Random user profiles across all proficiency levels
