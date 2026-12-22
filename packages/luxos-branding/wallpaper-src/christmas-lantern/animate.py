"""Mixes the layers from scene.py into the looping video and the still picture.

    animate.py LAYER_DIR OUT_NAME --still      OUT_NAME.jpg in 4K
    animate.py LAYER_DIR OUT_NAME              OUT_NAME.mp4 in Full HD
"""
import math
import subprocess
import sys
from multiprocessing.pool import ThreadPool
from pathlib import Path

import numpy as np
from PIL import Image

FPS, SECONDS = 24, 24
FRAMES = FPS * SECONDS
WEIGHTS = {"sky": 0.55, "candle": 0.8, "lights0": 0.42, "lights1": 0.42, "lights2": 0.5}
rng = np.random.default_rng(24)


def load(path, full_size):
    """The video is half the size of the picture, every pixel is the average of four."""
    layer = np.load(path).astype(np.float32)
    if full_size:
        return layer
    h, w = layer.shape[:2]
    return layer.reshape(h // 2, 2, w // 2, 2, -1).mean(axis=(1, 3))


def tone(x):
    """Linear light to the screen: ACES curve and gamma."""
    x = np.maximum(x, 0) * 0.9
    return np.clip((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0, 1) ** (1 / 2.2)


def box_blur(image, radius, axis):
    pad = [(0, 0)] * image.ndim
    pad[axis] = (radius + 1, radius)
    sums = np.cumsum(np.pad(image, pad, mode="edge"), axis=axis, dtype=np.float64)
    size = 2 * radius + 1
    ahead, behind = [slice(None)] * image.ndim, [slice(None)] * image.ndim
    ahead[axis], behind[axis] = slice(size, None), slice(None, -size)
    return ((sums[tuple(ahead)] - sums[tuple(behind)]) / size).astype(np.float32)


def blur(image, radius):
    """Wide blur of a linear picture, on a quarter of its size."""
    h, w = image.shape[:2]
    small = np.dstack([Image.fromarray(image[:, :, c]).resize((w // 4, h // 4), Image.BOX) for c in range(3)])
    for _ in range(3):
        for axis in (0, 1):
            small = box_blur(small, max(1, round(radius / 4)), axis)
    return np.dstack([Image.fromarray(small[:, :, c]).resize((w, h), Image.BICUBIC) for c in range(3)])


def with_glow(layer, amount):
    k = layer.shape[1] / 1920
    # the whole pixel is dimmed at once, so the glow keeps its colour
    peak = np.maximum(layer.max(axis=2, keepdims=True), 1e-6)
    bright = layer * (np.clip(peak - 0.6, 0, 6) / peak)
    return layer + amount * (0.6 * blur(bright, 14 * k) + 0.4 * blur(bright, 60 * k))


def wave(t, cycles, phases):
    """Periodic noise: whole cycles in the loop, so the end meets the start."""
    return sum(math.sin(2 * math.pi * (n * t + p)) for n, p in zip(cycles, phases)) / len(cycles)


# ---- snow --------------------------------------------------------------------------------------------------------

def disc(radius, soft):
    size = int(math.ceil(radius + soft)) + 1
    y, x = np.mgrid[-size:size + 1, -size:size + 1]
    return np.clip((radius + soft / 2 - np.hypot(x, y)) / soft, 0, 1).astype(np.float32)


class Snow:
    """Flakes of one distance. Every flake crosses the picture a whole number of times in the loop."""

    def __init__(self, count, radius, falls, alpha, sway, width, height):
        self.w, self.h, self.sway = width, height + 80, sway
        self.x, self.y = rng.uniform(0, width, count), rng.uniform(0, self.h, count)
        self.falls = rng.integers(falls[0], falls[1] + 1, count)
        self.cycles, self.phase = rng.integers(2, 6, count), rng.uniform(0, 1, count)
        self.alpha = rng.uniform(alpha * 0.5, alpha, count)
        self.stamps = [disc(r, max(1.2, r * 0.55)) for r in np.linspace(radius[0], radius[1], 6)]
        self.kind = rng.integers(0, 6, count)

    def layer(self, t):
        out = np.zeros((self.h + 80, self.w + 160), np.float32)
        xs = (self.x + self.sway * np.sin(2 * np.pi * (self.cycles * t + self.phase))) % self.w + 80
        ys = (self.y + self.falls * self.h * t) % self.h
        for x, y, kind, alpha in zip(xs, ys, self.kind, self.alpha):
            stamp = self.stamps[kind]
            half = stamp.shape[0] // 2
            ix, iy = int(x), int(y)
            fx, fy = x - ix, y - iy
            top, left = iy - half, ix - half
            if top < 0 or top + stamp.shape[0] + 1 > out.shape[0]:
                continue
            for dy, wy in ((0, 1 - fy), (1, fy)):
                for dx, wx in ((0, 1 - fx), (1, fx)):
                    out[top + dy:top + dy + stamp.shape[0], left + dx:left + dx + stamp.shape[1]] += stamp * (alpha * wx * wy)
        return np.minimum(out[40:40 + self.h - 80, 80:80 + self.w], 1)


# ---- main --------------------------------------------------------------------------------------------------------

def main():
    folder, name = Path(sys.argv[1]), sys.argv[2]
    still = "--still" in sys.argv
    layers = {n: load(folder / f"{n}.npy", still) * w for n, w in WEIGHTS.items()}
    front = load(folder / "mask.npy", still)[:, :, 0].clip(0, 1)
    h, w = front.shape
    k = w / 1920
    layers["candle"] = with_glow(layers["candle"], 0.5)
    for n in ("lights0", "lights1", "lights2"):
        layers[n] = with_glow(layers[n], 0.25)
    # the snow takes the colour of the light around it
    light = blur(sum(layers.values()), 160 * k)
    snow_color = np.minimum(light * 0.9 + np.array([0.16, 0.2, 0.3], np.float32), 1.3)
    far = Snow(int(420), (0.9 * k, 1.8 * k), (1, 2), 0.55, 14 * k, w, h)
    middle = Snow(int(150), (1.8 * k, 3.4 * k), (2, 3), 0.6, 26 * k, w, h)
    near = Snow(int(26), (9 * k, 19 * k), (3, 4), 0.16, 50 * k, w, h)
    phases = {n: rng.uniform(0, 1, 5) for n in layers}
    grain = rng.uniform(-0.5, 0.5, (h, w, 1)).astype(np.float32)

    def frame(i):
        t = i / FRAMES
        level = {"sky": 1.0,
                 "candle": 1 + 0.10 * wave(t, (17, 29, 43, 61, 83), phases["candle"]) + 0.05 * wave(t, (5, 7), phases["candle"]),
                 "lights0": 0.9 + 0.42 * wave(t, (4, 7), phases["lights0"]),
                 "lights1": 0.9 + 0.42 * wave(t, (5, 6), phases["lights1"]),
                 "lights2": 0.95 + 0.5 * wave(t, (3, 8), phases["lights2"])}
        image = sum(layers[n] * level[n] for n in layers)
        for snow, cover in ((far, 1 - front), (middle, None), (near, None)):
            a = snow.layer(t)
            a = (a if cover is None else a * cover)[:, :, None]
            image = image * (1 - a) + snow_color * a
        return (tone(image) * 255 + 0.5 + grain).clip(0, 255).astype(np.uint8)

    if still:
        Image.fromarray(frame(0)).save(f"{name}.jpg", quality=92)
        return
    encoder = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
                                "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "slow", "-crf", "21", "-profile:v", "high",
                                "-vf", "scale=out_range=pc:out_color_matrix=bt601", "-pix_fmt", "yuvj420p", "-colorspace", "bt470bg",
                                "-movflags", "+faststart", "-an", f"{name}.mp4"], stdin=subprocess.PIPE)
    with ThreadPool(4) as pool:
        for picture in pool.imap(frame, range(FRAMES), chunksize=1):
            encoder.stdin.write(picture.tobytes())
    encoder.stdin.close()
    sys.exit(encoder.wait())


main()
