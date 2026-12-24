#!/usr/bin/env python3
"""
CRC8 and measurement decoding for AHT21B.
Adapted from AHT21B_decode.hpp and AHT21B.cpp.

CRC8 calculation: polynomial 0x31, init 0xFF.
Measurement decoding: 20-bit humidity and temperature from 6-byte packet.
"""

# Rango físico de los valores medidos (igual que AHT21B_decode.hpp).
kTempMinC = -40.0
kTempMaxC = 85.0
kRhMinPct = 0.0
kRhMaxPct = 100.0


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


def decode_measurement(raw: bytes, temperature_c: list, humidity_pct: list) -> bool:
    """
    Decodifica los valores de 20 bits y valida el rango físico.

    Args:
        raw: 6 bytes from sensor [status, humidity MSB, humidity LSB, temp MSB, temp LSB, CRC]
        temperature_c: output list with one element for temperature in °C
        humidity_pct: output list with one element for humidity in %

    Returns:
        True if measurement is valid and within physical range.
    """
    if len(raw) < 6:
        return False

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
    if humidity < kRhMinPct or humidity > kRhMaxPct:
        return False
    if temperature < kTempMinC or temperature > kTempMaxC:
        return False

    # Rellenar output parameters
    temperature_c[0] = temperature
    humidity_pct[0] = humidity
    return True


# Standalone test
if __name__ == "__main__":
    # Test CRC8
    test_data = bytes([0x01, 0x02, 0x03, 0x04, 0x05])
    result_crc = crc8(test_data)
    print(f"CRC8 test: {result_crc:#04x}")

    # Test decode with sample data (all zeros - should fail range check)
    temp = [0.0]
    hum = [0.0]
    result = decode_measurement(bytes(6), temp, hum)
    print(f"Decode result: {result}, temp: {temp[0]}, hum: {hum[0]}")
