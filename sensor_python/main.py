#!/usr/bin/env python3
"""
Python adapter for AHT21B_bh1750 application.
Adapted from src/main.cpp and src/engine/Device_t.cpp.

Usage: python3 main.py [--version] [--help]

Hace lo mismo que el C++ en modo consola + servidor web: lee AHT21B
(temperatura/humedad) y BH1750 (luz) por I2C, con auto-detección,
configuración (config/config.cfg) y el mismo formato de salida. Sin OLED.
Expone las lecturas en http://<ip>:8080/ (y /api/readings, /health).
"""

import argparse
import json
import os
import signal
import sys
import threading
import time

# Add the parent directory to path so we can import sensor_python modules
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from sensor_python.AHT21B import AHT21B
from sensor_python.BH1750 import BH1750
from sensor_python.I2C_bus import (
    I2CBus,
    I2CError,
    AHT21B_DEFAULT_ADDR,
    BH1750_DEFAULT_ADDR,
)
from sensor_python.WebServer import WebServer

# Defaults (matching Device_t.hpp defaults)
LOOP_DELAY_MS = 1000
PRINT_INTERVAL_MS = 2000
AHT21B_ADDRESS = AHT21B_DEFAULT_ADDR
BH1750_ADDRESS = BH1750_DEFAULT_ADDR
WEB_PORT = 8080

# Parada cooperativa (SIGINT/SIGTERM), como g_stopRequested en el C++.
stop_event = threading.Event()


def _handle_signal(signum, frame):
    stop_event.set()


def find_version_file() -> str:
    """Lee VERSION del proyecto; si falta, devuelve 0.0.0."""
    version_path = os.path.join(PROJECT_ROOT, "VERSION")
    try:
        with open(version_path, "r") as f:
            return f.read().strip()
    except OSError:
        return "0.0.0"


def _parse_address(value) -> int:
    """Convierte la dirección I2C (número o texto '0x38') a int."""
    if isinstance(value, str):
        return int(value, 0)
    return int(value)


def load_config() -> dict:
    """
    Lee config/config.cfg (JSON) como Device_t::loadConfig() en el C++.
    Cualquier clave ausente o error mantiene los valores por defecto.
    """
    cfg = {
        "loop_delay_ms": LOOP_DELAY_MS,
        "print_interval_ms": PRINT_INTERVAL_MS,
        "use_aht21b": True,
        "use_bh1750": True,
        "use_web": True,
        "aht21b_address": AHT21B_ADDRESS,
        "bh1750_address": BH1750_ADDRESS,
        "web_port": WEB_PORT,
    }

    candidates = [
        os.path.join(os.getcwd(), "config", "config.cfg"),
        os.path.join(PROJECT_ROOT, "config", "config.cfg"),
    ]
    path = next((p for p in candidates if os.path.exists(p)), None)
    if path is None:
        print("[config] config/config.cfg not found, using defaults",
              file=sys.stderr)
        return cfg

    try:
        with open(path, "r") as f:
            data = json.load(f)
        cfg["loop_delay_ms"] = int(data.get("loop_delay_ms", cfg["loop_delay_ms"]))
        cfg["print_interval_ms"] = int(data.get("print_interval_ms", cfg["print_interval_ms"]))
        cfg["use_aht21b"] = bool(data.get("use_aht21b", cfg["use_aht21b"]))
        cfg["use_bh1750"] = bool(data.get("use_bh1750", cfg["use_bh1750"]))
        cfg["use_web"] = bool(data.get("use_web", cfg["use_web"]))
        cfg["aht21b_address"] = _parse_address(
            data.get("aht21b_address", cfg["aht21b_address"]))
        cfg["bh1750_address"] = _parse_address(
            data.get("bh1750_address", cfg["bh1750_address"]))
        cfg["web_port"] = int(data.get("web_port", cfg["web_port"]))
    except (OSError, ValueError, TypeError) as e:
        print(f"[config] config.cfg invalid, using defaults ({e})",
              file=sys.stderr)
    return cfg


def timestamp() -> str:
    """Timestamp local 'YYYY-MM-DD HH:MM:SS'."""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())


def main() -> int:
    version = find_version_file()

    parser = argparse.ArgumentParser(
        add_help=False,
        description="AHT21B_bh1750 - Temperature/humidity and light sensor reader",
    )
    parser.add_argument("--version", "-v", action="store_true")
    parser.add_argument("--help", "-h", action="store_true")
    args, _unknown = parser.parse_known_args()

    if args.version:
        print(f"App v{version}")
        return 0
    if args.help:
        print("Usage: main.py [options]\n"
              "Reads temperature/humidity (AHT21B) and light (BH1750) over\n"
              "I2C using smbus2, with an HTTP web server (no OLED yet).\n\n"
              "Options:\n"
              "  --version, -v   Show the application version and exit\n"
              "  --help, -h      Show this help and exit")
        return 0

    print(f"AHT21B_bh1750 v{version} - AHT21B temp/humidity + BH1750 light (I2C)")

    # Ctrl+C / SIGTERM limpio, como en el C++.
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    cfg = load_config()
    loop_delay_ms = cfg["loop_delay_ms"]
    print_interval_ms = cfg["print_interval_ms"]
    use_aht21b = cfg["use_aht21b"]
    use_bh1750 = cfg["use_bh1750"]
    use_web = cfg["use_web"]
    web_port = cfg["web_port"]
    aht21b_addr = cfg["aht21b_address"]
    bh1750_addr = cfg["bh1750_address"]

    # Abrir el bus I2C (equivale a bcm2835_init + i2c_begin del C++).
    i2c = None
    try:
        i2c = I2CBus(bus_number=1)
    except I2CError as e:
        print(f"[hw] I2C no disponible ({e}); modo consola, sin sensores",
              file=sys.stderr)
        use_aht21b = use_bh1750 = False

    aht21b = None
    bh1750 = None

    if i2c is not None:
        # Auto-detección: solo se usan los dispositivos que responden.
        if use_aht21b:
            aht21b = AHT21B(aht21b_addr)
            if aht21b.begin(i2c):
                print(f"[hw] AHT21B detectado (0x{aht21b_addr:02X})")
            else:
                use_aht21b = False
                print(f"[hw] AHT21B NO detectado (0x{aht21b_addr:02X}) - deshabilitado",
                      file=sys.stderr)
                aht21b = None
        if use_bh1750:
            bh1750 = BH1750(bh1750_addr)
            if bh1750.begin(i2c):
                print(f"[hw] BH1750 detectado (0x{bh1750_addr:02X})")
            else:
                use_bh1750 = False
                print(f"[hw] BH1750 NO detectado (0x{bh1750_addr:02X}) - deshabilitado",
                      file=sys.stderr)
                bh1750 = None

        # Resumen de arranque (como printDeviceSummary).
        active = []
        if use_aht21b and aht21b is not None:
            active.append(f"AHT21B (0x{aht21b_addr:02X})")
        if use_bh1750 and bh1750 is not None:
            active.append(f"BH1750 (0x{bh1750_addr:02X})")
        if active:
            print("[hw] Dispositivos activos: " + " ".join(active))
        else:
            print("[hw] Dispositivos activos: ninguno")
    else:
        print("[hw] Dispositivos activos: ninguno (modo consola, sin I2C)")

    # Estado de las últimas lecturas, compartido con el servidor web (como
    # snapshotReadings() del C++, protegido con mutex).
    readings_lock = threading.Lock()
    # Valores últimos conocidos para usar cuando una lectura falla (CRC mismatch, etc.)
    last_known_temp = 0.0
    last_known_hum = 0.0
    readings = {
        "version": version,
        "timestamp": "",
        "loop_count": 0,
        "aht21b_ok": False,
        "temperature_c": 0.0,
        "humidity_pct": 0.0,
        "bh1750_ok": False,
        "lux": 0.0,
    }

    def snapshot_readings() -> dict:
        with readings_lock:
            return dict(readings)

    # Servidor web opcional (use_web / web_port en config/config.cfg).
    web_server = None
    if use_web:
        web_server = WebServer(web_port, snapshot_readings)
        if not web_server.start():
            print(f"[web] disabled (failed to start on port {web_port})",
                  file=sys.stderr)
            web_server = None

    aht_ok = False
    bh_ok = False
    temperature_c = 0.0
    humidity_pct = 0.0
    lux = 0.0
    loop_count = 0
    interval_ticks = (
        print_interval_ms // loop_delay_ms
        if print_interval_ms > 0 and loop_delay_ms > 0 else 1
    )
    if interval_ticks <= 0:
        interval_ticks = 1

    try:
        while not stop_event.is_set():
            aht_ok = False
            bh_ok = False

            if use_aht21b and aht21b is not None:
                aht_ok, temp, hum = aht21b.read()
                if aht_ok:
                    temperature_c = temp
                    humidity_pct = hum
                    last_known_temp = temp
                    last_known_hum = hum
                else:
                    # Usar valores últimos conocidos si la lectura falla (CRC mismatch,
                    # sensor en rango físico pero error de checksum). Esto evita que la
                    # app muestre 0.0 o valores invariables cuando el sensor tiene
                    # lecturas intermitentes.
                    temperature_c = last_known_temp
                    humidity_pct = last_known_hum

            if use_bh1750 and bh1750 is not None:
                value = bh1750.read()
                bh_ok = value is not None
                if bh_ok:
                    lux = value

            # Actualizar el snapshot que sirve el servidor web.
            with readings_lock:
                readings["aht21b_ok"] = aht_ok
                readings["bh1750_ok"] = bh_ok
                if aht_ok:
                    readings["temperature_c"] = temperature_c
                    readings["humidity_pct"] = humidity_pct
                if bh_ok:
                    readings["lux"] = lux
                readings["timestamp"] = timestamp()

            # Print every printIntervalMs (loop 0 y múltiplos, como el C++).
            if loop_count == 0 or loop_count % interval_ticks == 0:
                line = f"[{timestamp()}] loop={loop_count}"
                if use_aht21b:
                    if aht_ok:
                        line += f" | Temp {temperature_c:.2f} C | RH {humidity_pct:.1f} %"
                    else:
                        line += " | AHT21B: read error"
                if use_bh1750:
                    if bh_ok:
                        line += f" | Lux {lux:.1f}"
                    else:
                        line += " | BH1750: read error"
                print(line, flush=True)

            loop_count += 1
            stop_event.wait(loop_delay_ms / 1000.0)
    except KeyboardInterrupt:
        pass
    finally:
        if web_server is not None:
            web_server.stop()
        if i2c is not None:
            i2c.close()

    print(f"\nBye (App v{version}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
