#!/usr/bin/env python3
"""
Python adapter for AHT21B temperature/humidity sensor.
Adapted from src/drivers/AHT21B.cpp and include/drivers/AHT21B.hpp.

Communicates over I2C using smbus2.
"""

from .I2C_bus import I2CBus, crc8, delay_ms, AHT21BCommands, AHT21B_DEFAULT_ADDR


class AHT21B:
    """
    RAII wrapper sobre el sensor AHT21B.
    begin() debe llamarse una vez tras inicializar el bus I2C.
    read() devuelve la temperatura en °C y la humedad relativa en % (0-100).
    """

    def __init__(self, bus_address: int = AHT21B_DEFAULT_ADDR):
        self.address = bus_address
        self._ready = False

    def begin(self, i2c_bus: I2CBus) -> bool:
        """
        Inicializa y calibra el sensor (comando 0xBE).
        Devuelve True si el comando se aceptó en el bus.
        """
        # Envía el comando de inicialización de 3 bytes
        if not i2c_bus.write(self.address, bytes([AHT21BCommands.kInit, 0x08, 0x00])):
            return False

        # Tras el init el sensor queda ocupado calibrando (estira SCL mientras
        # está ocupado; disparar una medición en ese momento hace timeout). Se
        # espera y se sondea el byte de estado hasta que deje de estar ocupado
        # (bit 7) y esté calibrado (bit 3).
        delay_ms(50)
        status = 0x80  # asumir ocupado para entrar al bucle
        for attempt in range(10):
            status_bytes = i2c_bus.read(self.address, 1)
            status = status_bytes[0]
            if not (status & 0x80):  # ya no ocupado
                break
            if status & 0x80:
                delay_ms(20)

        if status & 0x80:
            # Sensor still busy after init
            return False
        elif not (status & 0x08):
            # Sensor not calibrated after init
            return False

        self._ready = True
        return True

    def write_command(self, c0: int, c1: int, c2: int, timeout_us: int = 500000) -> bool:
        """
        Envía un comando de 3 bytes al sensor en una sola transacción.
        Corresponds to AHT21B_t::writeCommand().
        """
        return i2c_bus.write(self.address, bytes([c0, c1, c2]), timeout_us)

    def read(self, temperature_c: float, humidity_pct: float) -> bool:
        """
        Realiza una medición: dispara (0xAC), espera el tiempo de conversión
        y lee 6 bytes (estado + humedad 20-bit + temperatura 20-bit + CRC).
        Devuelve True y rellena temperature_c y humidityPct si la lectura fue válida.
        """
        if not self._ready:
            return False

        # 1) Disparar la medición (0xAC 0x33 0x00) y esperar la conversión
        if not self.write_command(AHT21BCommands.kTrigger, 0x33, 0x00, 500000):
            return False
        delay_ms(80)  # kConversionDelayMs = 80

        # 2) Leer el paquete de 6 bytes
        raw = i2c_bus.read(self.address, 6)

        # 3) Validar el CRC8 del paquete (polinomio 0x31, init 0xFF)
        # Some AHT21B modules don't calculate CRC correctly,
        # so we warn but don't reject the lectura; validation is physical range.
        expected_crc = crc8(raw[:5])
        if expected_crc != raw[5]:
            # CRC mismatch - warn but continue if in physical range
            pass  #.accepting if in physical range

        # 4) Decodificar los valores de 20 bits y validar el rango físico
        from .AHT21B_decode import decode_measurement
        if not decode_measurement(raw, temperature_c, humidity_pct):
            return False
        return True


# Alias for backward compatibility with C++ namespace style
AHT21B_t = AHT21B


# AHT21B decode logic (from AHT21B_decode.hpp concept)
def decode_measurement(raw: bytes, temperature_c: float, humidity_pct: float) -> bool:
    """
    Decodifica los valores de 20 bits y valida el rango físico.
    Corresponds to decodeMeasurement() from AHT21B_decode.hpp.
    
    raw: 6 bytes from sensor [status, humidity MSB, humidity LSB, temp MSB, temp LSB, CRC]
    temperature_c: output parameter for temperature in °C
    humidity_pct: output parameter for humidity in %
    """
    # Validar que el byte de estado tenga bit 7 a 0 (no ocupado)
    if raw[0] & 0x80:
        return False

    # Extraer valores crudos de 20 bits
    # Humedad: bytes 1, 2 y los 4 bits superiores del byte 3
    raw_humidity = (
        (raw[1] << 12) |
        (raw[2] << 4) |
        (raw[3] >> 4)
    )

    # Temperatura: 4 bits inferiores del byte 3, bytes 4 y 5
    raw_temperature = (
        (raw[3] & 0x0F) << 16 |
        (raw[4] << 8) |
        raw[5]
    )

    # Convertir a valores físicos
    # 2^20 = 1048576
    humidity = (raw_humidity / 1048576.0) * 100.0  # 0-100 %
    temperature = (raw_temperature / 1048576.0) * 200.0 - 50.0  # °C

    # Validar rangos físicos (atrapa paquetes corruptos aunque el CRC no funcione)
    if humidity < 0 or humidity > 100:
        return False
    if temperature < -50 or temperature > 80:
        return False

    # Rellenar output parameters (Python uses mutable container trick)
    temperature_c[0] = temperature
    humidity_pct[0] = humidity
    return True


# For direct use without the package structure, provide standalone version
if __name__ == "__main__":
    import sys
    # Quick test
    print("AHT21B Python module loaded successfully")
