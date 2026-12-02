"""Local game-world admission and encrypted relay checks, without real sockets."""
import importlib.util
import struct
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

service = Path(__file__).parent / 'service'
sys.path.insert(0, str(service))
from lan_game_world import GameWorlds
import lan_aux_wire as wire

worlds = GameWorlds()
assert worlds.create(0, 1, 2) is None
assert worlds.create(21624, 3, 2) is None
w = worlds.create(21624, 1, 2)
assert w.id != worlds.create(21624, 1, 2).id
t1, t2 = w.reserve(), w.reserve()
assert t1 != t2 and w.reserve() is None
assert w.attach(t1, 9, object()) is None
assert w.attach(t1, 21624, object()) == 0
assert w.attach(t1, 21624, object()) is None
assert w.attach(t2, 21624, object()) == 1
assert w.reserve() is None

with TemporaryDirectory() as tmp:
    old_argv = sys.argv
    sys.argv = ['lan_medius.py', str(Path(tmp) / 'server.log')]
    try:
        spec = importlib.util.spec_from_file_location('lan_medius', service / 'lan_medius.py')
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    finally:
        sys.argv = old_argv

    class Sock:
        def __init__(self, ip='127.0.0.1'): self.ip, self.packets = ip, []
        def getsockname(self): return self.ip, 10078
        def sendall(self, data): self.packets.append(data)
    class Udp:
        def __init__(self): self.sent = []
        def bind(self, addr): pass
        def getsockname(self): return '0.0.0.0', 12345
        def sendto(self, data, addr): self.sent.append((data, addr))
        def close(self): pass

    owner = m.Conn(Sock(), ('127.0.0.1', 1000), 10078)
    assert m.game_server_ip(owner) == '127.0.0.1'
    remote = m.Conn(Sock('192.168.1.7'), ('192.168.1.8', 1001), 10078)
    m.CONNECTIONS.add(remote)
    assert m.game_server_ip(owner) == '192.168.1.7'
    other = m.Conn(Sock('10.2.0.7'), ('10.2.0.8', 1002), 10078)
    m.CONNECTIONS.add(other)
    assert m.game_server_ip(owner) == '127.0.0.1'
    m.CONNECTIONS.clear()
    replies = []
    owner.app = lambda cls, typ, data: replies.append((cls, typ, data))
    msgid = b'X' * 21
    create = msgid + b'LANSESSION'.ljust(17, b'\0') + b'\0\0' + struct.pack('<III', 21624, 1, 2)
    m.create_game(owner, create)
    world_id = struct.unpack_from('<i', replies[-1][2], 28)[0]
    assert world_id and m.WORLDS.get(world_id)
    join = msgid + b'LANSESSION'.ljust(17, b'\0') + b'\0\0' + struct.pack('<i', world_id)
    m.join_game(owner, join)
    token1 = replies[-1][2][169:186].split(b'\0', 1)[0]
    m.join_game(owner, join)
    token2 = replies[-1][2][169:186].split(b'\0', 1)[0]
    assert len(token1) == len(token2) == 16 and token1 != token2
    original_socket = m.socket.socket
    m.socket.socket = lambda *args: Udp()
    try:
        a, b = m.Conn(Sock(), ('127.0.0.1', 2000), 10078), m.Conn(Sock(), ('192.168.1.8', 2001), 10078)
        a.rc_key, b.rc_key = bytes(range(64)), bytes(reversed(range(64)))
        for conn, token in ((a, token1), (b, token2)):
            body = struct.pack('<iI', world_id, 21624) + b'\0' * 64 + b'LANSESSION'.ljust(17, b'\0') + token.ljust(17, b'\0')
            conn.on(0x15, body)
            assert conn.world is not None and not conn.closed
        assert (a.player, b.player) == (0, 1)
        replay = m.Conn(Sock(), ('127.0.0.1', 3000), 10078)
        replay.rc_key = a.rc_key
        replay.on(0x15, struct.pack('<iI', world_id, 21624) + b'\0' * 64 + b'LANSESSION'.ljust(17, b'\0') + token1.ljust(17, b'\0'))
        assert replay.closed and replay.world is None
        for conn, endpoint in ((a, ('127.0.0.1', 1111)), (b, ('192.168.1.8', 2222))):
            body = struct.pack('<II16sHHHH', world_id, 21624, endpoint[0].encode(), endpoint[1], conn.player, conn.player + 1, 0)
            packet = wire.frame(0x16, body, lambda p: m.rcq_encrypt(conn.rc_key, p, m.CTX_RC_CLIENT))
            m.handle_aux(conn, packet, endpoint)
            assert conn.aux_peer == endpoint and conn.aux_socket.sent
        b.aux_socket.sent.clear()
        packet = wire.frame(0x02, b'race', lambda p: m.rcq_encrypt(a.rc_key, p, m.CTX_RC_CLIENT))
        m.handle_aux(a, packet, a.aux_peer)
        out, endpoint = b.aux_socket.sent[-1]
        assert endpoint == b.aux_peer
        assert wire.parse(out, lambda c, h: m.rcq_decrypt(b.rc_key, c, h)) == [(0x03, b'\0\0race')]
        b.aux_socket.sent.clear()
        m.handle_aux(a, packet, ('127.0.0.1', 9999))
        assert not b.aux_socket.sent
    finally:
        m.socket.socket = original_socket
        m.LOG.close()
print('LAN game worlds: passed')
