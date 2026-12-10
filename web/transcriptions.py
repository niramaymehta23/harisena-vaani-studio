"""Transcribing recordings, on this computer or on a Cloud Run GPU job (web/cloudjobs.py): the queue, pausing and
resuming, and the month's GPU limit."""

import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from threading import Lock
from uuid import uuid4

from flask import jsonify

from transcriber.files.storage import ROOT
from transcriber.speech.dictionary import dictionary_path
from web import usage
from web.cloudjobs import RemoteRun, run_remote, still_running
from web.parts import ACTIVE, Part, get, post
from web.reports import talk_failed
from web.runfiles import paused_message, read_meta, remove_folder
from web.workers import last_error, log_failure, run_worker, stop_worker

GPU_LIMIT_MESSAGE = (
    "This month's GPU limit ({hours:g} hours) is used up, so no new transcriptions can start. "
    "It resets on the 1st (UTC), or the site owner can raise it."
)
GPU_LIMIT_TAKEN_MESSAGE = (
    "The recordings under way or waiting may use up the rest of this month's GPU limit ({hours:g} hours). Try again "
    "once they have finished: any time they leave can be used then."
)
STILL_STOPPING = "This recording is still being stopped. Try again in a moment."
FAULT_HERE = "The site could not finish this transcription. Resume to try again."
NO_ROOM = 256  # run_on_gpu's answer when the GPU limit let no job start: no exit code a job can have
END_WAIT_SECONDS = 60  # how long a talk's place waits, once its result is in, for its GPU job to have ended


class GpuLimit(Exception):
    """This month's GPU limit leaves no room to start a talk."""


def gpu_timeout(duration: float | None) -> int:
    """Longest a GPU job may run for a recording, so a stuck job cannot run on: 10 minutes for start-up and model
    loading, plus a third of the recording's length, within 15 minutes to 1 hour. In Nov 2026 a 12-minute talk took
    3.5 minutes in all (about 1 to start, then about 6 times faster than real time), so this leaves twice that."""
    return int(min(3600, max(15 * 60, 10 * 60 + (duration or 3 * 3600) / 3)))


def expected_seconds(duration: float | None) -> float:
    """How long a recording's GPU job should take (see gpu_timeout): what it counts for in the month's GPU limit until
    it has run."""
    return 90 + (duration or 3 * 3600) / 6


def log_gpu(execution: str, status: dict, run_dir: Path) -> None:
    """Record the GPU time Cloud Run reports for a finished job (what Google bills), over the job's own estimate."""
    if status.get("started") and status.get("ended"):
        try:
            usage.record(execution, status["started"], status["ended"], run=Path(run_dir).name)
        except OSError:
            pass  # the job's own record stays


class Transcriptions(Part):
    """The transcription queue. With a GPU job several talks transcribe at once (VAANI_GPUS), each in a thread that
    follows its execution to the end, so a talk waits until one of those places is free. Without one, this computer
    transcribes one at a time."""

    def __init__(self, site, executor=None):
        super().__init__(site)
        self.places = self.settings.gpus if self.gpu_jobs else 1
        self.gpu = executor or ThreadPoolExecutor(max_workers=self.places, thread_name_prefix="asr-gpu")
        self.sequence = 0  # the order transcriptions were queued in
        # The talks let through to the GPU job and not settled yet: job id -> its execution, None until it has started.
        self.on_gpu: dict[str, str | None] = {}
        self.limit_lock = Lock()  # one talk at a time is checked against the GPU limit and let through
        self.resume_lock = Lock()  # one resume at a time: a second click finds the talk queued
        self.ending = set()  # executions a restart found still running for a talk you paused, being ended

    def gpu_limit(self, starting: str | None = None) -> str:
        """Why this month's GPU limit leaves no room for a talk, or "": it is used up, or will be with what the talks
        under way should still take. Adding a talk counts every talk running or waiting. The talk `starting` (its id)
        counts the others already let through, since each of those waiting is checked as it starts."""
        hours = self.settings.gpu_hours_per_month
        if self.gpu_jobs is None or not hours:
            return ""

        def counts(job_id, job) -> bool:
            if starting:
                return job_id in self.on_gpu and job_id != starting
            return job["status"] in ACTIVE

        used = usage.month_runs()
        with self.lock:
            under_way = [
                (job.get("duration"), self.on_gpu.get(job_id))
                for job_id, job in self.jobs.items()
                if counts(job_id, job)
            ]
        seconds = sum(used.values())
        if seconds >= hours * 3600:
            return GPU_LIMIT_MESSAGE.format(hours=hours)
        for duration, execution in under_way:
            so_far = used.get(execution.rsplit("/", 1)[-1], 0) if execution else 0
            seconds += max(0, expected_seconds(duration) - so_far)
        return GPU_LIMIT_TAKEN_MESSAGE.format(hours=hours) if seconds >= hours * 3600 else ""

    def let_through(self, job_id: str, timeout_seconds: int) -> dict[str, str]:
        """Called just before a talk's GPU job starts: check the limit and count the talk from now on, in one go, so
        that talks starting together each see the ones before. Returns what the job needs to wake this site."""
        with self.limit_lock:
            reason = self.gpu_limit(starting=job_id)
            if reason:
                raise GpuLimit(reason)
            with self.lock:
                self.on_gpu[job_id] = None
        return self.site.wakeups.book(job_id, time.time() + timeout_seconds)

    def start_due(self) -> bool:
        """Whether a talk waits that has a place, so this site is about to start it."""
        with self.lock:
            running = sum(1 for execution in self.on_gpu.values() if execution)
            waiting = any(job["status"] in ACTIVE and not self.on_gpu.get(job_id) for job_id, job in self.jobs.items())
        return waiting and running < self.places

    def settled(self, job_id: str) -> bool:
        """Whether nothing is left to take in of a talk's transcription: it ended, was stopped or never was."""
        with self.lock:
            job = self.jobs.get(job_id)
            return job_id not in self.on_gpu and (job is None or job["status"] not in ACTIVE)

    def gpu_job_running(self, execution: str) -> bool:
        return self.gpu_jobs is not None and still_running(self.gpu_jobs, execution)

    def queue_transcription(self, job_id, message, following=None):
        """`following` is the execution a restart found in the talk's RUN_FILE: the talk has a place already."""
        token = uuid4().hex
        with self.lock:
            if following:
                self.on_gpu[job_id] = following
            else:
                self.on_gpu.pop(job_id, None)  # the GPU job of the turn before has its place kept by that turn's thread
            self.sequence += 1
            self.site.steps.tasks[(job_id, "transcribe")] = token
            self.site.steps.stopping.pop((job_id, "transcribe"), None)  # a pause pressed as the turn before it ended
            self.jobs[job_id].update(status="queued", message=message, seq=self.sequence)
        self.gpu.submit(self.process, job_id, token)

    def process(self, job_id, token):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job or self.site.steps.tasks.get((job_id, "transcribe")) != token:
                if not job or job["status"] not in ACTIVE:
                    self.on_gpu.pop(job_id, None)
                return  # deleted, paused or queued again since
            job.update(status="loading", message="Loading the model. The first run may download model weights.")
            run_dir = Path(job["run_dir"])
            command = [sys.executable, str(ROOT / "scripts" / "transcribe.py"), job["source"], job["model"]]
            command += ["--mode", job.get("mode") or "mixed", "--output-dir", str(run_dir)]
            command += ["--dictionary", str(dictionary_path()), "--progress-json"]
            if self.gpu_jobs:  # a few seconds more while the GPU is there, and playing a word never waits for it
                command.append("--word-times")
        on_event = partial(self.followed, job, run_dir)
        on_start = partial(self.site.steps.started_worker, job_id, "transcribe")
        ending, wait = None, END_WAIT_SECONDS
        try:
            if self.gpu_jobs is None:
                code, logs = run_worker(command, on_event, on_start)
            else:
                code, logs, ending = self.run_on_gpu(job, run_dir, command, on_event, on_start)
            self.settle(job, run_dir, code, logs, self.site.steps.finished_worker(job_id, "transcribe", token))
        except Exception as error:
            with self.lock:  # its GPU job may still run, and ends by itself at its time limit
                ending, wait = self.on_gpu.get(job_id), gpu_timeout(job.get("duration"))
            self.broke_down(job, run_dir, token, error)
        finally:
            with self.lock:
                if self.site.steps.tasks.get((job_id, "transcribe")) in {None, token}:  # else it was resumed already
                    self.on_gpu.pop(job_id, None)
        if ending:
            self.keep_place(ending, run_dir, wait)

    def note(self, run_dir, **fields) -> None:
        """Keep these in the talk's RUN_FILE, for a restart; None takes one out. Written before the talk shows them: a
        resume takes them out, and they must not be written back after it. A talk goes on whether they are kept."""

        def change(meta):
            meta.update(fields)
            for name in [name for name, value in fields.items() if value is None]:
                del meta[name]

        try:
            self.site.catalogue.update_meta(run_dir, change)
        except OSError as error:
            print(f"{Path(run_dir).name}: could not save {', '.join(fields)} ({error}).", flush=True)

    def broke_down(self, job, run_dir, token, error) -> None:
        """A fault on this site, not in the recording, ended a talk's turn: say so, rather than show it under way for
        ever. The chunks done are kept, so a resume goes on after them."""
        traceback.print_exc()
        self.site.steps.finished_worker(job["id"], "transcribe", token)  # a pause asked for is not left for the resume
        with self.lock:
            if job["status"] not in ACTIVE:
                return  # it had ended already
        self.note(run_dir, failed=FAULT_HERE)
        with self.lock:
            job.update(status="error", message=FAULT_HERE)
        talk_failed(self.settings, job["id"], "Transcription", f"{FAULT_HERE} ({error!r})")
        self.site.catalogue.save_catalogue()

    def followed(self, job, run_dir, event) -> None:
        """follow(), passing over an event it can't read: the job goes on whatever its progress says."""
        try:
            self.follow(job, run_dir, event)
        except (KeyError, TypeError, ValueError) as error:
            print(f"Run {job['id']}: passed over progress that makes no sense ({error!r}).", flush=True)

    def follow(self, job, run_dir, event):
        """Show one of the worker's progress events."""
        changes = {}
        if event["stage"] == "transcribing":
            processed, total = event["processed"], job.get("duration")
            percent = min(99, round(processed / total * 100)) if total else None
            changes = {
                "status": "transcribing",
                "processed": processed,
                "progress": percent,
                "message": f"Transcribing · {event['chunks']} chunks completed",
            }
        elif event["stage"] == "complete":
            # Hosted, these come from the GPU job's progress file in the shared storage: only a transcript in
            # this run's own folder is taken in (it is read and offered for download from then on).
            txt, data = (Path(os.path.normpath(event[key])) for key in ("txt", "json"))
            if (txt.parent, data.parent, txt.suffix, data.suffix) == (run_dir, run_dir, ".txt", ".json"):
                changes = {"txt": str(txt), "json": str(data)}
            else:
                print(f"Run {job['id']}: ignored a transcript outside its folder ({txt}, {data}).", flush=True)
        elif event["stage"] == "loading":
            changes = {"device": event["device"]}
        with self.lock:
            job.update(changes)

    def run_on_gpu(self, job, run_dir, command, on_event, on_start) -> tuple[int, list[str], str | None]:
        """Transcribe on the GPU job, following the execution a restart left behind when there is one. Returns the exit
        code (or NO_ROOM), the last log lines, and the execution when Cloud Run has not said yet that it ended."""
        timeout = gpu_timeout(job.get("duration"))
        meta = read_meta(run_dir)
        last = {"execution": None, "ended": False}

        def before_start():
            if meta.get("execution") and meta.get("resumes"):
                lost = "Its GPU job ended without a result, so the site is starting it again."
                talk_failed(self.settings, job["id"], "Transcription", lost)
            return self.let_through(job["id"], timeout)

        def on_execution(name):
            if name:
                last["execution"] = name
                with self.lock:
                    self.on_gpu[job["id"]] = name
            self.note(run_dir, execution=name)

        def on_finish(name, status):
            last["ended"] = bool(status.get("ended"))
            log_gpu(name, status, run_dir)

        try:
            code, logs = run_remote(
                self.gpu_jobs,
                command,
                on_event,
                on_start,
                run_dir=run_dir,
                step="transcribe",
                timeout_seconds=timeout,
                saved=meta.get("execution"),
                before_start=before_start,
                on_execution=on_execution,
                on_finish=on_finish,
                stopped=lambda: self.site.steps.stop_asked(job["id"], "transcribe"),
            )
            if code and job.get("txt"):
                code = 0  # it ended while timing the words, the transcript saved by then
        except GpuLimit as error:
            code, logs = NO_ROOM, [f"Error: {error}"]
        except (OSError, ValueError, RuntimeError) as error:
            if last["execution"]:
                raise  # it had started: a fault in following it
            code, logs = 1, [f"Error: Could not start the transcription job ({error})."]
        return code, logs, None if last["ended"] else last["execution"]

    def settle(self, job, run_dir, code, logs, reason):
        """Take in how a transcription ended. `reason` is why it was stopped, if it was."""
        job_id, catalogue = job["id"], self.site.catalogue

        def change(**fields):
            with self.lock:
                job.update(fields)

        if reason == "delete":
            remove_folder(run_dir)  # in case it wrote after the folder was removed
            return
        if not code and job.get("txt"):
            # The transcript is in, written here or by the GPU job, which has written all it will. Whatever fails after
            # that, it is not transcribed (and paid for) again.
            try:
                catalogue.took_in(job)
                self.note(run_dir, resumes=None, failed=None, paused=None)
                # Gujlish follows straight away; English and the summary wait until you have fixed the words.
                self.site.steps.queue_stages(job_id, ("gujlish",))
            except Exception as error:
                with self.lock:
                    deleted = job_id not in self.jobs
                if not deleted:  # else there is nothing to go on with
                    traceback.print_exc()
                    talk_failed(self.settings, job_id, "Going on after the transcript", repr(error))
            change(status="complete", progress=100, message="Transcript ready")
        elif reason == "pause":
            self.note(run_dir, paused=True)
            change(status="paused", message=paused_message(job))
        else:
            log_failure(f"Transcription of run {job_id}", code, logs)
            message = last_error(logs, "Transcription stopped. You can retry to resume completed chunks.")
            self.note(run_dir, failed=message)
            change(status="error", message=message)
            if code != NO_ROOM:  # reaching the limit is not a fault
                talk_failed(self.settings, job_id, "Transcription", message)
        catalogue.save_catalogue()

    def keep_place(self, execution: str, run_dir: Path, seconds: float) -> None:
        """A GPU job saves its result moments before it ends. Keep its place until it has (at most `seconds`), so no
        more jobs ever run than there are GPUs, and record the time Cloud Run says it took."""
        RemoteRun(self.gpu_jobs, execution).wait(timeout=seconds)
        try:
            log_gpu(execution, self.gpu_jobs.status(execution), run_dir)
        except (OSError, ValueError, KeyError):
            pass  # the job's own record stays

    def end_execution(self, execution: str, run_dir: Path) -> None:
        """End the GPU job of a talk that was paused or failed just before a restart. It goes through the queue, as the
        job holds one of the places until it has ended; its talk can't be resumed until then."""
        with self.lock:
            self.ending.add(execution)

        def end():
            try:
                RemoteRun(self.gpu_jobs, execution).stop()
                self.site.catalogue.drop_meta(run_dir, "execution")
            finally:
                with self.lock:
                    self.ending.discard(execution)

        self.gpu.submit(end)

    @get("/api/usage")
    def gpu_usage(self):
        """This month's GPU job time and its estimated cost, for the page. Empty when there is no GPU job."""
        if self.gpu_jobs is None:
            return jsonify(gpu=False)
        summary = usage.summary(self.settings.gpu_hours_per_month, self.settings.gpu_pounds_per_hour)
        return jsonify(gpu=True, **summary)

    @post("/api/jobs/<job_id>/pause")
    def pause_job(self, job_id):
        """Pause a transcription. Finished chunks are kept on disk; resuming continues after them."""
        worker = None
        with self.lock:
            job = self.site.catalogue.find_job(job_id)
            if job["status"] not in ACTIVE:
                return jsonify(error="Only a recording being transcribed can be paused."), 409
            if job["status"] == "queued":
                self.site.steps.tasks.pop((job_id, "transcribe"), None)
                job.update(status="paused", message=paused_message(job))
            else:
                self.site.steps.stopping[(job_id, "transcribe")] = "pause"
                job["message"] = "Pausing…"
                # None when it has not started yet: it is stopped as soon as it starts.
                worker = self.site.steps.workers.get((job_id, "transcribe"))
        if isinstance(worker, RemoteRun):
            # Saved at once: if this website restarts before the GPU job has stopped, the pause still holds and
            # recover() cancels the job instead of following it again.
            self.site.catalogue.update_meta(job["run_dir"], lambda meta: meta.update(paused=True))
        if worker:
            stop_worker(worker)
        elif job["status"] == "paused":
            self.site.catalogue.update_meta(job["run_dir"], lambda meta: meta.update(paused=True))
        return jsonify(paused=True)

    @post("/api/jobs/<job_id>/resume")
    @post("/api/jobs/<job_id>/retry")
    def resume_job(self, job_id):
        with self.resume_lock:
            with self.lock:
                job = self.site.catalogue.find_job(job_id)
                if job["status"] not in {"error", "paused"}:
                    return jsonify(error="Only a paused or stopped recording can be resumed."), 409
            if read_meta(job["run_dir"]).get("execution") in self.ending:
                return jsonify(error=STILL_STOPPING), 409
            reason = self.gpu_limit()
            if reason:
                return jsonify(error=reason), 429
            self.site.catalogue.drop_meta(job["run_dir"], "paused", "failed", "resumes")
            self.queue_transcription(job_id, "Queued to continue from where it stopped")
        return jsonify(id=job_id), 202
