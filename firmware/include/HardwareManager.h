#pragma once

#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include <vector>
#include "pins.h"
#include "DisplayManager.h"
#include "AudioManager.h"

// WiFi connection constants
static constexpr uint32_t WIFI_CONNECT_TIMEOUT_MS = 15000;  // 15 s per attempt
static constexpr uint8_t  WIFI_MAX_RETRIES        = 5;
static constexpr uint32_t HTTP_TIMEOUT_MS         = 10000;  // 10 s HTTP timeout
static constexpr uint8_t  HTTP_MAX_RETRIES        = 3;
static constexpr uint32_t HTTP_BACKOFF_BASE_MS    = 500;    // 500 ms, doubles each retry

// =============================================================================
// DisplayData — passed to updateDisplay()
// =============================================================================

struct DisplayData {
    String speaker;   // "user" | "robot" | ""
    String text;
    String state;     // "menu" | "conversation" | "listening" | "thinking" | "error"
};

// =============================================================================
// HardwareManager — top-level hardware orchestration
// =============================================================================

class HardwareManager {
public:
    HardwareManager();

    /**
     * Initialize all hardware subsystems.
     * Call once from setup().
     * @return true if all subsystems initialized successfully.
     */
    bool initializeHardware();

    // --- Audio ---
    void startRecording();
    void stopRecording();
    uint8_t* getAudioBuffer(size_t& len);
    void playAudio(const uint8_t* pcm, size_t len);

    // --- Display ---
    void updateDisplay(const DisplayData& data);
    TouchEvent getTouch();

    // --- Network ---
    /**
     * Connect to WiFi using credentials stored in LittleFS.
     * Falls back to AP config mode if credentials are missing or connection fails.
     * Shows status on the TFT display throughout.
     * @return true if connected to a network (STA or AP mode).
     */
    bool connectWiFi();

    /**
     * HTTP POST with exponential-backoff retry.
     * Requires WiFi to be connected first (call connectWiFi()).
     * @param endpoint  Full URL, e.g. "http://192.168.1.10:8000/api/chat"
     * @param body      JSON request body
     * @param response  Populated with the response body on success
     * @return true on HTTP 2xx response.
     */
    bool httpPost(const String& endpoint, const String& body, String& response);

    /**
     * HTTP POST raw binary data (e.g. PCM audio for STT).
     * Sends with Content-Type: application/octet-stream.
     * @param endpoint  Full URL
     * @param data      Raw bytes to send
     * @param len       Number of bytes
     * @param response  Populated with the response body on success
     * @return true on HTTP 2xx response.
     */
    bool httpPostBinary(const String& endpoint, const uint8_t* data, size_t len, String& response);

    /**
     * HTTP POST JSON body, receive raw binary response (e.g. TTS PCM audio).
     * Checks Content-Type of response — if JSON (fallback), sets fallback=true.
     * @param endpoint  Full URL
     * @param jsonBody  JSON request body
     * @param outBytes  Populated with raw response bytes on success
     * @param fallback  Set to true if server returned a JSON fallback response
     * @return true on HTTP 2xx response.
     */
    bool httpPostBinaryResponse(const String& endpoint, const String& jsonBody,
                                 std::vector<uint8_t>& outBytes, bool& fallback);

    /** Returns true if the ESP32 is currently connected to a WiFi AP. */
    bool isWiFiConnected() const { return WiFi.status() == WL_CONNECTED; }

    // --- Persistent storage (LittleFS) ---
    void saveToLittleFS(const String& key, const String& value);
    String loadFromLittleFS(const String& key);

    /** Direct access to the display manager for callers that need it. */
    DisplayManager& display() { return _display; }

    /** Direct access to the audio manager for callers that need it. */
    AudioManager& audio() { return _audio; }

    /**
     * Upload a file stored in LittleFS to the server /api/document endpoint.
     * Shows progress and result on the TFT display.
     * Requirements: 4.1, 4.2, 4.4
     *
     * @param serverBase  Base URL, e.g. "http://192.168.1.10:8000"
     * @param userId      User ID string
     * @param fsPath      LittleFS path, e.g. "/resume.pdf"
     * @param docType     "resume" or "job_description"
     * @return true on successful upload and extraction.
     */
    bool uploadDocument(const String& serverBase, const String& userId,
                        const String& fsPath, const String& docType);

private:
    bool           _initialized;
    DisplayManager _display;
    AudioManager   _audio;

    // AP config-mode web server (used when no WiFi credentials are stored)
    WebServer*     _apServer;

    // Internal helpers
    bool _connectSTA(const String& ssid, const String& password);
    void _startAPConfigMode();
    void _handleAPRoot();
    void _handleAPSave();
};
