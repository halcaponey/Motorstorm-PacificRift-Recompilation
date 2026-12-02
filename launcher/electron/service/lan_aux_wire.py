"""SCE-RT game AUX-UDP framing; no sockets or game data.

Wire fields are cross-checked against Horizon's MIT-licensed RT.Models and
Server.Dme implementation (MIT; see HORIZON_LICENSE.txt).
"""
import socket
import struct


def frame(kind, payload=b'', encrypt=None):
    if not 0 <= kind < 128 or len(payload) > 65535:
        raise ValueError('invalid SCE-RT frame')
    if encrypt is not None and payload:
        prefix = payload[:2] if kind == 0x03 and len(payload) >= 2 else b''
        ciphertext, tag = encrypt(payload[len(prefix):])
        return bytes([kind | 0x80]) + struct.pack('<H', len(payload)) + tag + prefix + ciphertext
    return bytes([kind]) + struct.pack('<H', len(payload)) + payload


def parse(datagram, decrypt=None):
    messages = []
    p = 0
    while p < len(datagram):
        if len(datagram) - p < 3:
            raise ValueError('truncated frame header')
        kind, length = struct.unpack_from('<BH', datagram, p)
        p += 3
        encrypted = bool(kind & 0x80) and length != 0
        kind &= 0x7f
        if encrypted:
            if decrypt is None or len(datagram) - p < 4:
                raise ValueError('missing UDP decryptor or authentication tag')
            tag = datagram[p:p + 4]
            p += 4
        if length > len(datagram) - p:
            raise ValueError('truncated frame payload')
        body = datagram[p:p + length]
        p += length
        if encrypted:
            prefix = body[:2] if kind == 0x03 and len(body) >= 2 else b''
            body, valid = decrypt(body[len(prefix):], tag)
            if not valid:
                raise ValueError('invalid UDP authentication tag')
            body = prefix + body
        messages.append((kind, body))
    return messages


def connect_request(body):
    # Protocol versions >108: world, app, address, port, player, scert, unk.
    if len(body) != 32:
        raise ValueError('unexpected AUX connect length')
    world, app, ip, port, player, scert, unknown = struct.unpack('<II16sHHHH', body)
    try:
        ip = socket.inet_ntoa(socket.inet_aton(ip.split(b'\0', 1)[0].decode('ascii')))
    except (UnicodeDecodeError, OSError) as exc:
        raise ValueError('invalid AUX IPv4 address') from exc
    return world, app, ip, port, player, scert, unknown


def accept(player, scert, count, address, encrypt=None):
    ip, port = address
    return frame(0x19, struct.pack('<HIH', player, scert, count) + aux_info(ip, port), encrypt)


def aux_info(address, port):
    ip = socket.inet_ntoa(socket.inet_aton(address)).encode('ascii')
    return ip.ljust(16, b'\0') + struct.pack('<H', port)
