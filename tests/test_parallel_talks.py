"""Several talks transcribed at once on the hosted site: three on the GPU, the rest waiting their turn; the month's GPU
limit counting what is under way; a restart carrying on where the last one left off; and the wake-up that lets all of
this go on with every page closed. The GPU and Cloud Tasks are stand-ins: no test reaches Google."""

import http.client
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from tests.helpers import DeferredExecutor, stop_search_at_end, wait_for_background_check
from transcriber.files.storage import RUN_FILE
from web import usage
from web.catalogue import write_json
from web.cloudjobs import CloudRunJobs, events_file, start_when_allowed
from web.recordings import fingerprint
from web.runfiles import run_id
from web.server import create_app
from web.settings import Settings
from web.wakeups import CloudTasks

SECRET = "x" * 40
PASSWORD = "jai"
QUEUE = "projects/p/locations/r/queues/wake"


def until(condition, seconds=10):
    """Wait for `condition` to hold; whether it did."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


class FakeGpu:
    """Stands in for CloudRunJobs. Each execution runs until the test ends it."""

    clock = time

    def __init__(self):
        self.lock = threading.Lock()
        self.started: list[dict] = []
        self.running: set[str] = set()
        self.cancelled: list[str] = []
        self.ends_when_cancelled = True
        self.most_at_once = 0
        self.closed = False  # the test is over: whatever still starts ends at once

    def start(self, env, timeout_seconds):
        with self.lock:
            name = f"projects/p/locations/r/jobs/gpu/executions/gpu-{len(self.started) + 1}"
            command = json.loads(env["VAANI_JOB_COMMAND"])
            run_dir = Path(command[command.index("--output-dir") + 1])
            self.started.append({"name": name, "env": env, "timeout": timeout_seconds, "run_dir": run_dir})
            if not self.closed:
                self.running.add(name)
            self.most_at_once = max(self.most_at_once, len(self.running))
        return name

    def status(self, execution):
        done = execution not in self.running
        return {"done": done, "ok": done, "started": time.time() - 60, "ended": time.time() if done else None,
                "reason": ""}  # fmt: skip

    def cancel(self, execution):
        self.cancelled.append(execution)
        if self.ends_when_cancelled:
            self.running.discard(execution)

    def runs(self) -> list[str]:
        """The run folders started, in order."""
        return [started["run_dir"].name for started in self.started]

    def finish(self, index: int, code: int = 0, logs=("Done:",)):
        """End the execution started as number `index`: its transcript (when it went well) and its result are saved."""
        started = self.started[index]
        if not code:
            write_transcript(started["run_dir"])
        result(started["run_dir"], started["name"], code, logs)
        self.running.discard(started["name"])


def write_transcript(run_dir: Path):
    source = json.loads((run_dir / RUN_FILE).read_text(encoding="utf-8"))["source"]
    stem = run_dir / f"{Path(source).stem}.flex"
    data = {"source": source, "model": "flex", "mode": "mixed", "duration": 12.0,
            "segments": [{"start": 0, "end": 5, "text": "આજે વાત"}]}  # fmt: skip
    Path(f"{stem}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    Path(f"{stem}.txt").write_text("આજે વાત\n", encoding="utf-8")


def result(run_dir: Path, execution: str, code: int, logs):
    """The progress file run_job.py leaves when it ends."""
    stem = next((path.with_suffix("") for path in run_dir.glob("*.flex.json")), None)
    events = [] if code or not stem else [{"stage": "complete", "txt": f"{stem}.txt", "json": f"{stem}.json"}]
    state = {"count": len(events), "events": events, "logs": list(logs), "done": True, "code": code,
             "execution": execution.rsplit("/", 1)[-1]}  # fmt: skip
    events_file(run_dir, "transcribe").write_text(json.dumps(state), encoding="utf-8")


class FakeTasks:
    """Stands in for CloudTasks."""

    def __init__(self, fails=False):
        self.booked: list[dict] = []
        self.fails = fails

    def book(self, url, headers, at):
        if self.fails:
            raise urllib.error.HTTPError(url, 503, "Cloud Tasks is down", {}, None)
        self.booked.append({"url": url, "headers": headers, "at": at})
        return f"{QUEUE}/tasks/{len(self.booked)}"


class ParallelBase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        folders = {"DATA": "", "RECORDINGS": "recordings", "TRANSCRIPTS": "transcripts"}
        patches = [patch(f"transcriber.files.storage.{name}", self.root / folder) for name, folder in folders.items()]
        patches += [
            patch("tempfile.gettempdir", return_value=str(self.root / "tmp")),
            patch("web.cloudjobs.READ_EVERY_SECONDS", 0.01),
            patch("web.cloudjobs.STATUS_EVERY_SECONDS", 0.02),
            patch("web.cloudjobs.FINISH_GRACE_SECONDS", 0.05),
            patch("web.cloudjobs.STOP_CHECK_SECONDS", 0.02),
            patch("web.wakeups.CHECK_SECONDS", 0.01),
            patch("web.wakeups.SETTLE_SECONDS", 0.5),
            patch("web.wakeups.HOLD_SECONDS", 5),
            patch("web.steps.run_worker", side_effect=self.write_gujlish),
            patch("builtins.print"),
        ]
        for change in patches:
            change.start()
            self.addCleanup(change.stop)
        (self.root / "recordings").mkdir()
        self.gpu, self.tasks = FakeGpu(), FakeTasks()
        self.addCleanup(self.let_go)

    def let_go(self):
        """End every execution, so no queue thread outlives the test's storage."""
        with self.gpu.lock:
            self.gpu.ends_when_cancelled = self.gpu.closed = True
            self.gpu.running.clear()
        for app in getattr(self, "apps", []):
            site = app.extensions["asr_site"]
            site.transcriptions.gpu.shutdown(wait=True, cancel_futures=True)
            site.steps.text.shutdown(wait=True, cancel_futures=True)

    def write_gujlish(self, command, on_event, on_start=None):
        transcript = Path(command[2])
        transcript.with_name(f"{transcript.stem}.gujlish.json").write_text('{"segments": []}', encoding="utf-8")
        return 0, ["Done:"]

    def app(self, executor=None, **overrides):
        options = {"hosted": True, "secret_key": SECRET, "max_minutes": 90, "allow_gemini": False, "gpus": 3,
                   "site_url": "https://site.example", **overrides}  # fmt: skip
        app = create_app(executor=executor, settings=Settings(**options), gpu_jobs=self.gpu, wake_tasks=self.tasks)
        app.config["SESSION_COOKIE_SECURE"] = False
        wait_for_background_check(self, app)
        stop_search_at_end(self, app)
        if executor is None:
            self.apps = [*getattr(self, "apps", []), app]
        return app

    def recording(self, name="talk.wav") -> Path:
        path = self.root / "recordings" / name
        if not path.exists():
            command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=12", "-ar", "16000"]
            subprocess.run([*command, str(path)], check=True)
        return path

    def add(self, client, count=1) -> list:
        """Add `count` talks, all of one stored recording: nothing is sent."""
        form = {"fingerprint": fingerprint(self.recording()), "name": "talk.wav", "model": "flex"}
        return [client.post("/api/jobs", data=form) for _ in range(count)]

    def unfinished(self, number: int, name="talk", **meta) -> Path:
        """A run folder as a stopped site left it."""
        self.recording()
        run_dir = self.root / "transcripts" / name / "flex-mixed" / f"20261210-12000{number}-000000"
        run_dir.mkdir(parents=True)
        state = {"source": "talk.wav", "model": "flex", "mode": "mixed", "duration": 12.0, "size": 4, **meta}
        (run_dir / RUN_FILE).write_text(json.dumps(state), encoding="utf-8")
        return run_dir

    def meta(self, run_dir) -> dict:
        return json.loads((Path(run_dir) / RUN_FILE).read_text(encoding="utf-8"))

    def statuses(self, client) -> list[str]:
        """Every talk's status, the first added first."""
        return [run["status"] for run in reversed(client.get("/api/history").json)]


class TestThreeAtOnce(ParallelBase):
    def test_three_talks_transcribe_and_the_others_wait_their_turn(self):
        client = self.app().test_client()
        answers = self.add(client, 5)
        self.assertEqual([answer.status_code for answer in answers], [202] * 5)
        self.assertTrue(until(lambda: len(self.gpu.started) == 3))
        time.sleep(0.1)
        self.assertEqual(len(self.gpu.started), 3)
        self.assertEqual(self.statuses(client)[3:], ["queued", "queued"])
        self.gpu.finish(1)
        self.assertTrue(until(lambda: len(self.gpu.started) == 4))  # its place goes to the first one waiting
        self.gpu.finish(0)
        self.assertTrue(until(lambda: len(self.gpu.started) == 5))
        for index in (2, 3, 4):
            self.gpu.finish(index)
        self.assertTrue(until(lambda: self.statuses(client) == ["complete"] * 5))
        self.assertEqual(self.gpu.runs()[3:], sorted(self.gpu.runs())[3:])
        self.assertEqual(self.gpu.most_at_once, 3)

    def test_a_stopping_talk_keeps_its_place_until_its_gpu_job_has_ended(self):
        self.gpu.ends_when_cancelled = False
        client = self.app().test_client()
        ids = [answer.json["id"] for answer in self.add(client, 4)]
        self.assertTrue(until(lambda: len(self.gpu.started) == 3))
        self.assertEqual(client.post(f"/api/jobs/{ids[0]}/pause").status_code, 200)
        self.assertTrue(until(lambda: self.gpu.cancelled))
        time.sleep(0.1)
        self.assertEqual(len(self.gpu.started), 3)  # the GPU job is still ending
        self.gpu.running.discard(self.gpu.started[0]["name"])
        self.assertTrue(until(lambda: len(self.gpu.started) == 4))
        self.assertEqual(self.gpu.most_at_once, 3)
        self.assertEqual(self.statuses(client)[0], "paused")

    def test_a_site_without_a_gpu_job_transcribes_one_at_a_time(self):
        app = create_app(settings=Settings(gpus=3))
        stop_search_at_end(self, app)
        self.assertEqual(app.extensions["asr_site"].transcriptions.gpu._max_workers, 1)

    def test_a_start_cloud_run_refuses_is_tried_again_and_any_other_failure_is_not(self):
        waits, answers = [], []

        def opener(request, timeout=None):
            if "metadata" in request.full_url:
                return io.BytesIO(b'{"access_token": "t", "expires_in": 3600}')
            answer = answers.pop(0)
            if isinstance(answer, int):
                raise urllib.error.HTTPError(request.full_url, answer, "no", {}, None)
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(json.dumps({"metadata": {"name": answer}}).encode())

        jobs = CloudRunJobs("p", "r", "gpu", opener=opener)
        answers[:] = [429, 429, "gpu-1"]
        self.assertEqual(start_when_allowed(jobs, {}, 900, sleep=waits.append), "gpu-1")
        self.assertEqual(len(waits), 2)
        for failure in (503, TimeoutError("no answer: it may have started")):
            answers[:] = [failure, "gpu-2"]
            with self.assertRaises(OSError):
                start_when_allowed(jobs, {}, 900, sleep=waits.append)
            self.assertEqual(answers, ["gpu-2"])  # not asked a second time

    def test_two_resumes_at_once_start_one_gpu_job(self):
        app = self.app()
        client = app.test_client()
        job_id = self.add(client)[0].json["id"]
        self.assertTrue(until(lambda: self.gpu.started))
        self.gpu.finish(0, code=1, logs=("Error: no sound",))
        self.assertTrue(until(lambda: self.statuses(client) == ["error"]))
        catalogue, both = app.extensions["asr_site"].catalogue, threading.Barrier(2)
        drop = catalogue.drop_meta

        def slow(*args):  # both requests get this far together, unless one waits for the other
            try:
                both.wait(timeout=0.3)
            except threading.BrokenBarrierError:
                pass
            drop(*args)

        answers = []
        with patch.object(catalogue, "drop_meta", slow):
            clicks = [
                threading.Thread(
                    target=lambda: answers.append(app.test_client().post(f"/api/jobs/{job_id}/resume").status_code)
                )
                for _ in range(2)
            ]
            for click in clicks:
                click.start()
            for click in clicks:
                click.join()
        self.assertEqual(sorted(answers), [202, 409])
        self.assertTrue(until(lambda: len(self.gpu.started) == 2))
        time.sleep(0.1)
        self.assertEqual(len(self.gpu.started), 2)

    def test_a_talk_paused_while_cloud_run_is_busy_is_not_started(self):
        busy = urllib.error.HTTPError("https://run", 429, "busy", {}, None)
        client = self.app().test_client()
        with patch.object(self.gpu, "start", side_effect=busy) as start, patch("web.cloudjobs.START_WAITS", (0.3, 0.3)):
            job_id = self.add(client)[0].json["id"]
            self.assertTrue(until(lambda: start.called))
            self.assertEqual(client.post(f"/api/jobs/{job_id}/pause").status_code, 200)
            self.assertTrue(until(lambda: self.statuses(client) == ["paused"]))
            self.assertEqual(start.call_count, 1)


class TestFaultsHere(ParallelBase):
    """Faults on this site, not in a recording: a paid GPU job is still followed, and no talk stays "Transcribing"."""

    def test_a_job_is_followed_when_its_name_could_not_be_saved(self):
        app = self.app()
        catalogue = app.extensions["asr_site"].catalogue
        save = catalogue.update_meta

        def failing(run_dir, change):
            if not self.gpu.started:
                return save(run_dir, change)
            raise OSError("the bucket did not answer")

        client = app.test_client()
        with patch.object(catalogue, "update_meta", side_effect=failing):
            self.add(client)
            self.assertTrue(until(lambda: self.gpu.started))
            time.sleep(0.1)
            self.assertIn(self.statuses(client)[0], {"loading", "transcribing"})
        self.gpu.finish(0)
        self.assertTrue(until(lambda: self.statuses(client) == ["complete"]))
        self.assertEqual(len(self.gpu.started), 1)

    def test_progress_that_makes_no_sense_is_passed_over(self):
        client = self.app().test_client()
        self.add(client)
        self.assertTrue(until(lambda: self.gpu.started))
        started = self.gpu.started[0]
        events = [{"stage": "transcribing"}, {"stage": "transcribing", "processed": "x", "chunks": 1}, {}, "text"]
        state = {"count": len(events), "events": events, "execution": started["name"].rsplit("/", 1)[-1]}
        events_file(started["run_dir"], "transcribe").write_text(json.dumps(state), encoding="utf-8")
        time.sleep(0.1)
        self.assertIn(self.statuses(client)[0], {"loading", "transcribing"})
        # The rest of the events, as the job goes on to its end.
        write_transcript(started["run_dir"])
        stem = next(started["run_dir"].glob("*.flex.json")).with_suffix("")
        events.append({"stage": "complete", "txt": f"{stem}.txt", "json": f"{stem}.json"})
        state.update(count=len(events), done=True, code=0, logs=["Done:"])
        events_file(started["run_dir"], "transcribe").write_text(json.dumps(state), encoding="utf-8")
        self.gpu.running.clear()
        self.assertTrue(until(lambda: self.statuses(client) == ["complete"]))

    def test_the_name_of_a_gpu_job_is_written_again_until_the_storage_takes_it(self):
        failures = [OSError("the bucket did not answer")] * 2

        def failing(path, value):
            if path.name == RUN_FILE and value.get("execution") and failures:
                raise failures.pop()
            write_json(path, value)

        with patch("web.catalogue.WRITE_WAITS", (0, 0)), patch("web.catalogue.write_json", side_effect=failing):
            self.add(self.app().test_client())
            self.assertTrue(until(lambda: self.gpu.started))
            self.assertTrue(until(lambda: "execution" in self.meta(self.gpu.started[0]["run_dir"])))
        self.assertEqual(failures, [])

    def test_a_transcript_that_is_in_is_never_paid_for_again_whatever_fails_after(self):
        for fault in (OSError("the bucket did not answer"), RuntimeError("a fault")):
            app = self.app()
            client, site, before = app.test_client(), app.extensions["asr_site"], len(self.gpu.started)
            job_id = self.add(client)[0].json["id"]
            self.assertTrue(until(lambda: len(self.gpu.started) == before + 1))
            with patch.object(site.steps, "queue_stages", side_effect=fault), patch("traceback.print_exc"):
                self.gpu.finish(before)
                self.assertTrue(until(lambda: self.statuses(client)[-1] == "complete"))
            self.assertTrue(client.get(f"/api/jobs/{job_id}").json["segments"])

    def test_a_fault_here_says_so_and_keeps_the_place_of_the_job_that_still_runs(self):
        app = self.app()
        client, site = app.test_client(), app.extensions["asr_site"]
        self.add(client, 4)
        self.assertTrue(until(lambda: len(self.gpu.started) == 3))
        status, faults = self.gpu.status, [RuntimeError("a fault")]

        def faulty(execution):
            if execution.endswith("gpu-1") and faults:
                raise faults.pop()
            return status(execution)

        with patch.object(self.gpu, "status", faulty), patch("traceback.print_exc"):
            self.assertTrue(until(lambda: "error" in self.statuses(client)))
        failed = next(run for run in client.get("/api/history").json if run["status"] == "error")
        self.assertIn("Resume", failed["message"])
        time.sleep(0.1)
        self.assertEqual(len(self.gpu.started), 3)
        self.gpu.finish(0)
        self.assertTrue(until(lambda: len(self.gpu.started) == 4))
        self.assertEqual(self.gpu.most_at_once, 3)
        # Its own job left the transcript, so a resume takes that in and starts no other.
        self.assertEqual(client.post(f"/api/jobs/{failed['id']}/resume").status_code, 202)
        self.gpu.finish(1)
        self.assertTrue(until(lambda: client.get(f"/api/jobs/{failed['id']}").json["status"] == "complete"))
        self.assertEqual(len(self.gpu.started), 4)
        self.assertFalse(site.steps.stopping)

    def test_an_answer_cut_off_is_a_lost_connection_like_any_other(self):
        class Cut(io.BytesIO):
            def read(self, *_):
                raise http.client.IncompleteRead(b"{")

        def opener(request, timeout=None):
            if "metadata" in request.full_url:
                return io.BytesIO(b'{"access_token": "t", "expires_in": 3600}')
            if "garbled" in request.full_url:
                raise http.client.BadStatusLine("?")
            return Cut()

        jobs = CloudRunJobs("p", "r", "gpu", opener=opener)
        for execution in ("gpu-1", "garbled"):
            with self.assertRaises(OSError):
                jobs.status(execution)

    def test_a_pause_a_fault_cut_short_is_not_left_for_the_resume(self):
        app = self.app()
        client, site = app.test_client(), app.extensions["asr_site"]
        job_id = self.add(client)[0].json["id"]
        self.assertTrue(until(lambda: self.statuses(client) == ["loading"] and site.steps.workers))
        status = self.gpu.status

        def faulty(execution):
            if site.steps.stopping and threading.current_thread().name.startswith("asr-gpu"):
                raise RuntimeError("a fault")
            return status(execution)

        with patch.object(self.gpu, "status", faulty), patch("traceback.print_exc"):
            self.assertEqual(client.post(f"/api/jobs/{job_id}/pause").status_code, 200)
            self.assertTrue(until(lambda: self.statuses(client) == ["error"]))
        self.assertEqual((site.steps.stopping, site.steps.workers), ({}, {}))
        self.assertEqual(client.post(f"/api/jobs/{job_id}/resume").status_code, 202)
        self.assertTrue(until(lambda: len(self.gpu.started) == 2))

    def test_a_pause_pressed_as_a_failure_is_saved_is_not_left_for_the_resume(self):
        app = self.app()
        client, catalogue = app.test_client(), app.extensions["asr_site"].catalogue
        job_id = self.add(client)[0].json["id"]
        self.assertTrue(until(lambda: self.gpu.started and self.statuses(client) == ["loading"]))
        save, paused = catalogue.update_meta, []

        def slow(run_dir, change):
            if not paused and threading.current_thread().name.startswith("asr-gpu"):
                state = {}
                change(state)
                if "failed" in state:
                    paused.append(client.post(f"/api/jobs/{job_id}/pause").status_code)
            return save(run_dir, change)

        with patch.object(catalogue, "update_meta", slow):
            self.gpu.finish(0, code=1, logs=("Error: no sound",))
            self.assertTrue(until(lambda: self.statuses(client) == ["error"]))
        self.assertEqual(paused, [200])
        self.assertEqual(client.post(f"/api/jobs/{job_id}/resume").status_code, 202)
        self.assertTrue(until(lambda: len(self.gpu.started) == 2))

    def test_a_resume_is_not_undone_by_the_turn_it_follows(self):
        app = self.app(gpus=1)
        client, site = app.test_client(), app.extensions["asr_site"]
        save, seen, hold = site.catalogue.update_meta, [], threading.Event()
        save_catalogue = site.catalogue.save_catalogue

        def watched(run_dir, change):
            answer = save(run_dir, change)
            if self.meta(run_dir).get("paused") or self.meta(run_dir).get("failed"):
                seen.append(self.statuses(client)[0])
            return answer

        def held():  # the turn before is still saving as the talk is resumed
            save_catalogue()
            if threading.current_thread().name.startswith("asr-gpu") and self.statuses(client) == ["error"]:
                hold.wait(10)

        job_id = self.add(client)[0].json["id"]
        self.assertTrue(until(lambda: site.steps.workers))
        with patch.object(site.catalogue, "update_meta", side_effect=watched):
            with patch.object(site.catalogue, "save_catalogue", side_effect=held):
                self.gpu.finish(0, code=1, logs=["Error: no sound"])
                self.assertTrue(until(lambda: self.statuses(client) == ["error"]))
                self.assertEqual(client.post(f"/api/jobs/{job_id}/resume").status_code, 202)
                self.assertTrue(site.transcriptions.start_due())  # one that waits for a place, not one that has it
                hold.set()
                self.assertTrue(until(lambda: len(self.gpu.started) == 2))
        self.assertTrue(seen)
        self.assertNotIn("error", seen)  # shown only once it is written down, so a resume comes after it
        self.assertNotIn("failed", self.meta(self.gpu.started[0]["run_dir"]))

    def test_a_step_that_cannot_be_queued_or_breaks_is_marked_failed_and_holds_nothing(self):
        app = self.app()
        client, site = app.test_client(), app.extensions["asr_site"]
        job_id = self.add(client)[0].json["id"]
        self.assertTrue(until(lambda: self.gpu.started))
        self.gpu.finish(0)
        self.assertTrue(until(lambda: self.statuses(client) == ["complete"] and not site.steps.under_way()))
        with patch.object(site.catalogue, "update_meta", side_effect=OSError("the bucket did not answer")):
            with self.assertRaises(OSError):
                site.steps.queue_stages(job_id, ("gujlish",))
        self.assertFalse(site.steps.under_way())  # or every wake-up would hold the site awake for it
        self.assertEqual(client.get(f"/api/jobs/{job_id}").json["gujlish"]["status"], "error")
        with patch.object(site.catalogue, "took_in", side_effect=RuntimeError("a fault")), patch("traceback.print_exc"):
            site.steps.queue_stages(job_id, ("gujlish",))
            self.assertTrue(until(lambda: not site.steps.under_way()))
        stage = client.get(f"/api/jobs/{job_id}").json["gujlish"]
        self.assertEqual(stage["status"], "error")
        self.assertIn("again", stage["message"])
        self.assertEqual(client.post(f"/api/jobs/{job_id}/gujlish").status_code, 202)


class TestRestarts(ParallelBase):
    def queued(self, app) -> list[str]:
        """The runs whose transcription was queued, in order."""
        return [app.extensions["asr_jobs"][args[0]]["run_dir"][-22:] for _, args in self.deferred.tasks]

    def restart(self, **overrides):
        self.deferred = DeferredExecutor()
        app = self.app(executor=self.deferred, **overrides)
        app.test_client().get("/api/history")
        return app

    def test_every_unfinished_talk_goes_on_running_ones_first_then_in_the_order_added(self):
        running = "projects/p/locations/r/jobs/gpu/executions/gpu-7"
        self.gpu.running.add(running)
        third = self.unfinished(3, name="a talk")
        first = self.unfinished(1, name="z talk")
        second = self.unfinished(2, name="m talk")
        last = self.unfinished(4, name="b talk", execution=running)
        paused = self.unfinished(0, name="c talk", paused=True)
        app = self.restart()
        self.assertEqual(self.queued(app), [run.name for run in (last, first, second, third)])
        for run_dir in (last, first, second, third, paused):
            self.assertNotIn("resumes", self.meta(run_dir))  # waiting is not being cut short

    def test_waiting_through_many_restarts_never_stops_a_talk(self):
        self.unfinished(1)
        for _ in range(5):
            app = self.restart()
            self.assertEqual(len(self.queued(app)), 1)

    def test_a_talk_whose_gpu_job_died_runs_again_and_is_counted(self):
        run_dir = self.unfinished(1, execution="projects/p/locations/r/jobs/gpu/executions/gpu-dead")
        app = self.restart()
        self.assertEqual(len(self.queued(app)), 1)
        self.assertEqual(self.meta(run_dir)["resumes"], 1)

    def test_a_talk_an_older_version_gave_up_on_still_waits_for_you(self):
        """That version left only the count of restarts. A start of its own would be paid for unasked."""
        self.unfinished(1, resumes=3)
        app = self.restart()
        self.assertEqual(self.queued(app), [])
        self.assertEqual(self.statuses(app.test_client()), ["error"])

    def test_a_job_that_ended_with_an_error_shows_it_and_is_not_run_again(self):
        execution = "projects/p/locations/r/jobs/gpu/executions/gpu-9"
        run_dir = self.unfinished(1, execution=execution)
        result(run_dir, execution, 1, ["Error: This recording has no sound."])
        app = self.app()
        client = app.test_client()
        self.assertTrue(until(lambda: self.statuses(client) == ["error"]))
        self.assertEqual(client.get("/api/history").json[0]["message"], "This recording has no sound.")
        self.assertEqual(self.gpu.started, [])
        self.assertNotIn("execution", self.meta(run_dir))

    def test_one_talk_that_cannot_be_taken_up_holds_up_no_other(self):
        execution = "projects/p/locations/r/jobs/gpu/executions/gpu-9"
        done = self.unfinished(1, execution=execution)
        write_transcript(done)
        waiting = [self.unfinished(number, name=f"talk {number}") for number in (2, 3)]
        with patch("web.steps.Steps.queue_stages", side_effect=OSError("the bucket did not answer")):
            with patch("traceback.print_exc"):
                app = self.restart()
        self.assertEqual(self.queued(app), [run.name for run in waiting])

    def test_a_running_talk_is_followed_when_cloud_run_cannot_be_asked_about_it(self):
        execution = "projects/p/locations/r/jobs/gpu/executions/gpu-9"
        self.gpu.running.add(execution)
        run_dir = self.unfinished(1, execution=execution)
        with patch.object(self.gpu, "status", side_effect=OSError("Cloud Run did not answer")):
            client = self.app().test_client()
            self.assertTrue(until(lambda: self.statuses(client)[0] == "loading"))
            time.sleep(0.1)
        self.assertEqual(self.gpu.started, [])
        self.assertEqual(self.meta(run_dir)["execution"], execution)

    def test_a_job_cloud_run_no_longer_knows_has_ended(self):
        gone = urllib.error.HTTPError("https://run.googleapis.com", 404, "Not found", {}, None)
        execution = "projects/p/locations/r/jobs/gpu/executions/gpu-9"
        paused = self.unfinished(1, name="paused", paused=True, execution=execution)
        self.unfinished(2, execution=execution)
        status = self.gpu.status

        def asked(name):
            if name == execution:
                raise gone
            return status(name)

        with patch.object(self.gpu, "status", asked):
            client = self.app().test_client()
            client.get("/api/history")
            self.assertTrue(until(lambda: len(self.gpu.started) == 1))  # runs again
        self.assertNotIn("execution", self.meta(paused))
        self.assertEqual(self.gpu.cancelled, [])

    def test_a_stop_cut_short_by_a_restart_takes_a_place_until_it_is_done(self):
        execution = "projects/p/locations/r/jobs/gpu/executions/gpu-9"
        self.gpu.running.add(execution)
        self.gpu.ends_when_cancelled = False
        self.unfinished(1, name="paused", paused=True, execution=execution)
        for number in (2, 3, 4):
            self.unfinished(number, name=f"talk {number}")
        client = self.app().test_client()
        client.get("/api/history")
        self.assertTrue(until(lambda: len(self.gpu.started) == 2 and self.gpu.cancelled))
        time.sleep(0.1)
        self.assertEqual(len(self.gpu.started), 2)
        self.gpu.running.discard(execution)
        self.assertTrue(until(lambda: len(self.gpu.started) == 3))

    def test_a_stopped_talks_job_is_ended_even_when_cloud_run_cannot_be_asked_about_it(self):
        execution = "projects/p/locations/r/jobs/gpu/executions/gpu-9"
        self.gpu.running.add(execution)
        self.unfinished(1, paused=True, execution=execution)
        status, failures = self.gpu.status, [OSError("Cloud Run did not answer")]

        def unsure(name):
            if failures:
                raise failures.pop()
            return status(name)

        with patch.object(self.gpu, "status", unsure):
            self.app().test_client().get("/api/history")
            self.assertTrue(until(lambda: self.gpu.cancelled))
        self.assertNotIn(execution, self.gpu.running)


class TestGpuLimit(ParallelBase):
    """The limit here is 0.05 hours, 180 seconds; a 12-second talk is expected to take 92."""

    def test_talks_under_way_and_waiting_count_before_they_have_run(self):
        client = self.app(executor=DeferredExecutor(), gpu_hours_per_month=0.05).test_client()
        self.assertEqual([answer.status_code for answer in self.add(client, 2)], [202, 202])
        refused = self.add(client)[0]
        self.assertEqual(refused.status_code, 429)
        self.assertIn("GPU limit", refused.json["error"])
        self.assertIn("under way", refused.json["error"])  # not used up yet: some may be left once those have run
        early = client.post("/api/uploads", json={"size": 1000})
        self.assertEqual(early.status_code, 429)  # said before the file is sent
        self.assertEqual(early.json["error"], refused.json["error"])

    def test_a_resumed_talk_counts_too(self):
        client = self.app(executor=DeferredExecutor(), gpu_hours_per_month=0.05).test_client()
        ids = [answer.json["id"] for answer in self.add(client, 2)]
        self.assertEqual(client.post(f"/api/jobs/{ids[0]}/pause").status_code, 200)
        self.assertEqual(self.add(client)[0].status_code, 202)  # a paused talk gives its share back
        self.assertEqual(client.post(f"/api/jobs/{ids[0]}/resume").status_code, 429)

    def test_each_start_checks_again(self):
        client = self.app(gpus=1, gpu_hours_per_month=0.05).test_client()
        self.add(client, 2)
        self.assertTrue(until(lambda: len(self.gpu.started) == 1))
        usage.record("gpu-other", time.time() - 200, time.time())  # it took longer than expected
        self.gpu.finish(0)
        self.assertTrue(until(lambda: self.statuses(client) == ["complete", "error"]))
        self.assertIn("is used up", client.get("/api/history").json[0]["message"])
        self.assertEqual(len(self.gpu.started), 1)

    def test_three_starts_at_once_do_not_each_stop_the_others(self):
        for number in (1, 2, 3):
            self.unfinished(number)
        client = self.app(gpu_hours_per_month=0.05).test_client()  # room for two
        client.get("/api/history")
        self.assertTrue(until(lambda: self.statuses(client).count("error") == 1))
        self.assertEqual(len(self.gpu.started), 2)

    def test_a_running_job_is_followed_whatever_the_limit(self):
        execution = "projects/p/locations/r/jobs/gpu/executions/gpu-9"
        self.gpu.running.add(execution)
        run_dir = self.unfinished(1, execution=execution)
        usage.record("gpu-other", time.time() - 7200, time.time())
        client = self.app(gpu_hours_per_month=0.05).test_client()
        client.get("/api/history")
        time.sleep(0.1)
        self.assertIn(self.statuses(client)[0], {"loading", "transcribing"})
        write_transcript(run_dir)
        result(run_dir, execution, 0, ["Done:"])
        self.gpu.running.discard(execution)
        self.assertTrue(until(lambda: self.statuses(client) == ["complete"]))


class TestWakeUps(ParallelBase):
    def wake(self, client, task):
        """Cloud Tasks calling the site, as the task asks: no page is open and nobody is signed in."""
        return client.post(task["url"].removeprefix("https://site.example"), headers=task["headers"])

    def test_one_is_booked_before_each_gpu_job_and_the_job_is_told_of_it(self):
        client = self.app().test_client()
        before = time.time()
        job_id = self.add(client)[0].json["id"]
        self.assertTrue(until(lambda: self.gpu.started))
        (task,) = self.tasks.booked
        self.assertEqual(task["url"], f"https://site.example/api/wake/{job_id}")
        self.assertEqual(self.gpu.started[0]["env"]["VAANI_JOB_WAKE"], f"{QUEUE}/tasks/1")
        late = task["at"] - before - self.gpu.started[0]["timeout"]
        self.assertTrue(100 < late < 200, late)  # in case the job never says it ended

    def test_a_talk_still_starts_when_no_wake_up_can_be_booked(self):
        self.tasks.fails = True
        client = self.app().test_client()
        self.add(client)
        self.assertTrue(until(lambda: self.gpu.started))
        self.assertNotIn("VAANI_JOB_WAKE", self.gpu.started[0]["env"])

    def test_with_every_page_closed_a_finished_talk_gets_its_gujlish_and_the_next_one_starts(self):
        ended = "projects/p/locations/r/jobs/gpu/executions/gpu-old-1"
        done = self.unfinished(1, execution=ended)
        waiting = [self.unfinished(number) for number in (2, 3)]
        write_transcript(done)
        result(done, ended, 0, ["Done:"])
        app = self.app(password=PASSWORD, gpus=1)  # Cloud Run starts the site again for the wake-up
        headers = app.extensions["asr_site"].wakeups.headers(run_id(done))
        task = {"url": f"https://site.example/api/wake/{run_id(done)}", "headers": headers}
        response = self.wake(app.test_client(), task)
        self.assertEqual(response.status_code, 200)
        self.assertTrue((done / "talk.flex.gujlish.json").exists())  # before the answer: the site may stop after it
        self.assertEqual(self.gpu.runs(), [waiting[0].name])
        self.assertIn("execution", self.meta(waiting[0]))
        self.assertEqual(len(self.tasks.booked), 1)  # which wakes the site for the one after

    def test_it_is_asked_again_while_that_talk_is_unfinished(self):
        client = self.app().test_client()
        self.add(client)
        self.assertTrue(until(lambda: self.gpu.started and self.tasks.booked))
        # Any answer but 2xx is asked again; after a 429 or a 5xx Cloud Tasks also slows the whole queue down.
        self.assertEqual(self.wake(client, self.tasks.booked[0]).status_code, 409)
        self.gpu.finish(0)
        self.assertEqual(self.wake(client, self.tasks.booked[0]).status_code, 200)

    def test_a_deleted_talk_needs_no_more_wake_ups(self):
        client = self.app().test_client()
        job_id = self.add(client)[0].json["id"]
        self.assertTrue(until(lambda: self.tasks.booked))
        self.assertEqual(client.post(f"/api/jobs/{job_id}/delete").status_code, 200)
        self.assertEqual(self.wake(client, self.tasks.booked[0]).status_code, 200)

    def test_only_its_token_opens_the_address_and_nothing_starts_without_it(self):
        run_dir = self.unfinished(1)
        app = self.app(password=PASSWORD)
        client = app.test_client()
        site = app.extensions["asr_site"]
        address, other = f"/api/wake/{run_id(run_dir)}", site.wakeups.headers("0" * 32)
        for headers in ({}, {"X-Vaani-Wake": ""}, {"X-Vaani-Wake": "guess"}, other):
            with self.subTest(headers=headers):
                self.assertEqual(client.post(address, headers=headers).status_code, 403)
        self.assertFalse(site.upkeep.recovered)
        self.assertEqual(client.get("/api/history").status_code, 401)  # and it signs nobody in
        self.assertEqual(client.get(address, headers=site.wakeups.headers(run_id(run_dir))).status_code, 401)

    def test_the_task_cloud_tasks_is_given(self):
        sent = []

        def opener(request, timeout=None):
            if "metadata" in request.full_url:
                return io.BytesIO(b'{"access_token": "t", "expires_in": 3600}')
            sent.append((request.get_method(), request.full_url, json.loads(request.data)))
            return io.BytesIO(json.dumps({"name": f"{QUEUE}/tasks/5"}).encode())

        tasks = CloudTasks("p", "r", "wake", opener=opener)
        name = tasks.book("https://site.example/api/wake/a", {"X-Vaani-Wake": "t"}, 1_796_000_000.5)
        self.assertEqual(name, f"{QUEUE}/tasks/5")
        method, url, body = sent[0]
        self.assertEqual((method, url), ("POST", f"https://cloudtasks.googleapis.com/v2/{QUEUE}/tasks"))
        self.assertEqual(body["task"]["scheduleTime"], "2026-11-30T00:53:20Z")
        self.assertEqual(body["task"]["httpRequest"], {
            "url": "https://site.example/api/wake/a", "httpMethod": "POST", "headers": {"X-Vaani-Wake": "t"},
        })  # fmt: skip


class TestJobWakesTheSite(unittest.TestCase):
    """scripts/run_job.py runs the task it was told of as it ends, so the site need not wait for the hour it was
    booked for; a failure there never changes the transcription's result."""

    def run_job(self, wake, **failure) -> tuple[int, list, dict]:
        from tests.test_production_safety import load_job_script

        job = load_job_script()
        with tempfile.TemporaryDirectory() as temp:
            progress, worker = Path(temp) / ".job-transcribe.json", Path(temp) / "transcribe.py"
            worker.write_text("print('Done:')\n", encoding="utf-8")
            env = {"VAANI_JOB_COMMAND": json.dumps([sys.executable, str(worker), "talk.wav", "flex"]),
                   "VAANI_JOB_EVENTS": str(progress), "VAANI_JOB_WAKE": wake}  # fmt: skip
            states = []

            def run_now(name):
                states.append((name, json.loads(progress.read_text(encoding="utf-8"))))
                if failure:
                    raise failure["error"]

            with (
                patch.dict(os.environ, env),
                patch.object(job, "run_now", run_now),
                patch.object(job.usage, "record"),
                patch.object(job.time, "sleep"),
                patch.object(job, "TRANSCRIBE", worker.resolve()),
                patch("builtins.print"),
            ):
                code = job.main()
            return code, [name for name, _ in states], states[0][1] if states else {}

    def test_the_task_is_run_once_the_result_is_saved(self):
        code, ran, state = self.run_job(f"{QUEUE}/tasks/5")
        self.assertEqual((code, ran), (0, [f"{QUEUE}/tasks/5"]))
        self.assertTrue(state["done"])

    def test_nothing_is_run_without_a_task_or_with_something_else(self):
        for wake in ("", "https://elsewhere.example/", "../other"):
            with self.subTest(wake=wake):
                self.assertEqual(self.run_job(wake)[:2], (0, []))

    def test_a_failure_to_wake_the_site_leaves_the_result_alone(self):
        for error in (OSError("no network"), ValueError("not JSON")):
            with self.subTest(error=error):
                self.assertEqual(self.run_job(f"{QUEUE}/tasks/5", error=error)[0], 0)


class TestSettingsForParallelTalks(unittest.TestCase):
    ENV = {
        "VAANI_GPU_JOB": "gpu", "VAANI_PROJECT": "p", "VAANI_REGION": "r", "VAANI_BUCKET": "bucket",
        "VAANI_WAKE_QUEUE": "wake", "VAANI_SITE_URL": "https://site.example/", "VAANI_GPUS": "2",
    }  # fmt: skip

    def test_google_is_used_only_on_cloud_run(self):
        with patch.dict(os.environ, self.ENV), patch("builtins.print"):
            os.environ.pop("K_SERVICE", None)
            here = Settings.from_env()
        self.assertEqual((here.gpu_job, here.bucket, here.wake_queue), ("", "", ""))
        with patch.dict(os.environ, {**self.ENV, "K_SERVICE": "site"}):
            there = Settings.from_env()
        self.assertEqual((there.gpus, there.bucket, there.wake_queue), (2, "bucket", "wake"))
        self.assertEqual(there.site_url, "https://site.example")

    def test_three_gpus_unless_told_otherwise(self):
        self.assertEqual(Settings().gpus, 3)
        with patch.dict(os.environ, {"VAANI_GPUS": "0"}):
            with self.assertRaises(ValueError):
                Settings.from_env()


if __name__ == "__main__":
    unittest.main()
