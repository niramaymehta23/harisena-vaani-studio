"""Transcribing recordings, on this computer or on a Cloud Run GPU job (web/cloudjobs.py): the queue, pausing and
resuming, and the month's GPU limit."""

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

from flask import g, jsonify

from transcriber.files.storage import ROOT
from transcriber.speech.dictionary import dictionary_path
from web import usage
from web.cloudjobs import RemoteRun, run_remote
from web.parts import ACTIVE, Part, get, post
from web.runfiles import paused_message, read_meta, remove_folder
from web.workers import last_error, log_failure, run_worker, stop_worker

GPU_LIMIT_MESSAGE = (
    "This month's GPU limit ({hours:g} hours) is used up, so no new transcriptions can start. "
    "It resets on the 1st (UTC), or the site owner can raise it."
)
BUSY_MESSAGE = "A recording is already being transcribed. Pause or cancel it, or wait for it to finish."


def gpu_timeout(duration: float | None) -> int:
    """Longest a GPU job may run for a recording, so a stuck job cannot run on: 10 minutes for start-up and model
    loading, plus a third of the recording's length, within 15 minutes to 1 hour. In Nov 2026 a 12-minute talk took
    3.5 minutes in all (about 1 to start, then about 6 times faster than real time), so this leaves twice that."""
    return int(min(3600, max(15 * 60, 10 * 60 + (duration or 3 * 3600) / 3)))


def log_gpu(execution: str, status: dict, run_dir: Path) -> None:
    """Record the GPU time Cloud Run reports for a finished job (what Google bills), over the job's own estimate."""
    if status.get("started") and status.get("ended"):
        try:
            usage.record(execution, status["started"], status["ended"], run=Path(run_dir).name)
        except OSError:
            pass  # the job's own record stays


class Transcriptions(Part):
    """The transcription queue."""

    def __init__(self, site, executor=None):
        super().__init__(site)
        # Transcription needs the GPU, one recording at a time. Gujlish and the Gemini stages need neither.
        self.gpu = executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix="asr-gpu")
        # Requests let through to start a transcription on a hosted site, until they end (take_the_place).
        self.claims = set()
        self.sequence = 0  # the order transcriptions were queued in

    def gpu_limit_reached(self) -> bool:
        """True once this month's GPU job time has reached the limit (only when transcription runs on a GPU job)."""
        if self.gpu_jobs is None or not self.settings.gpu_hours_per_month:
            return False
        return usage.month_total()["seconds"] >= self.settings.gpu_hours_per_month * 3600

    def gpu_job_running(self, execution: str) -> bool:
        if self.gpu_jobs is None:
            return False
        try:
            return not self.gpu_jobs.status(execution)["done"]
        except (OSError, ValueError, KeyError):
            return False

    def queue_transcription(self, job_id, message):
        token = uuid4().hex
        with self.lock:
            self.sequence += 1
            self.site.steps.tasks[(job_id, "transcribe")] = token
            self.jobs[job_id].update(status="queued", message=message, seq=self.sequence)
        self.gpu.submit(self.process, job_id, token)

    def process(self, job_id, token):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job or self.site.steps.tasks.get((job_id, "transcribe")) != token:
                return  # deleted, paused or queued again since
            job.update(status="loading", message="Loading the model. The first run may download model weights.")
            run_dir = Path(job["run_dir"])
            command = [sys.executable, str(ROOT / "scripts" / "transcribe.py"), job["source"], job["model"]]
            command += ["--mode", job.get("mode") or "mixed", "--output-dir", str(run_dir)]
            command += ["--dictionary", str(dictionary_path()), "--progress-json"]

        def change(**fields):
            with self.lock:
                job.update(fields)

        def on_event(event):
            if event["stage"] == "transcribing":
                processed, total = event["processed"], job.get("duration")
                percent = min(99, round(processed / total * 100)) if total else None
                change(
                    status="transcribing",
                    processed=processed,
                    progress=percent,
                    message=f"Transcribing · {event['chunks']} chunks completed",
                )
            elif event["stage"] == "complete":
                # Hosted, these come from the GPU job's progress file in the shared storage: only a transcript in
                # this run's own folder is taken in (it is read and offered for download from then on).
                txt, data = (Path(os.path.normpath(event[key])) for key in ("txt", "json"))
                if (txt.parent, data.parent, txt.suffix, data.suffix) == (run_dir, run_dir, ".txt", ".json"):
                    change(txt=str(txt), json=str(data))
                else:
                    print(f"Run {job_id}: ignored a transcript outside its folder ({txt}, {data}).", flush=True)
            elif event["stage"] == "loading":
                change(device=event["device"])

        on_start = lambda worker: self.site.steps.started_worker(job_id, "transcribe", worker)  # noqa: E731
        if self.gpu_jobs is None:
            code, logs = run_worker(command, on_event, on_start)
        elif self.gpu_limit_reached():
            code, logs = 1, [f"Error: {GPU_LIMIT_MESSAGE.format(hours=self.settings.gpu_hours_per_month)}"]
        else:
            try:
                code, logs = run_remote(
                    self.gpu_jobs,
                    command,
                    on_event,
                    on_start,
                    run_dir=run_dir,
                    step="transcribe",
                    timeout_seconds=gpu_timeout(job.get("duration")),
                    saved=read_meta(run_dir).get("execution"),
                    on_execution=lambda name: self.site.catalogue.update_meta(
                        run_dir, lambda meta: meta.update(execution=name) if name else meta.pop("execution", None)
                    ),
                    on_finish=lambda name, status: log_gpu(name, status, run_dir),
                )
            except (OSError, ValueError, RuntimeError) as error:
                code, logs = 1, [f"Error: Could not start the transcription job ({error})."]
        reason = self.site.steps.finished_worker(job_id, "transcribe", token)
        if reason == "delete":
            remove_folder(run_dir)  # in case it wrote after the folder was removed
            return
        if not code and job.get("txt"):
            # The transcript is in, written here or by the GPU job, which has ended (run_remote returned).
            self.site.catalogue.took_in(job)
            self.site.catalogue.drop_meta(run_dir, "resumes", "failed", "paused")
            # Gujlish follows straight away; English and the summary wait until you have fixed the words.
            self.site.steps.queue_stages(job_id, ("gujlish",))
            change(status="complete", progress=100, message="Transcript ready")
        elif reason == "pause":
            change(status="paused", message=paused_message(job))
            self.site.catalogue.update_meta(run_dir, lambda meta: meta.update(paused=True))
        else:
            log_failure(f"Transcription of run {job_id}", code, logs)
            message = last_error(logs, "Transcription stopped. You can retry to resume completed chunks.")
            change(status="error", message=message)
            self.site.catalogue.update_meta(run_dir, lambda meta: meta.update(failed=message))
        self.site.catalogue.save_catalogue()

    def site_busy(self) -> bool:
        """Whether a recording is being transcribed or waits to be, or a request let through is about to add one.
        The caller holds lock."""
        return bool(self.claims) or any(job["status"] in ACTIVE for job in self.jobs.values())

    def take_the_place(self) -> bool:
        """On a hosted site one recording is transcribed or waits to be at a time, whichever browser started it: False
        while one is. A request let through holds the site's place until it ends (free_place), by when it has queued
        its run or given up, so two requests at once are never both let through. Work a restart picks up again asks
        site_busy itself (resume_run)."""
        if not self.settings.hosted:
            return True
        with self.lock:
            if self.site_busy():
                return False
            g.claim = object()
            self.claims.add(g.claim)
        return True

    def free_place(self, _error=None):
        claim = g.pop("claim", None)
        if claim is not None:
            with self.lock:
                self.claims.discard(claim)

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
        with self.lock:
            job = self.site.catalogue.find_job(job_id)
            if job["status"] not in {"error", "paused"}:
                return jsonify(error="Only a paused or stopped recording can be resumed."), 409
        if self.gpu_limit_reached():
            return jsonify(error=GPU_LIMIT_MESSAGE.format(hours=self.settings.gpu_hours_per_month)), 429
        if not self.take_the_place():
            return jsonify(error=BUSY_MESSAGE), 429
        self.site.catalogue.drop_meta(job["run_dir"], "paused", "failed", "resumes")
        self.queue_transcription(job_id, "Queued to continue from where it stopped")
        return jsonify(id=job_id), 202
