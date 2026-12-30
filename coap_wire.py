"""Minimal CoAP datagram codec, shared by CPython and MicroPython."""
import struct

CON, NON, ACK, RST = range(4)
EMPTY, GET, PUT = 0, 1, 3
CHANGED, CONTENT, BAD_REQUEST, NOT_FOUND = 68, 69, 128, 132
OBSERVE, URI_PATH, CONTENT_FORMAT = 6, 11, 12


def option_field(number):
    if number < 13:
        return number, b""
    if number < 269:
        return 13, bytes((number - 13,))
    return 14, struct.pack("!H", number - 269)


def encode(kind, code, mid, token=b"", options=(), payload=b""):
    data = bytearray(struct.pack("!BBH", 64 | (kind << 4) | len(token), code, mid))
    data.extend(token)
    previous = 0
    for number, value in options:
        delta, delta_bytes = option_field(number - previous)
        length, length_bytes = option_field(len(value))
        data.append(delta << 4 | length)
        data.extend(delta_bytes)
        data.extend(length_bytes)
        data.extend(value)
        previous = number
    if payload:
        data.append(255)
        data.extend(payload)
    return bytes(data)


def option_number(field, data, offset):
    if field < 13:
        return field, offset
    if field == 13 and offset < len(data):
        return 13 + data[offset], offset + 1
    if field == 14 and offset + 2 <= len(data):
        return 269 + struct.unpack("!H", data[offset:offset + 2])[0], offset + 2
    raise ValueError("Invalid CoAP option field")


def decode(data):
    if len(data) < 4:
        raise ValueError("Short CoAP datagram")
    first, code, mid = struct.unpack("!BBH", data[:4])
    token_length = first & 15
    if first >> 6 != 1 or token_length > 8 or 4 + token_length > len(data):
        raise ValueError("Invalid CoAP header")
    kind = (first >> 4) & 3
    offset = 4 + token_length
    token = data[4:offset]
    options = {}
    number = 0
    while offset < len(data):
        header = data[offset]
        offset += 1
        if header == 255:
            if offset == len(data):
                raise ValueError("Empty CoAP payload after marker")
            return kind, code, mid, token, options, data[offset:]
        delta, offset = option_number(header >> 4, data, offset)
        size, offset = option_number(header & 15, data, offset)
        if offset + size > len(data):
            raise ValueError("Truncated CoAP option")
        number += delta
        options.setdefault(number, []).append(data[offset:offset + size])
        offset += size
    return kind, code, mid, token, options, b""


def uint_option(value):
    length = 0
    limit = value
    while limit:
        length += 1
        limit >>= 8
    return bytes((value >> (index * 8)) & 255 for index in range(length - 1, -1, -1))
