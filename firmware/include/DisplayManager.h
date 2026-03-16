#pragma once

#include <Arduino.h>
#include <TFT_eSPI.h>
#include "pins.h"

// =============================================================================
// TouchEvent — returned by pollTouch()
// =============================================================================

struct TouchEvent {
    int  x;
    int  y;
    bool pressed;
    unsigned long timestamp;
};

// =============================================================================
// DisplayManager
// Owns the TFT_eSPI instance and XPT2046 touch controller.
// All display state transitions go through this class.
// =============================================================================

class DisplayManager {
public:
    DisplayManager();

    /**
     * Initialize TFT and touch controller.
     * Must be called once before any other method.
     */
    void begin();

    // -------------------------------------------------------------------------
    // Screen states
    // -------------------------------------------------------------------------

    /** Show the 4-personality selection menu. */
    void showPersonalityMenu();

    /**
     * Show a conversation bubble.
     * @param speaker  "You" or the personality name
     * @param text     Message text to display (word-wrapped)
     */
    void showConversation(const String& speaker, const String& text);

    /** Show a full-screen error message. */
    void showError(const String& msg);

    /** Show the "listening…" indicator (mic active). */
    void showListening();

    /** Show the "thinking…" animated indicator (waiting for LLM). */
    void showThinking();

    /**
     * Show the document selection screen.
     * Displays two buttons: "Resume" and "Job Description".
     * Requirements: 4.1, 4.2, 4.4
     */
    void showDocumentMenu();

    /**
     * Show upload progress and result on the TFT.
     * @param progress  0–100 percentage, or -1 for error state.
     * @param message   Status message (e.g. "Uploading...", "Done!", error text).
     * Requirements: 4.4
     */
    void showUploadProgress(int progress, const String& message);

    // -------------------------------------------------------------------------
    // Touch
    // -------------------------------------------------------------------------

    /**
     * Poll the XPT2046 touch controller.
     * Applies stored calibration offsets.
     * @return TouchEvent with mapped screen coordinates.
     */
    TouchEvent pollTouch();

    /**
     * Run a 4-point touch calibration routine and persist the result
     * to LittleFS via the provided save callback.
     * @param saveFn  Callback: saveFn(key, value) — delegates to HardwareManager
     */
    void calibrateTouch(void (*saveFn)(const String&, const String&));

    /**
     * Load previously saved calibration from LittleFS.
     * @param loadFn  Callback: loadFn(key) → value
     */
    void loadCalibration(String (*loadFn)(const String&));

private:
    TFT_eSPI _tft;

    // Calibration offsets (raw ADC → screen pixels)
    float _calX_scale;
    float _calY_scale;
    int   _calX_offset;
    int   _calY_offset;
    bool  _calLoaded;

    // Internal helpers
    void _drawHeader(const String& title, uint16_t bgColor);
    void _drawCenteredText(const String& text, int y, uint16_t color, uint8_t font);
    bool _getRawTouch(int& rawX, int& rawY);
};
