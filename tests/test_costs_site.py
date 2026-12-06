"""On Cloud Run, the website records how long it worked on each stage of a talk; anywhere else it records nothing."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import transcriber.files.storage as storage
from tests.helpers import DeferredExecutor, stop_search_at_end
from web.server import create_app
from web.settings import Settings


class TestStageTime(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.run_dir = self.root / "transcripts" / "talk" / "flex-mixed" / "20261014-120000-000001"
        self.run_dir.mkdir(parents=True)
        (self.run_dir / "talk.flex.txt").write_text("આજે વાત", encoding="utf-8")
        transcript = {"source": "talk.wav", "model": "flex", "mode": "mixed", "duration": 5.0,
                      "segments": [{"start": 0, "end": 5, "text": "આજે વાત"}]}  # fmt: skip
        (self.run_dir / "talk.flex.json").write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")
        for name, value in (("DATA", self.root), ("TRANSCRIPTS", self.root / "transcripts")):
            patcher = patch.object(storage, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        environment = patch.dict("os.environ", {"GEMINI_API_KEY": "example-key"})
        environment.start()
        self.addCleanup(environment.stop)

    def translate(self, settings: Settings, code: int = 0) -> str:
        executor = DeferredExecutor()
        app = create_app(executor=executor, settings=settings)
        stop_search_at_end(self, app)
        client = app.test_client()
        job_id = client.get("/api/history").json[0]["id"]
        self.assertEqual(client.post(f"/api/jobs/{job_id}/translate", json={}).status_code, 202)
        function, args = executor.tasks.pop(0)

        def worker(command, on_event, on_start=None):
            if not code:
                (self.run_dir / "talk.flex.en.txt").write_text("Today's talk", encoding="utf-8")
                (self.run_dir / "talk.flex.en.json").write_text('{"kind": "translation", "segments": []}')
            return code, ["Done:" if not code else "Error: it failed"]

        with patch("web.server.run_worker", side_effect=worker), patch("builtins.print"):
            function(*args)
        return client.get(f"/api/jobs/{job_id}").json["translation"]["status"]

    def records(self) -> list[dict]:
        folder = self.root / "usage" / "costs"
        return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.rglob("*.json"))]

    def test_each_stage_is_timed_on_cloud_run(self):
        self.assertEqual(self.translate(Settings(cloud_run=True)), "complete")
        self.assertEqual(self.translate(Settings(cloud_run=True), code=1), "error")  # a failed stage ran too
        records = self.records()
        # The site re-times the captions as a stage of its own after a translation that finished.
        self.assertEqual(sorted(record["stage"] for record in records), ["captions", "translation", "translation"])
        for record in records:
            self.assertEqual(
                {key: record[key] for key in ("service", "run", "recording")},
                {"service": "website", "run": "talk/flex-mixed/20261014-120000-000001", "recording": "talk.wav"},
            )
            self.assertIsInstance(record["seconds"], (int, float))

    def test_nothing_is_recorded_off_the_cloud(self):
        self.assertEqual(self.translate(Settings()), "complete")
        self.assertEqual(self.records(), [])

    def test_the_setting_follows_cloud_run(self):
        with patch.dict("os.environ", {"K_SERVICE": "site"}):
            self.assertTrue(Settings.from_env().cloud_run)
        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(Settings.from_env().cloud_run)


if __name__ == "__main__":
    unittest.main()
