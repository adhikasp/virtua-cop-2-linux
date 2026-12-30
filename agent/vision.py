"""Screen -> facts, with plain pixel maths and no model.

Virtua Cop 2 draws a lock-on ring round every enemy that can shoot. It closes
in blue, turns green, and moves through yellow to red as the enemy gets ready to fire. That ring
gives a target's position and its urgency, so nothing has to guess coordinates.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import ndimage

MAX_R = 260            # a gunman right in front of us gets a ring wider than half the screen
MIN_R = 17             # smaller circles are car lights, sparks and tick marks
ROUNDS = ((39, 300), (54, 309), (53, 325), (39, 334), (25, 325), (25, 309))
HEARTS = (84, 108, 132, 156)
HUB = (np.s_[312:323], np.s_[34:45])          # middle of the drum: always the same pixels
HUB_REF = np.load(Path(__file__).with_name("hub.npy")).astype(np.int16)
HUD_TOP = 318          # below this line sit the drum, the hearts and INSERT COIN(S)
CONTINUE = (np.s_[162:188], np.s_[154:307])   # the gold word "CONTINUE?" after the last life
CONTINUE_REF = np.load(Path(__file__).with_name("continue.npy"))
FLAT = 0.75            # share of a ring's pixels in one colour: rings are flat (0.83+), explosions are not (about 0.5)
_rng = np.random.default_rng(0)


@dataclass
class Ring:
    x: float
    y: float
    r: float
    colour: str        # blue | green | yellow | orange | red
    coverage: float


@dataclass
class Scene:
    rings: list[Ring]
    ammo: int          # rounds in the drum, 0-6 (reads 0 for one frame while the drum turns)
    lives: int         # 0-4
    drum: bool         # the drum is on screen, so the player has control
    flash: bool        # whole screen white (our shot) or red (we were hit): nothing to read


_ANG = (np.arange(24) + 0.5) / 24 * 2 * np.pi - np.pi


def _circles(pts: np.ndarray, col: np.ndarray, limit: int = 3) -> list[Ring]:
    """RANSAC circle fits. A ring must be drawn along nearly all of its on-screen arc."""
    found: list[Ring] = []
    for _ in range(limit):
        if len(pts) < 60:
            break
        tri = pts[_rng.integers(0, len(pts), (400, 3))]
        a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
        d = 2 * (a[:, 0] * (b[:, 1] - c[:, 1]) + b[:, 0] * (c[:, 1] - a[:, 1]) + c[:, 0] * (a[:, 1] - b[:, 1]))
        ok = np.abs(d) > 1
        a, b, c, d = a[ok], b[ok], c[ok], d[ok]
        sa, sb, sc = (a**2).sum(1), (b**2).sum(1), (c**2).sum(1)
        ux = (sa * (b[:, 1] - c[:, 1]) + sb * (c[:, 1] - a[:, 1]) + sc * (a[:, 1] - b[:, 1])) / d
        uy = (sa * (c[:, 0] - b[:, 0]) + sb * (a[:, 0] - c[:, 0]) + sc * (b[:, 0] - a[:, 0])) / d
        r = np.hypot(a[:, 0] - ux, a[:, 1] - uy)
        ok = (r > MIN_R) & (r < MAX_R) & (ux > 0) & (ux < 496) & (uy > -10) & (uy < 360)
        ux, uy, r = ux[ok], uy[ok], r[ok]
        if not len(r):
            break
        # Which twelfths-of-a-half of each circle could be seen at all?
        ex, ey = ux[:, None] + r[:, None] * np.cos(_ANG), uy[:, None] + r[:, None] * np.sin(_ANG)
        vis = (ex > 1) & (ex < 495) & (ey > 1) & (ey < HUD_TOP - 1)
        sub = pts if len(pts) <= 500 else pts[_rng.choice(len(pts), 500, replace=False)]
        dx, dy = sub[:, 0] - ux[:, None], sub[:, 1] - uy[:, None]
        near = np.abs(np.hypot(dx, dy) - r[:, None]) < 1.6
        bins = ((np.arctan2(dy, dx) + np.pi) / (2 * np.pi) * 24).astype(int) % 24
        hit = np.zeros((len(r), 24), bool)
        rows = np.broadcast_to(np.arange(len(r))[:, None], bins.shape)
        hit[rows[near], bins[near]] = True
        cover = (hit & vis).sum(1) / np.maximum(vis.sum(1), 1)
        cover[vis.sum(1) < 8] = 0
        share = near.mean(1)
        i = int(np.argmax(np.where(cover >= 0.8, share, 0)))
        if cover[i] < 0.8:
            break
        x, y, rad = float(ux[i]), float(uy[i]), float(r[i])
        dist = np.hypot(pts[:, 0] - x, pts[:, 1] - y)
        drawn = col[np.abs(dist - rad) < 3]
        middle = np.median(drawn, axis=0)
        flat = (np.abs(drawn - middle).max(axis=1) < 30).mean()
        red, green, blue = middle
        name = ("blue" if blue > 200 else "green" if red < 150 else "yellow" if green > 200
                else "orange" if green > 70 else "red")
        if flat >= FLAT:
            found.append(Ring(x, y, rad, name, float(cover[i])))
        keep = dist > max(rad * 1.45, rad + 14)   # drop its twin ring and its tick marks too
        pts, col = pts[keep], col[keep]
    return found


class Grenades:
    """A thrown grenade gets no ring. It is a brown blob with a pale lever that grows while the camera stands still."""

    def __init__(self):
        self.before, self.still, self.paths = None, 0, []

    def update(self, rgb: np.ndarray, frame: int) -> list[tuple[float, float, float, str]]:
        """-> (x, y, radius, "grenade") for every grenade in the air."""
        im = rgb.astype(np.int16)
        coarse = im[4:310:6, 4:492:6].sum(2)
        moving = self.before is None or (np.abs(coarse - self.before) > 45).mean() >= 0.12
        self.before, self.still = coarse, 0 if moving else self.still + 1
        if self.still < 3:
            self.paths = []
            return []
        # The raw picture is grainy, which breaks a small blob up. Average each pixel with its neighbours first.
        im[:-1, :-1] = (im[:-1, :-1] + im[1:, :-1] + im[:-1, 1:] + im[1:, 1:]) >> 2
        for x, y, size, area in self._blobs(im):
            near = min((p for p in self.paths if p[-1][0] != frame), key=lambda p: np.hypot(p[-1][1] - x, p[-1][2] - y), default=None)
            if near and np.hypot(near[-1][1] - x, near[-1][2] - y) < 22 and 0.6 < size / near[-1][3] < 1.8:
                near.append((frame, x, y, size, area))
            else:
                self.paths.append([(frame, x, y, size, area)])
        self.paths = [p for p in self.paths if frame - p[-1][0] <= 8]
        return [(p[-1][1], p[-1][2], p[-1][3] / 2, "grenade") for p in self.paths
                if p[-1][0] == frame and len(p) >= 6 and p[-1][4] > 1.3 * p[0][4]
                and np.hypot(p[-1][1] - p[0][1], p[-1][2] - p[0][2]) > 18
                and np.hypot(p[-1][1] - p[-6][1], p[-1][2] - p[-6][2]) > 3]      # still moving: not a girder

    @staticmethod
    def _blobs(im):
        r, g, b = im[..., 0], im[..., 1], im[..., 2]
        m = (r > 60) & (r < 165) & (r - g > 18) & (r - g < 62) & (g - b > 8) & (g - b < 45)
        m[HUD_TOP:] = False
        m = ndimage.binary_closing(ndimage.binary_opening(m, np.ones((3, 3))), iterations=2)
        lab, _ = ndimage.label(m)
        for i, (sy, sx) in enumerate(ndimage.find_objects(lab), 1):
            h, w = sy.stop - sy.start, sx.stop - sx.start
            if not (8 <= max(h, w) <= 130 and min(h, w) >= 6 and max(h, w) / min(h, w) < 2.6):
                continue
            area = int((lab[sy, sx] == i).sum())
            if area < 45 or area < 0.5 * h * w:
                continue
            c = im[max(sy.start - 6, 0):sy.stop + 6, max(sx.start - 6, 0):sx.stop + 6]
            pale = ((c.min(2) > 125) & (c.max(2) - c.min(2) < 30)).sum()
            if pale >= 0.04 * area:
                yield sx.start + w / 2, sy.start + h / 2, max(h, w), area


class Close:
    """A man who jumps up right in front of the camera with an axe or a knife. He never gets a ring and strikes
    after about 0.9 s. In File 1 these men wear plain dark blue or purple, and so do only gunmen, never civilians."""

    MIN_AREA = 700         # in half-size pixels: only men who stand close

    def __init__(self):
        self.seen, self.ringed = [], []

    def update(self, rgb: np.ndarray, frame: int, rings: list[Ring]) -> list[tuple[float, float, float, str]]:
        """-> (x, y, radius, "close") for every big blue or purple man without a ring."""
        im = rgb[:HUD_TOP:2, ::2].astype(np.int16)
        r, g, b = im[..., 0], im[..., 1], im[..., 2]
        purple = (r > 25) & (b - g > 25) & (r - g > 18) & (g > 0.2 * b) & (g < 0.38 * b) & (b >= r) & (b - r < 40) & (b < 130)
        navy = (r < 30) & (b > 50) & (b < 150) & (g > 25) & (b - g > 25) & (b - g < 75) & (g - r > 12)
        now = []
        for m in (purple, navy):
            if m.sum() < self.MIN_AREA:
                continue
            lab, n = ndimage.label(ndimage.binary_opening(m, np.ones((3, 3))))
            area = np.bincount(lab.ravel())[1:]
            for i in np.nonzero(area >= self.MIN_AREA)[0]:
                ys, xs = np.nonzero(lab == i + 1)
                if 2 * ys.mean() < 180:      # high up, so not a man right in front of us
                    continue
                now.append((2 * xs.mean(), 2 * ys.mean(), float(max(np.ptp(xs), np.ptp(ys)))))
        # A man with a ring is somebody else's job, and so is his body while it falls.
        self.ringed = [p for p in self.ringed if frame - p[0] < 90]
        self.ringed += [(frame, x, y) for x, y, _ in now if any(np.hypot(o.x - x, o.y - y) < o.r for o in rings)]
        self.seen = [p for p in self.seen if frame - p[0] <= 12] + [(frame, x, y) for x, y, _ in now]
        return [(x, y, r, "close") for x, y, r in now
                if len({f for f, u, v in self.seen if np.hypot(u - x, v - y) < 70}) >= 3
                and all(np.hypot(u - x, v - y) > 110 for _, u, v in self.ringed)]


class Boss:
    """The end boss gets no ring, and neither do the things he throws. The camera stands still, so whatever
    differs from the usual picture is either him or something flying at us."""

    NAME = np.s_[48:62, 76:118]               # the gold word "BOSS"
    NAME_REF = np.load(Path(__file__).with_name("boss.npy"))
    BAR = np.s_[50:59, 120:376]

    def __init__(self):
        self.shots, self.usual, self.last, self.strange = [], None, -999, 0

    def health(self, rgb: np.ndarray) -> float | None:
        """Share of the green BOSS bar that is left (0 = beaten), or None when there is no bar."""
        r, g, b = (rgb[self.NAME][..., i].astype(np.int16) for i in range(3))
        gold = (r > 180) & (g > 110) & (b < 130)
        if gold[self.NAME_REF].mean() < 0.8 or gold[~self.NAME_REF].mean() > 0.4:
            return None
        r, g, b = (rgb[self.BAR][..., i].astype(np.int16) for i in range(3))
        full = ((g > 180) & (r < 90) & (b < 90)).mean(0) > 0.7
        return float(full.mean())

    def update(self, rgb: np.ndarray, frame: int) -> list[tuple[float, float, float, str]]:
        """-> (x, y, radius, "boss" or "thrown") for everything in front of the usual picture."""
        small = rgb[::2, ::2]
        if frame - self.last >= 16:
            if self.usual is not None and (np.abs(small.astype(np.int16) - self.usual).sum(2) > 90).mean() > 0.6:
                self.strange += 1
                if self.strange > 6:          # a new camera position: start again
                    self.shots, self.usual, self.strange = [], None, 0
            else:
                self.strange = 0
                self.shots = (self.shots + [small.copy()])[-21:]
                if len(self.shots) >= 3:
                    mid = len(self.shots) // 2
                    self.usual = np.partition(np.stack(self.shots), mid, axis=0)[mid].astype(np.int16)
            self.last = frame
        if self.usual is None:
            return []
        m = np.abs(small.astype(np.int16) - self.usual).sum(2) > 90
        m[HUD_TOP // 2:] = False
        m[22:32, 38:190] = False              # the bar itself
        m[146:, :36] = False                  # the drum
        if m.mean() > 0.6:
            return []
        m = ndimage.binary_closing(m, iterations=3)
        m = ndimage.binary_opening(m, iterations=2)
        lab, _ = ndimage.label(m)
        out = []
        for i, (sy, sx) in enumerate(ndimage.find_objects(lab), 1):
            if (lab[sy, sx] == i).sum() >= 30:
                x, y, r = sx.start + sx.stop, sy.start + sy.stop, max(sx.stop - sx.start, sy.stop - sy.start)
                out.append((x, y, r, "boss" if r <= 25 and 125 < y < 190 else "thrown"))
        return out


def asks_continue(rgb: np.ndarray) -> bool:
    box = rgb[CONTINUE].astype(np.int16)
    gold = (box[..., 0] > 200) & (box[..., 1] > 110) & (box[..., 2] < 110)
    return bool(gold[CONTINUE_REF].mean() > 0.8 and gold[~CONTINUE_REF].mean() < 0.4)


def read(rgb: np.ndarray) -> Scene:
    """rgb: 384x496x3 uint8."""
    r, g, b = (rgb[..., i].astype(np.int16) for i in range(3))
    flash = bool(((r > 120) & (r > 2 * g) & (r > 2 * b)).mean() > 0.45 or (rgb[::16, ::16] > 240).mean() > 0.95)
    drum = not flash and bool(np.abs(rgb[HUB].astype(np.int16) - HUB_REF).mean() < 18)
    ammo = lives = 0
    if drum:
        for x, y in ROUNDS:
            p = rgb[y - 3:y + 4, x - 3:x + 4]
            ammo += bool(p[..., :2].mean() > 170 and p.min(axis=2).mean() > 90)
        for x in HEARTS:       # they pulse between bright and dark red
            hr, hg, hb = rgb[349:356, x - 3:x + 4].reshape(-1, 3).mean(0)
            lives += bool(hr > 55 and hr > 2.2 * hg and hr > 2.2 * hb)
    vivid = (np.maximum(r, g) > 215) & (b < 50)
    vivid[HUD_TOP:] = False
    lock = (np.abs(r - 50) < 16) & (np.abs(g - 190) < 22) & (b > 240)
    lock[HUD_TOP:] = False
    rings: list[Ring] = []
    for mask in () if flash else (vivid, lock):
        ys, xs = np.nonzero(mask)
        for ring in _circles(np.c_[xs, ys].astype(float), rgb[ys, xs].astype(float)):
            if all(np.hypot(ring.x - o.x, ring.y - o.y) > 40 for o in rings):
                rings.append(ring)
    return Scene(rings, ammo, lives, drum, flash)
