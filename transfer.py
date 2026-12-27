"""File sending and safe receiving."""
from pathlib import Path

import config


def safe_target(folder, name):
    """Strip any path from a remote file name and never overwrite."""
    base = name.replace("\\", "/").split("/")[-1]
    base = "".join(c for c in base if c.isprintable() and c not in '<>:"|?*').strip(". ")
    base = base or "file"
    stem, suffix = Path(base).stem, Path(base).suffix
    if stem.upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(10)),
                        *(f"LPT{i}" for i in range(10))}:
        stem = "_" + stem
    target, n = folder / f"{stem}{suffix}", 1
    while target.exists():
        target, n = folder / f"{stem} ({n}){suffix}", n + 1
    return target


class Receiver:
    def __init__(self, folder):
        self.folder = folder
        self.file = None
        self.left = 0

    def start(self, name, size):
        self.abort()
        if not 0 <= size <= config.MAX_FILE:
            raise ValueError("file too large")
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = safe_target(self.folder, name)
        self.file = self.path.open("xb")
        self.left = size
        return self._finish()

    def chunk(self, data):
        if self.file is None or len(data) > self.left:
            raise ValueError("unexpected file data")
        self.file.write(data)
        self.left -= len(data)
        return self._finish()

    def _finish(self):
        if self.left:
            return None
        self.file.close()
        self.file = None
        return self.path

    def abort(self):
        if self.file is not None:
            self.file.close()
            self.file = None
            self.path.unlink(missing_ok=True)


def send_file(channel, path):
    size = path.stat().st_size
    if size > config.MAX_FILE:
        raise ValueError("file too large")
    channel.send({"t": "file", "name": path.name, "size": size})
    with path.open("rb") as f:
        while size:
            data = f.read(min(config.CHUNK, size))
            if not data:
                raise OSError("file shrank while sending")
            channel.send({"t": "chunk"}, data)
            size -= len(data)
