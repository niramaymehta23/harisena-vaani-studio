"""Draws the studio's moving pictures (a diya's flame, a turning wheel) and writes each as a Lottie file.

    python3 studio/tools/motions.py          write remotion/src/motions/<name>.json
    python3 studio/tools/motions.py --check  say which files no longer match what this draws

Every drawing is a 256 by 256 square that loops without a jump, at 30 frames a second. Paint is named by role ("gold",
"line"), not by colour: remotion/src/motion.tsx gives each role the clip's own colours, so one file suits every look.
The files are ordinary Lottie, so they also open in Glaxnimate.
"""

import argparse
import json
import math
import re
import sys
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1] / "remotion" / "src" / "motions"
SIZE, FPS = 256, 30
LINE = 8  # how wide outlines are, in units of the square
# Stand-in colours for the roles, so a file looks right by itself (in Glaxnimate, say). The clip's look replaces them.
ROLES = {
    "line": "#2c2622",
    "dark": "#2c2622",
    "red": "#d0573a",
    "gold": "#e8b24a",
    "green": "#7ba577",
    "pink": "#e6a3ae",
    "brown": "#a9744a",
    "blue": "#86b3cf",
    "pale": "#fff8ec",
    "shade": "#2c2622",  # these three are see-through: the side away from the light,
    "light": "#ffffff",  # the side towards it,
    "glow": "#e8b24a",  # and the light around a flame
}
SEE_THROUGH = {"shade": 15, "light": 45, "glow": 22}  # percent

# ---- Lottie, from a few small pieces ---------------------------------------------------------------------------------
# A drawing is nested groups of shapes, written from back to front. A value that moves is given as keyframes,
# [(frame, value), ...], whose last value looks the same as the first, so the loop closes.

SMOOTH = ({"x": [0.37], "y": [0]}, {"x": [0.63], "y": [1]})
STEADY = ({"x": [0.333], "y": [0.333]}, {"x": [0.667], "y": [0.667]})


def _round(value):
    if isinstance(value, (list, tuple)):
        return [_round(v) for v in value]
    # twice, so the last bit of a sine, which differs from one machine to the next, never decides
    return round(round(value, 6), 2) if isinstance(value, float) else value


def _moves(value) -> bool:
    return isinstance(value, list) and bool(value) and isinstance(value[0], tuple)


def _key(value) -> list:
    return list(value) if isinstance(value, (list, tuple)) else [value]


def _value(value, ease=SMOOTH) -> dict:
    """A Lottie property: a number, a pair or a path, fixed or with keyframes."""
    if not _moves(value):
        return {"a": 0, "k": _round(value)}
    out, into = ease
    frames = [{"t": frame, "s": _round(_key(v)), "o": out, "i": into} for frame, v in value]
    frames[-1] = {key: frames[-1][key] for key in ("t", "s")}
    return {"a": 1, "k": frames}


def outline(d: str) -> dict:
    """A Lottie shape from an SVG path of absolute M, L, C, Q and Z commands (one line, open or closed)."""
    points, before, after, closed = [], [], [], False
    for letter, rest in re.findall(r"([MLCQZ])([^MLCQZ]*)", d):
        numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?(?:e-?\d+)?", rest)]
        closed = closed or letter == "Z"
        take = {"M": 2, "L": 2, "C": 6, "Q": 4, "Z": 1}[letter]
        for at in range(0, len(numbers), take):
            n = numbers[at : at + take]
            if letter in "ML":
                points.append(n), before.append(n), after.append(n)
                continue
            if letter == "Q":
                (x, y), (qx, qy, ex, ey) = points[-1], n
                n = [x + (qx - x) * 2 / 3, y + (qy - y) * 2 / 3, ex + (qx - ex) * 2 / 3, ey + (qy - ey) * 2 / 3, ex, ey]
            after[-1] = n[:2]
            points.append(n[4:]), before.append(n[2:4]), after.append(n[4:])
    if closed and math.dist(points[0], points[-1]) < 0.01:
        before[0] = before.pop()
        points.pop(), after.pop()

    def relative(handles):  # Lottie keeps handles relative to their point
        return _round([[p[0] - q[0], p[1] - q[1]] for p, q in zip(handles, points)])

    return {"c": closed, "v": _round(points), "i": relative(before), "o": relative(after)}


def paint(role: str, width: float | None = None, opacity: float | None = None, grow: int = 0) -> dict:
    """A fill, or a stroke `width` wide, in a role's colour. `grow` says how the width follows that of the outlines."""
    colour = [round(int(ROLES[role][n : n + 2], 16) / 255, 4) for n in (1, 3, 5)]
    item = {
        "ty": "fl" if width is None else "st",
        "nm": role,
        "c": {"a": 0, "k": [*colour, 1]},
        "o": {"a": 0, "k": opacity or SEE_THROUGH.get(role, 100)},
    }
    if width is None:
        return item | {"r": 2}
    return item | {"w": {"a": 0, "k": width}, "lc": 2, "lj": 2} | ({"grow": grow} if grow else {})


def group(*children, about=(0, 0), move=(0, 0), turn=0, scale=(100, 100), fade=100, ease=SMOOTH) -> dict:
    """Shapes that move together: turned and scaled about a point, then moved. Children are listed back to front."""
    ax, ay = about
    where = [(f, (ax + x, ay + y)) for f, (x, y) in move] if _moves(move) else (ax + move[0], ay + move[1])
    transform = {
        "ty": "tr",
        "a": _value(about),
        "p": _value(where, ease),
        "r": _value(turn, ease),
        "s": _value(scale, ease),
        "o": _value(fade, ease),
        "sk": {"a": 0, "k": 0},
        "sa": {"a": 0, "k": 0},
    }
    return {"ty": "gr", "it": [*reversed(children), transform]}  # Lottie lists the front first


def _drawn(shapes: list[dict], *paints) -> dict:
    return {"ty": "gr", "it": [*shapes, *paints, group()["it"][-1]]}


def _filled(shapes, fill, line, opacity) -> dict:
    outlined = line and fill not in SEE_THROUGH
    return _drawn(shapes, *([paint("line", LINE, grow=1)] if outlined else []), paint(fill, opacity=opacity))


def _stroked(shapes, role, width, line, opacity=None) -> dict:
    if not line:
        return _drawn(shapes, paint(role, width, opacity))
    inside, edge = paint(role, width - LINE, grow=-1), paint("line", width + LINE, grow=1)
    return _drawn(shapes, inside, edge, paint(role, width))


def _path(d, ease) -> list[dict]:
    if _moves(d):
        return [{"ty": "sh", "ks": _value([(frame, outline(p)) for frame, p in d], ease)}]
    return [{"ty": "sh", "ks": {"a": 0, "k": outline(d)}}]


def path(d, fill: str, line=True, opacity=None, ease=SMOOTH) -> dict:
    """A filled path, or keyframes of paths, with an outline (none for a see-through role)."""
    return _filled(_path(d, ease), fill, line, opacity)


def rod(d, role: str, width: float, line=False, opacity=None, ease=SMOOTH) -> dict:
    """A stroked path, perhaps with an outline on both sides."""
    return _stroked(_path(d, ease), role, width, line, opacity)


def _oval(x, y, rx, ry) -> list[dict]:
    centre, size = {"a": 0, "k": _round([x, y])}, {"a": 0, "k": _round([rx * 2, (ry or rx) * 2])}
    return [{"ty": "el", "p": centre, "s": size}]


def oval(x, y, rx, ry=None, fill="gold", line=True, opacity=None, hole=0) -> dict:
    """A filled oval, or a round one with a hole of that radius in it."""
    return _filled(_oval(x, y, rx, ry) + (_oval(x, y, hole, hole) if hole else []), fill, line, opacity)


def motion(name: str, frames: int, *children) -> dict:
    """A whole Lottie file. Its children are listed back to front."""
    still = {"a": 0, "k": 0}
    place = {"a": 0, "k": [0, 0, 0]}
    layer = {"ty": 4, "nm": name, "ind": 1, "ip": 0, "op": frames, "st": 0, "sr": 1, "ddd": 0, "bm": 0, "ao": 0}
    layer["ks"] = {"o": {"a": 0, "k": 100}, "r": still, "p": place, "a": place, "s": {"a": 0, "k": [100, 100, 100]}}
    layer["shapes"] = list(reversed(children))
    sizes = {"fr": FPS, "ip": 0, "op": frames, "w": SIZE, "h": SIZE}
    return {"v": "5.13.0", "nm": name, **sizes, "ddd": 0, "assets": [], "layers": [layer]}


def through(points: list[tuple[float, float]]) -> str:
    """The C commands of a smooth line through points, carrying on from the first."""
    out = []
    for n in range(len(points) - 1):
        (x0, y0), (x1, y1) = points[max(0, n - 1)], points[n]
        (x2, y2), (x3, y3) = points[n + 1], points[min(len(points) - 1, n + 2)]
        near, far = (x1 + (x2 - x0) / 6, y1 + (y2 - y0) / 6), (x2 - (x3 - x1) / 6, y2 - (y3 - y1) / 6)
        out.append("C " + " ".join(f"{v:.2f}" for v in (*near, *far, x2, y2)))
    return " ".join(out)


def crescent(x, y, r, depth, towards=45) -> str:
    """The shaded side of a circle: what's left when the same circle, moved `depth` towards the light, is cut out of it."""
    axis, half = math.radians(towards), depth / (2 * r)

    def arc(back: float, reach: float) -> list[tuple[float, float]]:
        cx, cy = x - back * math.cos(axis), y - back * math.sin(axis)
        turns = (axis + reach * (n / 6 - 1) for n in range(13))
        return [(cx + r * math.cos(a), cy + r * math.sin(a)) for a in turns]

    outer, inner = arc(0, math.acos(-half)), arc(depth, -math.acos(half))
    return f"M {outer[0][0]:.2f} {outer[0][1]:.2f} {through(outer)} {through(inner)} Z"


def around(shape: dict, times: int, about=(128, 128), start=0.0) -> list[dict]:
    """Copies of a shape, spread evenly round a point."""
    return [group(shape, about=about, turn=start + 360 * n / times) for n in range(times)]


# ---- The drawings ----------------------------------------------------------------------------------------------------


def bell() -> dict:
    body = "M 128 60 C 100 60 92 92 89 122 C 86 150 76 166 64 180 L 192 180 C 180 166 170 150 167 122 C 164 92 156 60 128 60 Z"
    lip = "M 60 180 L 196 180 C 205 180 207 188 205 194 C 203 200 199 202 193 202 L 63 202 C 57 202 53 200 51 194 C 49 188 51 180 60 180 Z"
    return motion(
        "bell",
        48,
        group(
            rod("M 128 18 L 128 46", "dark", 7),
            oval(128, 56, 17, fill="brown", hole=5),
            group(
                rod("M 128 170 L 128 208", "dark", 7),
                oval(128, 214, 16, fill="brown"),
                path(crescent(128, 214, 16, 9), "shade"),
                about=(128, 150),
                turn=[(0, 5), (4, 8), (28, -8), (48, 5)],
            ),
            path(body, "gold"),
            path("M 87 130 Q 128 146 169 130 L 172 146 Q 128 162 84 146 Z", "red", line=False),
            path(
                "M 192 180 C 180 166 170 150 167 122 C 164 92 156 60 128 60 C 142 66 147 96 149 124 C 151 152 158 168 168 180 Z",
                "shade",
            ),
            rod("M 106 92 C 103 102 102 110 101 118", "light", 8),
            path(lip, "gold"),
            path(
                "M 168 180 L 196 180 C 205 180 207 188 205 194 C 203 200 199 202 193 202 L 150 202 C 162 198 168 190 168 180 Z",
                "shade",
            ),
            about=(128, 18),
            turn=[(0, -9), (24, 9), (48, -9)],
        ),
        path("M 86 8 L 170 8 C 180 8 180 28 170 28 L 86 28 C 76 28 76 8 86 8 Z", "brown"),
        path("M 80 20 C 110 24 146 24 176 20 C 176 25 174 28 170 28 L 86 28 C 82 28 80 25 80 20 Z", "shade"),
    )


def boat() -> dict:
    steps, frames = 6, 72

    def sea(phase: float, y: float, height: float, reach: float, deep: float) -> str:
        top = []
        for n in range(17):
            share = n / 16
            swell = math.sin(math.pi * share) ** 0.6 * math.sin(2 * math.pi * (share * 3 - phase))
            top.append((128 + (share - 0.5) * 2 * reach, y + height * swell))
        (x, _y), ends = top[0], reach * 0.72
        return f"M {x} {y} {through(top)} C {128 + ends} {y + deep} {128 - ends} {y + deep} {x} {y} Z"

    def swell(y: float, height: float, reach: float, deep: float, ahead: float) -> list:
        return [(frames * n // steps, sea(n / steps + ahead, y, height, reach, deep)) for n in range(steps + 1)]

    slack = "M 138 46 C 170 62 196 100 204 144 C 182 139 160 139 138 144 Z"
    full = "M 138 46 C 180 62 208 100 207 141 C 184 136 160 137 138 144 Z"
    hull = "M 30 154 C 70 164 186 164 226 154 C 218 188 200 212 178 218 L 78 218 C 56 212 38 188 30 154 Z"
    return motion(
        "boat",
        frames,
        group(
            rod("M 130 36 L 130 160", "brown", 16, line=True),
            path("M 120 64 C 100 80 80 110 68 144 C 86 140 102 140 120 144 Z", "gold"),
            path([(0, slack), (36, full), (72, slack)], "pale"),
            path("M 190 143 C 184 104 168 72 150 54 C 180 66 202 100 204 142 Z", "shade"),
            path("M 138 24 C 152 18 162 28 178 22 C 172 30 170 34 176 40 C 160 44 150 36 138 40 Z", "red", line=False),
            path(hull, "brown"),
            path(
                "M 30 154 C 70 164 186 164 226 154 C 224 162 222 168 219 174 C 180 184 76 184 37 174 C 34 168 32 162 30 154 Z",
                "red",
                line=False,
            ),
            path(
                "M 226 154 C 218 188 200 212 178 218 L 120 218 C 166 212 190 190 200 159 C 210 158 218 156 226 154 Z",
                "shade",
            ),
            about=(128, 200),
            turn=[(0, -4), (36, 4), (72, -4)],
            move=[(0, (0, 2)), (18, (0, -3)), (36, (0, 2)), (54, (0, -3)), (72, (0, 2))],
        ),
        path(swell(200, 6, 120, 54, 0), "blue", ease=STEADY),
        path(swell(216, 4, 86, 28, 0.3), "light", ease=STEADY),
    )


def book() -> dict:
    def page(x: float, top: float, bow: float) -> tuple[str, list[str]]:
        """One page from the spine out to `x`, its outer top corner at `top`, bowed up by `bow`; and its lines of text."""
        dx, tall = x - 128, 116

        def along(share: float, down: float) -> tuple[float, float]:
            lift = bow * 4 * share * (1 - share)
            return 128 + dx * share, 92 + (top - 92) * share - lift + tall * down

        edge = [along(n / 6, 0) for n in range(7)]
        foot = [along(n / 6, 1) for n in range(6, -1, -1)]
        rows = []
        for n in range(4):
            row = [along(share, 0.2 + n * 0.19) for share in (0.18, 0.5, 0.84 if n < 3 else 0.6)]
            rows.append(f"M {row[0][0]:.2f} {row[0][1]:.2f} {through(row)}")
        fx, fy = foot[0]
        return f"M 128 92 {through(edge)} L {fx:.2f} {fy:.2f} {through(foot)} Z", rows

    lifted = [(14, 224, 84, 12), (25, 204, 44, 20), (36, 130, 22, 4), (47, 52, 44, 20), (58, 32, 84, 12)]
    turning = [(0, *lifted[0][1:]), *lifted, (90, *lifted[-1][1:])]
    pages = [(frame, *page(x, top, bow)) for frame, x, top, bow in turning]
    (left, left_text), (right, right_text) = page(32, 84, 12), page(224, 84, 12)
    covers = "M 128 100 C 96 78 58 76 18 86 L 18 214 C 60 206 100 212 128 228 C 156 212 196 206 238 214 L 238 86 C 198 76 160 78 128 100 Z"
    return motion(
        "book",
        90,
        path(covers, "red"),
        path(left, "pale"),
        path(right, "pale"),
        *[rod(row, "brown", 6, opacity=45) for row in (*left_text, *right_text)],
        path([(f, d) for f, d, _rows in pages], "pale"),
        *[rod([(f, rows[n]) for f, _d, rows in pages], "brown", 6, opacity=45) for n in range(4)],
        path(
            "M 128 92 C 124 90 120 88 116 87 L 116 203 C 120 204 124 206 128 208 C 130 207 132 206 134 205 L 134 89 C 132 90 130 91 128 92 Z",
            "shade",
        ),
    )


def clock() -> dict:
    frames = 2160  # the short hand goes round once
    hand = "M {0} 138 L {1} {2} C {1} {3} {4} {3} {4} {2} L {5} 138 C {5} 147 {0} 147 {0} 138 Z"
    return motion(
        "clock",
        frames,
        oval(128, 128, 108, fill="red"),
        path(crescent(128, 128, 108, 22), "shade"),
        rod("M 36 104 C 46 70 70 46 102 36", "light", 8),
        oval(128, 128, 82, fill="pale"),
        *around(rod("M 128 58 L 128 64", "dark", 6), 12),
        *around(rod("M 128 56 L 128 70", "dark", 10), 4),
        group(
            path(hand.format(120, 122, 92, 82, 134, 136), "dark", line=False),
            about=(128, 128),
            turn=[(0, 300), (frames, 660)],
            ease=STEADY,
        ),
        group(
            path(hand.format(122, 123.5, 72, 64, 132.5, 134), "dark", line=False),
            about=(128, 128),
            turn=[(0, 60), (frames, 60 + 360 * 12)],
            ease=STEADY,
        ),
        oval(128, 128, 11, fill="gold"),
    )


def diya() -> dict:
    def flame(tip: float, lean: float) -> str:
        return (
            f"M {128 + lean} {tip} C {140 + lean * 0.5} {tip + 34} 168 84 168 109 C 168 131 150 143 128 143 "
            f"C 106 143 88 131 88 109 C 88 84 {116 + lean * 0.5} {tip + 34} {128 + lean} {tip} Z"
        )

    def heart(tip: float, lean: float) -> str:
        return (
            f"M {128 + lean} {tip} C {134 + lean} {tip + 20} 149 98 149 114 C 149 129 140 137 128 137 "
            f"C 116 137 107 129 107 114 C 107 98 {122 + lean} {tip + 20} {128 + lean} {tip} Z"
        )

    beat = [(0, 28, 0), (10, 20, -7), (21, 34, 6), (33, 22, 8), (45, 32, -5), (60, 28, 0)]
    foot = "M 90 212 L 166 212 C 168 224 174 232 184 240 L 72 240 C 82 232 88 224 90 212 Z"
    bowl = "M 26 150 C 32 198 76 224 128 224 C 180 224 224 198 230 150 Z"
    return motion(
        "diya",
        60,
        group(
            oval(128, 104, 92, fill="glow"),
            about=(128, 104),
            scale=[(0, (100, 100)), (15, (94, 94)), (33, (106, 106)), (60, (100, 100))],
        ),
        path(foot, "red"),
        path(foot, "shade"),
        path(bowl, "red"),
        *[
            oval(x, y, 7, fill="gold", line=False)
            for x, y in ((57, 182), (90, 198), (128, 204), (166, 198), (199, 182))
        ],
        path("M 230 150 C 224 198 180 224 128 224 C 118 224 108 223 98 221 C 150 218 190 194 200 150 Z", "shade"),
        oval(128, 150, 102, 25, fill="brown"),
        oval(128, 154, 82, 16, fill="gold", line=False),
        rod("M 128 160 L 128 138", "pale", 13),
        path([(f, flame(tip, lean)) for f, tip, lean in beat], "gold"),
        path([(f, heart(tip + 50, lean * 0.5)) for f, tip, lean in beat], "pale", line=False),
    )


def flag() -> dict:
    steps, frames = 8, 64

    def cloth(phase: float, top: float, bottom: float, reach: float) -> str:
        """The pennant between two lines that leave the pole at `top` and `bottom` and meet at its tip."""

        def wave(share: float) -> float:
            return 15 * share**0.8 * math.sin(2 * math.pi * (share * 1.1 - phase))

        shares = [n / 6 for n in range(7)]
        upper = [(66 + reach * s, top + (94 - top) * s + wave(s)) for s in shares]
        lower = [(66 + reach * s, bottom + (94 - bottom) * s + wave(s)) for s in reversed(shares)]
        return f"M {upper[0][0]} {upper[0][1]} {through(upper)} {through(lower)} Z"

    def waving(top: float, bottom: float, reach: float) -> list:
        return [(frames * n // steps, cloth(n / steps, top, bottom, reach)) for n in range(steps + 1)]

    return motion(
        "flag",
        frames,
        path(waving(40, 152, 170), "red", ease=STEADY),
        path(waving(70, 122, 108), "gold", line=False, ease=STEADY),
        path(waving(112, 152, 170), "shade", ease=STEADY),
        rod("M 58 34 L 58 242", "brown", 16, line=True),
        rod("M 61 38 L 61 240", "shade", 5),
        oval(58, 24, 15, fill="gold"),
        path(crescent(58, 24, 15, 9), "shade"),
    )


def hourglass() -> dict:
    glass = (
        "M 84 44 L 172 44 C 172 96 138 106 135 128 C 138 150 172 160 172 212 L 84 212 C 84 160 118 150 121 128 "
        "C 118 106 84 96 84 44 Z"
    )
    # The sand above and below the neck, full and run out. The glass turned over with its sand run out is the glass at
    # the start, which closes the loop.
    heap = "M 94 210 C 94 186 108 170 122 167 C 126 166 130 166 134 167 C 148 170 162 186 162 210 Z"
    spot = "M 127.9 210 C 128 210 128 210 128 210 C 128 210 128 210 128 210 C 128 210 128 210 128.1 210 Z"
    over = "M 162 46 C 162 70 148 86 134 89 C 130 90 126 90 122 89 C 108 86 94 70 94 46 Z"
    sunk = "M 162 64 C 160 86 142 98 131 116 C 129 118 127 118 125 116 C 114 98 96 86 94 64 Z"
    last = "M 128.1 118 C 128 118 128 118 128 118 C 128 118 128 118 128 118 C 128 118 128 118 127.9 118 Z"
    return motion(
        "hourglass",
        126,
        group(
            rod("M 70 40 L 70 216", "brown", 16, line=True),
            rod("M 186 40 L 186 216", "brown", 16, line=True),
            path(glass, "blue", opacity=42),
            path([(0, over), (12, sunk), (90, last), (126, last)], "gold", line=False),
            path([(0, spot), (6, spot), (90, heap), (126, heap)], "gold", line=False),
            group(rod("M 128 116 L 128 204", "gold", 5), fade=[(0, 0), (6, 100), (86, 100), (90, 0), (126, 0)]),
            rod("M 100 62 C 102 80 110 90 118 100", "light", 8),
            rod("M 156 194 C 154 176 146 166 138 156", "light", 8),
            path("M 60 22 L 196 22 C 206 22 206 46 196 46 L 60 46 C 50 46 50 22 60 22 Z", "red"),
            path("M 60 210 L 196 210 C 206 210 206 234 196 234 L 60 234 C 50 234 50 210 60 210 Z", "red"),
            about=(128, 128),
            turn=[(0, 0), (94, 0), (122, 180), (126, 180)],
            scale=[(0, (100, 100)), (94, (100, 100)), (108, (86, 86)), (122, (100, 100)), (126, (100, 100))],
        ),
    )


def lotus() -> dict:
    def petal(w: float, h: float) -> str:
        return (
            f"M 128 190 C {128 - w} {190 - h * 0.28} {128 - w * 0.86} {190 - h * 0.8} 128 {190 - h} "
            f"C {128 + w * 0.86} {190 - h * 0.8} {128 + w} {190 - h * 0.28} 128 190 Z"
        )

    def tip(w: float, h: float) -> str:
        return (
            f"M 128 {190 - h * 0.96} C {128 - w * 0.52} {190 - h * 0.82} {128 - w * 0.5} {190 - h * 0.64} 128 {190 - h * 0.46} "
            f"C {128 + w * 0.5} {190 - h * 0.64} {128 + w * 0.52} {190 - h * 0.82} 128 {190 - h * 0.96} Z"
        )

    def leaf(angle: float, w: float, h: float, fill: str, wait: int = 0) -> dict:
        """One petal, opening and closing a little; the middle ones stretch instead."""
        if angle:
            moves = {"turn": [(0, angle * 0.93), (60 + wait, angle * 1.05), (120, angle * 0.93)]}
        else:
            moves = {"scale": [(0, (100, 98)), (60, (100, 103)), (120, (100, 98))]}
        return group(path(petal(w, h), fill), path(tip(w, h), "light"), about=(128, 190), **moves)

    def ripple(y: float, reach: float, start: int) -> dict:
        wider, narrower = (103 - start, 100), (88 + start, 100)
        return group(
            rod(f"M {128 - reach} {y} Q 128 {y + reach * 0.2} {128 + reach} {y}", "blue", 8),
            about=(128, y),
            scale=[(0, narrower), (60, wider), (120, narrower)],
        )

    return motion(
        "lotus",
        120,
        ripple(220, 104, 0),
        ripple(236, 62, 10),
        path("M 12 196 C 44 172 212 172 244 196 C 212 226 44 226 12 196 Z", "green"),
        path("M 244 196 C 212 226 44 226 12 196 C 60 214 196 214 244 196 Z", "shade"),
        leaf(-80, 36, 108, "red"),
        leaf(80, 36, 108, "red"),
        leaf(-27, 38, 152, "red", 6),
        leaf(27, 38, 152, "red", 6),
        leaf(-55, 38, 136, "pink", 4),
        leaf(55, 38, 136, "pink", 4),
        leaf(0, 42, 158, "pink"),
        leaf(-36, 36, 104, "pink", 8),
        leaf(36, 36, 104, "pink", 8),
        leaf(0, 40, 100, "red"),
    )


def mala() -> dict:
    beads, frames = 22, 40

    def spot(turn: float) -> tuple[float, float]:
        a = math.pi / 2 + turn * 2 * math.pi
        return 128 + 86 * math.cos(a), 100 + 80 * math.sin(a)

    def bead(n: int) -> dict:
        """A bead that moves on to where the next one was."""
        x, y = spot(n / beads)
        step = [(frames * part // 4, spot((n + part / 4) / beads)) for part in range(5)]
        return group(
            oval(x, y, 12, fill="brown"),
            path(crescent(x, y, 12, 7), "shade"),
            oval(x - 4, y - 4.4, 3.2, fill="light"),
            about=(x, y),
            move=[(frame, (px - x, py - y)) for frame, (px, py) in step],
            ease=STEADY,
        )

    tassel = "M 112 200 L 144 200 C 147 216 152 230 154 246 L 102 246 C 104 230 109 216 112 200 Z"
    return motion(
        "mala",
        frames,
        *[bead(n) for n in range(beads)],
        group(
            path(tassel, "red"),
            *[rod(f"M {128 + s} 208 Q {128 + s * 1.4} 224 {128 + s * 1.9} 240", "shade", 4) for s in (-10, 0, 10)],
            path("M 112 194 L 144 194 C 150 194 150 208 144 208 L 112 208 C 106 208 106 194 112 194 Z", "gold"),
            about=(128, 186),
            turn=[(0, -3), (20, 3), (40, -3)],
        ),
        oval(128, 182, 18, fill="gold"),
        path(crescent(128, 182, 18, 10), "shade"),
        oval(122, 176, 4.5, fill="light"),
    )


def sapling() -> dict:
    def stem(x: float) -> str:
        return f"M 128 200 C {128 - (x - 128) * 0.3:.2f} 170 {128 + (x - 128) * 0.5:.2f} 140 {x} 100"

    blade = "M 128 100 C 102 74 98 40 128 12 C 158 40 154 74 128 100 Z"

    def leaf(angle: float, size: float, sway: int) -> dict:
        return group(
            path(blade, "green"),
            path("M 128 100 C 130 70 130 42 128 12 C 158 40 154 74 128 100 Z", "shade"),
            rod("M 128 90 L 128 44", "light", 5),
            about=(128, 100),
            turn=[(0, angle - sway), (45 - sway, angle + sway), (90, angle - sway)],
            scale=(size, size),
        )

    return motion(
        "sapling",
        90,
        rod([(0, stem(121)), (45, stem(135)), (90, stem(121))], "green", 17, line=True),
        group(leaf(0, 62, 5), leaf(-60, 100, 3), leaf(60, 100, 4), move=[(0, (-7, 0)), (45, (7, 0)), (90, (-7, 0))]),
        path("M 36 240 C 42 208 86 194 128 194 C 170 194 214 208 220 240 Z", "brown"),
        path("M 220 240 C 214 208 170 194 128 194 C 168 204 188 222 188 240 Z", "shade"),
        *[oval(x, y, 6, 4.5, fill="shade") for x, y in ((84, 222), (122, 214), (148, 226))],
    )


def scales() -> dict:
    tilt = [(0, -7), (45, 7), (90, -7)]

    def pan(x: float) -> dict:
        bowl = f"M {x - 44} 152 L {x + 44} 152 C {x + 40} 178 {x + 20} 190 {x} 190 C {x - 20} 190 {x - 40} 178 {x - 44} 152 Z"
        side = f"M {x + 44} 152 C {x + 40} 178 {x + 20} 190 {x} 190 C {x - 6} 190 {x - 12} 189 {x - 18} 186 C {x + 4} 184 {x + 20} 170 {x + 24} 152 Z"
        return group(
            rod(f"M {x - 36} 152 L {x} 72 L {x + 36} 152", "dark", 5),
            path(bowl, "red"),
            path(side, "shade"),
            about=(x, 72),
            turn=[(frame, -angle) for frame, angle in tilt],  # a pan hangs straight down
        )

    foot = "M 84 216 C 84 206 92 204 100 204 L 156 204 C 164 204 172 206 172 216 L 182 238 L 74 238 Z"
    beam = "M 50 62 C 80 56 104 52 128 52 C 152 52 176 56 206 62 C 218 64 218 82 206 82 C 176 78 152 78 128 78 C 104 78 80 78 50 82 C 38 82 38 64 50 62 Z"
    return motion(
        "scales",
        90,
        rod("M 128 64 L 128 212", "brown", 22, line=True),
        rod("M 133 70 L 133 208", "shade", 9),
        path(foot, "brown"),
        path("M 120 204 L 156 204 C 164 204 172 206 172 216 L 182 238 L 112 238 C 138 230 140 212 120 204 Z", "shade"),
        group(
            path(beam, "gold"),
            pan(50),
            pan(206),
            about=(128, 66),
            turn=tilt,
        ),
        oval(128, 66, 18, fill="gold"),
        oval(128, 66, 7, fill="red", line=False),
        path("M 128 48 C 118 40 120 28 128 16 C 136 28 138 40 128 48 Z", "gold"),
    )


def wheel() -> dict:
    spoke = group(rod("M 128 100 L 128 44", "gold", 16, line=True), oval(128, 70, 11, fill="gold"))
    return motion(
        "wheel",
        45,
        group(
            oval(128, 128, 90, fill="pale", line=False),
            *around(spoke, 8),
            oval(128, 128, 110, fill="brown", hole=82),
            *around(rod("M 128 25 L 128 39", "shade", 5), 16, start=11.25),
            *around(oval(128, 32, 6, fill="gold", line=False), 8),
            about=(128, 128),
            turn=[(0, 0), (45, 45)],
            ease=STEADY,
        ),
        rod("M 34 150 C 26 112 42 66 84 44", "light", 7),
        oval(128, 128, 35, fill="red"),
        path(crescent(128, 128, 35, 13), "shade"),
        oval(128, 128, 18, fill="gold"),
        oval(128, 128, 6, fill="dark", line=False),
    )


DRAWINGS = (bell, boat, book, clock, diya, flag, hourglass, lotus, mala, sapling, scales, wheel)


def drawn_files() -> dict[Path, str]:
    """What each file of the library should hold."""
    lottie = {draw.__name__: draw() for draw in DRAWINGS}
    return {FOLDER / f"{name}.json": json.dumps(data, separators=(",", ":")) + "\n" for name, data in lottie.items()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="Only say which files differ from what this draws")
    args = parser.parse_args(argv)
    files = drawn_files()
    if args.check:
        wrong = [p for p, text in files.items() if not p.exists() or p.read_text(encoding="utf-8") != text]
        wrong += sorted(set(FOLDER.glob("*.json")) - set(files))
        for file in wrong:
            print(f"{file.name} doesn't match what motions.py draws. Run it to write the files again.")
        return 1 if wrong else 0
    FOLDER.mkdir(parents=True, exist_ok=True)
    for file, text in files.items():
        file.write_text(text, encoding="utf-8")
    print(f"{len(files)} moving pictures in {FOLDER}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
