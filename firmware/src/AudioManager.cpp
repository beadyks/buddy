#include "AudioManager.h"

#include <driver/i2s.h>

// =============================================================================
// I2S port — use I2S_NUM_0 for the shared bus
// =============================================================================
static constexpr i2s_port_t I2S_PORT = I2S_NUM_0;

// =============================================================================
// Constructor
// =============================================================================

AudioManager::AudioManager()
    : _mode(AudioMode::IDLE)
    , _volume(50)
    , _ringFilled(0)
{
    memset(_ringBuf, 0, sizeof(_ringBuf));
}

// =============================================================================
// Internal: uninstall I2S driver (safe to call even if not installed)
// =============================================================================

void AudioManager::_uninstallI2S() {
    if (_mode != AudioMode::IDLE) {
        i2s_driver_uninstall(I2S_PORT);
        _mode = AudioMode::IDLE;
    }
}

// =============================================================================
// Internal: install I2S in receive (mic) mode
// INMP441: WS=PIN_I2S_WS, SCK=PIN_I2S_SCK, SD=PIN_I2S_DIN
// =============================================================================

bool AudioManager::_installMicI2S() {
    i2s_config_t cfg = {
        .mode                 = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX),
        .sample_rate          = AUDIO_SAMPLE_RATE,
        .bits_per_sample      = I2S_BITS_PER_SAMPLE_16BIT,
        .channel_format       = I2S_CHANNEL_FMT_ONLY_LEFT,   // INMP441 L/R tied to GND → left channel
        .communication_format = I2S_COMM_FORMAT_STAND_I2S,
        .intr_alloc_flags     = ESP_INTR_FLAG_LEVEL1,
        .dma_buf_count        = 4,
        .dma_buf_len          = 256,
        .use_apll             = false,
        .tx_desc_auto_clear   = false,
        .fixed_mclk           = 0
    };

    i2s_pin_config_t pins = {
        .bck_io_num   = PIN_I2S_SCK,
        .ws_io_num    = PIN_I2S_WS,
        .data_out_num = I2S_PIN_NO_CHANGE,   // RX only — no output
        .data_in_num  = PIN_I2S_DIN
    };

    esp_err_t err = i2s_driver_install(I2S_PORT, &cfg, 0, nullptr);
    if (err != ESP_OK) {
        Serial.printf("[Audio] ERROR: i2s_driver_install (mic) failed: %d\n", err);
        return false;
    }

    err = i2s_set_pin(I2S_PORT, &pins);
    if (err != ESP_OK) {
        Serial.printf("[Audio] ERROR: i2s_set_pin (mic) failed: %d\n", err);
        i2s_driver_uninstall(I2S_PORT);
        return false;
    }

    i2s_zero_dma_buffer(I2S_PORT);
    Serial.printf("[Audio] Mic mode: WS=%d SCK=%d DIN=%d @ %dHz 16-bit mono\n",
                  PIN_I2S_WS, PIN_I2S_SCK, PIN_I2S_DIN, AUDIO_SAMPLE_RATE);
    return true;
}

// =============================================================================
// Internal: install I2S in transmit (speaker) mode
// MAX98357A: LRC=PIN_I2S_WS, BCLK=PIN_I2S_SCK, DIN=PIN_I2S_DOUT
// =============================================================================

bool AudioManager::_installSpeakerI2S() {
    i2s_config_t cfg = {
        .mode                 = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_TX),
        .sample_rate          = AUDIO_SAMPLE_RATE,
        .bits_per_sample      = I2S_BITS_PER_SAMPLE_16BIT,
        .channel_format       = I2S_CHANNEL_FMT_ONLY_LEFT,   // mono output
        .communication_format = I2S_COMM_FORMAT_STAND_I2S,
        .intr_alloc_flags     = ESP_INTR_FLAG_LEVEL1,
        .dma_buf_count        = 4,
        .dma_buf_len          = 256,
        .use_apll             = false,
        .tx_desc_auto_clear   = true,    // auto-clear on underrun (prevents noise)
        .fixed_mclk           = 0
    };

    i2s_pin_config_t pins = {
        .bck_io_num   = PIN_I2S_SCK,
        .ws_io_num    = PIN_I2S_WS,
        .data_out_num = PIN_I2S_DOUT,
        .data_in_num  = I2S_PIN_NO_CHANGE   // TX only — no input
    };

    esp_err_t err = i2s_driver_install(I2S_PORT, &cfg, 0, nullptr);
    if (err != ESP_OK) {
        Serial.printf("[Audio] ERROR: i2s_driver_install (speaker) failed: %d\n", err);
        return false;
    }

    err = i2s_set_pin(I2S_PORT, &pins);
    if (err != ESP_OK) {
        Serial.printf("[Audio] ERROR: i2s_set_pin (speaker) failed: %d\n", err);
        i2s_driver_uninstall(I2S_PORT);
        return false;
    }

    i2s_zero_dma_buffer(I2S_PORT);
    Serial.printf("[Audio] Speaker mode: WS=%d SCK=%d DOUT=%d @ %dHz 16-bit mono\n",
                  PIN_I2S_WS, PIN_I2S_SCK, PIN_I2S_DOUT, AUDIO_SAMPLE_RATE);
    return true;
}

// =============================================================================
// Public: beginMicMode
// =============================================================================

bool AudioManager::beginMicMode() {
    _uninstallI2S();
    _ringFilled = 0;
    if (!_installMicI2S()) return false;
    _mode = AudioMode::MIC;
    return true;
}

// =============================================================================
// Public: beginSpeakerMode
// =============================================================================

bool AudioManager::beginSpeakerMode() {
    _uninstallI2S();
    if (!_installSpeakerI2S()) return false;
    _mode = AudioMode::SPEAKER;
    return true;
}

// =============================================================================
// Public: switchToMic / switchToSpeaker (explicit half-duplex switching)
// =============================================================================

bool AudioManager::switchToMic() {
    if (_mode == AudioMode::MIC) return true;   // already in mic mode
    return beginMicMode();
}

bool AudioManager::switchToSpeaker() {
    if (_mode == AudioMode::SPEAKER) return true;   // already in speaker mode
    return beginSpeakerMode();
}

// =============================================================================
// Public: stop
// =============================================================================

void AudioManager::stop() {
    _uninstallI2S();
    _ringFilled = 0;
}

// =============================================================================
// Public: captureAudio
// Reads up to bufLen bytes from I2S mic into buf.
// Also copies into the internal ring buffer (overwrites from start each call).
// =============================================================================

bool AudioManager::captureAudio(uint8_t* buf, size_t bufLen, size_t& bytesRead) {
    if (_mode != AudioMode::MIC) {
        Serial.println("[Audio] ERROR: captureAudio called outside MIC mode");
        bytesRead = 0;
        return false;
    }

    esp_err_t err = i2s_read(I2S_PORT, buf, bufLen, &bytesRead, pdMS_TO_TICKS(100));
    if (err != ESP_OK) {
        Serial.printf("[Audio] ERROR: i2s_read failed: %d\n", err);
        bytesRead = 0;
        return false;
    }

    // Mirror into ring buffer (capped at AUDIO_BUFFER_SIZE)
    size_t copyLen = (bytesRead < AUDIO_BUFFER_SIZE) ? bytesRead : AUDIO_BUFFER_SIZE;
    memcpy(_ringBuf, buf, copyLen);
    _ringFilled = copyLen;

    return true;
}

// =============================================================================
// Public: playPCM
// Writes raw 16kHz 16-bit mono PCM to the I2S amplifier in chunks.
// =============================================================================

bool AudioManager::playPCM(const uint8_t* buf, size_t len) {
    if (_mode != AudioMode::SPEAKER) {
        Serial.println("[Audio] ERROR: playPCM called outside SPEAKER mode");
        return false;
    }

    // Apply software volume scaling if < 100
    // We work on a local copy to avoid mutating the caller's buffer.
    // For large buffers we process in AUDIO_BUFFER_SIZE chunks.
    size_t offset = 0;
    uint8_t chunk[AUDIO_BUFFER_SIZE];

    while (offset < len) {
        size_t chunkLen = len - offset;
        if (chunkLen > AUDIO_BUFFER_SIZE) chunkLen = AUDIO_BUFFER_SIZE;

        memcpy(chunk, buf + offset, chunkLen);

        // Software volume: scale 16-bit samples by _volume/100
        if (_volume < 100) {
            int16_t* samples = reinterpret_cast<int16_t*>(chunk);
            size_t   numSamples = chunkLen / 2;
            for (size_t i = 0; i < numSamples; i++) {
                samples[i] = (int16_t)((int32_t)samples[i] * _volume / 100);
            }
        }

        size_t bytesWritten = 0;
        esp_err_t err = i2s_write(I2S_PORT, chunk, chunkLen, &bytesWritten, pdMS_TO_TICKS(200));
        if (err != ESP_OK) {
            Serial.printf("[Audio] ERROR: i2s_write failed: %d\n", err);
            return false;
        }

        offset += chunkLen;
    }

    return true;
}

// =============================================================================
// Public: setVolume (0–100)
// =============================================================================

void AudioManager::setVolume(uint8_t level) {
    _volume = (level > 100) ? 100 : level;
    Serial.printf("[Audio] Volume set to %d%%\n", _volume);
    // If PIN_AMP_SD is wired to a GPIO, configure LEDC PWM here for hardware gain.
    // Current design: SD pin is tied to 3.3V (max gain), so software scaling only.
}

// =============================================================================
// Public: getRingBuffer
// =============================================================================

uint8_t* AudioManager::getRingBuffer(size_t& filledBytes) {
    filledBytes = _ringFilled;
    return _ringBuf;
}
