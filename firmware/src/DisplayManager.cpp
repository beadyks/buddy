#include "DisplayManager.h"

// =============================================================================
// Colour palette (RGB565)
// =============================================================================
#define COL_BG          0x0000   // Black
#define COL_HEADER      0x1A3A   // Dark teal
#define COL_WHITE       0xFFFF
#define COL_LIGHT_GREY  0xC618
#define COL_ACCENT      0x07FF   // Cyan
#define COL_ERROR       0xF800   // Red
#define COL_LISTEN      0x07E0   // Green
#define COL_THINK       0xFFE0   // Yellow
#define COL_FRIEND      0x3666   // Muted blue
#define COL_GF          0xF81F   // Magenta
#define COL_HR          0x001F   // Blue
#define COL_TUTOR       0x07E0   // Green

// Calibration LittleFS keys
static const char* CAL_KEY_X_SCALE  = "cal_x_scale";
static const char* CAL_KEY_Y_SCALE  = "cal_y_scale";
static const char* CAL_KEY_X_OFFSET = "cal_x_offset";
static const char* CAL_KEY_Y_OFFSET = "cal_y_offset";

// Default calibration (raw ADC range ~200–3900 → 0–239 / 0–319)
static const float  DEFAULT_X_SCALE  = 0.0683f;   // 240 / (3800 - 290)
static const float  DEFAULT_Y_SCALE  = 0.0939f;   // 320 / (3800 - 390)
static const int    DEFAULT_X_OFFSET = -20;
static const int    DEFAULT_Y_OFFSET = -37;

// =============================================================================
// Constructor
// =============================================================================

DisplayManager::DisplayManager()
    : _tft(),
      _calX_scale(DEFAULT_X_SCALE),
      _calY_scale(DEFAULT_Y_SCALE),
      _calX_offset(DEFAULT_X_OFFSET),
      _calY_offset(DEFAULT_Y_OFFSET),
      _calLoaded(false)
{}

// =============================================================================
// begin
// =============================================================================

void DisplayManager::begin() {
    _tft.init();
    _tft.setRotation(0);          // Portrait, connector at bottom
    _tft.fillScreen(COL_BG);
    _tft.setTextColor(COL_WHITE, COL_BG);
    _tft.setTextSize(1);
}

// =============================================================================
// showPersonalityMenu
// =============================================================================

void DisplayManager::showPersonalityMenu() {
    _tft.fillScreen(COL_BG);
    _drawHeader("Choose Personality", COL_HEADER);

    // Four personality buttons — 2×2 grid
    // Each cell: 110×110 px, 10 px margin
    struct { const char* label; uint16_t color; int x; int y; } buttons[4] = {
        { "Friend",    COL_FRIEND, 10,  60  },
        { "Girlfriend",COL_GF,    125, 60  },
        { "HR",        COL_HR,    10,  180 },
        { "Tutor",     COL_TUTOR, 125, 180 },
    };

    for (auto& b : buttons) {
        _tft.fillRoundRect(b.x, b.y, 105, 105, 10, b.color);
        _tft.setTextColor(COL_WHITE, b.color);
        _tft.setTextDatum(MC_DATUM);
        _tft.drawString(b.label, b.x + 52, b.y + 52, 4);
    }
    _tft.setTextDatum(TL_DATUM);
}

// =============================================================================
// showConversation
// =============================================================================

void DisplayManager::showConversation(const String& speaker, const String& text) {
    _tft.fillScreen(COL_BG);
    _drawHeader(speaker, COL_HEADER);

    // Word-wrap text into the body area (y=40 to y=310)
    _tft.setTextColor(COL_WHITE, COL_BG);
    _tft.setTextWrap(true);
    _tft.setCursor(5, 45);
    _tft.setTextFont(2);
    _tft.print(text);
    _tft.setTextWrap(false);
}

// =============================================================================
// showError
// =============================================================================

void DisplayManager::showError(const String& msg) {
    _tft.fillScreen(COL_BG);
    _drawHeader("Error", COL_ERROR);

    _tft.setTextColor(COL_WHITE, COL_BG);
    _tft.setTextWrap(true);
    _tft.setCursor(5, 45);
    _tft.setTextFont(2);
    _tft.print(msg);
    _tft.setTextWrap(false);
}

// =============================================================================
// showListening
// =============================================================================

void DisplayManager::showListening() {
    _tft.fillScreen(COL_BG);
    _drawHeader("Listening...", COL_LISTEN);

    // Pulsing circle indicator
    _tft.fillCircle(120, 180, 50, COL_LISTEN);
    _tft.setTextColor(COL_BG, COL_LISTEN);
    _tft.setTextDatum(MC_DATUM);
    _tft.drawString("MIC", 120, 180, 4);
    _tft.setTextDatum(TL_DATUM);

    _drawCenteredText("Speak now...", 260, COL_LIGHT_GREY, 2);
}

// =============================================================================
// showDocumentMenu
// =============================================================================

void DisplayManager::showDocumentMenu() {
    _tft.fillScreen(COL_BG);
    _drawHeader("Upload Document", COL_HEADER);

    // Two large buttons: Resume (top) and Job Description (bottom)
    // Resume button — blue
    _tft.fillRoundRect(15, 70, 210, 80, 12, COL_HR);
    _tft.setTextColor(COL_WHITE, COL_HR);
    _tft.setTextDatum(MC_DATUM);
    _tft.drawString("Resume", 120, 110, 4);

    // Job Description button — teal
    _tft.fillRoundRect(15, 175, 210, 80, 12, COL_HEADER);
    _tft.setTextColor(COL_WHITE, COL_HEADER);
    _tft.drawString("Job Description", 120, 215, 3);

    _tft.setTextDatum(TL_DATUM);
    _drawCenteredText("Select document type", 285, COL_LIGHT_GREY, 2);
}

// =============================================================================
// showUploadProgress
// =============================================================================

void DisplayManager::showUploadProgress(int progress, const String& message) {
    _tft.fillScreen(COL_BG);

    if (progress < 0) {
        // Error state
        _drawHeader("Upload Failed", COL_ERROR);
        _tft.setTextColor(COL_WHITE, COL_BG);
        _tft.setTextWrap(true);
        _tft.setCursor(5, 50);
        _tft.setTextFont(2);
        _tft.print(message);
        _tft.setTextWrap(false);
        _drawCenteredText("Tap to retry", 290, COL_LIGHT_GREY, 2);
    } else if (progress >= 100) {
        // Success state
        _drawHeader("Upload Complete", COL_LISTEN);
        _tft.setTextColor(COL_LISTEN, COL_BG);
        _tft.setTextDatum(MC_DATUM);
        _tft.drawString("Done!", 120, 160, 6);
        _tft.setTextDatum(TL_DATUM);
        _drawCenteredText(message, 230, COL_WHITE, 2);
    } else {
        // In-progress state
        _drawHeader("Uploading...", COL_THINK);

        // Progress bar background
        _tft.fillRoundRect(10, 140, 220, 24, 6, COL_LIGHT_GREY);
        // Progress bar fill
        int fillW = static_cast<int>(220.0f * progress / 100.0f);
        if (fillW > 0) {
            _tft.fillRoundRect(10, 140, fillW, 24, 6, COL_THINK);
        }
        // Percentage label
        String pct = String(progress) + "%";
        _tft.setTextColor(COL_WHITE, COL_BG);
        _tft.setTextDatum(MC_DATUM);
        _tft.drawString(pct, 120, 185, 4);
        _tft.setTextDatum(TL_DATUM);

        _drawCenteredText(message, 230, COL_LIGHT_GREY, 2);
    }
}

// =============================================================================
// showThinking
// =============================================================================

void DisplayManager::showThinking() {
    _tft.fillScreen(COL_BG);
    _drawHeader("Thinking...", COL_THINK);

    // Animated dots — draw three dots as a static frame
    // (caller can call this repeatedly for animation)
    _tft.setTextColor(COL_THINK, COL_BG);
    _tft.setTextDatum(MC_DATUM);
    _tft.drawString("...", 120, 180, 7);
    _tft.setTextDatum(TL_DATUM);

    _drawCenteredText("Processing...", 260, COL_LIGHT_GREY, 2);
}

// =============================================================================
// pollTouch
// =============================================================================

TouchEvent DisplayManager::pollTouch() {
    TouchEvent evt = {0, 0, false, millis()};

    int rawX, rawY;
    if (!_getRawTouch(rawX, rawY)) {
        return evt;  // not pressed
    }

    // Apply calibration: map raw ADC values to screen coordinates
    int screenX = static_cast<int>(rawX * _calX_scale) + _calX_offset;
    int screenY = static_cast<int>(rawY * _calY_scale) + _calY_offset;

    // Clamp to display bounds
    screenX = constrain(screenX, 0, TFT_WIDTH  - 1);
    screenY = constrain(screenY, 0, TFT_HEIGHT - 1);

    evt.x       = screenX;
    evt.y       = screenY;
    evt.pressed = true;
    return evt;
}

// =============================================================================
// calibrateTouch
// =============================================================================

void DisplayManager::calibrateTouch(void (*saveFn)(const String&, const String&)) {
    // Simple 2-point calibration using top-left and bottom-right targets
    struct { int tx; int ty; const char* label; } targets[2] = {
        { 20,  20,  "Touch top-left cross"    },
        { 220, 300, "Touch bottom-right cross" },
    };

    int rawPoints[2][2];  // [point][x/y]

    for (int i = 0; i < 2; i++) {
        _tft.fillScreen(COL_BG);
        _drawCenteredText(targets[i].label, 140, COL_WHITE, 2);

        // Draw crosshair
        _tft.drawLine(targets[i].tx - 10, targets[i].ty,
                      targets[i].tx + 10, targets[i].ty, COL_ACCENT);
        _tft.drawLine(targets[i].tx, targets[i].ty - 10,
                      targets[i].tx, targets[i].ty + 10, COL_ACCENT);

        // Wait for touch
        int rx, ry;
        while (!_getRawTouch(rx, ry)) { delay(20); }
        rawPoints[i][0] = rx;
        rawPoints[i][1] = ry;
        delay(300);  // debounce
    }

    // Compute scale and offset from 2 points
    _calX_scale  = static_cast<float>(targets[1].tx - targets[0].tx)
                   / static_cast<float>(rawPoints[1][0] - rawPoints[0][0]);
    _calY_scale  = static_cast<float>(targets[1].ty - targets[0].ty)
                   / static_cast<float>(rawPoints[1][1] - rawPoints[0][1]);
    _calX_offset = targets[0].tx - static_cast<int>(rawPoints[0][0] * _calX_scale);
    _calY_offset = targets[0].ty - static_cast<int>(rawPoints[0][1] * _calY_scale);

    // Persist to LittleFS
    if (saveFn) {
        saveFn(CAL_KEY_X_SCALE,  String(_calX_scale,  6));
        saveFn(CAL_KEY_Y_SCALE,  String(_calY_scale,  6));
        saveFn(CAL_KEY_X_OFFSET, String(_calX_offset));
        saveFn(CAL_KEY_Y_OFFSET, String(_calY_offset));
    }

    _calLoaded = true;
    _tft.fillScreen(COL_BG);
    _drawCenteredText("Calibration saved!", 160, COL_LISTEN, 2);
    delay(1000);
}

// =============================================================================
// loadCalibration
// =============================================================================

void DisplayManager::loadCalibration(String (*loadFn)(const String&)) {
    if (!loadFn) return;

    String xs = loadFn(CAL_KEY_X_SCALE);
    String ys = loadFn(CAL_KEY_Y_SCALE);
    String xo = loadFn(CAL_KEY_X_OFFSET);
    String yo = loadFn(CAL_KEY_Y_OFFSET);

    if (xs.length() > 0 && ys.length() > 0) {
        _calX_scale  = xs.toFloat();
        _calY_scale  = ys.toFloat();
        _calX_offset = xo.toInt();
        _calY_offset = yo.toInt();
        _calLoaded   = true;
    }
    // If nothing stored, defaults from constructor remain active
}

// =============================================================================
// Private helpers
// =============================================================================

void DisplayManager::_drawHeader(const String& title, uint16_t bgColor) {
    _tft.fillRect(0, 0, TFT_WIDTH, 35, bgColor);
    _tft.setTextColor(COL_WHITE, bgColor);
    _tft.setTextDatum(MC_DATUM);
    _tft.drawString(title, TFT_WIDTH / 2, 17, 2);
    _tft.setTextDatum(TL_DATUM);
}

void DisplayManager::_drawCenteredText(const String& text, int y,
                                        uint16_t color, uint8_t font) {
    _tft.setTextColor(color, COL_BG);
    _tft.setTextDatum(MC_DATUM);
    _tft.drawString(text, TFT_WIDTH / 2, y, font);
    _tft.setTextDatum(TL_DATUM);
}

bool DisplayManager::_getRawTouch(int& rawX, int& rawY) {
    // TFT_eSPI exposes getTouch() which reads XPT2046 via the shared SPI bus.
    // It returns true when a valid touch is detected and fills uint16_t coords.
    uint16_t tx, ty;
    bool touched = _tft.getTouch(&tx, &ty);
    rawX = static_cast<int>(tx);
    rawY = static_cast<int>(ty);
    return touched;
}
