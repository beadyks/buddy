#include <Arduino.h>
#include <vector>
#include "HardwareManager.h"

HardwareManager hw;

// Server base URL — update to match your local server IP
static const char* SERVER_BASE = "http://192.168.1.100:8000";

// ---------------------------------------------------------------------------
// Response parsing helpers
// ---------------------------------------------------------------------------

/**
 * Parse the STT response JSON.
 * Returns the transcript string, or "" on fallback/error.
 * Sets sttFallback=true when the server signals Whisper is unavailable.
 * Requirements: 4.4
 */
static String parseSTTResponse(const String& json, bool& sttFallback) {
    sttFallback = false;
    // Check for fallback flag: {"transcript": "", "fallback": true}
    if (json.indexOf("\"fallback\": true") >= 0 || json.indexOf("\"fallback\":true") >= 0) {
        sttFallback = true;
        return "";
    }
    // Extract transcript value
    int start = json.indexOf("\"transcript\":");
    if (start < 0) return "";
    start = json.indexOf("\"", start + 13);
    if (start < 0) return "";
    int end = json.indexOf("\"", start + 1);
    if (end < 0) return "";
    return json.substring(start + 1, end);
}

/**
 * Parse the chat response JSON and extract the reply field.
 * Requirements: 4.4
 */
static String parseChatReply(const String& json) {
    int start = json.indexOf("\"reply\":");
    if (start < 0) return "";
    start = json.indexOf("\"", start + 8);
    if (start < 0) return "";
    int end = json.indexOf("\"", start + 1);
    if (end < 0) return "";
    return json.substring(start + 1, end);
}

// ---------------------------------------------------------------------------
// Voice interaction loop
// ---------------------------------------------------------------------------

/**
 * Run one full voice exchange:
 *   1. Record audio from mic
 *   2. POST to /api/stt — on STT fallback, show text-input prompt
 *   3. POST to /api/chat — on 503, show "LLM unavailable" error
 *   4. POST to /api/tts — on TTS fallback, display text without audio
 * Requirements: 4.4
 */
static void runVoiceExchange(const String& sessionId, const String& personality,
                              int proficiencyLevel) {
    // --- Step 1: Capture audio ---
    hw.display().showListening();
    hw.startRecording();

    // Accumulate PCM into a heap buffer over ~3 seconds
    // 16kHz × 16-bit × 3s = 96000 bytes
    static const size_t RECORD_BYTES = 96000;
    static uint8_t recordBuf[RECORD_BYTES];
    size_t totalCaptured = 0;
    uint32_t recordStart = millis();

    while (millis() - recordStart < 3000 && totalCaptured < RECORD_BYTES) {
        size_t chunk = 0;
        size_t remaining = RECORD_BYTES - totalCaptured;
        hw.audio().captureAudio(recordBuf + totalCaptured, remaining, chunk);
        totalCaptured += chunk;
    }

    hw.stopRecording();

    size_t audioLen = totalCaptured;
    uint8_t* audioBuf = recordBuf;

    // --- Step 2: STT ---
    hw.display().showThinking();
    String sttResponse;
    bool sttOk = hw.httpPostBinary(
        String(SERVER_BASE) + "/api/stt",
        audioBuf, audioLen,
        sttResponse
    );

    if (!sttOk) {
        // httpPost already showed "Server not responding" on the display
        return;
    }

    bool sttFallback = false;
    String transcript = parseSTTResponse(sttResponse, sttFallback);

    if (sttFallback || transcript.isEmpty()) {
        // Whisper unavailable — show text input prompt (Req 4.4)
        hw.display().showConversation("Input", "STT unavailable.\nType your message.");
        return;
    }

    // --- Step 3: Chat ---
    String chatBody = "{\"session_id\":\"" + sessionId + "\","
                      "\"personality\":\"" + personality + "\","
                      "\"message\":\"" + transcript + "\","
                      "\"proficiency_level\":" + String(proficiencyLevel) + "}";

    String chatResponse;
    bool chatOk = hw.httpPost(
        String(SERVER_BASE) + "/api/chat",
        chatBody,
        chatResponse
    );

    if (!chatOk) {
        // httpPost already showed "Server not responding"
        return;
    }

    // Check for 503 Ollama unavailable (httpPost returns false for non-2xx,
    // but we also check the response body for the detail message)
    if (chatResponse.indexOf("LLM service unavailable") >= 0 ||
        chatResponse.indexOf("ollama serve") >= 0) {
        hw.display().showError("LLM unavailable.\nRun: ollama serve");
        return;
    }

    String reply = parseChatReply(chatResponse);
    if (reply.isEmpty()) {
        hw.display().showError("Empty reply\nfrom server");
        return;
    }

    // --- Step 4: TTS ---
    // TTS returns raw PCM bytes — use a dedicated binary fetch
    String ttsBody = "{\"text\":\"" + reply + "\"}";
    std::vector<uint8_t> ttsAudio;
    bool ttsFallback = false;
    bool ttsOk = hw.httpPostBinaryResponse(
        String(SERVER_BASE) + "/api/tts",
        ttsBody,
        ttsAudio,
        ttsFallback
    );

    if (!ttsOk) {
        hw.display().showConversation(personality, reply);
        return;
    }

    if (ttsFallback || ttsAudio.empty()) {
        hw.display().showConversation(personality, reply);
        return;
    }

    // Play audio and show speaking state
    hw.display().showConversation(personality, reply);
    hw.playAudio(ttsAudio.data(), ttsAudio.size());
}

// ---------------------------------------------------------------------------
// WiFi reconnect with display feedback
// ---------------------------------------------------------------------------

/**
 * Attempt WiFi reconnect with animated display feedback.
 * Shows "Reconnecting..." on the TFT and retries with exponential backoff.
 * Requirements: 4.4
 */
static void handleWiFiLost() {
    uint32_t backoffMs = 2000;
    for (uint8_t attempt = 1; attempt <= 5; attempt++) {
        String msg = "Reconnecting...\nAttempt " + String(attempt) + "/5";
        hw.display().showError(msg);
        Serial.printf("[WiFi] Reconnect attempt %d/5\n", attempt);

        if (hw.connectWiFi()) {
            hw.display().showConversation("WiFi", "Reconnected!");
            delay(1000);
            return;
        }

        delay(backoffMs);
        backoffMs *= 2;
    }
    hw.display().showError("WiFi failed.\nCheck router.");
}

// ---------------------------------------------------------------------------
// setup / loop
// ---------------------------------------------------------------------------

void setup() {
    if (!hw.initializeHardware()) {
        // Halt — hardware init failed, nothing else can run
        while (true) { delay(1000); }
    }

    // Connect to WiFi — shows status on TFT, falls back to AP config mode
    hw.connectWiFi();

    // Show personality selection menu
    hw.display().showPersonalityMenu();
}

void loop() {
    // Monitor WiFi and reconnect if lost (Req 4.4)
    if (!hw.isWiFiConnected()) {
        handleWiFiLost();
    }

    // Poll touch for personality selection or session start
    TouchEvent touch = hw.getTouch();
    if (touch.pressed) {
        // Simple demo: start a voice exchange with default settings
        // Full UI state machine would map touch coordinates to personality buttons
        runVoiceExchange("session-001", "friend", 2);
    }

    delay(50);
}
