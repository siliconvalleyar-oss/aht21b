# Skills Learned — AHT21B_bh1750 C++ Codebase

## I2C Bus Implementation (Linux/bcm2835)

### `src/drivers/I2C_bus.cpp`
- **BSC1 controller**: Direct memory-mapped access to the BCM2835 BSC1 I2C controller
- **Byte offsets**: All registers divided by 4 since bcm2835 uses `uint32_t*` offsets
- **`bsc()` function**: Returns `bcm2835_peripherals + BCM2835_BSC1_BASE / 4`
- **Write sequence**:
  1. Set slave address via `bcm2835_i2c_setSlaveAddress(addr)`
  2. Clear control register, status flags (S_CLKT, S_ERR, S_DONE)
  3. Write data length to `DLEN`
  4. Write FIFO entries one-by-one (max `BCM2835_BSC_FIFO_SIZE` = 16)
  5. Set control: `I2CEN | ST` (start)
  6. Poll `S_DONE` with timeout check (`nowUs() > deadline`)
  7. Check for NACK (`S_ERR`), clock-stretch (`S_CLKT`), incomplete transfers
  8. Clear `S_DONE` flag on completion
- **Read sequence**:
  1. Same initial setup (address, clear flags, set DLEN)
  2. Set control: `I2CEN | ST | READ`
  3. Poll `S_DONE` with timeout
  4. Read FIFO entries while `S_RXD` is set
  5. Post-checks for errors, clock-stretch, incomplete reads
- **Error recovery** (`recover()` function):
  - Disable controller: `bcm2835_peri_write_nb(control, 0)`
  - Clear status flags: S_CLKT | S_ERR | S_DONE
  - Clear FIFO: set `BCM2835_BSC_C_CLEAR_1`
  - Re-enable: `bcm2835_peri_write_nb(control, BCM2835_BSC_C_I2CEN)`
- **Timeout mechanism**: Uses `nowUs()` based on `std::chrono::steady_clock` with 100ms default timeout
- **Key insight**: Original `bcm2835_i2c_write()`/()` have NO timeout and hang forever on stuck slaves; this wrapper adds proper timeout and recovery

## AHT21B Temperature/Humidity Sensor Driver

### `src/drivers/AHT21B.cpp` + `include/drivers/AHT21B.hpp`
- **I2C address**: Default `0x38`, configurable via `setAddress()`
- **Commands**:
  - `kInit = 0xBE` — initialization/calibration command (3 bytes: 0xBE 0x08 0x00)
  - `kTrigger = 0xAC` — measurement trigger (3 bytes: 0xAC 0x33 0x00)
- **Timing**: 
  - `kConversionDelayMs = 80` (datasheet typical)
  - Init requires 50ms delay + status polling loop (max 10 attempts)
  - Measurement trigger has 500ms timeout
  - After trigger: 80ms delay before reading
- **Read flow**:
  1. Write trigger command (with generous 500ms timeout for SCL stretch)
  2. `bcm2835_delay(80)` — wait for conversion
  3. Read 6 bytes: [status, humidity MSB, humidity LSB, temp MSB, temp LSB, CRC]
  4. Validate CRC8 (polynomial 0x31, init 0xFF) — logged as warning but **not rejected**; accepting if in physical range
  5. Decode 20-bit values:
     - Humidity: raw_20bit / 1048576.0 * 100
     - Temperature: raw_20bit / 1048576.0 * 200 - 50
  6. Physical range validation via `decodeMeasurement()` from `AHT21B_decode.hpp`
- **Status byte bit interpretation**:
  - Bit 7 (0x80): Busy flag — must be 0 for valid data
  - Bit 3 (0x08): Calibrated flag — must be set after init
- **Design decision**: CRC mismatch does NOT reject the reading; only warns. Physical range check is the real validator.

## BH1750 Light Sensor Driver

### `src/drivers/BH1750.cpp` + `include/drivers/BH1750.hpp`
- **I2C address**: Default `0x23` (ADDR grounded), `0x5C` with ADDR at 3.3V
- **Commands**:
  - `kPowerOn = 0x01` — wake sensor
  - `kPowerDown = 0x00` — power save mode
  - `kReset = 0x07` — reset register
  - `kContHResMode = 0x10` — continuous high-resolution mode (1 lx, ~120ms/sample)
- **Read flow**:
  1. `begin()`: send `kPowerOn` then `kContHResMode`
  2. `read(float* lux)`: simply read 2 bytes (MSB first) from register
  3. Convert: `lux = raw_16bit / 1.2`
- **Key insight**: In continuous mode, sensor pushes data without needing a read command — just 2-byte read returns current lux value

## OLED Display Driver (SSD1306)

### `src/oled/SSD1306_OLED.cpp` + `include/oled/SSD1306_OLED.hpp`
- **Display**: 128x32 pixels, 4 pages of 8 pixels each
- **Buffer management**:
  - Buffer allocated via `malloc()` in `OLEDbegin()` — critical: without it, `OLEDclearBuffer()` would memset a null pointer and crash
  - Buffer size: `_OLED_WIDTH * (_OLED_HEIGHT / 8)` bytes
  - Freed in destructor with `free(buffer)`
- **I2C handling**:
  - `OLED_I2C_ON()`: starts I2C, sets slave address, configures clock divider or baudrate
  - `OLED_I2C_OFF()`: ends I2C session
  - `OLEDenable` flow: malloc buffer → set I2C params → `OLEDinit()` → power on sequence
- **Init sequence** (`OLEDinit()`):
  - Delay 100ms
  - DISPLAY_OFF
  - Set display clock div ratio (0x80)
  - Set multiplex ratio (`_OLED_HEIGHT - 1`)
  - Display offset (0x00)
  - Set start line (0x00)
  - Charge pump (0x14)
  - Memory address mode (0x00 = horizontal)
  - Segment remap (0x01)
  - COM scan dir (0xDEC)
  - COM pins config (varies by height: 64→0x12, 32→0x02, 16→0x02)
  - Contrast control (0xCF for 64, 0x8F for 32)
  - Pre-charge period (0xF1)
  - VCOM deselect (0x40)
  - Display all on resume (0xA4)
  - Normal display (0xA6)
  - Deactivate scroll (0x2E)
  - DISPLAY_ON
- **Font system** (from `src/oled/SSD1306_OLED_font.cpp`):
  - 6 fonts defined: Default(5x8), Thick(7x8), SevenSeg(4x8), Wide(8x8), Tiny(3x8), Homespun(7x8)
  - Big numbers(16x32) and Med numbers(16x16)
  - Font data stored as const arrays of byte patterns (5 bytes per char for 5x8)
  - Font selection via `setFontNum(OLEDFontType_e)` with enum values 1-8
  - Font widths/heights defined in config or deduced from font type
- **Graphics operations**:
  - `drawPixel()`, `drawLine()`, `drawRect()`, `drawCircle()`, `drawTriangle()`
  - `fillCircle()`, `fillRect()`, `fillRoundRect()`, `fillTriangle()`
  - `drawFastVLine()`, `drawFastHLine()`
  - `drawChar()` — draws character using font bitmap data
  - `drawText()` — draws string with cursor wrapping
  - `drawRoundRect()`, `drawBitmap()`
- **Scrolling**: `OLED_StartScrollRight/Left/DiagRight/DiagLeft`, `OLED_StopScroll()`
- **Contrast**: `OLEDContrast(uint8_t)` via SET_CONTRAST_CONTROL command
- **Invert**: `OLEDInvert(bool)` via INVERT_DISPLAY command

## Print/Formatting Utilities

### `src/oled/SSD1306_OLED_Print.cpp`
- **Class `Print`** base class with `write()`, `print()`, `println()` methods
- Supports: `print(const char*)`, `print(char)`, `print(int/unsigned int/long/unsigned long)`, `print(double, digits)`
- `printNumber(unsigned long, base)` — converts number to string in given base
- `printFloat(double, uint8_t digits)` — prints float with specified decimal digits, handles NaN/Inf/overflow
- Rounding: adds 0.5 then truncates to achieve correct rounding (e.g., `print(1.999, 2)` → "2.00")

## Web Server

### `src/web/WebServer.cpp` + `include/web/WebServer.hpp`
- **Port**: Configurable (default 8080), set via `hardware.cfg` or `config/config.cfg`
- **Endpoints**:
  - `GET /` or `GET /index.html` — HTML page with card-based UI
  - `GET /api/readings` — JSON with version, timestamp, loop_count, aht21b/temperature/humidity, bh1750/lux
  - `GET /health` — `{"status":"ok"}`
  - Other → 404 with `{"error":"not_found"}`
- **Architecture**:
  - `WebServer(uint16_t port, ReadingsProvider provider)` — constructor takes callback
  - `start()`: creates socket, binds to `INADDR_ANY`, listens on port, spawns `std::thread` for `serve()`
  - `serve()`: loop `accept()`-ing clients, calling `handleClient()`, closing connection
  - `handleClient()`: reads first line of HTTP request, routes to appropriate handler
  - Thread-safe: `std::atomic<bool> running_`, `stop_` for control
  - Readings provided via `std::function<Readings()>` callback (lambda in `Device_t::run()`)
- **HTML output**: Bootstrap-like styling, cards for each sensor, auto-refresh meta every 2 seconds
- **JSON output**: Fixed precision(2) for floats, includes version/timestamp/loop_count

## Configuration System

### `src/engine/Device_t.cpp` — `loadConfig()`
- **Two config files**:
  1. `config/config.cfg` — JSON with: `loop_delay_ms`, `print_interval_ms`, `use_oled`, `use_aht21b`, `use_bh1750`, `use_web`, I2C addresses, `web_port`, `i2c_baudrate_hz`
  2. `config/hardware.cfg` — JSON with: `i2c_baudrate_hz`
- **Default values** (from `Device_t` class in `Device_t.hpp`):
  - `loopDelayMs_ = 1000`
  - `printIntervalMs_ = 2000`
  - `useOled_ = true`, `useAht21b_ = true`, `useBh1750_ = true`, `useWeb_ = true`
  - `aht21bAddr_ = 0x38`, `bh1750Addr_ = 0x23`, `oledAddr_ = 0x3C`
  - `i2cBaudrateHz_ = 100000`
  - `webPort_ = 8080`
- **JSON parsing** with `nlohmann::json`, falls back to defaults on parse error
- **Hardware check**: `initHardware()` verifies `geteuid() == 0` for root; without root, all I2C devices are disabled

## Signal Handling

### `src/engine/Device_t.cpp`
- **SIGINT/SIGTERM handler**: `handleSignal(int)` sets `std::atomic<bool> g_stopRequested = true`
- **Main loop** (`run()`): `while (!g_stopRequested.load())` — exits cleanly on Ctrl+C
- **Destructor** (`~Device_t()`): stops web server, OLED power down, `bcm2835_close()`

## Key Design Patterns

1. **RAII (Resource Acquisition Is Initialization)**:
   - `std::make_unique<Device_t>()` in `main.cpp`
   - `std::unique_ptr<Web::WebServer>` in `Device_t`
   - `AHT21B_t`, `BH1750_t` as stack-allocated members in `Device_t`
   - OLED display: raw pointer with manual `new`/`delete` (with non-virtual dtor suppression)

2. **Separation of concerns**:
   - `main.cpp`: entry point, minimal logic
   - `Device_t`: hardware orchestration, config, main loop
   - Drivers: pure I2C communication, no knowledge of app state
   - Web server: stateless HTTP handler, gets readings via callback
   - OLED: display-agnostic graphics, font system separate

3. **Fault tolerance**:
   - Auto-detection: each `begin()` returns bool; if false, device disabled
   - Config errors: fall back to defaults, log to stderr
   - No root: disable all I2C, run in console-only mode
   - Sensor not responding: skip, don't crash

4. **Threading model**:
   - Main loop: single-threaded, `bcm2835_delay()` for timing
   - Web server: separate `std::thread` for `serve()`
   - Readings: `std::mutex` protected, `snapshotReadings()` for thread-safe copy
   - Atomics: `g_stopRequested`, `running_`, `stop_` flags

5. **Version compilation**:
   - `-DVERSION="x.y.z"` from Makefile → `VERSION` macro
   - Read from `VERSION` file at compile time, NOT at runtime
   - Fallback "0.0.0" for manual compilations

## Build System

- **Makefile**: compiles all `.cpp` files from `src/` into `bin/App`
- **Dependencies**: bcm2835, nlohmann/json, wiring/SPI (implicit via bcm2835)
- **Config files**: `config/config.cfg`, `config/hardware.cfg` (JSON)
- **Version**: `VERSION` file at project root, injected at compile time
