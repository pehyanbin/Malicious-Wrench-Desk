"""Pairs a host and a viewer by ID and forwards their encrypted bytes."""
import argparse
import json
import socket
import threading

import config
from protocol import recv_frame, send_frame

hosts = {}
lock = threading.Lock()


def pipe(src, dst):
    try:
        while data := src.recv(config.CHUNK):
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def handle(sock):
    try:
        sock.settimeout(15)
        msg = json.loads(recv_frame(sock, 256))
        if msg["role"] == "host":
            ident = str(msg.get("id") or "")
            if not (len(ident) == 9 and ident.isdigit()):
                send_frame(sock, b'{"ok": false}')
                sock.close()
                return
            with lock:
                stale = hosts.pop(ident, None)
                hosts[ident] = sock
            if stale is not None:
                try:
                    stale.close()
                except OSError:
                    pass
            send_frame(sock, json.dumps({"ok": True, "id": ident}).encode())
            sock.settimeout(None)
            return  # the socket stays parked until a viewer claims it
        with lock:
            host = hosts.pop(str(msg["id"]), None)
        if host is None:
            send_frame(sock, b'{"ok": false}')
        else:
            try:
                send_frame(host, b'{"peer": true}')
                send_frame(sock, b'{"ok": true}')
            except OSError:
                host.close()
                raise
            sock.settimeout(None)
            threading.Thread(target=pipe, args=(host, sock), daemon=True).start()
            pipe(sock, host)
            host.close()
        sock.close()
    except (OSError, ValueError, KeyError, TypeError):
        sock.close()


def serve(server):
    while True:
        sock, _ = server.accept()
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        threading.Thread(target=handle, args=(sock,), daemon=True).start()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=config.RELAY_PORT)
    args = ap.parse_args()
    with socket.create_server((args.bind, args.port)) as server:
        print(f"relay listening on {args.bind}:{args.port}")
        serve(server)
