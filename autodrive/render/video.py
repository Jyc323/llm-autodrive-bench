"""Per-run video with a HUD: model, speed, steering, model latency, and its latest reason."""

import textwrap

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def _font(size):
    for name in ("DejaVuSans.ttf", "Arial.ttf", "Helvetica.ttc"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


class RunVideo:
    """Collects frames (RGB arrays) and writes an mp4 with a sidebar of the model's words."""

    def __init__(self, path, label: str, fps: int = 20, sidebar: int = 424):
        import imageio.v2 as imageio

        self.writer = imageio.get_writer(str(path), fps=fps, codec="libx264", quality=7, macro_block_size=8)
        self.label, self.sidebar = label, sidebar
        self.reason, self.latency, self.crash = "", None, 0
        self.f_big, self.f_small = _font(26), _font(18)

    def note(self, reason: str | None = None, latency: float | None = None):
        if reason:
            self.reason = reason
        if latency is not None:
            self.latency = latency

    def flash(self, frames: int = 10):
        self.crash = frames

    def add(self, rgb: np.ndarray, speed: float, steer: float, sim_t: float):
        h, w = rgb.shape[:2]
        canvas = Image.new("RGB", (w + self.sidebar, h), (18, 18, 22))
        frame = Image.fromarray(rgb)
        if self.crash > 0:
            red = Image.new("RGB", frame.size, (255, 0, 0))
            frame = Image.blend(frame, red, 0.35)
            self.crash -= 1
        canvas.paste(frame, (0, 0))
        d = ImageDraw.Draw(canvas)
        x = w + 18
        d.text((x, 16), self.label, font=self.f_big, fill=(255, 255, 255))
        lat = f"{self.latency:.1f}s" if self.latency is not None else "-"
        d.text((x, 56), f"t {sim_t:5.1f}s   speed {speed:4.1f} m/s", font=self.f_small, fill=(200, 200, 200))
        d.text((x, 80), f"steer {steer * 100:+5.0f}%   think {lat}", font=self.f_small, fill=(200, 200, 200))
        y = 120
        for line in textwrap.wrap(self.reason, 38)[:14]:
            d.text((x, y), line, font=self.f_small, fill=(150, 220, 255))
            y += 24
        self.writer.append_data(np.array(canvas))

    def close(self):
        self.writer.close()
