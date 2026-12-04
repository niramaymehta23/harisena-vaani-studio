"""Rendering on Daytona: a failed start or a dropped download must not lose a sandbox or a render. No Daytona needed:
the CLI is played by a fake that answers the way the real one did when it failed (2 Dec 2026)."""

import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "studio" / "tools"))  # it imports studio.py from beside it
spec = importlib.util.spec_from_file_location("studio_daytona_render", ROOT / "studio" / "tools" / "daytona_render.py")
daytona = importlib.util.module_from_spec(spec)
spec.loader.exec_module(daytona)

NAMED = "sandbox sbx_Cfhz-us-east-ash-1 was created, but GET /sandboxes/sbx_Cfhz-us-east-ash-1: request timed out"
OTHERS = [  # the account's other sandboxes: never to be touched
    {"id": "sbx_r7riders-us-east-ash-1", "status": "started", "labels": {}},
    {"id": "sbx_Other-us-east-ash-1", "status": "pending", "labels": {"purpose": "harisena-render", "render": "else"}},
]


class FakeCli:
    """The Daytona CLI, as subprocess.run sees it."""

    def __init__(self, create_error="", create_out=None, ours=None, lists=(True, True), deletes=True):
        self.create_error, self.create_out, self.ours = create_error, create_out, ours
        self.lists, self.deletes = list(lists), deletes
        self.deleted, self.listed, self.tag = [], 0, None

    def __call__(self, args, **kwargs):
        def answer(code, out="", err=""):
            text = kwargs.get("text")
            return types.SimpleNamespace(
                returncode=code, stdout=out if text else out.encode(), stderr=err if text else err.encode()
            )

        command = args[1:3]
        if command == ["sandbox", "create"]:
            self.tag = next(a for a in args if a.startswith("render=")).split("=", 1)[1]
            if self.create_error:
                return answer(1, err=json.dumps({"error": {"message": self.create_error}}))
            return answer(0, self.create_out if self.create_out is not None else json.dumps({"id": "sbx_Good"}))
        if command == ["sandbox", "list"]:
            works = self.lists[self.listed] if self.listed < len(self.lists) else True
            self.listed += 1
            if not works:
                return answer(1, err='{"error":{"message":"401 unauthorized"}}')
            mine = {"id": self.ours, "status": "pending", "labels": {"purpose": "harisena-render", "render": self.tag}}
            return answer(0, json.dumps({"items": OTHERS + ([mine] if self.ours else [])}))
        if command == ["sandbox", "delete"]:
            self.deleted.append(args[3])
            return answer(0 if self.deletes else 1)
        raise AssertionError(f"unexpected command: {args}")


class CreateTest(unittest.TestCase):
    def create(self, cli: FakeCli) -> str:
        with (
            mock.patch.object(daytona.shutil, "which", return_value="/usr/local/bin/daytona"),  # the CLI may be absent
            mock.patch.object(daytona.subprocess, "run", cli),
            mock.patch.object(daytona.time, "sleep"),
        ):
            try:
                return daytona.create("image")
            except daytona.StudioError as error:
                return f"error: {error}"
            finally:
                self.assertFalse({o["id"] for o in OTHERS} & set(cli.deleted), "deleted someone else's sandbox")

    def test_a_sandbox_that_starts_is_returned_and_kept(self):
        cli = FakeCli()
        self.assertEqual(self.create(cli), "sbx_Good")
        self.assertEqual((cli.deleted, cli.listed), ([], 0))

    def test_it_deletes_the_sandbox_the_error_names(self):
        cli = FakeCli(create_error=NAMED)
        said = self.create(cli)
        self.assertEqual(cli.deleted, ["sbx_Cfhz-us-east-ash-1"])
        self.assertIn("request timed out", said)
        self.assertIn("Deleted the sandbox it made (sbx_Cfhz-us-east-ash-1)", said)

    def test_it_finds_its_sandbox_by_its_own_label(self):
        cli = FakeCli(create_error="401 unauthorized", ours="sbx_Ours")
        self.create(cli)
        self.assertEqual(cli.deleted, ["sbx_Ours"])

    def test_it_looks_again_when_the_list_fails_once(self):
        cli = FakeCli(create_error="request timed out", ours="sbx_Late", lists=(False, True))
        self.create(cli)
        self.assertEqual((cli.deleted, cli.listed), (["sbx_Late"], 2))

    def test_a_create_that_printed_no_id_still_cleans_up(self):
        cli = FakeCli(create_out="not json", ours="sbx_Junk")
        self.assertIn("gave no id", self.create(cli))
        self.assertEqual(cli.deleted, ["sbx_Junk"])

    def test_it_deletes_nothing_when_nothing_was_made(self):
        cli = FakeCli(create_error="quota exceeded")
        self.assertEqual(self.create(cli), "error: daytona sandbox create failed: quota exceeded")
        self.assertEqual(cli.deleted, [])

    def test_it_says_what_to_look_for_when_it_cannot_check(self):
        cli = FakeCli(create_error="401 unauthorized", lists=(False, False))
        said = self.create(cli)
        self.assertEqual(cli.deleted, [])
        self.assertIn(f"label render={cli.tag}", said)

    def test_it_says_how_to_delete_one_daytona_refused_to(self):
        cli = FakeCli(create_error=NAMED, deletes=False)
        self.assertIn("daytona sandbox delete sbx_Cfhz-us-east-ash-1", self.create(cli))


class FetchTest(unittest.TestCase):
    DATA = bytes(range(256)) * 4000

    def fetch(self, run) -> tuple[Path, str]:
        folder = Path(tempfile.mkdtemp())
        output = folder / "clip.mp4"
        with (
            mock.patch.object(daytona, "daytona", lambda args: str(len(self.DATA))),
            mock.patch.object(daytona.subprocess, "run", run),
            mock.patch.object(daytona.time, "sleep"),
        ):
            try:
                daytona.fetch("sbx", "/work/out.mp4", output)
                return output, ""
            except daytona.StudioError as error:
                return output, str(error)

    def test_a_dropped_connection_carries_on_from_the_last_byte(self):
        starts = []

        def run(args, stdout, stderr):
            start = int(args[-1].split("+")[1].split()[0]) - 1
            starts.append(start)
            dropped = len(starts) < 3
            stdout.write(self.DATA[start : start + 300_000] if dropped else self.DATA[start:])
            return types.SimpleNamespace(returncode=255 if dropped else 0, stderr=b"Connection reset by peer")

        output, said = self.fetch(run)
        self.assertEqual(said, "")
        self.assertEqual(starts, [0, 300_000, 600_000])
        self.assertEqual(output.read_bytes(), self.DATA)

    def test_it_gives_up_and_keeps_no_part_file(self):
        def run(args, stdout, stderr):
            return types.SimpleNamespace(returncode=255, stderr=b"Connection reset by peer")

        output, said = self.fetch(run)
        self.assertIn(f"after {daytona.FETCH_TRIES} tries", said)
        self.assertFalse(output.exists() or output.with_name("clip.mp4.part").exists())


if __name__ == "__main__":
    unittest.main()
