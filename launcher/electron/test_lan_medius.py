"""Regression tests for LAN SCE-RT stream framing, without network sockets."""
import importlib.util
import struct
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

with TemporaryDirectory() as tmp:
    old_argv = sys.argv
    sys.path.insert(0, str(Path(__file__).parent / 'service'))
    sys.argv = ['lan_medius.py', str(Path(tmp) / 'medius.log')]
    try:
        spec = importlib.util.spec_from_file_location('lan_medius', Path(__file__).parent / 'service' / 'lan_medius.py')
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    finally:
        sys.argv = old_argv

    class Socket:
        def __init__(self): self.packets = []
        def sendall(self, packet): self.packets.append(packet)

    sock = Socket()
    conn = m.Conn(sock, ('127.0.0.1', 1234), 10078)
    conn.rc_key = bytes(range(64))
    seen = []
    conn.on = lambda kind, body: seen.append((kind, body))
    payload = b'hello'
    cipher, tag = m.rcq_encrypt(conn.rc_key, payload, m.CTX_RC_CLIENT)
    next_frame = b'\x85' + struct.pack('<H', len(payload)) + tag + cipher
    conn.feed(b'\x97\0\0' + next_frame[:2])
    assert seen == [(0x17, b'')]
    conn.feed(next_frame[2:])
    assert seen == [(0x17, b''), (0x05, payload)] and not conn.buf
    conn.feed(b'\x83\x02\0\0\0\0\x60\x01\0')
    assert seen[-1] == (0x03, b'\x01\0')
    route, data = b'\x01\0', b'peer data'
    cipher, tag = m.rcq_encrypt(conn.rc_key, data, m.CTX_RC_CLIENT)
    conn.feed(b'\x83' + struct.pack('<H', len(route + data)) + tag + route + cipher)
    assert seen[-1] == (0x03, route + data)
    damaged = bytearray(next_frame)
    damaged[-1] ^= 1
    conn.feed(damaged + b'\x17\0\0')
    assert seen == [(0x17, b''), (0x05, payload), (0x03, b'\x01\0'), (0x03, route + data), (0x17, b'')] and not conn.buf
    conn.send(0x03, route + data)
    sent = sock.packets[-1]
    assert sent[7:9] == route and m.rcq_decrypt(conn.rc_key, sent[9:], sent[3:7]) == (data, True)
    conn.send(0x17, b'')
    assert sock.packets[-1] == b'\x17\0\0'
    m.LOG.close()
print('LAN Medius framing: passed')
