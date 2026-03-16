#pragma once

#include <Arduino.h>
#include "pins.h"

// =============================================================================
// AudioManager — half-duplex I2S audio for INMP441 mic + MAX98357A amp
//
// The I2S bus is shared: WS=GPIO4, SCK=GPIO5.
// Speaker data = GPIO7 (DOUT), mic data = GPIO6 (DIN).
// Recording and playback CANNOT happen simultaneously.
// =============================================================================

// I2S audio parameters
static constexpr int    AUDIO_SAMPLE_RATE  = 16000;   // 16 kHz
static constexpr int    AUDIO_BIT_DEPTH    = 16;       // 16-bit
static constexpr size_t AUDIO_BUFFER_SIZE  = 4096;     // bytes (ring buffer)

// MAX98357A SD pin — used for volume control via PWM duty cycle
// SD pin is not wired to a GPIO in the current design; volume is fixed.
// If wired later, define PIN_AMP_SD here.

// =============================================================================
// AudioMode — tracks which direction the I2S peripheral is configured for
// =============================================================================
enum class AudioMode {
    IDLE,
    MIC,
    SPEAKER
};

// =============================================================================
// AudioManager
// =============================================================================
class AudioManager {
public:
    AudioManager();

    // -------------------------------------------------------------------------
    // Mode switching
    // -------------------------------------------------------------------------

    /**
     * Tear down any active I2S config and reinitialize in receive (mic) mode.
     * INMP441: WS=PIN_I2S_WS, SCK=PIN_I2S_SCK, SD=PIN_I2S_DIN
     * @return true on success.
     */
    bool beginMicMode();

    /**
     * Tear down any active I2S config and reinitialize in transmit (speaker) mode.
     * MAX98357A: LRC=PIN_I2S_WS, BCLK=PIN_I2S_SCK, DIN=PIN_I2S_DOUT
     * @return true on success.
     */
    bool beginSpeakerMode();

    /**
     * Switch to mic mode (alias for beginMicMode with explicit teardown).
     * Safe to call from any state.
     */
    bool switchToMic();

    /**
     * Switch to speaker mode (alias for beginSpeakerMode with explicit teardown).
     * Safe to call from any state.
     */
    bool switchToSpeaker();

    /**
     * Uninstall the I2S driver and set mode to IDLE.
     */
    void stop();

    // -------------------------------------------------------------------------
    // Capture (mic mode)
    // -------------------------------------------------------------------------

    /**
     * Read up to bufLen bytes of PCM from the I2S mic into buf.
     * Must be in MIC mode (call beginMicMode() first).
     * @param buf       Destination buffer (caller-allocated, >= bufLen bytes)
     * @param bufLen    Maximum bytes to read
     * @param bytesRead Actual bytes read
     * @return true if bytes were read successfully.
     */
    bool captureAudio(uint8_t* buf, size_t bufLen, size_t& bytesRead);

    // -------------------------------------------------------------------------
    // Playback (speaker mode)
    // -------------------------------------------------------------------------

    /**
     * Write PCM audio to the I2S amplifier.
     * Must be in SPEAKER mode (call beginSpeakerMode() first).
     * @param buf  Raw 16kHz 16-bit mono PCM bytes
     * @param len  Number of bytes to play
     * @return true if all bytes were written successfully.
     */
    bool playPCM(const uint8_t* buf, size_t len);

    /**
     * Set output volume (0–100).
     * Currently controls MAX98357A gain via SD pin PWM if wired.
     * Falls back to a software gain scale if SD pin is not available.
     */
    void setVolume(uint8_t level);

    // -------------------------------------------------------------------------
    // State query
    // -------------------------------------------------------------------------
    AudioMode currentMode() const { return _mode; }
    uint8_t   volume()      const { return _volume; }

    // -------------------------------------------------------------------------
    // Ring buffer access (for HardwareManager integration)
    // -------------------------------------------------------------------------

    /**
     * Returns a pointer to the internal 4096-byte ring buffer and its
     * current fill level. Valid only after captureAudio() calls.
     */
    uint8_t* getRingBuffer(size_t& filledBytes);

private:
    AudioMode _mode;
    uint8_t   _volume;

    // 4096-byte ring buffer for captured PCM
    uint8_t  _ringBuf[AUDIO_BUFFER_SIZE];
    size_t   _ringFilled;   // bytes currently valid in _ringBuf

    // Internal helpers
    void _uninstallI2S();
    bool _installMicI2S();
    bool _installSpeakerI2S();
};
