"""Generate the AstroLapse application icon (astrolapse/resources/app.png and app.ico).

Original geometric artwork, no fonts: an "AL" monogram over a night sky with
circular star trails, a mountain ridge and a sunset glow. Sizes up to 32 px use
a simplified design so the letters stay legible.
Run: .runtime\\python\\python.exe scripts\\make_icon.py
"""
import math
from pathlib import Path
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "astrolapse" / "resources"
BASE = 1024
SS = 2  # supersampling factor for smooth edges


def lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def rounded_mask(size, radius):
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius, fill=255)
    return mask


def background(size, detailed):
    top, middle, horizon = (8, 12, 38), (34, 26, 82), (255, 140, 66)
    image = Image.new("RGB", (size, size))
    draw = ImageDraw.Draw(image)
    for y in range(size):
        t = y / (size - 1)
        # Night sky down to a warm glow just above the ridge (ridge at about 0.66-0.76).
        color = (lerp(top, middle, t / 0.45) if t < 0.45 else
                 lerp(middle, horizon, min(1.0, (t - 0.45) / 0.30) ** 1.6))
        draw.line((0, y, size, y), fill=color)
    if detailed:
        # Concentric star trails around a pole above the top-right corner.
        trails = Image.new("L", (size, size), 0)
        trail_draw = ImageDraw.Draw(trails)
        pole = (size * 0.86, size * 0.06)
        rng = random.Random(7)
        for _ in range(70):
            radius = rng.uniform(0.08, 1.05) * size
            start = rng.uniform(95, 185)
            span = rng.uniform(12, 38)
            width = max(1, round(size * rng.choice((0.0025, 0.0035, 0.005))))
            box = (pole[0] - radius, pole[1] - radius, pole[0] + radius, pole[1] + radius)
            trail_draw.arc(box, start, start + span, fill=rng.randint(90, 230), width=width)
        image.paste(Image.new("RGB", (size, size), (220, 230, 255)), (0, 0), trails)
    # Mountain ridge silhouette.
    ridge = [(0, size), (0, size * 0.80)]
    points = [(0.0, 0.82), (0.14, 0.76), (0.26, 0.81), (0.42, 0.71), (0.55, 0.79), (0.68, 0.74),
              (0.82, 0.81), (1.0, 0.77)]
    ridge += [(x * size, y * size) for x, y in points] + [(size, size)]
    draw.polygon(ridge, fill=(10, 10, 24))
    return image


def monogram(size, stroke):
    """Geometric 'A' and 'L' as a white mask."""
    mask = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(mask)
    s = size
    w = stroke * s
    top, bottom = 0.14 * s, 0.62 * s
    # A: two slanted legs meeting at the apex, plus a crossbar.
    apex = (0.36 * s, top)
    left, right = (0.13 * s, bottom), (0.59 * s, bottom)
    draw.line((left, apex), fill=255, width=round(w))
    draw.line((apex, right), fill=255, width=round(w))
    draw.ellipse((apex[0] - w / 2, apex[1] - w / 2, apex[0] + w / 2, apex[1] + w / 2), fill=255)
    bar_y = top + (bottom - top) * 0.62
    bar_half = (bar_y - top) / (bottom - top) * (right[0] - left[0]) / 2
    draw.line((apex[0] - bar_half, bar_y, apex[0] + bar_half, bar_y), fill=255, width=round(w * 0.8))
    # L: vertical stem and foot.
    stem_x = 0.70 * s
    draw.rectangle((stem_x - w / 2, top, stem_x + w / 2, bottom), fill=255)
    draw.rectangle((stem_x - w / 2, bottom - w, 0.90 * s, bottom), fill=255)
    # Clip the A legs flat at the baseline.
    draw.rectangle((0, bottom, s, s), fill=0)
    return mask


def render(size, detailed=True):
    big = size * SS
    art = background(big, detailed)
    letters = monogram(big, 0.085 if detailed else 0.12)
    glow = letters.filter(ImageFilter.GaussianBlur(big * 0.02))
    art = Image.composite(Image.new("RGB", art.size, (255, 196, 120)), art,
                          ImageChops.multiply(glow, Image.new("L", art.size, 150)))
    art.paste(Image.new("RGB", art.size, (250, 247, 240)), (0, 0), letters)
    icon = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    icon.paste(art, (0, 0), rounded_mask(big, round(big * 0.22)))
    return icon.resize((size, size), Image.Resampling.LANCZOS)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    master = render(BASE)
    master.save(OUT / "app.png")
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = [render(size, detailed=size >= 48) for size in sizes]
    images[-1].save(OUT / "app.ico", format="ICO", sizes=[(s, s) for s in sizes], append_images=images[:-1])
    print(f"Wrote {OUT / 'app.png'} and {OUT / 'app.ico'}")


if __name__ == "__main__":
    main()
