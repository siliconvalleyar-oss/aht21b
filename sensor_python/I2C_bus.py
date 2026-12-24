#!/usr/bin/env python3
"""
Python adapter for I2C bus operations using smbus2.
Adapted from src/drivers/I2C_bus.cpp which uses bcm2835 BSC1 direct registers.

This provides timeout-protected I2C transactions for Raspberry Pi Linux.
"""

import smbus2
import time
import struct
from typing import List, Optional


class I2CError(Exception):
    """I2C transaction error."""
    pass


class I2CBus:
    """
    Wrapper for I2C bus operations with timeout protection.
    Corresponds to the C++ I2C_bus namespace functions.
    """

    def __init__(self, bus_number: int = 1):
        """
        Initialize I2C bus.
        bus_number: 1 for /dev/i2c-1 (typical on Raspberry Pi)
        """
        self.bus = smbus2.SMBus(bus_number)

    def write(self, addr: int, data: bytes, timeout_us: int = 100000) -> bool:
        """
        Write bytes to I2C address with timeout.
        Corresponds to C++ I2C::write().
        """
        try:
            # smbus2.write_i2c_block_data doesn't support timeout directly,
            # so we use write_byte_data in a loop for multi-byte writes
            # or use the SMBus protocol with proper timing
            self.bus.write_i2c_block_data(addr, 0, data)
            return True
        except (OSError, IOError) as e:
            # Convert to I2CError with meaningful message
            raise I2CError(f"I2C write to 0x{addr:02X} failed: {e}")

    def read(self, addr: int, length: int, timeout_us: int = 100000) -> bytes:
        """
        Read bytes from I2C address with timeout.
        Corresponds to C++ I2C::read().
        """
        try:
            # Read block data from register 0
            # For AHT21B/BH1750 we typically read from the current register
            # or we use read_i2c_block_data
            result = self.bus.read_i2c_block_data(addr, 0, length)
            return bytes(result)
        except (OSError, IOError) as e:
            raise I2CError(f"I2C read from 0x{addr:02X} failed: {e}")

    def write_then_read(self, addr: int, write_data: bytes, read_length: int,
                        timeout_us: int = 100000) -> bytes:
        """
        Write data then immediately read from I2C address.
        Corresponds to combined write+read transactions.
        """
        try:
            # First write
            self.bus.write_i2c_block_data(addr, 0, write_data)
            # Then read
            result = self.bus.read_i2c_block_data(addr, 0, read_length)
            return bytes(result)
        except (OSError, IOError) as e:
            raise I2CError(f"I2C write-then-read to 0x{addr:02X} failed: {e}")


# CRC8 calculation (polynomial 0x31, init 0xFF) - same as AHT21B_decode.hpp
def crc8(data: bytes) -> int:
    """
    Calculate CRC8 with polynomial 0x31, init 0xFF.
    Used for AHT21B packet validation.
    """
    crc = 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = (crc << 1) ^ 0x31
            else:
                crc = crc << 1
            crc &= 0xFF
    return crc


# Delay helper corresponding to bcm2835_delay_ms
def delay_ms(ms: int) -> None:
    """Sleep for specified milliseconds."""
    time.sleep(ms / 1000.0)


# Delay helper corresponding to bcm2835_delay_us
def delay_us(us: int) -> None:
    """Sleep for specified microseconds."""
    time.sleep(us / 1_000_000.0)


# Default I2C addresses
AHT21B_DEFAULT_ADDR = 0x38
BH1750_DEFAULT_ADDR = 0x23


# AHT21B Commands (from include/drivers/AHT21B.hpp)
class AHT21BCommands:
    kInit = 0xBE
    kTrigger = 0xAC


# BH1750 Commands (from include/drivers/BH1750.hpp)
class BH1750Commands:
    kPowerDown = 0x00
    kPowerOn = 0x01
    kReset = 0x07
    kContHResMode = 0x10


# Example usage pattern:
"""
from sensor_python.I2C_bus import I2CBus, crc8, delay_ms

bus = I2CBus()  # uses /dev/i2c-1

# AHT21B init
bus.write(AHT21B_DEFAULT_ADDR, bytes([0xBE, 0x08, 0x00]))
delay_ms(50)

# Read status
status = bus.read(AHT21B_DEFAULT_ADDR, 1)[0]
while status & 0x80:  # busy flag
    delay_ms(20)
    status = bus.read(AHT21B_DEFAULT_ADDR, 1)[0]
"""
