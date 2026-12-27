"""Primary monitor capture and changed-tile JPEG encoding."""
import io
import os
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageChops

import config


def changed_tiles(previous, current, tile=config.TILE):
    """Yield (x, y, image) for every tile that differs. previous=None means all."""
    w, h = current.size
    if previous is not None and previous.size != current.size:
        previous = None
    for y in range(0, h, tile):
        for x in range(0, w, tile):
            box = (x, y, min(x + tile, w), min(y + tile, h))
            part = current.crop(box)
            if previous is None or ImageChops.difference(previous.crop(box), part).getbbox():
                yield x, y, part


def encode(image):
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=config.JPEG_QUALITY)
    return buf.getvalue()


_pool = ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 4))


def encode_tiles(previous, current):
    """Return [(x, y, jpeg)] for changed tiles, encoded in parallel."""
    changed = list(changed_tiles(previous, current))
    data = _pool.map(encode, [part for _, _, part in changed])
    return [(x, y, jpeg) for (x, y, _), jpeg in zip(changed, data)]


def fit(image):
    """Scale down to MAX_SIZE, keeping the aspect ratio. Never scales up."""
    scale = min(config.MAX_SIZE[0] / image.width, config.MAX_SIZE[1] / image.height)
    if scale >= 1:
        return image
    size = (round(image.width * scale), round(image.height * scale))
    return image.resize(size, Image.BILINEAR)


def grab(sct):
    monitor = sct.monitors[1]
    shot = sct.grab(monitor)
    return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX"), monitor
