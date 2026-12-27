"""Run on the machine being controlled. Headless, fixed ID, no authentication."""
import argparse
import json
import queue
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path

import mss
from cryptography.exceptions import InvalidTag

import config
import screen
from control import Controller
from protocol import handshake, recv_frame, send_frame
from transfer import Receiver

RECEIVED = Path.home() / "Downloads" / "WrenchDesk"


class HostApp:
    def __init__(self, root, relay, port):
        self.root, self.relay, self.port = root, relay, port
        self.ident = config.FIXED_ID
        self.channel = None
        self.ui = queue.Queue()
        root.title("WrenchDesk host")
        self.info = tk.StringVar(value="connecting to relay...")
        self.status = tk.StringVar(value="")
        tk.Label(root, textvariable=self.info, font=("Consolas", 16), justify="left").pack(padx=24, pady=12)
        tk.Label(root, textvariable=self.status).pack()
        self.stop = tk.Button(root, text="Disconnect", state="disabled", command=self.disconnect)
        self.stop.pack(pady=12)
        root.protocol("WM_DELETE_WINDOW", self.quit)
        threading.Thread(target=self.serve, daemon=True).start()
        self.pump()

    def pump(self):
        while not self.ui.empty():
            self.ui.get()()
        self.root.after(50, self.pump)

    def call_ui(self, fn):
        done, box = threading.Event(), []

        def run():
            box.append(fn())
            done.set()

        self.ui.put(run)
        done.wait()
        return box[0]

    def say(self, text):
        if sys.stdout is not None:
            print(text, flush=True)
        self.ui.put(lambda: self.status.set(text))

    def show_id(self):
        if sys.stdout is not None:
            print(f"ID: {self.ident}", flush=True)

    def disconnect(self):
        if self.channel:
            self.channel.close()

    def quit(self):
        self.disconnect()
        self.root.destroy()

    def serve(self):
        while True:
            try:
                self.serve_one()
            except InvalidTag:
                self.say("rejected: malformed handshake")
                time.sleep(2)
            except (OSError, ValueError, KeyError) as e:
                self.say(f"disconnected: {e}")
                time.sleep(2)

    def serve_one(self):
        with socket.create_connection((self.relay, self.port), timeout=15) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            send_frame(sock, json.dumps({"role": "host", "id": self.ident}).encode())
            reply = json.loads(recv_frame(sock, 256))
            if not reply.get("ok"):
                self.say("relay refused ID")
                time.sleep(2)
                return
            self.show_id()
            sock.settimeout(None)
            recv_frame(sock, 256)  # relay says a viewer arrived
            sock.settimeout(30)
            channel = handshake(sock, is_host=True)
            hello, _ = channel.recv()
            name = str(hello.get("name", "unknown"))[:64]
            sock.settimeout(None)
            self.session(channel, name)

    def session(self, channel, name):
        self.channel = channel
        self.ui.put(lambda: self.stop.config(state="normal"))
        self.say(f"CONNECTED: {name} is controlling this computer")
        alive = threading.Event()
        alive.set()
        ready = threading.Semaphore(config.FRAMES_IN_FLIGHT)
        monitor = {}
        ready_monitor = threading.Event()
        sender = threading.Thread(target=self.stream, daemon=True,
                                  args=(channel, alive, ready, monitor, ready_monitor))
        sender.start()
        control, files = Controller(), Receiver(RECEIVED)
        try:
            ready_monitor.wait(10)
            while True:
                msg, body = channel.recv()
                kind = msg.get("t")
                if kind == "ack":
                    ready.release()
                elif kind == "file":
                    if done := files.start(str(msg["name"]), int(msg["size"])):
                        self.say(f"received {done}")
                elif kind == "chunk":
                    if done := files.chunk(body):
                        self.say(f"received {done}")
                elif kind == "clip_set":
                    text = body[:config.MAX_CLIPBOARD].decode("utf-8", "replace")
                    self.ui.put(lambda t=text: (self.root.clipboard_clear(), self.root.clipboard_append(t)))
                elif kind == "clip_get":
                    channel.send({"t": "clip"}, self.call_ui(self.read_clipboard))
                elif monitor:
                    control.apply(msg, monitor)
        finally:
            alive.clear()
            control.release_all()
            files.abort()
            channel.close()
            self.channel = None
            self.ui.put(lambda: self.stop.config(state="disabled"))
            self.say("session ended")

    def read_clipboard(self):
        try:
            return self.root.clipboard_get().encode()[:config.MAX_CLIPBOARD]
        except tk.TclError:
            return b""

    def stream(self, channel, alive, ready, monitor, ready_monitor):
        previous = None
        try:
            with mss.mss() as sct:
                while alive.is_set():
                    start = time.monotonic()
                    if not ready.acquire(timeout=1):
                        continue
                    image, mon = screen.grab(sct)
                    monitor.update(mon)
                    image = screen.fit(image)
                    ready_monitor.set()
                    tiles = screen.encode_tiles(previous, image)
                    previous = image
                    if tiles:
                        meta = [[x, y, len(d)] for x, y, d in tiles]
                        channel.send({"t": "frame", "size": image.size, "tiles": meta},
                                     b"".join(d for _, _, d in tiles))
                    else:
                        ready.release()
                    time.sleep(max(0, 1 / config.FPS - (time.monotonic() - start)))
        except OSError:
            channel.close()  # the session loop reports the disconnect
        except Exception as e:
            self.say(f"screen capture stopped: {e}")
            channel.close()


def detach_to_pythonw():
    """Relaunch under pythonw.exe with no console so the terminal window disappears."""
    if sys.platform != "win32":
        return
    exe = Path(sys.executable).resolve()
    if exe.name.lower() != "python.exe":
        return
    pyw = exe.with_name("pythonw.exe")
    if not pyw.exists():
        return
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(
        [str(pyw), str(Path(__file__).resolve()), *sys.argv[1:]],
        creationflags=flags, close_fds=True, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    sys.exit(0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("relay")
    ap.add_argument("--port", type=int, default=config.RELAY_PORT)
    args = ap.parse_args()
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        detach_to_pythonw()
    root = tk.Tk()
    root.withdraw()
    HostApp(root, args.relay, args.port)
    root.mainloop()


if __name__ == "__main__":
    main()
