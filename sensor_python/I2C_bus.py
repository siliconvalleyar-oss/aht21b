#!/usr/bin/env python3
"""
Python adapter for I2C bus operations using smbus2.
Adapted from src/drivers/I2C_bus.cpp which uses bcm2835 BSC1 direct registers.

Usa transacciones I2C "crudas" (i2c_rdwr) sin byte de registro, igual que
bcm2835_i2c_write/read en el C++: los sensores AHT21B y BH1750 reciben los
comandos tal cual y leen desde el registro actual.
"""

import time

import smbus2
from smbus2 import i2c_msg


class I2CError(Exception):
    """I2C transaction error."""
    pass


class I2CBus:
    """
    Wrapper for I2C bus operations.
    Corresponds to the C++ I2C_bus namespace functions.
    """

    def __init__(self, bus_number: int = 1):
        """
        Initialize I2C bus.
        bus_number: 1 for /dev/i2c-1 (typical on Raspberry Pi)
        """
        self.bus_number = bus_number
        try:
            self.bus = smbus2.SMBus(bus_number)
        except OSError as e:
            raise I2CError(f"No se pudo abrir /dev/i2c-{bus_number}: {e}") from e

    def write(self, addr: int, data: bytes, timeout_us: int = 100000) -> bool:
        """
        Write bytes to I2C address (raw write, no register byte).
        Corresponds to C++ I2C::write().
        Lanza I2CError si el bus no acepta la transacción (NACK, timeout...).
        """
        try:
            # i2c_rdwr envía exactamente los bytes dados: sin byte de registro.
            # El timeout lo gestiona el driver i2c-dev del kernel de la Pi.
            self.bus.i2c_rdwr(i2c_msg.write(addr, bytes(data)))
            return True
        except (OSError, IOError) as e:
            raise I2CError(f"I2C write to 0x{addr:02X} failed: {e}") from e

    def read(self, addr: int, length: int, timeout_us: int = 100000) -> bytes:
        """
        Read bytes from I2C address (raw read, no register byte).
        Corresponds to C++ I2C::read().
        Lanza I2CError si el bus no acepta la transacción.
        """
        try:
            msg = i2c_msg.read(addr, length)
            self.bus.i2c_rdwr(msg)
            return bytes(msg)
        except (OSError, IOError) as e:
            raise I2CError(f"I2C read from 0x{addr:02X} failed: {e}") from e

    def write_then_read(self, addr: int, write_data: bytes, read_length: int,
                        timeout_us: int = 100000) -> bytes:
        """
        Write data then immediately read from I2C address.
        Corresponds to combined write+read transactions.
        """
        try:
            write_msg = i2c_msg.write(addr, bytes(write_data))
            read_msg = i2c_msg.read(addr, read_length)
            self.bus.i2c_rdwr(write_msg, read_msg)
            return bytes(read_msg)
        except (OSError, IOError) as e:
            raise I2CError(
                f"I2C write-then-read to 0x{addr:02X} failed: {e}") from e

    def close(self) -> None:
        """Cierra el descriptor del bus I2C."""
        self.bus.close()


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
