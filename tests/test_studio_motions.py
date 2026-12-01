"""The studio's moving pictures: the library's files, the looks' colours for them, and storyboards that name them. No node
needed."""

import contextlib
import importlib.util
import io
import json
import math
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "studio" / "remotion" / "src"


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"studio_tool_{name}", ROOT / "studio" / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


motions = load("motions")
studio = load("studio")
LIBRARY = {draw.__name__: draw() for draw in motions.DRAWINGS}
DIYA = LIBRARY["diya"]


def lamp(**change) -> dict:
    """The diya's file with its one layer changed."""
    return {**DIYA, "layers": [{**DIYA["layers"][0], **change}]}


def inside(value, found=None) -> list[dict]:
    """Every object in a Lottie file."""
    found = [] if found is None else found
    if isinstance(value, dict):
        found.append(value)
        value = list(value.values())
    for item in value if isinstance(value, list) else []:
        inside(item, found)
    return found


def between(a, b, share: float):
    if isinstance(a, dict):
        return {key: between(a[key], b[key], share) for key in a}
    if isinstance(a, list):
        return [between(x, y, share) for x, y in zip(a, b)]
    return a + (b - a) * share


def at(prop: dict, frame: float):
    """A property's value at a frame, going straight from each keyframe to the next."""
    if not prop["a"]:
        return prop["k"]
    keys = prop["k"]
    if frame >= keys[-1]["t"]:
        return keys[-1]["s"]
    after = next(i for i, key in enumerate(keys) if key["t"] > frame)
    a, b = keys[after - 1], keys[after]
    return between(a["s"], b["s"], 0 if a.get("h") else (frame - a["t"]) / (b["t"] - a["t"]))


def placed(point, transform: dict, frame: float):
    """Where a point of a group ends up at a frame."""
    (ax, ay), (px, py), (sx, sy), turn = (at(transform[key], frame) for key in "apsr")
    turn = math.radians(turn[0] if isinstance(turn, list) else turn)
    x, y = (point[0] - ax) * sx / 100, (point[1] - ay) * sy / 100
    return px + x * math.cos(turn) - y * math.sin(turn), py + x * math.sin(turn) + y * math.cos(turn)


def curve(path: dict) -> list:
    """Points along a path, four to a side."""
    corners, points = path["v"], []
    for a in range(len(corners) if path["c"] else len(corners) - 1):
        b = (a + 1) % len(corners)
        out, into = ([c + h for c, h in zip(corners[n], path[side][n])] for n, side in ((a, "o"), (b, "i")))
        for share in (0, 0.25, 0.5, 0.75):
            left = 1 - share
            parts = left**3, 3 * share * left**2, 3 * share**2 * left, share**3
            points.append([sum(p * n for p, n in zip(parts, side)) for side in zip(corners[a], out, into, corners[b])])
    return [*points, corners[-1]]


def shapes(items: list[dict], frame: float) -> list[tuple]:
    """What a group draws at a frame, as ((role, outline's width, circle's width), points), leaving out what can't be
    seen. A circle is its centre, since it looks the same however far it has turned."""
    transform = next((item for item in items if item["ty"] == "tr"), None)
    drawn, outlines = [], []
    for item in items:
        if item["ty"] == "gr":
            drawn += shapes(item["it"], frame)
        elif item["ty"] == "sh":
            path = at(item["ks"], frame)
            outlines.append((None, curve(path[0] if isinstance(path, list) else path)))
        elif item["ty"] == "el":
            (x, y), (w, h) = item["p"]["k"], item["s"]["k"]
            round_ = [[x, y]] if w == h else [[x - w / 2, y], [x + w / 2, y], [x, y - h / 2], [x, y + h / 2]]
            outlines.append((w, round_))
    for item in items:
        if item["ty"] in ("fl", "st"):
            drawn += [((item["nm"], item.get("w", {}).get("k"), wide), points) for wide, points in outlines]
    if transform is None:
        return drawn
    shown = at(transform["o"], frame)
    if not (shown[0] if isinstance(shown, list) else shown):
        return []
    grown = abs(at(transform["s"], frame)[0]) / 100
    return [
        (
            (name, *(width and round(width * grown, 3) for width in widths)),
            [placed(p, transform, frame) for p in points],
        )
        for (name, *widths), points in drawn
    ]


def same(a, b) -> bool:
    """Whether two drawn shapes are the same one, whichever point each starts from."""
    return a[0] == b[0] and all(min(math.dist(p, q) for q in b[1]) < 0.5 for p in a[1])


class TestLibrary(unittest.TestCase):
    def test_the_files_are_what_the_script_draws(self):
        self.assertEqual(motions.main(["--check"]), 0)
        self.assertEqual({p.stem for p in (SOURCE / "motions").glob("*.json")}, set(LIBRARY))

    def test_a_file_changed_or_added_by_hand_is_noticed(self):
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(motions, "FOLDER", Path(temp) / "motions"):
            with contextlib.redirect_stdout(io.StringIO()) as said:
                self.assertEqual(motions.main([]), 0)
                self.assertEqual(motions.main(["--check"]), 0)
                (motions.FOLDER / "diya.json").write_text("{}", encoding="utf-8")
                (motions.FOLDER / "extra.json").write_text("{}", encoding="utf-8")
                self.assertEqual(motions.main(["--check"]), 1)
            self.assertIn("diya.json", said.getvalue())
            self.assertIn("extra.json", said.getvalue())

    def test_every_file_loops_without_a_jump(self):
        for name, data in LIBRARY.items():
            with self.subTest(name):
                for prop in inside(data["layers"]):
                    if prop.get("a") != 1:
                        continue
                    frames = [key["t"] for key in prop["k"]]
                    self.assertEqual(frames, sorted(set(frames)))
                    self.assertEqual((frames[0], frames[-1]), (0, data["op"]))
                    if isinstance(prop["k"][0]["s"][0], dict):  # a path that changes shape keeps its points
                        self.assertEqual(len({len(key["s"][0]["v"]) for key in prop["k"]}), 1)
                (layer,) = data["layers"]
                first, last = (shapes(layer["shapes"], frame) for frame in (0, data["op"]))
                for a, b in ((first, last), (last, first)):
                    for shape in a:
                        spread = max(math.dist(shape[1][0], p) for p in shape[1])
                        if len(shape[1]) == 1 or spread > 1:
                            self.assertTrue(any(same(shape, other) for other in b), shape)

    def test_every_file_stays_inside_its_square(self):
        # beyond it, the player cuts a drawing off
        for name, data in LIBRARY.items():
            (layer,) = data["layers"]
            for frame in range(data["op"] + 1):
                for (_role, line, wide), points in shapes(layer["shapes"], frame):
                    reach = (line or 0) / 2 + (wide / 2 if len(points) == 1 else 0)
                    for point in points:
                        self.assertTrue(all(reach <= n <= 256 - reach for n in point), (name, frame, point, reach))

    def test_the_paint_is_named_by_roles_the_clips_know(self):
        text = (SOURCE / "motion.tsx").read_text(encoding="utf-8")
        roles = set(re.findall(r'"(\w+)"', re.search(r"const ROLES = \[(.*?)\] as const", text, re.S)[1]))
        self.assertEqual(roles, set(motions.ROLES))
        self.assertEqual(re.search(r"const BASE = (\d+);", text)[1], str(motions.LINE))
        for name, data in LIBRARY.items():
            used = {item["nm"] for item in inside(data["layers"]) if item.get("ty") in ("fl", "st")}
            self.assertLessEqual(used, roles, name)

    def test_every_look_has_colours_for_the_roles(self):
        text = (SOURCE / "looks.ts").read_text(encoding="utf-8")
        blocks = re.findall(r'^    name: "(\w+)".*?^    motion: \{\n(.*?)^    \},', text, re.S | re.M)
        self.assertEqual([name for name, _ in blocks], list(studio.STYLES))
        see_through = {"shade", "light", "glow"}
        for name, block in blocks:
            colours = dict(re.findall(r'(\w+): "(#[0-9a-f]{6}|)"', block))
            self.assertEqual(set(colours) - see_through, set(motions.ROLES) - see_through - {"line"}, name)
            for role, colour in colours.items():
                self.assertTrue(colour or role in see_through | {"dark"}, f"{name} has no {role}")


class TestStoryboards(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.talk = Path(temp.name)
        icons = mock.patch.object(studio, "icon_names", return_value={"bell", "clock", "coins"})
        icons.start()
        self.addCleanup(icons.stop)

    def board(self, **extra) -> dict:
        rows = [{"left": "Lamp", "right": "Light", "left_icon": "diya", "icon": "wheel"}] * 3
        return {
            "style": "folk",
            "motions": ["diya", "wheel", "bell", "boat"],
            "scenes": [
                {"type": "hook", "from": 0, "to": 4, "headline": "Why?", "art": ["diya", "clock"]},
                {"type": "compare", "from": 4, "to": 11, "title": "What it gives", "rows": rows},
                {
                    "type": "list",
                    "from": 11,
                    "to": 18,
                    "title": "Do",
                    "items": [{"text": "Ring it", "icon": "bell"}] * 2,
                },
                {"type": "picture", "from": 18, "to": 24, "setting": "water", "hero": "boat"},
            ],
            **extra,
        }

    def check(self, board: dict) -> tuple[list[str], list[str]]:
        clip = {"format": "short", "duration": 24, "has_video": False}
        with mock.patch.object(studio, "_check_post", return_value=[]):
            return studio.check_storyboard(board, clip, studio.motion_files(self.talk))

    def own(self, name: str, data: object) -> Path:
        folder = self.talk / "motions"
        folder.mkdir(exist_ok=True)
        path = folder / f"{name}.json"
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return path

    def test_a_library_motion_is_art_a_row_icon_a_list_icon_and_a_hero(self):
        self.assertEqual(self.check(self.board()), ([], []))

    def test_a_name_is_a_motion_only_when_the_storyboard_lists_it(self):
        errors, _ = self.check(self.board(motions=["diya", "wheel", "boat"]))
        self.assertEqual(errors, [])  # bell is then the icon of that name
        errors, _ = self.check(self.board(motions=["bell", "wheel", "boat"]))
        self.assertTrue(any("no icon called 'diya'" in e for e in errors))

    def test_an_unknown_name_is_refused(self):
        board = self.board(motions=["diya", "wheel", "bell", "boat", "dragon"])
        board["scenes"][0]["art"] = ["dragon"]
        (error,), _ = self.check(board)  # and isn't then looked for among the icons
        self.assertIn("no motion called 'dragon'", error)
        self.assertIn("diya", error)

    def test_a_list_of_names_is_needed(self):
        for wrong in ("diya", {"diya": "a lamp"}, [1]):
            errors, _ = self.check(self.board(motions=wrong))
            self.assertIn("motions must be a list of names.", errors)

    def test_a_name_cannot_be_a_picture_too(self):
        errors, _ = self.check(self.board(pictures={"diya": "a small clay lamp with one flame"}))
        self.assertTrue(any("a picture and a motion" in e for e in errors))

    def test_an_unused_motion_is_flagged(self):
        _, warnings = self.check(self.board(motions=["diya", "wheel", "bell", "boat", "lotus"]))
        self.assertEqual(warnings, ["The motion 'lotus' isn't used by any scene."])

    def test_a_table_of_two_kinds_is_flagged(self):
        board = self.board()
        board["scenes"][1]["rows"] = [{"left": "Lamp", "right": "Light", "left_icon": "diya", "icon": "coins"}] * 3
        _, warnings = self.check(board)
        self.assertTrue(any("mixes motions and icons" in w for w in warnings))

    def test_a_picture_in_a_list_counts_as_used(self):
        board = self.board(pictures={"purse": "an open leather purse of gold coins"})
        board["scenes"][2]["items"] = [{"text": "Give", "icon": "purse"}, {"text": "Ring it", "icon": "bell"}]
        self.assertEqual(self.check(board), ([], []))

    def test_a_talk_s_own_lottie_file_plays_beside_the_library(self):
        self.own("oil-lamp", LIBRARY["diya"])
        board = self.board(motions=["diya", "wheel", "bell", "oil-lamp"])
        board["scenes"][3]["hero"] = "oil-lamp"
        self.assertEqual(self.check(board), ([], []))

    def test_a_talk_s_own_file_cannot_take_a_studio_name(self):
        self.own("diya", LIBRARY["wheel"])
        errors, _ = self.check(self.board())
        self.assertTrue(any("name of one of the studio's" in e for e in errors))

    def test_files_a_clip_cannot_play_are_refused(self):
        damaged, drawn = "isn't a Lottie JSON file, or it is damaged", "drawn shapes only"
        wrong = [
            (damaged, "not json"),
            (damaged, {"layers": []}),
            (damaged, {**DIYA, "layers": 5}),
            (damaged, {**DIYA, "assets": {"length": 1}}),
            (damaged, {**DIYA, "v": 5}),
            (damaged, {**DIYA, "op": math.inf}),
            (damaged, lamp(ks=None)),
            (damaged, lamp(shapes={})),
            (damaged, lamp(ty=0, refId="missing")),
            ("too old", {**DIYA, "v": "4.1.8"}),
            ("nothing to play", {**DIYA, "layers": []}),
            ("nothing to play", {**DIYA, "op": 0.5}),
            ("several files", {**DIYA, "segments": [{"time": 1}]}),
            ("expressions", lamp(ks={"o": {"a": 0, "k": 100, "x": "time * 90"}})),
            ("expressions", lamp(ks={"o": {"a": 0, "k": 100, "x": ["time * 90"]}})),
            ("expressions", lamp(ks={"o": {"a": 0, "k": 100, "x": [["time * 90"]]}})),
            ("expressions", {**DIYA, "slots": {"fade": {"p": {"a": 0, "k": 100, "x": "time * 90"}}}}),
            (drawn, lamp(ty=5)),
            (drawn, lamp(ty=[])),
            (drawn, {**DIYA, "assets": [{"id": "a", "layers": [{"ty": 2, "refId": "photo", "ks": {}}]}]}),
            ("over 1 MB", {**DIYA, "nm": "x" * studio.MOTION_BYTES}),
        ]
        for number, (why, data) in enumerate(wrong):
            with self.subTest(why, number=number):
                self.own("oil-lamp", data)
                errors, _ = self.check(self.board(motions=["diya", "wheel", "bell", "boat", "oil-lamp"]))
                self.assertTrue(any(why in e and "oil-lamp.json" in e for e in errors), errors)

    def test_what_a_file_names_but_never_draws_is_left_out(self):
        # the player would fetch it, from wherever it is
        away = "http://example.invalid/"
        font = {"fName": "a", "fFamily": "a", "fStyle": "", "origin": 1, "fPath": f"{away}a.css"}
        photo = {"id": "photo", "w": 1, "h": 1, "u": away, "p": "a.png"}
        table = {"id": "table", "t": 3, "u": away, "p": "a.json"}
        nested = {"id": "nested", "layers": DIYA["layers"]}
        extra = {"fonts": {"list": [font]}, "chars": [{"ch": "a"}], "assets": [photo, nested, table]}
        path = self.own("oil-lamp", {**lamp(ty=0, refId="nested"), **extra})
        self.assertEqual(studio.read_motion(path), {**lamp(ty=0, refId="nested"), "assets": [nested]})

    def test_a_position_in_two_parts_is_not_taken_for_an_expression(self):
        split = {"s": True, "x": {"a": 0, "k": 1}, "y": {"a": 0, "k": 2}}
        mask = {"mode": "a", "x": {"a": 0, "k": 0}}
        data = lamp(ks={"p": split}, masksProperties=[mask])
        self.assertEqual(studio.read_motion(self.own("oil-lamp", data)), data)

    def test_a_clip_carries_the_motions_it_lists_and_no_others(self):
        self.own("oil-lamp", LIBRARY["diya"])
        target = self.talk / "clips" / "01-why"
        target.mkdir(parents=True)
        (target / "captions.json").write_text("[]", encoding="utf-8")
        clip = {"format": "short", "duration": 24, "has_video": False}
        for listed in (["wheel", "oil-lamp"], [], None):
            board = self.board(motions=listed)
            props = json.loads(studio.write_props(self.talk, target, clip, board).read_text(encoding="utf-8"))
            self.assertEqual(set(props["motions"]), set(listed or []))
        board = self.board(motions=["wheel", "oil-lamp"])
        props = json.loads(studio.write_props(self.talk, target, clip, board).read_text(encoding="utf-8"))
        self.assertEqual(props["motions"], {"oil-lamp": LIBRARY["diya"], "wheel": LIBRARY["wheel"]})


if __name__ == "__main__":
    unittest.main()
