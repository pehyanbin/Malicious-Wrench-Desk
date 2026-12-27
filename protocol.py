"""Framing and end-to-end encryption shared by host, viewer and relay."""
import json
import socket
import struct
import threading

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

import config


def recv_exact(sock, size):
    data = bytearray()
    while len(data) < size:
        part = sock.recv(size - len(data))
        if not part:
            raise ConnectionError("connection closed")
        data += part
    return bytes(data)


def send_frame(sock, payload):
    sock.sendall(struct.pack(">I", len(payload)) + payload)


def recv_frame(sock, limit=config.MAX_FRAME):
    (size,) = struct.unpack(">I", recv_exact(sock, 4))
    if size > limit:
        raise ConnectionError("frame too large")
    return recv_exact(sock, size)


class Channel:
    """Encrypted message channel: a JSON header plus an optional binary body."""

    def __init__(self, sock, send_key, recv_key):
        self.sock = sock
        self._tx = ChaCha20Poly1305(send_key)
        self._rx = ChaCha20Poly1305(recv_key)
        self._tx_seq = 0
        self._rx_seq = 0
        self._lock = threading.Lock()

    def send(self, header, body=b""):
        head = json.dumps(header).encode()
        plain = struct.pack(">I", len(head)) + head + body
        with self._lock:
            nonce = self._tx_seq.to_bytes(12, "big")
            self._tx_seq += 1
            send_frame(self.sock, self._tx.encrypt(nonce, plain, None))

    def recv(self):
        nonce = self._rx_seq.to_bytes(12, "big")
        plain = self._rx.decrypt(nonce, recv_frame(self.sock), None)
        self._rx_seq += 1
        (n,) = struct.unpack(">I", plain[:4])
        return json.loads(plain[4:4 + n]), plain[4 + n:]

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()


def _public_bytes(key):
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def handshake(sock, is_host):
    """X25519 handshake with no authentication; keys are bound to both public values."""
    private = X25519PrivateKey.generate()
    mine = _public_bytes(private)
    if is_host:
        send_frame(sock, mine)
        theirs = recv_frame(sock, 32)
        host_pub, viewer_pub = mine, theirs
    else:
        theirs = recv_frame(sock, 32)
        send_frame(sock, mine)
        host_pub, viewer_pub = theirs, mine
    shared = private.exchange(X25519PublicKey.from_public_bytes(theirs))
    keys = HKDF(hashes.SHA256(), 64, None, host_pub + viewer_pub).derive(shared)
    host_key, viewer_key = keys[:32], keys[32:]
    if is_host:
        return Channel(sock, host_key, viewer_key)
    return Channel(sock, viewer_key, host_key)
