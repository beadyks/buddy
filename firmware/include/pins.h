#pragma once

// =============================================================================
// Pin Definitions — ESP32-S3-N16R8
// Intelligent Desk Robot
// =============================================================================

// -----------------------------------------------------------------------------
// SPI Display — 2.8" TFT ILI9341 (240×320)
// -----------------------------------------------------------------------------
#define PIN_SPI_SCK     12   // SPI clock (shared with touch)
#define PIN_SPI_MOSI    11   // SPI data out (shared with touch)
#define PIN_SPI_MISO    13   // SPI data in  (shared with touch)
#define PIN_TFT_DC       8   // Data / command select
#define PIN_TFT_RST      9   // Hardware reset
#define PIN_TFT_CS      10   // Display chip select

// Resistive touch controller — XPT2046 (shared SPI bus)
#define PIN_TOUCH_CS    15   // Touch chip select
#define PIN_TOUCH_IRQ   16   // Touch interrupt

// -----------------------------------------------------------------------------
// I2S Shared Bus — half-duplex (mic XOR speaker, never simultaneous)
// -----------------------------------------------------------------------------
#define PIN_I2S_WS       4   // Word select  — AMP LRC  = MIC WS
#define PIN_I2S_SCK      5   // Bit clock    — AMP BCLK = MIC SCK
#define PIN_I2S_DOUT     7   // Data out     — MAX98357A DIN  (speaker only)
#define PIN_I2S_DIN      6   // Data in      — INMP441  SD   (mic only)

// -----------------------------------------------------------------------------
// Buttons
// -----------------------------------------------------------------------------
#define PIN_CAP_TOUCH    1   // TTP223B capacitive touch button (active HIGH)
#define PIN_BTN_TICK    20   // Physical tick button (active LOW, pull-up)
#define PIN_BTN_TILE    21   // Physical tile button (active LOW, pull-up)
