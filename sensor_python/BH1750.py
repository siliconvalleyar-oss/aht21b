#!/usr/bin/env python3
"""
Python adapter for BH1750 light sensor.
Adapted from src/drivers/BH1750.cpp and include/drivers/BH1750.hpp.

Communicates over I2C using smbus2.
"""

from typing import Optional

from .I2C_bus import I2CBus, I2CError, BH1750Commands, BH1750_DEFAULT_ADDR


def lux_from_raw(raw: int) -> float:
    """
    Convierte el valor crudo de 16 bits a lux (÷1.2).
    Función pura, usada por el driver y por los unit tests.
    """
    return raw / 1.2


class BH1750:
    """
    RAII wrapper sobre el sensor BH1750.
    begin() lo enciende en modo continua de alta resolución;
    read() devuelve la iluminancia en lux.
    """

    def __init__(self, bus_address: int = BH1750_DEFAULT_ADDR):
        self.address = bus_address
        self._ready = False
        self._bus = None

    def set_address(self, bus_address: int) -> None:
        """Cambia la dirección I2C antes de begin()."""
        self.address = bus_address

    def begin(self, i2c_bus: I2CBus) -> bool:
        """
        Enciende el sensor (0x01) y lo pone en modo de medición continua de
        alta resolución (0x10). Devuelve True si el bus aceptó los comandos.
        """
        self._bus = i2c_bus
        self._ready = False

        # Encender el sensor y seleccionar el modo de medición continua de alta
        # resolución (resolución 1 lx, ~120 ms por muestra).
        if not self._write_command(BH1750Commands.kPowerOn):
            return False
        if not self._write_command(BH1750Commands.kContHResMode):
            return False
        self._ready = True
        return True

    def _write_command(self, cmd: int) -> bool:
        """Envía un comando de 1 byte al sensor (como BH1750_t::writeCommand)."""
        if self._bus is None:
            return False
        try:
            return self._bus.write(self.address, bytes([cmd]))
        except I2CError:
            return False

    def read(self) -> Optional[float]:
        """
        Lee la iluminancia actual en lux (2 bytes).
        Devuelve el valor en lux, o None si la lectura falló.
        """
        if not self._ready or self._bus is None:
            return None

        # En modo continuo el sensor empuja el resultado sin comando previo:
        # basta con leer los 2 bytes del registro de datos.
        try:
            raw = self._bus.read(self.address, 2)
        except I2CError:
            return None
        if len(raw) != 2:
            return None

        # Convertir los 2 bytes (MSB primero) a lux (÷1.2; ver BH1750.hpp)
        return lux_from_raw((raw[0] << 8) | raw[1])

    def power_down(self) -> bool:
        """Vuelve al modo de bajo consumo (0x00)."""
        return self._write_command(BH1750Commands.kPowerDown)


# Alias for backward compatibility with C++ namespace style
BH1750_t = BH1750


# Standalone test
if __name__ == "__main__":
    print("BH1750 Python module loaded successfully")
    print(f"lux_from_raw(0x0000) = {lux_from_raw(0):.1f}")
    print(f"lux_from_raw(0xFFFF) = {lux_from_raw(65535):.1f}")
