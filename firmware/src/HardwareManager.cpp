#include "HardwareManager.h"
#include "DisplayManager.h"
#include "AudioManager.h"

#include <LittleFS.h>
#include <WiFi.h>
#include <WebServer.h>
#include <HTTPClient.h>
#include <vector>

// =============================================================================
// Constructor
// =============================================================================

HardwareManager::HardwareManager()
    : _initialized(false), _apServer(nullptr)
{}

// =============================================================================
// initializeHardware
// =============================================================================

bool HardwareManager::initializeHardware() {
    Serial.begin(115200);
    Serial.println("[HW] Initializing hardware...");

    // --- GPIO: buttons ---
    pinMode(PIN_CAP_TOUCH, INPUT);
    pinMode(PIN_BTN_TICK,  INPUT_PULLUP);
    pinMode(PIN_BTN_TILE,  INPUT_PULLUP);

    // --- LittleFS ---
    if (!LittleFS.begin(true /* format on fail */)) {
        Serial.println("[HW] ERROR: LittleFS mount failed");
        return false;
    }
    Serial.println("[HW] LittleFS OK");

    // --- Display (TFT_eSPI via DisplayManager) ---
    _display.begin();
    // Load touch calibration from LittleFS (uses already-mounted filesystem)
    _display.loadCalibration([](const String& key) -> String {
        File f = LittleFS.open("/" + key + ".txt", "r");
        if (!f) return "";
        String v = f.readString();
        f.close();
        return v;
    });
    Serial.printf("[HW] Display SPI: SCK=%d MOSI=%d MISO=%d DC=%d RST=%d CS=%d\n",
                  PIN_SPI_SCK, PIN_SPI_MOSI, PIN_SPI_MISO,
                  PIN_TFT_DC, PIN_TFT_RST, PIN_TFT_CS);

    // --- I2S (AudioManager initializes on demand in Task 3) ---
    Serial.printf("[HW] I2S bus: WS=%d SCK=%d DOUT=%d DIN=%d\n",
                  PIN_I2S_WS, PIN_I2S_SCK, PIN_I2S_DOUT, PIN_I2S_DIN);

    _initialized = true;
    Serial.println("[HW] Hardware initialization complete");
    return true;
}

// =============================================================================
// Audio — delegates to AudioManager (half-duplex I2S)
// =============================================================================

void HardwareManager::startRecording() {
    if (!_audio.switchToMic()) {
        Serial.println("[HW] ERROR: failed to switch to mic mode");
    }
}

void HardwareManager::stopRecording() {
    _audio.stop();
}

uint8_t* HardwareManager::getAudioBuffer(size_t& len) {
    return _audio.getRingBuffer(len);
}

void HardwareManager::playAudio(const uint8_t* pcm, size_t len) {
    if (!_audio.switchToSpeaker()) {
        Serial.println("[HW] ERROR: failed to switch to speaker mode");
        return;
    }
    _audio.playPCM(pcm, len);
}

// =============================================================================
// Display stubs (implemented in Task 2 — DisplayManager)
// =============================================================================

void HardwareManager::updateDisplay(const DisplayData& data) {
    if (data.state == "menu") {
        _display.showPersonalityMenu();
    } else if (data.state == "document_menu") {
        _display.showDocumentMenu();
    } else if (data.state == "upload_progress") {
        // data.text encodes "progress:message", e.g. "50:Uploading..."
        int sep = data.text.indexOf(':');
        int progress = (sep > 0) ? data.text.substring(0, sep).toInt() : -1;
        String msg   = (sep > 0) ? data.text.substring(sep + 1) : data.text;
        _display.showUploadProgress(progress, msg);
    } else if (data.state == "conversation") {
        _display.showConversation(data.speaker, data.text);
    } else if (data.state == "listening") {
        _display.showListening();
    } else if (data.state == "thinking") {
        _display.showThinking();
    } else if (data.state == "error") {
        _display.showError(data.text);
    }
}

TouchEvent HardwareManager::getTouch() {
    return _display.pollTouch();
}

// =============================================================================
// Network — WiFi connection + HTTP client with exponential-backoff retry
// =============================================================================

bool HardwareManager::connectWiFi() {
    // Load stored credentials
    String ssid     = loadFromLittleFS("wifi_ssid");
    String password = loadFromLittleFS("wifi_password");

    if (ssid.length() > 0) {
        Serial.printf("[WiFi] Connecting to SSID: %s\n", ssid.c_str());
        if (_connectSTA(ssid, password)) {
            Serial.printf("[WiFi] Connected. IP: %s\n", WiFi.localIP().toString().c_str());
            _display.showConversation("WiFi", "Connected: " + WiFi.localIP().toString());
            return true;
        }
        Serial.println("[WiFi] STA connection failed — falling back to AP mode");
    } else {
        Serial.println("[WiFi] No credentials stored — starting AP config mode");
    }

    _startAPConfigMode();
    return true;  // AP mode is active; caller can serve config page
}

bool HardwareManager::_connectSTA(const String& ssid, const String& password) {
    WiFi.mode(WIFI_STA);
    WiFi.begin(ssid.c_str(), password.c_str());

    _display.showThinking();  // show "connecting" animation

    uint32_t start = millis();
    while (WiFi.status() != WL_CONNECTED) {
        if (millis() - start > WIFI_CONNECT_TIMEOUT_MS) {
            WiFi.disconnect(true);
            return false;
        }
        delay(250);
    }
    return true;
}

// ---------------------------------------------------------------------------
// AP config mode — hosts a minimal HTML form so the user can enter WiFi creds
// ---------------------------------------------------------------------------

void HardwareManager::_startAPConfigMode() {
    const char* apSSID = "DeskRobot-Setup";
    WiFi.mode(WIFI_AP);
    WiFi.softAP(apSSID);

    Serial.printf("[WiFi] AP mode active. SSID: %s  IP: %s\n",
                  apSSID, WiFi.softAPIP().toString().c_str());

    _display.showError("AP: " + String(apSSID) + "\n" + WiFi.softAPIP().toString());

    if (_apServer) {
        delete _apServer;
    }
    _apServer = new WebServer(80);

    // Capture 'this' for the lambda handlers
    _apServer->on("/", [this]() { _handleAPRoot(); });
    _apServer->on("/save", HTTP_POST, [this]() { _handleAPSave(); });
    _apServer->begin();

    // Block here and serve config requests until credentials are saved
    Serial.println("[WiFi] Waiting for WiFi credentials via AP config page...");
    while (true) {
        _apServer->handleClient();
        delay(10);
        // After _handleAPSave() stores credentials it calls ESP.restart(),
        // so this loop only exits via reboot.
    }
}

void HardwareManager::_handleAPRoot() {
    const char* html =
        "<!DOCTYPE html><html><body>"
        "<h2>Desk Robot WiFi Setup</h2>"
        "<form method='POST' action='/save'>"
        "SSID: <input name='ssid' type='text'><br>"
        "Password: <input name='pass' type='password'><br>"
        "<input type='submit' value='Save &amp; Reboot'>"
        "</form></body></html>";
    _apServer->send(200, "text/html", html);
}

void HardwareManager::_handleAPSave() {
    if (_apServer->hasArg("ssid") && _apServer->hasArg("pass")) {
        saveToLittleFS("wifi_ssid",     _apServer->arg("ssid"));
        saveToLittleFS("wifi_password", _apServer->arg("pass"));
        _apServer->send(200, "text/html",
            "<html><body><p>Saved! Rebooting...</p></body></html>");
        delay(1000);
        ESP.restart();
    } else {
        _apServer->send(400, "text/plain", "Missing ssid or pass");
    }
}

// ---------------------------------------------------------------------------
// httpPostBinaryResponse — POST JSON, receive raw binary (e.g. TTS PCM)
// ---------------------------------------------------------------------------

bool HardwareManager::httpPostBinaryResponse(const String& endpoint, const String& jsonBody,
                                              std::vector<uint8_t>& outBytes, bool& fallback) {
    fallback = false;
    if (WiFi.status() != WL_CONNECTED) {
        _display.showError("No WiFi");
        return false;
    }

    HTTPClient http;
    http.begin(endpoint);
    http.addHeader("Content-Type", "application/json");
    http.setTimeout(HTTP_TIMEOUT_MS);

    int httpCode = http.POST(jsonBody);

    if (httpCode < 200 || httpCode >= 300) {
        Serial.printf("[HTTP] TTS POST error %d\n", httpCode);
        http.end();
        _display.showError("Server not responding");
        return false;
    }

    // Check Content-Type — if JSON, it's a fallback response
    String contentType = http.header("Content-Type");
    if (contentType.indexOf("application/json") >= 0 ||
        contentType.indexOf("text/") >= 0) {
        fallback = true;
        http.end();
        return true;
    }

    // Stream binary response into outBytes
    int contentLen = http.getSize();
    WiFiClient* stream = http.getStreamPtr();

    if (contentLen > 0) {
        outBytes.resize(contentLen);
        size_t offset = 0;
        while (offset < (size_t)contentLen && stream->connected()) {
            if (stream->available()) {
                outBytes[offset++] = stream->read();
            }
        }
    } else {
        // Chunked — read until connection closes
        while (stream->connected() || stream->available()) {
            if (stream->available()) {
                outBytes.push_back(stream->read());
            }
        }
    }

    http.end();
    return true;
}

// ---------------------------------------------------------------------------
// httpPostBinary — POST raw bytes (e.g. PCM audio for STT)
// ---------------------------------------------------------------------------

bool HardwareManager::httpPostBinary(const String& endpoint, const uint8_t* data,
                                      size_t len, String& response) {
    if (WiFi.status() != WL_CONNECTED) {
        _display.showError("No WiFi");
        return false;
    }

    HTTPClient http;
    http.begin(endpoint);
    http.addHeader("Content-Type", "application/octet-stream");
    http.setTimeout(HTTP_TIMEOUT_MS);

    int httpCode = http.POST(const_cast<uint8_t*>(data), len);

    if (httpCode >= 200 && httpCode < 300) {
        response = http.getString();
        http.end();
        return true;
    }

    Serial.printf("[HTTP] Binary POST error %d\n", httpCode);
    response = http.getString();
    http.end();
    _display.showError("Server not responding");
    return false;
}



bool HardwareManager::httpPost(const String& endpoint, const String& body, String& response) {
    if (WiFi.status() != WL_CONNECTED) {
        Serial.println("[HTTP] Not connected to WiFi");
        _display.showError("No WiFi");
        return false;
    }

    uint32_t backoffMs = HTTP_BACKOFF_BASE_MS;

    for (uint8_t attempt = 1; attempt <= HTTP_MAX_RETRIES; attempt++) {
        Serial.printf("[HTTP] POST %s (attempt %d/%d)\n",
                      endpoint.c_str(), attempt, HTTP_MAX_RETRIES);

        HTTPClient http;
        http.begin(endpoint);
        http.addHeader("Content-Type", "application/json");
        http.setTimeout(HTTP_TIMEOUT_MS);

        int httpCode = http.POST(body);

        if (httpCode >= 200 && httpCode < 300) {
            response = http.getString();
            http.end();
            Serial.printf("[HTTP] OK %d\n", httpCode);
            return true;
        }

        Serial.printf("[HTTP] Error %d on attempt %d\n", httpCode, attempt);
        response = http.getString();  // capture error body for diagnostics
        http.end();

        if (attempt < HTTP_MAX_RETRIES) {
            String msg = "Retry " + String(attempt) + "/" + String(HTTP_MAX_RETRIES - 1);
            _display.showError(msg);
            Serial.printf("[HTTP] Waiting %u ms before retry\n", backoffMs);
            delay(backoffMs);
            backoffMs *= 2;  // exponential backoff

            // Attempt WiFi reconnect if connection dropped between retries
            if (WiFi.status() != WL_CONNECTED) {
                Serial.println("[HTTP] WiFi dropped — reconnecting...");
                _display.showThinking();
                String ssid     = loadFromLittleFS("wifi_ssid");
                String password = loadFromLittleFS("wifi_password");
                _connectSTA(ssid, password);
            }
        }
    }

    _display.showError("Server not responding");
    Serial.println("[HTTP] All retries exhausted");
    return false;
}

// =============================================================================
// Document upload (multipart/form-data → /api/document)
// Requirements: 4.1, 4.2, 4.4
// =============================================================================

bool HardwareManager::uploadDocument(const String& serverBase, const String& userId,
                                      const String& fsPath, const String& docType) {
    if (WiFi.status() != WL_CONNECTED) {
        _display.showError("No WiFi\nConnect first");
        return false;
    }

    // Open file from LittleFS
    File f = LittleFS.open(fsPath, "r");
    if (!f) {
        _display.showUploadProgress(-1, "File not found:\n" + fsPath);
        return false;
    }

    size_t fileSize = f.size();
    if (fileSize == 0) {
        f.close();
        _display.showUploadProgress(-1, "File is empty");
        return false;
    }

    // Read file into buffer
    uint8_t* buf = new uint8_t[fileSize];
    f.read(buf, fileSize);
    f.close();

    // Extract filename from path
    String filename = fsPath;
    int slashIdx = fsPath.lastIndexOf('/');
    if (slashIdx >= 0) filename = fsPath.substring(slashIdx + 1);

    _display.showUploadProgress(10, "Connecting...");

    // Build multipart/form-data body manually
    String boundary = "----ESP32Boundary7a3f";
    String url = serverBase + "/api/document?user_id=" + userId + "&doc_type=" + docType;

    HTTPClient http;
    http.begin(url);
    http.setTimeout(HTTP_TIMEOUT_MS);

    String header =
        "--" + boundary + "\r\n"
        "Content-Disposition: form-data; name=\"file\"; filename=\"" + filename + "\"\r\n"
        "Content-Type: application/octet-stream\r\n\r\n";
    String footer = "\r\n--" + boundary + "--\r\n";

    size_t totalLen = header.length() + fileSize + footer.length();
    http.addHeader("Content-Type", "multipart/form-data; boundary=" + boundary);
    http.addHeader("Content-Length", String(totalLen));

    _display.showUploadProgress(30, "Uploading...");

    // Stream the multipart body
    WiFiClient* stream = http.getStreamPtr();
    stream->print(header);
    stream->write(buf, fileSize);
    stream->print(footer);
    delete[] buf;

    _display.showUploadProgress(70, "Processing...");

    int httpCode = http.POST("");  // body already streamed
    String responseBody = http.getString();
    http.end();

    if (httpCode == 200) {
        _display.showUploadProgress(100, "Document ready!");
        Serial.printf("[DOC] Upload OK: %s\n", responseBody.c_str());
        return true;
    } else if (httpCode == 422) {
        // Tika parse failure — show human-readable suggestion (Req 4.4)
        _display.showUploadProgress(-1, "Cannot read file.\nTry TXT format.");
        Serial.printf("[DOC] Tika error 422: %s\n", responseBody.c_str());
        return false;
    } else {
        String errMsg = "Upload failed\n(HTTP " + String(httpCode) + ")";
        _display.showUploadProgress(-1, errMsg);
        Serial.printf("[DOC] Upload error %d: %s\n", httpCode, responseBody.c_str());
        return false;
    }
}

// =============================================================================
// LittleFS persistence
// =============================================================================

void HardwareManager::saveToLittleFS(const String& key, const String& value) {
    String path = "/" + key + ".txt";
    File f = LittleFS.open(path, "w");
    if (!f) {
        Serial.printf("[FS] ERROR: cannot open %s for write\n", path.c_str());
        return;
    }
    f.print(value);
    f.close();
}

String HardwareManager::loadFromLittleFS(const String& key) {
    String path = "/" + key + ".txt";
    File f = LittleFS.open(path, "r");
    if (!f) {
        return "";  // key not found — caller handles missing value
    }
    String value = f.readString();
    f.close();
    return value;
}
