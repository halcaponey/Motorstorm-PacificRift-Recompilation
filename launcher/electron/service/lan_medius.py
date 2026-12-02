"""Local LAN Medius (SCE-RT) compatibility service. Our own code; the protocol facts (RT message
ids, framing, the PS3 'RCQ' stream cipher and its 4-byte hash, textbook RSA-512 with e=17, the hello certificate
layout with the modulus at blob offset 0x194) come from Horizon (https://github.com/Horizon-Private-Server/
horizon-server, MIT, (c) 2020 Daniel Gerendasy). Reads no Sony material: the hello certificate is built here.

Implements the login, lobby and LAN game-world subset used by the port.
usage: lan_medius.py <log> <seconds> [server_ip] [ready_file]"""
import random
import socket
import select
import struct
import sys
import time
import lan_aux_wire
from lan_game_world import GameWorlds

LOG = open(sys.argv[1] if len(sys.argv) > 1 else 'medius_lan.log', 'a', buffering=1)
RUN_S = float(sys.argv[2]) if len(sys.argv) > 2 else 600
SERVER_IP = sys.argv[3] if len(sys.argv) > 3 else '127.0.0.1'
READY_FILE = sys.argv[4] if len(sys.argv) > 4 else None


def log(*a):
    LOG.write(time.strftime('%H:%M:%S ') + ' '.join(str(x) for x in a) + '\n')


M32 = 0xFFFFFFFF
R3, R5 = 0x5B3AA654, 0x75970A4D
CTX_RC_SERVER, CTX_RC_CLIENT, CTX_RSA = 1, 3, 7


def _round(s):
    r16, r17, r18, r19 = s
    r19 ^= R3
    r18 = (r18 + r16 + r19) & M32
    r18 = ((r18 << 7) | (r18 >> 25)) & M32
    r17 = (r17 + r19 + r18) & M32
    r18 ^= R5
    r17 = ((r17 << 11) | (r17 >> 21)) & M32
    r16 = (r16 + r18 + r17) & M32
    r16 = ((r16 >> 15) | (r16 << 17)) & M32
    r0 = r16 & r17
    r17 = (~r17) & M32
    r0 |= r18 & r17
    r19 = (r19 + r0) & M32
    r16 = (~r16) & M32
    return [r16, r17, r18, r19]


def _words(b):
    b = b + b'\0' * (-len(b) % 4)
    return [struct.unpack_from('<I', b, i)[0] for i in range(0, len(b), 4)]


def rc_pass(data, s, mode=None):
    """mode None: absorb only; 'enc' / 'dec': returns the transformed bytes (same length)."""
    out = bytearray()
    for w in _words(data):
        s = _round(s)
        if mode == 'dec':
            w ^= s[3]
            s[3] ^= w
            out += struct.pack('<I', w)
        else:
            s[3] ^= w
            if mode == 'enc':
                out += struct.pack('<I', s[3])
    return s, bytes(out[:len(data)])


IV0 = rc_pass(b'\0' * 16, [0, 0, 0, 0])[0]


def rcq_hash(data, ctx):
    s = list(IV0)
    for w in _words(data):
        s = _round(s)
        s[3] ^= w
    h = ((sum(s) & M32) & 0x1FFFFFFF) | (ctx << 29)
    return struct.pack('<I', h)


def _seed(key, hsh):
    s = list(_words(key[:16]))
    s, _ = rc_pass(hsh, s)
    ivb = b''.join(struct.pack('<I', x) for x in s)
    s, _ = rc_pass(ivb, s, 'enc')
    return s


def rcq_encrypt(key, plain, ctx):
    h = rcq_hash(plain, ctx)
    _, c = rc_pass(plain, _seed(key, h), 'enc')
    return c, h


def rcq_decrypt(key, cipher, h):
    # SCERT uses a zero digest (context bits aside) to mark plaintext.
    if struct.unpack('<I', h)[0] & 0x1fffffff == 0:
        return cipher, True
    _, p = rc_pass(cipher, _seed(key, h), 'dec')
    return p, rcq_hash(p, h[3] >> 5) == h


# ---- RSA-512, e = 17, textbook; numbers are little-endian byte strings on the wire ----
def _is_prime(n):
    if n < 2:
        return False
    for p in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
        if n % p == 0:
            return n == p
    d, r = n - 1, 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for _ in range(24):
        x = pow(random.randrange(2, n - 1), d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def rsa_keygen():
    def prime():
        while True:
            value = random.getrandbits(256) | (1 << 255) | 1
            if (value - 1) % 17 and _is_prime(value):
                return value

    p = prime()
    while True:
        q = prime()
        if p != q:
            n = p * q
            if n.bit_length() == 512:
                return n, pow(17, -1, (p - 1) * (q - 1))


def le(b):
    return int.from_bytes(b, 'little')


def tole(x, n=64):
    return (x % (1 << (8 * n))).to_bytes(n, 'little')


SERVER_N, SERVER_D = rsa_keygen()


def der(tag, body):
    n = len(body)
    if n < 0x80:
        return bytes([tag, n]) + body
    if n < 0x100:
        return bytes([tag, 0x81, n]) + body
    return bytes([tag, 0x82, n >> 8, n & 0xFF]) + body


def name(cn):
    def rdn(oid, v):
        return der(0x31, der(0x30, der(0x06, bytes([0x55, 0x04, oid])) + der(0x13, v.encode())))
    return der(0x30, rdn(6, 'US') + rdn(8, 'CA') + rdn(7, 'San Diego') +
               rdn(10, 'SONY Computer Entertainment America Inc.') + rdn(11, 'SCERT Group') + rdn(3, cn))


def hello_blob(n):
    """'q\\0 \\0\\x06' + LE length + an X.509 certificate of our own making (issuer and subject names in the
    layout SCE-RT servers use, our modulus, a zero signature) + 4 zero bytes. The modulus must land at blob 0x194."""
    sha1rsa = der(0x30, der(0x06, bytes.fromhex('2a864886f70d010105')) + b'\x05\x00')
    spki = der(0x30, der(0x30, der(0x06, bytes.fromhex('2a864886f70d010101')) + b'\x05\x00') +
               der(0x03, b'\x00' + der(0x30, der(0x02, b'\x00' + n.to_bytes(64, 'big')) + der(0x02, b'\x00\x00\x11'))))
    tbs = der(0x30, der(0xA0, der(0x02, b'\x02')) + der(0x02, bytes.fromhex('4c414e0000000000000000000000000000000001')) +
              sha1rsa + name('SCERT Root Authority') +
              der(0x30, der(0x17, b'260101000000Z') + der(0x17, b'460101000000Z')) + name('MAS 1') + spki)
    cert = der(0x30, tbs + sha1rsa + der(0x03, b'\x00' + b'\x00' * 256))
    blob = b'\x71\x00\x00\x06' + struct.pack('<H', len(cert)) + cert + b'\0\0\0\0'
    assert blob[0x194:0x194 + 64] == n.to_bytes(64, 'big'), 'modulus offset'
    return blob


HELLO = hello_blob(SERVER_N)

RT = {0x00: 'CONNECT_TCP', 0x01: 'DISCONNECT', 0x02: 'APP_BROADCAST', 0x03: 'APP_SINGLE', 0x04: 'APP_LIST', 0x05: 'CLIENT_ECHO',
      0x0B: 'APP_TOSERVER', 0x0C: 'UDP_APP', 0x0D: 'SET_RECV_FLAG', 0x0E: 'SET_AGG_TIME', 0x0F: 'FLUSH_ALL', 0x12: 'CRYPTKEY_PUBLIC',
      0x1F: 'SERVER_ECHO', 0x20: 'DISCONNECT_WITH_REASON', 0x21: 'CONNECT_READY_TCP', 0x23: 'CONNECT_READY_REQUIRE', 0x24: 'HELLO',
      0x2B: 'WALLCLOCK_QUERY', 0x2D: 'TIMEBASE_QUERY', 0x31: 'SYSTEM_MESSAGE', 0x35: 'MAX_MSGLEN', 0x3B: 'MULTI_APP_TOSERVER'}

WORLDS = GameWorlds()
AUX_SOCKETS = {}
CONNECTIONS = set()


def handle_aux(conn, packet, source):
    decrypt = lambda data, tag: rcq_decrypt(conn.rc_key, data, tag)
    for kind, body in lan_aux_wire.parse(packet, decrypt):
        if kind == 0x16:
            world, app, _ip, _port, player, scert, _unknown = lan_aux_wire.connect_request(body)
            if (world, app, player, scert) != (conn.world.id, conn.app_id, conn.player, conn.player + 1):
                continue
            conn.aux_peer = source
            encrypt = lambda data: rcq_encrypt(conn.rc_key, data, CTX_RC_CLIENT)
            conn.aux_socket.sendto(lan_aux_wire.accept(player, scert, len(conn.world.peers), source, encrypt), source)
        elif source != conn.aux_peer:
            continue
        elif kind == 0x05:
            encrypt = lambda data: rcq_encrypt(conn.rc_key, data, CTX_RC_CLIENT)
            conn.aux_socket.sendto(lan_aux_wire.frame(kind, body, encrypt), source)
        elif kind in (0x02, 0x03, 0x04):
            peers = conn.world.peers
            if kind == 0x02:
                selected, payload = set(peers), body
            elif kind == 0x03 and len(body) >= 2:
                selected, payload = {struct.unpack_from('<H', body)[0]}, body[2:]
            elif kind == 0x04 and body and len(body) >= 1 + body[0]:
                size = body[0]
                selected = {p for p in peers if p // 8 < size and body[1 + p // 8] & (1 << (p % 8))}
                payload = body[1 + size:]
            else:
                continue
            for player in selected:
                peer = peers.get(player)
                if peer is not None and peer is not conn and peer.aux_peer is not None:
                    encrypt = lambda data: rcq_encrypt(peer.rc_key, data, CTX_RC_CLIENT)
                    peer.aux_socket.sendto(lan_aux_wire.frame(0x03, struct.pack('<H', conn.player) + payload, encrypt), peer.aux_peer)


class Conn:
    def __init__(self, sock, addr, port):
        self.s, self.addr, self.port = sock, addr, port
        self.buf = b''
        self.client_n = None
        self.rc_key = None
        self.app_id = None
        self.version = None
        self.closed = False
        self.world = None
        self.player = None
        self.aux_socket = None
        self.aux_peer = None

    def send(self, mid, payload, encrypt=True):
        if encrypt and payload and self.rc_key and mid not in (0x13, 0x25):
            prefix = payload[:2] if mid == 0x03 and len(payload) >= 2 else b''
            c, h = rcq_encrypt(self.rc_key, payload[len(prefix):], CTX_RC_CLIENT)
            pkt = bytes([mid | 0x80]) + struct.pack('<H', len(payload)) + h + prefix + c
        else:
            pkt = bytes([mid]) + struct.pack('<H', len(payload)) + payload
        log(f'  -> {self.port} {mid:02X} {len(payload)}: {payload[:96].hex()}')
        try:
            self.s.sendall(pkt)
        except OSError as e:
            log('send error', e)

    def app(self, cls, typ, body):
        """A Medius message; one over 512 bytes goes as DME PacketFragment messages (class 0, type 2) of at
        most 484 bytes of body each: the client's buffer is 512 (a whole 816-byte universe answer overran
        it and corrupted its heap, Kmed22-33)."""
        if len(body) + 2 <= 512:
            self.send(0x0A, bytes([cls, typ]) + body)
            return
        parts = [body[i:i + 484] for i in range(0, len(body), 484)]
        for k, part in enumerate(parts):
            self.send(0x0A, bytes([0, 2, cls, typ]) + struct.pack('<HHHB3xii', len(part), len(parts), k, 0, len(body),
                                                                 k * 484) + part)

    def feed(self, data):
        self.buf += data
        while len(self.buf) >= 3:
            mid = self.buf[0]
            n = struct.unpack_from('<H', self.buf, 1)[0]
            enc = mid & 0x80
            # SCERT empty messages contain no hash, even with the high bit set.
            total = 3 + n + (4 if enc and n else 0)
            if len(self.buf) < total:
                return
            body = self.buf[3:total]
            self.buf = self.buf[total:]
            if enc and n:
                h, c = body[:4], body[4:]
                ctx = h[3] >> 5
                if ctx == CTX_RSA:
                    p = tole(pow(le(c), SERVER_D, SERVER_N), len(c))
                    ok = rcq_hash(p, ctx) == h
                    if not ok:
                        p = tole(pow(le(c), SERVER_D, SERVER_N) + SERVER_N, len(c))
                        ok = rcq_hash(p, ctx) == h
                elif self.rc_key:
                    prefix = c[:2] if (mid & 0x7f) == 0x03 and len(c) >= 2 else b''
                    p, ok = rcq_decrypt(self.rc_key, c[len(prefix):], h)
                    p = prefix + p
                else:
                    p, ok = c, False
                if not ok:
                    log(f'  !! {self.port} {mid & 0x7F:02X} decrypt failed ctx {ctx}')
                    continue
                body = p
            self.on(mid & 0x7F, body)

    def on(self, mid, b):
        if mid == 0x15:
            log(f'<- {self.port} {mid:02X} CONNECT_TCP_AUX_UDP {len(b)} (access token omitted)')
        else:
            log(f'<- {self.port} {mid:02X} {RT.get(mid, "?")} {len(b)}: {b[:160].hex()}')
        if mid == 0x24:   # HELLO: u16 params, the client's certificate
            self.version = struct.unpack_from('<H', b, 2)[0]
            self.send(0x25, HELLO, False)
        elif mid == 0x12:  # CRYPTKEY_PUBLIC: the client's modulus, little-endian
            self.client_n = le(b[:64])
            key = bytearray(random.getrandbits(8) for _ in range(64))
            key[63] = 0      # keep it below the client's modulus
            self.rc_key = bytes(key)
            h = rcq_hash(self.rc_key, CTX_RSA)
            c = tole(pow(le(self.rc_key), 17, self.client_n), 64)
            pkt = bytes([0x13 | 0x80]) + struct.pack('<H', 64) + h + c
            log(f'  -> {self.port} 13 CRYPTKEY_PEER (rsa)')
            self.s.sendall(pkt)
        elif mid == 0x15:  # CONNECT_TCP_AUX_UDP, using a reserved game ticket
            if len(b) < 106 or self.world is not None or self.rc_key is None:
                self.closed = True
                return
            world_id, self.app_id = struct.unpack_from('<iI', b, 0)
            world = WORLDS.get(world_id)
            token = b[89:106].split(b'\0', 1)[0].decode('ascii', errors='ignore')
            if world is None:
                self.closed = True
                return
            player = world.attach(token, self.app_id, self)
            if player is None:
                self.closed = True
                return
            self.world, self.player = world, player
            try:
                self.aux_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self.aux_socket.bind(('0.0.0.0', 0))
                AUX_SOCKETS[self.aux_socket] = self
            except OSError:
                world.peers.pop(player, None)
                if self.aux_socket is not None:
                    self.aux_socket.close()
                    self.aux_socket = None
                self.closed = True
                return
            self.send(0x22, b'\x00' + struct.pack('<h', 584))
        elif mid == 0x00:  # CONNECT_TCP: i32 world, i32 app id, ...
            world, self.app_id = struct.unpack_from('<iI', b, 0)
            log(f'   connect world {world} app {self.app_id}')
            self.send(0x22, b'\x00' + struct.pack('<h', 584))
        elif mid == 0x23:  # READY_REQUIRE
            if self.world is not None:
                ip = lan_aux_wire.aux_info(self.addr[0], 0)[:16]
                self.send(0x07, struct.pack('<HIH', self.player, self.player + 1, len(self.world.peers)) + ip)
            else:
                ip = socket.inet_aton(self.addr[0])
                self.send(0x07, struct.pack('<HIH', 0, random.randrange(0x1000, 0xFFFF), 1) + ip)
        elif mid == 0x21:  # READY_TCP
            if self.world is not None:
                ticks = int((time.monotonic() - self.world.created) * 1000) & M32
                self.send(0x26, struct.pack('<BI', 4, ticks))
                self.send(0x18, lan_aux_wire.aux_info(local_ip(self), self.aux_socket.getsockname()[1]))
                return
            self.send(0x1A, struct.pack('<H', 1))
            self.send(0x1F, struct.pack('<II', int(time.time()) & M32, 0))
        elif mid == 0x17 and self.world is not None:
            if self.aux_peer is None:
                return
            self.send(0x1A, struct.pack('<H', len(self.world.peers)))
            for peer in list(self.world.peers.values()):
                if peer is self or peer.aux_peer is None:
                    continue
                def notify(dest, source):
                    dest.send(0x08, struct.pack('<hhh', source.player, source.player + 1, 0) +
                              lan_aux_wire.aux_info(source.addr[0], 0)[:16] + b'\0' * 64)
                notify(peer, self)
                notify(self, peer)
        elif mid == 0x02 and self.world is not None:
            for peer in list(self.world.peers.values()):
                if peer is not self:
                    peer.send(0x03, struct.pack('<H', self.player) + b)
        elif mid == 0x03 and self.world is not None and len(b) >= 2:
            peer = self.world.peers.get(struct.unpack_from('<H', b)[0])
            if peer is not None and peer is not self:
                peer.send(0x03, struct.pack('<H', self.player) + b[2:])
        elif mid == 0x04 and self.world is not None and b and len(b) >= 1 + b[0]:
            size = b[0]
            for player, peer in list(self.world.peers.items()):
                if peer is not self and player // 8 < size and b[1 + player // 8] & (1 << (player % 8)):
                    peer.send(0x03, struct.pack('<H', self.player) + b[1 + size:])
        elif mid == 0x2D and self.world is not None and len(b) >= 4:
            ticks = int((time.monotonic() - self.world.created) * 1000) & M32
            self.send(0x2E, b[:4] + struct.pack('<I', ticks))
        elif mid == 0x05:
            self.send(0x05, b)
        elif mid in (0x01, 0x20):
            self.closed = True
        elif mid == 0x0B:
            self.medius(b[0], b[1], b[2:])
        elif mid == 0x3B:  # MULTI_APP_TOSERVER: RT messages back to back (id, u16 length, payload)
            o = 0
            while o + 3 <= len(b):
                sid, sn = b[o], struct.unpack_from('<H', b, o + 1)[0]
                self.on(sid, b[o + 3:o + 3 + sn])
                o += 3 + sn

    def medius(self, cls, typ, body):
        log(f'   medius class {cls} type 0x{typ:02X} body {len(body)}: {body[:200].hex()}')
        handler = HANDLERS.get((cls, typ))
        if handler:
            handler(self, body)
        else:
            log(f'   UNHANDLED medius {cls}/0x{typ:02X}')


def fixstr(s, n):
    b = s.encode()[:n - 1]
    return b + b'\0' * (n - len(b))


HANDLERS = {}
CLS_LOBBY, CLS_LOBBYEXT = 1, 4
MAS_PORT, MLS_PORT = 10075, 10078


def handler(cls, typ):
    def reg(f):
        HANDLERS[(cls, typ)] = f
        return f
    return reg


def local_ip(c):
    return c.s.getsockname()[0]


def game_server_ip(c):
    own = local_ip(c)
    if not own.startswith('127.'):
        return own
    interfaces = set()
    for other in CONNECTIONS:
        try:
            candidate = local_ip(other)
        except OSError:
            continue
        if candidate != '0.0.0.0' and not candidate.startswith('127.'):
            interfaces.add(candidate)
    return next(iter(interfaces)) if len(interfaces) == 1 else own


ACCOUNTS = {}          # online id -> account id
WORLD_LOBBY = 1


def account_id(name):
    if name not in ACCOUNTS:
        ACCOUNTS[name] = 100 + len(ACCOUNTS)
    return ACCOUNTS[name]


def net_address(typ, ip, port):
    return struct.pack('<I', typ) + fixstr(ip, 16) + struct.pack('<i', port)


def connect_info(c, port, world, access_key='LANACCESS'):
    """NetConnectionInfo: type (1 client-server TCP), two addresses (external server, NAT service), the
    target world, the server key (64 zero bytes), session key and access key (17 each), 2 pad."""
    ip = game_server_ip(c) if world != WORLD_LOBBY else local_ip(c)
    return (struct.pack('<i', 1) + net_address(1, ip, port) + net_address(3, ip, 10070) +
            struct.pack('<i', world) + b'\0' * 64 + fixstr('LANSESSION', 17) + fixstr(access_key, 17) + b'\0\0')


@handler(CLS_LOBBYEXT, 0x27)    # ExtendedSessionBegin
@handler(CLS_LOBBY, 0x03)       # SessionBegin
@handler(CLS_LOBBYEXT, 0x8B)    # SessionBegin1
def session_begin(c, b):
    c.app(CLS_LOBBY, 0x04, b[:21] + b'\0' * 3 + struct.pack('<i', 0) + fixstr('LANSESSION', 17) + b'\0' * 3)


@handler(CLS_LOBBYEXT, 0x58)    # TicketLogin: msgid, session key 17, u32, BE version, BE size, ticket
def ticket_login(c, b):
    msgid = b[:21]
    ver, size = struct.unpack_from('>II', b, 21 + 17 + 4)
    t = b[21 + 17 + 12:21 + 17 + 12 + size]
    name = t[8:8 + 32].split(b'\0')[0].decode(errors='replace') if t[:8] == b'PS3PTKT1' else ''
    if not name:
        name = 'Player%d' % (len(ACCOUNTS) + 1)
    c.name = name
    aid = account_id(name)
    log(f'   TicketLogin ver 0x{ver:08X} size {size} -> "{name}" account {aid}')
    out = (msgid + b'\0' * 3 + struct.pack('<ii', 0, 0) + msgid + struct.pack('<iiii', 0, aid, 1, WORLD_LOBBY) +
           connect_info(c, MLS_PORT, WORLD_LOBBY))
    c.app(CLS_LOBBYEXT, 0x59, out)


def pad3_status(msgid, status=0):
    return msgid + b'\0' * 3 + struct.pack('<i', status)


@handler(CLS_LOBBYEXT, 0x2F)
def create_game(c, b):
    if len(b) < 52:
        c.app(CLS_LOBBY, 0x1E, pad3_status(b[:21].ljust(21, b'\0'), -1) + struct.pack('<i', 0))
        return
    app_id, minimum, maximum = struct.unpack_from('<III', b, 40)
    world = WORLDS.create(app_id, minimum, maximum)
    c.app(CLS_LOBBY, 0x1E, pad3_status(b[:21], 0 if world else -1) + struct.pack('<i', world.id if world else 0))


@handler(CLS_LOBBY, 0xF3)
def join_game(c, b):
    if len(b) < 44:
        c.app(CLS_LOBBY, 0x24, pad3_status(b[:21].ljust(21, b'\0'), -1) + struct.pack('<i', 0) + connect_info(c, MLS_PORT, 0))
        return
    world = WORLDS.get(struct.unpack_from('<i', b, 40)[0])
    ticket = world.reserve() if world else None
    status = 0 if ticket else -1
    c.app(CLS_LOBBY, 0x24, pad3_status(b[:21], status) + struct.pack('<i', 0) +
          connect_info(c, MLS_PORT, world.id if ticket else 0, ticket or ''))


@handler(CLS_LOBBYEXT, 0x0A)    # DnasSignaturePost: no answer
def dnas_post(c, b):
    pass


LOCATIONS = [(1, 'LAN')]


@handler(CLS_LOBBY, 0x8C)       # GetLocations -> one GetLocationsResponse per location
def get_locations(c, b):
    for i, (lid, nm) in enumerate(LOCATIONS):
        c.app(CLS_LOBBY, 0x8D, b[:21] + b'\0' * 3 + struct.pack('<i', lid) + fixstr(nm, 64) +
              struct.pack('<i', 0) + bytes([i == len(LOCATIONS) - 1]) + b'\0' * 3)


@handler(CLS_LOBBYEXT, 0x7B)    # SetLocalizationParamsRequest1 -> status (Lobby 0xA4)
@handler(CLS_LOBBYEXT, 0x5A)    # SetLocalizationParamsRequest2
@handler(CLS_LOBBY, 0xA3)       # SetLocalizationParams
def set_localization(c, b):
    c.app(CLS_LOBBY, 0xA4, pad3_status(b[:21]))


@handler(CLS_LOBBY, 0x49)       # UpdateUserState: no answer
def update_user_state(c, b):
    log(f'   UpdateUserState action {struct.unpack_from("<i", b, 20)[0] if len(b) >= 24 else "?"}')


@handler(CLS_LOBBYEXT, 0x6D)    # NpIdPostRequest: msgid, session key, the NP id handle (16 + term) -> status 0x6E
def npid_post(c, b):
    nm = b[38:54].split(bytes(1))[0].decode(errors='replace')
    if nm:
        c.name = nm
    log(f'   NpIdPost "{nm}"')
    c.app(CLS_LOBBYEXT, 0x6E, pad3_status(b[:21]))


STATS = {}             # account id -> 256-byte account stats (kept while the server runs)


def name_of(aid):
    for n, i in ACCOUNTS.items():
        if i == aid:
            return n
    return ''


@handler(CLS_LOBBY, 0x31)       # PlayerInfo(msgid, session key, 2 pad, account id)
def player_info(c, b):
    aid = struct.unpack_from('<i', b, 40)[0]
    nm = name_of(aid)
    log(f'   PlayerInfo {aid} "{nm}"')
    c.app(CLS_LOBBY, 0x32, pad3_status(b[:21], 0 if nm else 1) + fixstr(nm, 32) +
          struct.pack('<iii', c.app_id or 21624, 2, 1) + STATS.get(aid, bytes(256)))


@handler(CLS_LOBBY, 0x11)       # AccountUpdateStats(msgid, session key, stats 256)
def update_stats(c, b):
    aid = ACCOUNTS.get(getattr(c, 'name', ''), -1)
    if aid >= 0:
        STATS[aid] = bytes(b[38:38 + 256]).ljust(256, bytes(1))
    c.app(CLS_LOBBY, 0x12, pad3_status(b[:21]))


@handler(CLS_LOBBYEXT, 0x5D)  # MatchGetSupersetListRequest
def match_superset_list(c, b):
    if len(b) < 38:
        log('   truncated MatchGetSupersetListRequest')
        return
    # Experiment: the guest decoder reads a status at offset 26 and then
    # five little-endian integers before three variable-length strings.
    name, description, extra = b'Casual', b'LAN matchmaking', b''
    response = (b[:21] + b'\0' * 4 + b'\x01' + struct.pack('<iIIIII', 0, 1, 0,
                len(name), len(description), len(extra)) + name + b'\0' + description + b'\0' + b'\0')
    response = response.ljust(597, b'\0')
    log('   MatchGetSupersetList -> LAN superset 1 (padded length fields experiment)')
    c.app(CLS_LOBBYEXT, 0x5E, response)


@handler(CLS_LOBBYEXT, 0x71)    # JoinLeastPopulatedChannel -> already in it (the one LAN lobby on this server)
def join_least_populated(c, b):
    st = 9 if c.port == MLS_PORT else 0
    c.app(CLS_LOBBYEXT, 0x72, b[:21] + struct.pack('<ii', st, WORLD_LOBBY) + connect_info(c, MLS_PORT, WORLD_LOBBY))


@handler(CLS_LOBBY, 0x05)       # SessionEnd
def session_end(c, b):
    c.app(CLS_LOBBY, 0x06, pad3_status(b[:21]))


@handler(CLS_LOBBY, 0xC8)
def get_universe_information(c, b):
    msgid = b[:21]
    flt = struct.unpack_from('<I', b, 24)[0]
    log(f'   GetUniverseInformation filter 0x{flt:X}')
    if flt & 0x200:   # SVO URL: none (1-byte length 0)
        c.app(CLS_LOBBYEXT, 0x1E, msgid + b'\0')
    out = msgid + struct.pack('<iI', 0, flt)
    if flt & 0x04: out += struct.pack('<I', 1)
    if flt & 0x08: out += fixstr('LAN', 128)
    if flt & 0x10: out += fixstr(local_ip(c), 128) + struct.pack('<i', MAS_PORT)
    if flt & 0x20: out += fixstr('LAN game', 256)
    if flt & 0x40: out += struct.pack('<iii', 1, 1, 256)
    if flt & 0x80: out += fixstr('', 8) + fixstr('', 128)
    if flt & 0x100: out += fixstr('', 128)
    if flt & 0x200: out += fixstr('', 128)
    out += b'\x01'
    c.app(CLS_LOBBYEXT, 0x11, out)


def main():
    ports = [10071, 10075, 10078, 10079, 10073, 10076, 10077, 10072]
    ls = []
    failed = False
    for p in ports:
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind(('0.0.0.0', p))
            s.listen(8)
            ls.append(s)
        except OSError as e:
            log('bind', p, e)
            failed = True
            s.close()
    udp = []
    for p in (10070, 50000):
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            u.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            u.bind(('0.0.0.0', p))
            udp.append(u)
        except OSError as e:
            log('bind udp', p, e)
            failed = True
            u.close()
    if failed:
        for sock in ls + udp:
            sock.close()
        raise SystemExit('LAN matchmaking ports could not be opened')
    log(f'listening tcp {[s.getsockname()[1] for s in ls]} udp {[u.getsockname()[1] for u in udp]}, server ip {SERVER_IP}')
    if READY_FILE:
        with open(READY_FILE, 'x', encoding='ascii') as ready:
            ready.write('ready\n')
    conns = {}
    def close_conn(sock):
        conn = conns.pop(sock, None)
        if conn is None:
            return
        CONNECTIONS.discard(conn)
        if conn.world is not None:
            world = conn.world
            world.peers.pop(conn.player, None)
            for peer in list(world.peers.values()):
                peer.send(0x09, struct.pack('<hhh', conn.player, conn.player + 1, 0) +
                          lan_aux_wire.aux_info(conn.addr[0], 0)[:16])
            if conn.player == 0:
                WORLDS.worlds.pop(world.id, None)
            else:
                WORLDS.remove_if_empty(world)
        if conn.aux_socket is not None:
            AUX_SOCKETS.pop(conn.aux_socket, None)
            conn.aux_socket.close()
        sock.close()

    end = time.time() + RUN_S
    while time.time() < end:
        r, _, _ = select.select(ls + udp + list(AUX_SOCKETS) + list(conns), [], [], 0.5)
        for s in r:
            if s in ls:
                c, a = s.accept()
                c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                conns[c] = Conn(c, a, s.getsockname()[1])
                CONNECTIONS.add(conns[c])
                log(f'accept {a} on {s.getsockname()[1]}')
            elif s in AUX_SOCKETS:
                d, a = s.recvfrom(65536)
                try:
                    handle_aux(AUX_SOCKETS[s], d, a)
                except (ValueError, OSError) as e:
                    log('AUX error', repr(e))
            elif s in udp:
                d, a = s.recvfrom(65536)
                log(f'udp {a} on {s.getsockname()[1]} {len(d)}: {d[:128].hex()}')
            elif s in conns:
                try:
                    d = s.recv(65536)
                except OSError:
                    d = b''
                if not d:
                    log(f'close {conns[s].addr} on {conns[s].port}')
                    close_conn(s)
                    continue
                try:
                    conns[s].feed(d)
                    if conns[s].closed:
                        close_conn(s)
                except Exception as e:
                    import traceback
                    log('ERROR', repr(e), traceback.format_exc())
                    close_conn(s)


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'selftest':
        LOG = sys.stdout
        k = bytes(range(64))
        for msg in (b'', b'a', b'hello world!', bytes(range(100))):
            c, h = rcq_encrypt(k, msg, 3)
            p, ok = rcq_decrypt(k, c, h)
            assert p == msg and ok, msg
        print('IV0', ' '.join(f'{x:08X}' for x in IV0))
        m = le(bytes(range(1, 65))) % SERVER_N
        assert pow(pow(m, 17, SERVER_N), SERVER_D, SERVER_N) == m
        print('selftest ok, hello', len(HELLO))
        sys.exit(0)
    main()
