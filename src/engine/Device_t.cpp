#include "engine/Device_t.hpp"

#include "drivers/I2C_bus.hpp"

#include <bcm2835.h>
#include <SSD1306_OLED.hpp>

// La librería SSD1306 define un macro `swap(a,b)` que rompe std::swap usado
// por nlohmann::json: se anula aquí (solo este TU; la librería conserva su
// macro en sus propios fuentes) antes de incluir la cabecera JSON.
#undef swap

#include <atomic>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <fstream>
#include <mutex>
#include <unistd.h>

#include <nlohmann/json.hpp>

namespace Device {

namespace {

// Dimensiones del display SSD1306 usado (128x32, 4 filas de 8 píxeles).
constexpr int kOledWidth = 128;
constexpr int kOledHeight = 32;

// Versión de la app: se inyecta en tiempo de compilación por el Makefile con
// -DVERSION="x.y.z" (leída del archivo VERSION del repo). NUNCA se lee el
// archivo en tiempo de ejecución; el fallback cubre compilaciones manuales.
#ifndef VERSION
#define VERSION "0.0.0"
#endif

// Handler de SIGINT/SIGTERM: solo marca el flag cooperativo para que el
// bucle de run() salga limpio (y el destructor cierre bcm2835).
std::atomic<bool> g_stopRequested{false};
void handleSignal(int) {
    g_stopRequested.store(true);
}

// Formatea un timestamp local "YYYY-MM-DD HH:MM:SS" para los logs.
std::string timestamp() {
    std::time_t now = std::time(nullptr);
    std::tm tm{};
    localtime_r(&now, &tm);
    char buf[32] = {0};
    std::strftime(buf, sizeof(buf), "%Y-%m-%d %H:%M:%S", &tm);
    return buf;
}

}  // namespace

Device_t::Device_t(int argc, char* argv[]) : argc_(argc), argv_(argv) {}

Device_t::~Device_t() {
    if (webServer_) {
        webServer_->stop();
        webServer_.reset();
    }
    // Apagar el display (libera el bus) y cerrar bcm2835 si se inicializó.
    if (oled_ != nullptr) {
        oled_->OLEDclearBuffer();
        oled_->OLEDupdate();
        oled_->OLEDPowerDown();
        // SSD1306 tiene funciones virtuales y destructor no virtual; el delete
        // es seguro aquí porque oled_ siempre apunta a un SSD1306 concreto
        // (nunca a un tipo derivado).
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wdelete-non-virtual-dtor"
        delete oled_;
#pragma GCC diagnostic pop
        oled_ = nullptr;
    }
    bcm2835_close();
}

bool Device_t::handleCliFlags() {
    for (int i = 1; i < argc_; ++i) {
        const std::string arg = argv_[i];
        if (arg == "--version" || arg == "-v") {
            // La versión es la macro de compilación (nunca el archivo VERSION).
            std::printf("App v%s\n", VERSION);
            return true;
        }
        if (arg == "--help" || arg == "-h") {
            std::printf(
                "Usage: App [options]\n"
                "Reads temperature/humidity (AHT21B) and light (BH1750) over\n"
                "I2C using bcm2835, with an optional SSD1306 OLED display and HTTP server.\n\n"
                "Options:\n"
                "  --version, -v   Show the application version and exit\n"
                "  --help, -h      Show this help and exit\n\n"
                "The version is baked in at compile time from the VERSION file.\n");
            return true;
        }
    }
    return false;
}

bool Device_t::loadConfig() {
    // Configuración de aplicación: config/config.cfg. Cualquier clave
    // ausente conserva el valor por defecto del miembro.
    {
        std::ifstream file("config/config.cfg");
        if (file.is_open()) {
            try {
                nlohmann::json j;
                file >> j;
                loopDelayMs_ = j.value("loop_delay_ms", loopDelayMs_);
                printIntervalMs_ = j.value("print_interval_ms", printIntervalMs_);
                useOled_ = j.value("use_oled", useOled_);
                useAht21b_ = j.value("use_aht21b", useAht21b_);
                useBh1750_ = j.value("use_bh1750", useBh1750_);
                useWeb_ = j.value("use_web", useWeb_);
                aht21bAddr_ = j.value("aht21b_address", aht21bAddr_);
                bh1750Addr_ = j.value("bh1750_address", bh1750Addr_);
                oledAddr_ = j.value("oled_address", oledAddr_);
                webPort_ = static_cast<uint16_t>(j.value("web_port", static_cast<int>(webPort_)));
                // Aplicar las direcciones a los drivers antes de begin().
                aht21b_.setAddress(aht21bAddr_);
                bh1750_.setAddress(bh1750Addr_);
            } catch (const nlohmann::json::exception& e) {
                std::fprintf(stderr, "[config] config.cfg invalid, using defaults (%s)\n",
                             e.what());
            }
        } else {
            std::fprintf(stderr, "[config] config/config.cfg not found, using defaults\n");
        }
    }
    // Configuración de hardware: config/hardware.cfg (bus y velocidad I2C).
    {
        std::ifstream file("config/hardware.cfg");
        if (file.is_open()) {
            try {
                nlohmann::json j;
                file >> j;
                i2cBaudrateHz_ = j.value("i2c_baudrate_hz", i2cBaudrateHz_);
            } catch (const nlohmann::json::exception& e) {
                std::fprintf(stderr, "[config] hardware.cfg invalid (%s)\n", e.what());
            }
        }
    }
    return true;
}

bool Device_t::initHardware() {
    // bcm2835_init() mapea /dev/mem (requiere root o el usuario en el grupo
    // apropiado); si falla, la app avisa y sigue con solo consola.
    if (!bcm2835_init()) {
        useAht21b_ = useBh1750_ = useOled_ = false;
        std::fprintf(stderr, "[hw] bcm2835_init() failed; running without hardware\n");
        return false;
    }

    // IMPORTANTE (bcm2835 v1.71): sin root, init() "tiene exito" pero solo
    // mapea /dev/gpiomem (exclusivamente GPIO). El puntero de I2C (bsc1)
    // queda en MAP_FAILED y cualquier acceso I2C (set_baudrate, writes) escribe
    // sobre una direccion invalida -> SIGSEGV. Los sensores y el OLED necesitan
    // I2C real (/dev/mem), asi que sin root se continua en modo consola.
    if (geteuid() != 0) {
        // Sin I2C no hay dispositivos: se limpian los flags para que el bucle
        // no intente leer sensores (modo consola puro, sin "read error").
        useAht21b_ = useBh1750_ = useOled_ = false;
        std::fprintf(stderr,
                     "[hw] bcm2835 I2C (sensores/OLED) requiere root: ejecutar "
                     "con 'sudo ./bin/App'; sin root la app corre en modo consola\n");
        return false;
    }

    // Bus I2C del kernel (i2c-1 por defecto en las Pi modernas).
    bcm2835_i2c_begin();
    bcm2835_i2c_set_baudrate(i2cBaudrateHz_);

    // Auto-detección: solo se usan los dispositivos que responden en el bus.
    // begin() de cada driver ya sondea (comando + comprobación); si falla, se
    // deshabilita el dispositivo y la app opera solo con los conectados.
    if (useAht21b_) {
        if (aht21b_.begin()) {
            std::printf("[hw] AHT21B detectado (0x%02X)\n", aht21bAddr_);
        } else {
            useAht21b_ = false;
            std::fprintf(stderr, "[hw] AHT21B NO detectado (0x%02X) - deshabilitado\n",
                         aht21bAddr_);
        }
    }
    if (useBh1750_) {
        if (bh1750_.begin()) {
            std::printf("[hw] BH1750 detectado (0x%02X)\n", bh1750Addr_);
        } else {
            useBh1750_ = false;
            std::fprintf(stderr, "[hw] BH1750 NO detectado (0x%02X) - deshabilitado\n",
                         bh1750Addr_);
        }
    }

    // Display OLED opcional. Se sondea con un write barato antes de
    // inicializarlo: un display ausente haría que OLEDbegin() quemara cientos
    // de reintentos (varios segundos al arrancar) y que cada vuelta del bucle
    // perdiera tiempo en OLEDupdate(). Sin ACK, se omite por completo.
    if (useOled_) {
        const uint8_t probe[2] = {0x00, 0xAE};  // control byte + DISPLAY_OFF
        if (I2C::write(oledAddr_, probe, sizeof(probe), 20000)) {
            oled_ = new SSD1306(kOledWidth, kOledHeight);
            oled_->OLEDbegin(BCM2835_I2C_CLOCK_DIVIDER_626, oledAddr_);
            oled_->OLEDclearBuffer();
            oled_->setFontNum(OLEDFontType_Default);
            oled_->setTextSize(1);
            oled_->setTextColor(WHITE);
            std::printf("[hw] OLED detectado (0x%02X)\n", oledAddr_);
        } else {
            useOled_ = false;
            std::fprintf(stderr, "[hw] OLED NO detectado (0x%02X) - deshabilitado\n",
                         oledAddr_);
        }
    }
    return true;
}

void Device_t::printDeviceSummary(bool hardwareReady) {
    // Resumen de arranque: lista los dispositivos que la auto-detección dejó
    // activos. Sin I2C (sin root) no hay ningún dispositivo.
    if (!hardwareReady) {
        std::printf("[hw] Dispositivos activos: ninguno (modo consola, sin I2C)\n");
        return;
    }
    std::printf("[hw] Dispositivos activos:");
    int count = 0;
    if (useAht21b_) {
        std::printf(" AHT21B (0x%02X)", aht21bAddr_);
        ++count;
    }
    if (useBh1750_) {
        std::printf(" BH1750 (0x%02X)", bh1750Addr_);
        ++count;
    }
    if (useOled_ && oled_ != nullptr) {
        std::printf(" OLED (0x%02X)", oledAddr_);
        ++count;
    }
    if (count == 0) {
        std::printf(" ninguno");
    }
    std::printf("\n");
}

void Device_t::printReadings() {
    // Solo se muestran los dispositivos detectados al arrancar; un sensor
    // ausente no aparece (ni se lee, ni gasta tiempo en el bus).
    Web::Readings r = snapshotReadings();
    std::printf("[%s] loop=%lu", r.timestamp.c_str(), r.loop_count);
    if (useAht21b_) {
        if (r.aht21b_ok) {
            std::printf(" | Temp %.2f C | RH %.1f %%", r.temperature_c, r.humidity_pct);
        } else {
            std::printf(" | AHT21B: read error");
        }
    }
    if (useBh1750_) {
        if (r.bh1750_ok) {
            std::printf(" | Lux %.1f", r.lux);
        } else {
            std::printf(" | BH1750: read error");
        }
    }
    std::printf("\n");
    std::fflush(stdout);
}

Web::Readings Device_t::snapshotReadings() const {
    std::lock_guard<std::mutex> lock(readingsMutex_);
    Web::Readings r;
    r.aht21b_ok = aht21bOk_;
    r.temperature_c = temperatureC_;
    r.humidity_pct = humidityPct_;
    r.bh1750_ok = bh1750Ok_;
    r.lux = lux_;
    r.loop_count = loopCount_;
    r.version = VERSION;
    r.timestamp = lastTimestamp_;
    return r;
}

void Device_t::updateDisplay() {
    if (oled_ == nullptr) {
        return;
    }
    // Pantalla 128x32: 4 filas de 8 píxeles.
    oled_->OLEDclearBuffer();
    oled_->setCursor(0, 0);
    oled_->print("AHT21B_bh1750 v");
    oled_->print(VERSION);

    oled_->setCursor(0, 8);
    if (useAht21b_) {
        if (aht21bOk_) {
            oled_->print("T:");
            oled_->print(temperatureC_, 1);
            oled_->print("C H:");
            oled_->print(humidityPct_, 1);
            oled_->print("%");
        } else {
            oled_->print("AHT21B: ERR");
        }
    }

    oled_->setCursor(0, 16);
    if (useBh1750_) {
        if (bh1750Ok_) {
            oled_->print("Lux:");
            oled_->print(lux_, 1);
        } else {
            oled_->print("BH1750: ERR");
        }
    }

    oled_->setCursor(0, 24);
    oled_->print("loop ");
    oled_->print(loopCount_);

    oled_->OLEDupdate();
}

void Device_t::run() {
    // 1) Flags de CLI: --version/--help terminan antes de tocar el hardware.
    if (handleCliFlags()) {
        return;
    }

    // 2) Banner con la versión compilada (macro VERSION, no el archivo).
    std::printf("AHT21B_bh1750 v%s - AHT21B temp/humidity + BH1750 light (I2C)\n",
                VERSION);

    // 3) Ctrl+C limpio: el handler solo marca un flag atómico.
    std::signal(SIGINT, handleSignal);
    std::signal(SIGTERM, handleSignal);

    // 4) Configuración y hardware (tolerante a fallos): la auto-detección
    //    decide qué dispositivos quedan activos.
    loadConfig();
    const bool hardwareReady = initHardware();
    printDeviceSummary(hardwareReady);

    if (useWeb_) {
        webServer_ = std::make_unique<Web::WebServer>(
            webPort_, [this]() { return snapshotReadings(); });
        if (!webServer_->start()) {
            std::fprintf(stderr, "[web] disabled (failed to start on port %u)\n",
                         static_cast<unsigned>(webPort_));
            webServer_.reset();
        }
    }

    // 5) Bucle principal: lee los sensores, imprime cada printIntervalMs y
    //    refresca el OLED, hasta Ctrl+C.
    while (!g_stopRequested.load()) {
        bool ahtOk = false;
        bool bhOk = false;
        float temp = 0.0f;
        float hum = 0.0f;
        float lux = 0.0f;

        if (useAht21b_) {
            ahtOk = aht21b_.read(&temp, &hum);
        }
        if (useBh1750_) {
            bhOk = bh1750_.read(&lux);
        }

        {
            std::lock_guard<std::mutex> lock(readingsMutex_);
            aht21bOk_ = ahtOk;
            bh1750Ok_ = bhOk;
            if (ahtOk) {
                temperatureC_ = temp;
                humidityPct_ = hum;
            }
            if (bhOk) {
                lux_ = lux;
            }
            lastTimestamp_ = timestamp();
        }

            const int intervalTicks = (printIntervalMs_ > 0 && loopDelayMs_ > 0)
                                      ? (printIntervalMs_ / loopDelayMs_)
                                      : 1;
        if (loopCount_ == 0 || (intervalTicks > 0 && loopCount_ % static_cast<unsigned long>(intervalTicks) == 0)) {
            printReadings();
            updateDisplay();
        }

        ++loopCount_;
        bcm2835_delay(static_cast<uint32_t>(loopDelayMs_));
    }

    if (webServer_) {
        webServer_->stop();
    }
    std::printf("\nBye (App v%s).\n", VERSION);
}

}  // namespace Device
