"""Run on the machine you control from."""
import argparse
import io
import json
import platform
import queue
import socket
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog

from cryptography.exceptions import InvalidTag
from PIL import Image, ImageTk

import config
from protocol import handshake, recv_frame, send_frame
from transfer import send_file


def connect(relay, port, ident):
    sock = socket.create_connection((relay, port), timeout=15)
    try:
        send_frame(sock, json.dumps({"role": "viewer", "id": ident}).encode())
        if not json.loads(recv_frame(sock, 256))["ok"]:
            raise ConnectionError("no host with that ID is waiting")
        channel = handshake(sock, is_host=False)
        channel.send({"t": "hello", "name": platform.node()})
        sock.settimeout(None)
        return channel
    except BaseException:
        sock.close()
        raise


class ViewerApp:
    def __init__(self, root, channel):
        self.root, self.channel = root, channel
        self.inbox = queue.Queue()
        self.outbox = queue.Queue()
        self.remote = None
        self.view = (0, 0, 1, 1)
        self.dirty = False
        self.photo = None
        self.frames = 0
        self.since = time.monotonic()
        bar = tk.Frame(root)
        bar.pack(fill="x")
        for label, fn in (("Send file", self.pick_file), ("Push clipboard", self.push_clip),
                          ("Pull clipboard", lambda: self.send({"t": "clip_get"}))):
            tk.Button(bar, text=label, command=fn, takefocus=0).pack(side="left")
        self.status = tk.Label(bar, text="connected")
        self.status.pack(side="right")
        self.fps = tk.Label(bar, text="")
        self.fps.pack(side="right", padx=8)
        self.bar = bar
        self.canvas = tk.Canvas(root, width=min(1920, root.winfo_screenwidth()),
                                height=min(1080, root.winfo_screenheight() - 120), bg="black", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.item = self.canvas.create_image(0, 0, anchor="nw")
        self.bind()
        threading.Thread(target=self.receive, daemon=True).start()
        threading.Thread(target=self.transmit, daemon=True).start()
        self.pump()

    def send(self, header, body=b""):
        self.outbox.put((header, body))

    def transmit(self):
        try:
            while True:
                header, body = self.outbox.get()
                if header["t"] == "sendfile":
                    try:
                        send_file(self.channel, header["path"])
                        self.inbox.put(({"t": "note", "text": "file sent"}, b""))
                    except ValueError as e:
                        self.inbox.put(({"t": "note", "text": str(e)}, b""))
                else:
                    self.channel.send(header, body)
        except OSError:
            self.inbox.put(({"t": "note", "text": "disconnected"}, b""))
            self.channel.close()

    def receive(self):
        try:
            while True:
                self.inbox.put(self.channel.recv())
        except (OSError, ValueError, InvalidTag):
            self.inbox.put(({"t": "note", "text": "disconnected"}, b""))

    def pump(self):
        applied = 0
        for _ in range(self.inbox.qsize()):  # bounded so the window stays responsive
            msg, body = self.inbox.get()
            if msg["t"] == "frame":
                self.apply_frame(msg, body)
                self.frames += 1
                applied += 1
            elif msg["t"] == "clip":
                self.root.clipboard_clear()
                self.root.clipboard_append(body.decode("utf-8", "replace"))
                self.status.config(text="clipboard pulled")
            elif msg["t"] == "note":
                self.status.config(text=msg["text"])
        if self.dirty:
            self.render()
        for _ in range(applied):  # ack after drawing, so a slow viewer slows the host
            self.send({"t": "ack"})
        elapsed = time.monotonic() - self.since
        if elapsed >= 1:
            self.fps.config(text=f"{self.frames / elapsed:.0f} updates/s")
            self.frames, self.since = 0, time.monotonic()
        self.root.after(5, self.pump)

    def apply_frame(self, msg, body):
        size = tuple(msg["size"])
        if not (0 < size[0] <= 16384 and 0 < size[1] <= 16384):
            return
        if self.remote is None or self.remote.size != size:
            self.remote = Image.new("RGB", size)
        offset = 0
        for x, y, length in msg["tiles"]:
            with Image.open(io.BytesIO(body[offset:offset + length])) as tile:
                self.remote.paste(tile, (x, y))
            offset += length
        self.dirty = True

    def render(self):
        self.dirty = False
        if self.remote is None:
            return
        cw, ch = max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())
        scale = min(cw / self.remote.width, ch / self.remote.height)
        w, h = max(1, int(self.remote.width * scale)), max(1, int(self.remote.height * scale))
        ox, oy = (cw - w) // 2, (ch - h) // 2
        self.view = (ox, oy, w, h)
        shown = self.remote if (w, h) == self.remote.size else self.remote.resize((w, h), Image.BILINEAR)
        if self.photo is None or (self.photo.width(), self.photo.height()) != (w, h):
            self.photo = ImageTk.PhotoImage(shown)
            self.canvas.itemconfig(self.item, image=self.photo)
        else:
            self.photo.paste(shown)
        self.canvas.coords(self.item, ox, oy)

    def point(self, event):
        ox, oy, w, h = self.view
        return (event.x - ox) / w, (event.y - oy) / h

    def mouse(self, event, kind, **extra):
        x, y = self.point(event)
        inside = 0 <= x <= 1 and 0 <= y <= 1
        if inside or (kind == "button" and not extra["down"]):
            self.send({"t": kind, "x": x, "y": y, **extra})

    def button(self, event, number, down):
        self.canvas.focus_set()
        self.mouse(event, "button", b=number, down=down)

    def key(self, event, down):
        self.send({"t": "key", "down": down, "code": event.keycode, "sym": event.keysym,
                   "char": event.char, "vk": event.keycode if sys.platform == "win32" else 0})
        return "break"

    def toggle_fullscreen(self, _event=None):
        on = not self.root.attributes("-fullscreen")
        self.root.attributes("-fullscreen", on)
        if on:
            self.bar.pack_forget()
        else:
            self.bar.pack(fill="x", before=self.canvas)
        return "break"

    def bind(self):
        c = self.canvas
        c.bind("<Motion>", lambda e: self.mouse(e, "move"))
        for n in (1, 2, 3):
            c.bind(f"<ButtonPress-{n}>", lambda e, n=n: self.button(e, n, True))
            c.bind(f"<ButtonRelease-{n}>", lambda e, n=n: self.button(e, n, False))
        c.bind("<MouseWheel>", lambda e: self.mouse(e, "scroll", dy=1 if e.delta > 0 else -1))
        c.bind("<Button-4>", lambda e: self.mouse(e, "scroll", dy=1))
        c.bind("<Button-5>", lambda e: self.mouse(e, "scroll", dy=-1))
        c.bind("<F11>", self.toggle_fullscreen)  # stays local
        c.bind("<KeyPress>", lambda e: self.key(e, True))
        c.bind("<KeyRelease>", lambda e: self.key(e, False))
        c.bind("<FocusOut>", lambda e: self.send({"t": "release_all"}))
        c.bind("<Configure>", lambda e: setattr(self, "dirty", True))
        c.focus_set()

    def pick_file(self):
        if path := filedialog.askopenfilename():
            self.send({"t": "sendfile", "path": Path(path)})

    def push_clip(self):
        try:
            data = self.root.clipboard_get().encode()[:config.MAX_CLIPBOARD]
        except tk.TclError:
            return
        self.send({"t": "clip_set"}, data)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("relay")
    ap.add_argument("id")
    ap.add_argument("--port", type=int, default=config.RELAY_PORT)
    args = ap.parse_args()
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    root = tk.Tk()
    root.withdraw()
    try:
        channel = connect(args.relay, args.port, args.id.replace(" ", ""))
    except (OSError, ValueError, ConnectionError) as e:
        sys.exit(f"connection failed: {e}")
    root.deiconify()
    root.title(f"WrenchDesk - {args.id}")
    ViewerApp(root, channel)
    try:
        root.mainloop()
    finally:
        channel.close()


if __name__ == "__main__":
    main()
