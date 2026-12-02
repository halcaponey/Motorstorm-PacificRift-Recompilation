"""Real Medius service subprocess: encrypted login, game admission, TCP/AUX relay.

Run from the repository root:
  py -3 launcher/electron/test_lan_medius_socket.py --out generated/analysis/lan_direct/medius_socket
Uses the service's normal exclusive ports; fails if another host owns them.
Closes only clients and the subprocess it creates. No original game data.
"""
import argparse
import contextlib
import importlib.util
import json
from pathlib import Path
import socket
import struct
import subprocess
import sys
import time


SERVICE = Path(__file__).parent / 'service'
APP = 21624
MSGID = b'SocketProbe'.ljust(21, b'\0')
SESSION = b'LANSESSION'.ljust(17, b'\0')


def load_codec(out):
    sys.path.insert(0, str(SERVICE))
    old_argv = sys.argv
    try:
        sys.argv = ['lan_medius.py', str(out / 'codec.log')]
        spec = importlib.util.spec_from_file_location('socket_probe_codec', SERVICE / 'lan_medius.py')
        codec = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(codec)
        return codec
    finally:
        sys.argv = old_argv


class Peer:
    def __init__(self, codec, port):
        self.codec = codec
        self.sock = socket.create_connection(('127.0.0.1', port), timeout=3)
        self.sock.settimeout(3)
        self.key = None
        self.udp = None

    def __enter__(self):
        try:
            modulus, private = self.codec.rsa_keygen()
            self.send(0x24, struct.pack('<HH', 0, 113) + self.codec.hello_blob(modulus))
            hello = self.expect(0x25)
            assert len(hello) >= 0x1D4
            self.send(0x12, self.codec.tole(modulus))
            mid, ciphertext, tag = self.packet()
            assert mid == 0x13 and tag and len(ciphertext) == 64
            self.key = self.codec.tole(pow(self.codec.le(ciphertext), private, modulus))
            assert self.codec.rcq_hash(self.key, self.codec.CTX_RSA) == tag
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *_):
        self.sock.close()
        if self.udp:
            self.udp.close()

    def exact(self, length):
        data = bytearray()
        while len(data) < length:
            block = self.sock.recv(length - len(data))
            if not block:
                raise ConnectionError('service closed the probe connection')
            data.extend(block)
        return bytes(data)

    def packet(self):
        mid, length = struct.unpack('<BH', self.exact(3))
        tag = self.exact(4) if mid & 0x80 and length else None
        return mid & 0x7F, self.exact(length), tag

    def expect(self, expected):
        mid, body, tag = self.packet()
        assert mid == expected, (hex(mid), hex(expected))
        if tag:
            assert self.key, 'encrypted message before key exchange'
            prefix = body[:2] if mid == 0x03 else b''
            body, valid = self.codec.rcq_decrypt(self.key, body[len(prefix):], tag)
            assert valid, 'invalid server RCQ authentication'
            body = prefix + body
        return body

    def send(self, mid, body=b'', fragment=False):
        encrypt = (lambda data: self.codec.rcq_encrypt(self.key, data, self.codec.CTX_RC_CLIENT)) if self.key else None
        packet = self.codec.lan_aux_wire.frame(mid, body, encrypt)
        if fragment:
            # Exercise stream buffering with a split encrypted header.
            self.sock.sendall(packet[:2])
            self.sock.sendall(packet[2:6])
            self.sock.sendall(packet[6:])
        else:
            self.sock.sendall(packet)

    def connect_lobby(self):
        self.send(0x00, struct.pack('<iI', 1, APP))
        assert self.expect(0x22) == b'\0' + struct.pack('<h', 584)
        self.send(0x23)
        self.expect(0x07)
        self.send(0x21)
        self.expect(0x1A)
        self.expect(0x1F)

    def app(self, cls, kind, body, response):
        self.send(0x0B, bytes([cls, kind]) + body, fragment=True)
        result = self.expect(0x0A)
        assert result[:2] == bytes(response)
        assert result[2:23] == MSGID
        return result[2:]

    def session(self):
        response = self.app(1, 3, MSGID, (1, 4))
        assert struct.unpack_from('<i', response, 24)[0] == 0

    def login(self, name):
        ticket = b'PS3PTKT1' + name.encode('ascii').ljust(32, b'\0')
        body = MSGID + SESSION + b'\0' * 4 + struct.pack('>II', 0x21010000, len(ticket)) + ticket
        response = self.app(4, 0x58, body, (4, 0x59))
        assert struct.unpack_from('<i', response, 24)[0] == 0
        assert response[77:93].split(b'\0')[0] == b'127.0.0.1'
        assert struct.unpack_from('<i', response, 93)[0] == 10078
        return struct.unpack_from('<i', response, 57)[0]

    def join(self, world, success=True):
        response = self.app(1, 0xF3, MSGID + SESSION + b'\0\0' + struct.pack('<i', world), (1, 0x24))
        status = struct.unpack_from('<i', response, 24)[0]
        assert (status == 0) == success
        return response[169:186].split(b'\0', 1)[0]

    def attach(self, world, ticket):
        self.send(0x15, struct.pack('<iI', world, APP) + b'\0' * 64 + SESSION + ticket.ljust(17, b'\0'))
        self.expect(0x22)
        self.send(0x23)
        accept = self.expect(0x07)
        self.player, self.scert = struct.unpack_from('<HI', accept)
        self.send(0x21)
        self.expect(0x26)
        info = self.expect(0x18)
        self.aux_address = info[:16].split(b'\0')[0].decode(), struct.unpack_from('<H', info, 16)[0]
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind(('127.0.0.1', 0))
        self.udp.settimeout(3)
        body = struct.pack('<II16sHHHH', world, APP, b'127.0.0.1', self.udp.getsockname()[1], self.player, self.scert, 0)
        self.send_udp(0x16, body)
        messages = self.receive_udp()
        assert messages[0][0] == 0x19 and struct.unpack_from('<H', messages[0][1])[0] == self.player

    def send_udp(self, mid, body):
        encrypt = lambda data: self.codec.rcq_encrypt(self.key, data, self.codec.CTX_RC_CLIENT)
        self.udp.sendto(self.codec.lan_aux_wire.frame(mid, body, encrypt), self.aux_address)

    def receive_udp(self):
        packet, source = self.udp.recvfrom(65536)
        assert source == self.aux_address
        return self.codec.lan_aux_wire.parse(packet, lambda data, tag: self.codec.rcq_decrypt(self.key, data, tag))


def exercise(codec):
    with contextlib.ExitStack() as stack:
        universe = stack.enter_context(Peer(codec, 10071))
        universe.connect_lobby()
        discovered = universe.app(1, 0xC8, MSGID + b'\0' * 3 + struct.pack('<I', 0x10), (4, 0x11))
        assert struct.unpack_from('<i', discovered, 21)[0] == 0
        assert discovered[29:157].split(b'\0')[0] == b'127.0.0.1'
        login_port = struct.unpack_from('<i', discovered, 157)[0]
        assert login_port == 10075
        auth = stack.enter_context(Peer(codec, login_port))
        auth.connect_lobby()
        auth.session()
        host_id = auth.login('SocketHost')
        auth2 = stack.enter_context(Peer(codec, 10075))
        auth2.connect_lobby()
        auth2.session()
        assert auth2.login('SocketGuest') != host_id
        lobby = stack.enter_context(Peer(codec, 10078))
        lobby.connect_lobby()
        lobby.session()
        created = lobby.app(4, 0x2F, MSGID + SESSION + b'\0\0' + struct.pack('<III', APP, 1, 2), (1, 0x1E))
        assert struct.unpack_from('<i', created, 24)[0] == 0
        world = struct.unpack_from('<i', created, 28)[0]
        assert world > 1
        ticket1, ticket2 = lobby.join(world), lobby.join(world)
        assert ticket1 != ticket2 and len(ticket1) == len(ticket2) == 16
        lobby.join(world, success=False)
        host = stack.enter_context(Peer(codec, 10078))
        host.attach(world, ticket1)
        guest = stack.enter_context(Peer(codec, 10078))
        guest.attach(world, ticket2)
        assert (host.player, guest.player) == (0, 1)
        guest.send(0x17)
        assert struct.unpack('<H', guest.expect(0x1A))[0] == 2
        assert struct.unpack_from('<h', guest.expect(0x08))[0] == 0
        assert struct.unpack_from('<h', host.expect(0x08))[0] == 1
        host.send(0x02, b'tcp-host-to-guest', fragment=True)
        assert guest.expect(0x03) == b'\0\0tcp-host-to-guest'
        guest.send(0x03, b'\0\0tcp-guest-to-host')
        assert host.expect(0x03) == b'\x01\0tcp-guest-to-host'
        host.send_udp(0x02, b'udp-host-to-guest')
        assert guest.receive_udp() == [(0x03, b'\0\0udp-host-to-guest')]
        guest.send_udp(0x03, b'\0\0udp-guest-to-host')
        assert host.receive_udp() == [(0x03, b'\x01\0udp-guest-to-host')]
        with Peer(codec, 10078) as replay:
            replay.send(0x15, struct.pack('<iI', world, APP) + b'\0' * 64 + SESSION + ticket1.ljust(17, b'\0'))
            assert replay.sock.recv(1) == b'', 'reused admission token was accepted'
        host.sock.close()
        assert struct.unpack_from('<h', guest.expect(0x09))[0] == 0
        lobby.join(world, success=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / 'result.json').unlink(missing_ok=True)
    ready = out / ('ready-' + str(time.time_ns()))
    codec = load_codec(out)
    command = [sys.executable, str((SERVICE / 'lan_medius.py').resolve()), str(out / 'service.log'), '20', '127.0.0.1', str(ready)]
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=flags)
    forced = False
    try:
        deadline = time.monotonic() + 5
        while not ready.exists():
            if process.poll() is not None:
                raise RuntimeError('Probe service could not start (ports may be in use): ' + process.communicate()[0].decode(errors='replace'))
            if time.monotonic() > deadline:
                raise TimeoutError('Probe service readiness timeout')
            time.sleep(0.01)
        exercise(codec)
        result = {'status': 'VERIFIED service socket fixture; PARTIAL game validation',
                  'tested': ['universe discovery and advertised login endpoint',
                             'real RSA/RCQ exchange', 'encrypted session and ticket login',
                             'distinct accounts', 'game creation/admission/full-room errors',
                             'AUX negotiation and peer notification', 'encrypted two-way TCP/UDP relay',
                             'admission-token replay rejection', 'host disconnect and stale-room rejection'],
                  'not_tested': ['original game client', 'direct-IP GUI', 'two-PC race']}
    finally:
        # The service has its own bounded runtime; no process-name termination.
        try:
            output, _ = process.communicate(timeout=25)
        except subprocess.TimeoutExpired:
            forced = True
            process.terminate()  # only our Popen-owned probe, never another service
            output, _ = process.communicate(timeout=5)
        (out / 'process.log').write_bytes(output)
        codec.LOG.close()
        ready.unlink(missing_ok=True)
    if forced or process.returncode != 0:
        raise RuntimeError(f'Probe service did not exit normally: {process.returncode}')
    result['service_exit_code'] = process.returncode
    result['service_command'] = command
    (out / 'result.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print('LAN Medius sockets: passed (discovery, encrypted login, admission, TCP/UDP relay, disconnect)')


if __name__ == '__main__':
    main()
