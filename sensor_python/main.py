#!/usr/bin/env python3
"""
Python adapter for AHT21B_bh1750 application.
Adapted from src/main.cpp and src/engine/Device_t.cpp.

Usage: python3 main.py [--version] [--help]
"""

import sys
import argparse
import time
import os

# Add the parent directory to path so we can import sensor_python modules
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sensor_python.AHT21B import AHT21B, AHT21B_t
from sensor_python.BH1750 import BH1750, BH1750_t
from sensor_python.I2C_bus import I2CBus, delay_ms

# Constants (matching Device_t.hpp defaults)
VERSION = "0.0.0"  # Will be overridden or read from VERSION file
LOOP_DELAY_MS = 1000
PRINT_INTERVAL_MS = 2000

# OLED not included in Python version (would need separate library)


def find_version_file():
    """Try to read VERSION file from project root."""
    # Navigate up from sensor_python/ to project root
    current = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    version_path = os.path.join(current, "VERSION")
    if os.path.exists(version_path):
        with open(version_path, "r") as f:
            return f.read().strip()
    return "0.0.0"


def main():
    version = find_version_file()
    
    # Parse CLI flags
    parser = argparse.ArgumentParser(
        description="AHT21B_bh1750 - Temperature/humidity and light sensor reader"
    )
    parser.add_argument(
        "--version", "-v",
        action="store_true",
        help="Show the application version and exit"
    )
    
    args = parser.parse_args()
    
    if args.version:
        print(f"App v{version}")
        return 0
    
    # Initialize I2C bus
    print("AHT21B_bh1750 - AHT21B temp/humidity + BH1750 light (I2C)")
    print(f"App v{version}")
    
    # Create I2C bus
    i2c = I2CBus(bus_number=1)
    
    # Initialize AHT21B
    aht21b = AHT21B()
    aht21b_ok = False
    temperature_c = 0.0
    humidity_pct = 0.0
    
    if aht21b.begin(i2c):
        print(f"[hw] AHT21B detectado (0x{aht21b.address:02X})")
        # Try a reading
        aht21b_ok = aht21b.read(temperature_c, humidity_pct)
        if aht21b_ok:
            print(f"[hw] AHT21B: T={temperature_c:.2f} C RH={humidity_pct:.1f}%")
        else:
            print("[hw] AHT21B: read error")
    else:
        print(f"[hw] AHT21B NO detectado (0x{aht21b.address:02X}) - deshabilitado")
    
    # Initialize BH1750
    bh1750 = BH1750()
    bh1750_ok = False
    lux = 0.0
    
    if bh1750.begin(i2c):
        print(f"[hw] BH1750 detectado (0x{bh1750.address:02X})")
        # Try a reading - need delay for conversion
        delay_ms(120)  # modo continua alta resolucion ~120 ms
        lux = bh1750.read(i2c)
        bh1750_ok = lux > 0
        if bh1750_ok:
            print(f"[hw] BH1750: Lux={lux:.1f}")
        else:
            print("[hw] BH1750: read error")
    else:
        print(f"[hw] BH1750 NO detectado (0x{bh1750.address:02X}) - deshabilitado")
    
    # Main loop
    loop_count = 0
    last_timestamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
    print_interval_ticks = PRINT_INTERVAL_MS // LOOP_DELAY_MS if LOOP_DELAY_MS > 0 else 1
    
    try:
        while True:
            aht_ok = False
            bh_ok = False
            
            if aht21b_ok:
                aht_ok = aht21b.read(temperature_c, humidity_pct)
            
            if bh1750_ok:
                delay_ms(120)  # conversion delay
                lux = bh1750.read(i2c)
                bh_ok = lux > 0
            
            loop_count += 1
            last_timestamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
            
            # Print every printIntervalMs
            if loop_count % print_interval_ticks == 0:
                print(f"[{last_timestamp}] loop={loop_count}", end="")
                if aht_ok:
                    print(f" | T={temperature_c:.2f} C | RH={humidity_pct:.1f} %%", end="")
                else:
                    print(" | AHT21B: read error", end="")
                if bh1750_ok:
                    print(f" | Lux={lux:.1f}", end="")
                else:
                    print(" | BH1750: read error", end="")
                print()
            
            delay_ms(LOOP_DELAY_MS)
            
    except KeyboardInterrupt:
        print("\nBye!")
        return 0


if __name__ == "__main__":
    sys.exit(main())
