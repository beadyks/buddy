// =============================================================================
// TFT_eSPI User Setup — ILI9341 on ESP32-S3
// Place this file in the TFT_eSPI library folder OR use build_flags to point
// to it. With PlatformIO the library will pick it up from include/ automatically
// when build_flags contains -DUSER_SETUP_LOADED.
// =============================================================================

#define USER_SETUP_LOADED   // Tell TFT_eSPI this file is present

// Driver
#define ILI9341_DRIVER

// Display dimensions
#define TFT_WIDTH   240
#define TFT_HEIGHT  320

// SPI pins (must match pins.h)
#define TFT_MISO    13
#define TFT_MOSI    11
#define TFT_SCLK    12
#define TFT_CS      10
#define TFT_DC       8
#define TFT_RST      9

// Touch controller (XPT2046) on the same SPI bus
#define TOUCH_CS    15

// SPI frequency
#define SPI_FREQUENCY        40000000   // 40 MHz for display
#define SPI_READ_FREQUENCY    20000000
#define SPI_TOUCH_FREQUENCY   2500000   // 2.5 MHz for touch

// Colour order
#define TFT_RGB_ORDER TFT_BGR

// Fonts
#define LOAD_GLCD    // Font 1 — original Adafruit 8-pixel font
#define LOAD_FONT2   // Font 2 — small 16-pixel high font
#define LOAD_FONT4   // Font 4 — medium 26-pixel high font
#define LOAD_FONT6   // Font 6 — large 48-pixel font
#define LOAD_FONT7   // Font 7 — 7-segment 48-pixel font
#define LOAD_FONT8   // Font 8 — large 75-pixel font
#define LOAD_GFXFF   // FreeFonts — include access to the 48 Adafruit_GFX free fonts
#define SMOOTH_FONT
