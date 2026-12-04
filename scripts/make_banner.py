#!/usr/bin/env python3
"""Draw the site's pictures: a nuclear chain reaction in two-colour pixel art.

    static/img/banner.png    the header banner (drawn at 480x70, shown at 960x140)
    static/img/button.png    an 88x31 button for other people to link to you
    static/img/preview.png   the picture shown when someone shares a link to the site
    static/favicon.png/.ico  the little icon in the browser tab

A neutron strikes a heavy nucleus; the next nucleus, excited and stretched,
sheds a gamma ray; a third splits into two fragments and throws out neutrons;
the neutron-rich fragments beta-decay, sending electrons (curving trails) and
antineutrinos (faint straight lines) off to the left.

Needs numpy and Pillow. Change BUTTON_TEXT to your own name, then run it.
Other banner designs are in private/banner-options/ and private/banner-drafts/.
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

STATIC = Path(__file__).resolve().parent.parent / "static"
BUTTON_TEXT = ["OWEN", "YOUNG"]   # two short lines, upper case reads best
SKY, LIGHT = (16, 28, 79), (232, 236, 255)
W, H = 480, 70
BAYER = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16 + 1 / 32
THRESH = np.tile(BAYER, (H // 4 + 1, W // 4 + 1))[:H, :W]
y, x = np.mgrid[0:H, 0:W].astype(float)
checker = ((x + y) % 2 == 0)


def to_image(on, scale=1):
    im = Image.fromarray(np.where(on[..., None], LIGHT, SKY).astype(np.uint8))
    return im.resize((im.width * scale, im.height * scale), Image.NEAREST) if scale != 1 else im


def save(im, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    im.convert("P", palette=Image.ADAPTIVE, colors=2).save(path, optimize=True)
    print("wrote", path.relative_to(STATIC.parent), im.size)


def blob(cx, cy, s):
    return np.exp(-((x - cx) ** 2 + (y - cy) ** 2) / (2 * s * s))


def smooth_noise(rng, scale, octaves=4):
    """Cheap fractal noise: sum of upsampled random grids."""
    out = np.zeros((H, W))
    amp, total = 1.0, 0.0
    for o in range(octaves):
        s = max(2, int(scale / 2 ** o))
        g = rng.random((H // s + 2, W // s + 2))
        im = Image.fromarray((g * 255).astype(np.uint8)).resize(((W // s + 2) * s, (H // s + 2) * s), Image.BICUBIC)
        out += amp * (np.asarray(im, float)[:H, :W] / 255)
        total += amp
        amp *= 0.5
    return out / total


def disc_layer(discs, on):
    """Crisp pixel-art nucleons. discs: (px, py, pz, r, proton). Nearest disc wins each pixel."""
    zbuf = np.full((H, W), -1e9)
    idx = np.full((H, W), -1)
    for i, (px, py, pz, rad, prot) in enumerate(discs):
        d2 = (x - px) ** 2 + (y - py) ** 2
        z = pz + np.sqrt(np.clip(rad * rad - d2, 0, None))
        show = (d2 < rad * rad) & (z > zbuf)
        zbuf[show] = z[show]
        idx[show] = i
    covered = idx >= 0
    on &= ~covered
    for px, py, pz, rad, prot in discs:         # a dark ring keeps each nucleon distinct from the background
        on &= ~((x - px) ** 2 + (y - py) ** 2 < (rad + 1.0) ** 2)
    for i, (px, py, pz, rad, prot) in enumerate(discs):
        mine = idx == i
        if not mine.any():
            continue
        d = np.hypot(x - px, y - py)
        inner = mine & (d < rad - 0.9)
        shadow = ((x - px) * -0.6 + (y - py) * -0.7) < -rad * 0.35
        if prot:
            fill = inner & ~(shadow & ~checker)
        else:
            fill = inner & checker & ~(shadow & (x % 2 == 0))
        hi = mine & (np.hypot(x - (px - rad * 0.35), y - (py - rad * 0.35)) < max(0.8, rad * 0.22))
        on |= fill | hi
    return on


def pack(rng, n, R, r, center=(0.0, 0.0, 0.0), tries=60000, frac_p=0.45):
    pts = []
    for _ in range(tries):
        p = rng.uniform(-1, 1, 3) * R
        if np.linalg.norm(p) > R - r * 0.5:
            continue
        if all(np.linalg.norm(p - q) > 2 * r * 0.92 for q, _ in pts):
            pts.append((p, rng.random() < frac_p))
            if len(pts) >= n:
                break
    return [(center[0] + p[0], center[1] + p[1], p[2], r, prot) for p, prot in pts]




def dots(on, pts):
    for px, py in pts:
        ix, iy = int(round(px)), int(round(py))
        if 0 <= ix < W and 0 <= iy < H:
            on[iy, ix] = True


def trail(on, x1, y1, x2, y2, n=7, fade=True):
    """Dotted motion trail from (x1, y1) towards (x2, y2), sparser at the far end."""
    pts = []
    for k in range(n):
        t = k / (n - 1)
        if fade and k % 2 and t < 0.5:
            continue
        pts.append((x1 + t * (x2 - x1), y1 + t * (y2 - y1)))
    dots(on, pts)


def speed_lines(on, cx, cy, dx, dy, spread=6, length=8, count=3):
    """Short dashes behind something moving in direction (dx, dy)."""
    n = np.hypot(dx, dy)
    ux, uy = dx / n, dy / n
    px, py = -uy, ux
    for k in range(count):
        off = (k - (count - 1) / 2) * spread / max(count - 1, 1) * 2
        sx, sy = cx - ux * 2 + px * off, cy - uy * 2 + py * off
        dots(on, [(sx - ux * t, sy - uy * t) for t in range(0, length, 2)])



# ------------------------------------------------------------ 12. a chain reaction
rng = np.random.default_rng(57)
rn = 4.3
on = np.zeros((H, W), bool)
discs = []


def nucleus(cx, cy, R, n, frac_p=0.39):
    return pack(rng, n, R, rn, center=(cx, cy), tries=40000, frac_p=frac_p)


def peanut(cx, cy, R, sep, n, frac_p=0.39, tilt=0.0):
    """A nucleus stretched into two lobes, as just before it splits."""
    pts = []
    ca, sa = np.cos(tilt), np.sin(tilt)
    for _ in range(60000):
        p = rng.uniform(-1, 1, 3) * np.array([R + sep, R, R])
        d1 = np.linalg.norm(p - [-sep, 0, 0])
        d2 = np.linalg.norm(p - [sep, 0, 0])
        if min(d1, d2) > R - rn * 0.5:
            continue
        if all(np.linalg.norm(p - q) > 2 * rn * 0.92 for q, _ in pts):
            pts.append((p, rng.random() < frac_p))
            if len(pts) >= n:
                break
    return [(cx + p[0] * ca - p[1] * sa, cy + p[0] * sa + p[1] * ca, p[2], rn, pr) for p, pr in pts]


# 1. a neutron arriving at an intact nucleus
n1x, n1y = 262, 38
discs += nucleus(n1x, n1y, 16, 40)
discs.append((n1x - 25, n1y + 6, 0, rn, False))                      # the incoming neutron
# 2. an excited nucleus, stretched and wobbling, shedding a gamma ray
n2x, n2y = 322, 30
discs += peanut(n2x, n2y, 11.5, 7.5, 40, tilt=0.35)
# 3. a nucleus splitting: two fragments flying apart, neutrons thrown out
f_ax, f_ay, f_bx, f_by = 376, 50, 412, 22
discs += nucleus(f_ax, f_ay, 11.5, 18, frac_p=0.40)
discs += nucleus(f_bx, f_by, 12.5, 22, frac_p=0.38)
fission_n = [(398, 44, 0, rn, False), (392, 27, 0, rn, False), (420, 53, 0, rn, False)]
discs += fission_n
# 4. the next nucleus, about to be hit
n4x, n4y = 455, 46
discs += nucleus(n4x, n4y, 15, 36)
# a fragment from an earlier split, flying away down and to the left
discs += nucleus(292, 55, 10, 12, frac_p=0.4)
# more neutrons loose in the scene, each with a trail (added below)
loose_n = [(352, 9, 0, rn, False), (440, 14, 0, rn, False), (236, 16, 0, rn, False), (320, 58, 0, rn, False),
           (470, 24, 0, rn, False), (344, 62, 0, rn, False)]
discs += loose_n
for px, py, pz, r, _ in discs:
    assert r <= px <= W - 1 - r and r <= py <= H - 1 - r, f"nucleon at ({px:.0f}, {py:.0f}) would be cut off by the edge"
on = disc_layer(discs, on)
covered = np.zeros((H, W), bool)
for px, py, pz, r, _ in discs:
    covered |= (x - px) ** 2 + (y - py) ** 2 < (r + 1.5) ** 2

# motion: trails behind the neutrons, speed lines behind the fragments, the gamma ray as a wave
trail(on, n1x - 25 - 6, n1y + 7.5, n1x - 25 - 17, n1y + 10, n=6)        # incoming neutron
trail(on, 398 - 6, 44 - 2.5, 398 - 20, 44 - 8, n=6)                     # fission neutrons, from the split point
trail(on, 392 - 5, 27 + 3, 392 - 15, 27 + 10, n=5)
trail(on, 420 - 6, 53 - 2.5, 420 - 20, 53 - 7, n=6)
speed_lines(on, f_ax - 9, f_ay + 6, 1.2, -0.5 * -1, spread=5, length=9)  # lower fragment moving down-left
speed_lines(on, f_ax - 11, f_ay + 3, -1, 0.45, spread=6, length=10)
speed_lines(on, f_bx + 9, f_by - 7, -1, 0.75, spread=6, length=10)       # upper fragment moving up-right
speed_lines(on, 292 + 7, 55 - 9, -0.6, 1, spread=5, length=8)            # old fragment heading down and left
# gamma ray from the excited nucleus: a short wavy line heading up and right
g0x, g0y = n2x + 15, n2y - 14
dots(on, [(g0x + t, g0y - t * 0.55 + 1.6 * np.sin(t * 1.1)) for t in np.arange(0, 22, 0.6)])
# a wobble around the excited nucleus: two short arcs
for a0 in (2.6, 5.8):
    dots(on, [(n2x + 21 * np.cos(a), n2y + 15 * np.sin(a)) for a in np.arange(a0, a0 + 0.7, 0.12)])
# trails for the loose neutrons: (neutron, where it came from)
for (px, py, _, _, _), (fx, fy) in zip(loose_n, [(376, 30), (412, 22), (262, 38), (322, 30), (455, 46), (376, 50)]):
    dx, dy = px - fx, py - fy
    d = np.hypot(dx, dy)
    trail(on, px - dx / d * 6, py - dy / d * 6, px - dx / d * 20, py - dy / d * 20, n=6)


def free(pts):
    """Only the dots that don't land on a nucleus."""
    return [(px, py) for px, py in pts if 0 <= int(round(px)) < W and 0 <= int(round(py)) < H
            and not covered[int(round(py)), int(round(px))]]


# beta decay of the neutron-rich fragments: electrons on curving paths, antineutrinos dead straight
emitters = [(376, 50), (412, 22), (292, 55), (455, 46), (322, 30)]
for k in range(9):
    ex, ey = emitters[k % len(emitters)]
    a0 = np.pi + rng.uniform(-0.55, 0.55)            # heading left, give or take
    curv = rng.choice([-1, 1]) * rng.uniform(0.006, 0.02)
    length = rng.uniform(70, 190)
    pts, px, py, a = [], ex, ey, a0
    for t in np.arange(0, length, 0.5):
        px += np.cos(a) * 0.5
        py += np.sin(a) * 0.5
        a += curv * 0.5
        if t > 12 and int(t * 2) % 5 == 0:
            pts.append((px, py))
    dots(on, free(pts))
    hx, hy = int(round(px)), int(round(py))      # the electron itself: a small solid dot at the head
    for dx in (0, 1):
        for dy in (0, 1):
            if 0 <= hx + dx < W and 0 <= hy + dy < H:
                on[hy + dy, hx + dx] = True
for k in range(6):
    ex, ey = emitters[(k * 2 + 1) % len(emitters)]
    a = np.pi + rng.uniform(-0.25, 0.25)
    length = rng.uniform(150, 300)
    pts = [(ex + np.cos(a) * t, ey + np.sin(a) * t) for t in np.arange(14, length, 4)]
    dots(on, free(pts))
    hx, hy = ex + np.cos(a) * length, ey + np.sin(a) * length   # a tiny hollow square marks the neutrino
    dots(on, [(hx + dx, hy + dy) for dx, dy in ((-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1))])
# a second gamma ray, from the lower fragment, heading down and left
g0x, g0y = 362, 58
dots(on, free([(g0x - t, g0y + t * 0.35 + 1.6 * np.sin(t * 1.1)) for t in np.arange(0, 26, 0.6)]))
save(to_image(on, 2), STATIC / "img" / "banner.png")


# ------------------------------------------------------------ the 88x31 button, the favicon and the link preview
nuc = on[n1y - 15:n1y + 16, n1x - 15:n1x + 13]            # the first nucleus, with its incoming neutron cut off
btn = Image.new("RGB", (88, 31), SKY)
btn.paste(to_image(nuc), (59, 0))
draw = ImageDraw.Draw(btn)
font = ImageFont.load_default_imagefont()               # the classic tiny bitmap font, no smoothing
for i, line in enumerate(BUTTON_TEXT[:2]):
    draw.text((4, 6 + 11 * i), line, font=font, fill=LIGHT)
draw.rectangle((0, 0, 87, 30), outline=LIGHT)
save(btn, STATIC / "img" / "button.png")

fav = to_image(on[n1y - 16:n1y + 16, n1x - 16:n1x + 16])
save(fav, STATIC / "favicon.png")
fav.save(STATIC / "favicon.ico", sizes=[(16, 16), (32, 32)])
print("wrote static/favicon.ico")

# link preview, 1200x630: the name in big pixel letters over the reaction, enlarged 4x
prev = Image.new("RGB", (1200, 630), SKY)
art = to_image(on[:, 205:480], 4)                       # 1100 x 280
prev.paste(art, ((1200 - art.width) // 2, 290))
name = Image.new("RGB", (240, 12), SKY)
ImageDraw.Draw(name).text((0, 0), " ".join(BUTTON_TEXT), font=font, fill=LIGHT)
bbox = name.getbbox() or (0, 0, 1, 1)
name = name.crop((0, 0, bbox[2], 12)).resize((bbox[2] * 6, 72), Image.NEAREST)
prev.paste(name, (60, 120))
save(prev, STATIC / "img" / "preview.png")
