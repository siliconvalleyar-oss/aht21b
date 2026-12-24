#!/usr/bin/env python3
"""
Python adapter for BH1750 light sensor.
Adapted from src/drivers/BH1750.cpp and include/drivers/BH1750.hpp.

Communicates over I2C using smbus2.
"""

from .I2C_bus import I2CBus, BH1750Commands, BH1750_DEFAULT_ADDR


class BH1750:
    """
    RAII wrapper sobre el sensor BH1750.
    begin() lo enciende en modo continua de alta resolución;
    read() devuelve la iluminancia en lux.
    """

    def __init__(self, bus_address: int = BH1750_DEFAULT_ADDR):
        self.address = bus_address
        self._ready = False

    def begin(self, i2c_bus: I2CBus) -> bool:
        """
        Enciende el sensor (0x01) y lo pone en modo de medición continua de
        alta resolución (0x10). Devuelve True si el bus aceptó los comandos.
        """
        # Encender el sensor y seleccionar el modo de medición continua de alta
        # resolución (resolución 1 lx, ~120 ms por muestra).
        if not i2c_bus.write(self.address, bytes([BH1750Commands.kPowerOn])):
            return False
        if not i2c_bus.write(self.address, bytes([BH1750Commands.kContHResMode])):
            return False
        self._ready = True
        return True

    def read(self, i2c_bus: I2CBus) -> float:
        """
        Lee la iluminancia actual en lux (2 bytes).
        Devuelve True y rellena lux si la lectura fue válida.
        """
        if not self._ready:
            return 0.0

        # En modo continuo el sensor empuja el resultado sin comando previo:
        # basta con leer los 2 bytes del registro de datos.
        raw = i2c_bus.read(self.address, 2)

        # Convertir los 2 bytes (MSB primero) a lux (÷1.2; ver BH1750.hpp)
        from .AHT21B_decode import lux_from_raw
        lux = lux_from_raw((raw[0] << 8) | raw[1])
        return lux

    def power_down(self, i2c_bus: I2CBus) -> bool:
        """
        Vuelve al modo de bajo consumo (0x00).
        """
        return i2c_bus.write(self.address, bytes([BH1750Commands.kPowerDown]))


# Alias for backward compatibility with C++ namespace style
BH1750_t = BH1750


# Convenience function for standalone use
def lux_from_raw(raw: int) -> float:
    """
    Convierte el valor crudo de 16 bits a lux (÷1.2).
    Función pura, usada por el driver y por los unit tests.
    """
    return raw / 1.2


# Standalone test
if __name__ == "__main__":
    import sys
    print("BH1750 Python module loaded successfully")
    print(f"lux_from_raw(0x0000) = {lux_from_raw(0):.1f}")
    print(f"lux_from_raw(0xFFFF) = {lux_from_raw(65535):.1f}")
