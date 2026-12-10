"""The steps after a transcription (Gujlish, English, captions, summary): queueing, running, stopping and showing them.
They run on their own queue, so a translation never waits for a transcription or the reverse."""

import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from uuid import uuid4

from flask import jsonify, request

from transcriber.costs import ledger
from transcriber.english.llm import gemini_available
from transcriber.files.storage import ROOT
from transcriber.speech.dictionary import dictionary_path
from web.parts import Part, get, post
from web.reports import talk_failed
from web.runfiles import remove_folder
from web.workers import (
    PROGRESS_EVENTS,
    STAGES,
    last_error,
    log_failure,
    plain_error,
    run_worker,
    stage_output,
    stop_worker,
)

STOPPED = "Stopped. Start it again to continue where it left off."
FAULT_HERE = "The site could not finish this step. Start it again."


def stage_command(transcript_json, key, engine="auto", recording=None):
    command = [sys.executable, str(ROOT / STAGES[key].script), transcript_json, "--progress-json"]
    if key == "gujlish":
        command += ["--dictionary", str(dictionary_path()), "--engine", engine]
    if key == "translation":
        command.append("--no-captions")  # the captions run as their own step, with their own progress
    if key == "captions" and recording:
        command += ["--audio", recording]  # to time the captions to the speech
    return command


def busy(job, *keys):
    return any((job.get(key) or {}).get("status") in {"queued", "running"} for key in keys)


def needs_gemini(key: str, engine: str = "auto") -> bool:
    return key != "gujlish" or engine == "gemini"


class Steps(Part):
    """The steps after a transcription."""

    def __init__(self, site, executor=None):
        super().__init__(site)
        self.text = executor or ThreadPoolExecutor(max_workers=2, thread_name_prefix="asr-text")
        # Of every step, transcribing included; a step is "transcribe" or a stage key.
        self.workers = {}  # (job id, step) -> its running process
        self.tasks = {}  # (job id, step) -> the queued task allowed to run it; stopping or queueing again changes it
        self.stopping = {}  # (job id, step) -> why its process is being stopped: "pause", "stop" or "delete"
        self.queued = set()  # the tasks handed to `text` and not finished

    def started_worker(self, job_id, step, worker):
        """Keep a running process so it can be stopped, and stop it at once if that was asked before it started."""
        with self.lock:
            self.workers[(job_id, step)] = worker
            asked = (job_id, step) in self.stopping
        if asked:
            stop_worker(worker)

    def finished_worker(self, job_id, step, token):
        """Forget the step's process and task; return why it was stopped, if it was."""
        with self.lock:
            self.workers.pop((job_id, step), None)
            if self.tasks.get((job_id, step)) == token:
                del self.tasks[(job_id, step)]
            return self.stopping.pop((job_id, step), None)

    def stop_asked(self, job_id, step) -> bool:
        with self.lock:
            return (job_id, step) in self.stopping

    def under_way(self) -> bool:
        """Whether any step after transcription runs or waits to."""
        with self.lock:
            return bool(self.queued)

    def set_stage(self, job, key, **fields):
        with self.lock:
            job.setdefault(key, {}).update(fields)

    def queue_stages(self, job_id, keys, engine="auto"):
        token = uuid4().hex
        # The Gujlish is written from the transcript, so it is marked queued between word fixes (edit_lock): a save
        # that found it idle has written before it starts, and later saves wait until it is written (make_changes).
        with self.edit_lock if "gujlish" in keys else nullcontext(), self.lock:
            job = self.jobs[job_id]
            self.queued.add(token)
            for key in keys:
                self.tasks[(job_id, key)] = token
                job[key] = {"status": "queued", "progress": None, "message": "Waiting to start…"}
            steps = [(key, stage_command(job["json"], key, engine, job.get("source"))) for key in keys]

        def change(meta):
            meta["pending"] = sorted({*meta.get("pending", []), *keys})
            meta["engine"] = engine

        try:
            self.site.catalogue.update_meta(job["run_dir"], change)
            self.text.submit(self.run_queued, job_id, steps, token)
        except BaseException:
            self.broke_down(job_id, keys, token)
            raise

    def run_queued(self, job_id, steps, token):
        try:
            self.run_stages(job_id, steps, token)
        except Exception as error:
            traceback.print_exc()
            self.broke_down(job_id, [key for key, _ in steps], token)
            verbs = ", ".join(STAGES[key].verb for key, _ in steps)
            talk_failed(self.settings, job_id, verbs, f"{FAULT_HERE} ({error!r})")
        finally:
            with self.lock:
                self.queued.discard(token)

    def broke_down(self, job_id, keys, token) -> None:
        """A fault on this site, not in the talk, ended these steps: say so, rather than show them under way for ever."""
        with self.lock:
            self.queued.discard(token)
            job = self.jobs.get(job_id)  # None: deleted meanwhile
            for key in keys:
                if self.tasks.get((job_id, key)) == token:
                    del self.tasks[(job_id, key)]
                    self.workers.pop((job_id, key), None)
                    self.stopping.pop((job_id, key), None)  # or its next start would be stopped
                if job and busy(job, key):
                    job[key] = {"status": "error", "progress": None, "message": FAULT_HERE}

    def run_stage(self, job_id, key, command, token) -> bool:
        """Run a stage's worker script as a subprocess, mirroring its progress events into the job. True when done."""
        with self.lock:
            job = self.jobs.get(job_id)
            if not job or self.tasks.get((job_id, key)) != token:
                return False
        verb = STAGES[key].verb
        self.set_stage(job, key, status="running", progress=None, message=f"{verb}…")

        def on_event(event):
            if event["stage"] in PROGRESS_EVENTS and event["total"]:
                percent = min(99, round(event["done"] / event["total"] * 100))
                self.set_stage(job, key, progress=percent, message=f"{verb} · {event['done']} of {event['total']}")

        started = time.monotonic()
        try:
            code, logs = run_worker(command, on_event, lambda worker: self.started_worker(job_id, key, worker))
        except OSError as error:
            code, logs = 1, [f"Error: {error}"]
        if self.settings.cloud_run:  # the site's time on this stage, however it ended, as a cost record
            seconds = round(time.monotonic() - started, 1)
            ledger.record("website", {"stage": key, **ledger.run_tags(job["json"]), "seconds": seconds})
        reason = self.finished_worker(job_id, key, token)
        if reason == "delete":
            remove_folder(Path(job["run_dir"]))
            return False
        made = self.site.catalogue.took_in(job)  # however it ended, it may have written files
        if key == "summary":
            # Named from the summary on disk, however the stage ended: the summary is written before the YouTube
            # details, so it may be new even when those failed or were stopped. Before it shows, so no page sees it
            # without its name.
            self.site.catalogue.name_from_summary(job)
        if reason == "stop":
            self.set_stage(job, key, status="idle", progress=None, message=STOPPED)
        elif not code and key in made:
            self.set_stage(job, key, status="complete", progress=100, message="Ready")
        else:
            log_failure(f"{verb} for run {job_id}", code, logs)
            message = last_error(logs, f"{verb} stopped. Start it again to resume.")
            self.set_stage(job, key, status="error", message=plain_error(message) if self.settings.hosted else message)
            talk_failed(self.settings, job_id, verb, message)
        done = job[key]["status"] == "complete"
        self.site.catalogue.finish_pending(job["run_dir"], {key}, progressed=done)
        self.site.catalogue.save_catalogue()
        return done

    def run_stages(self, job_id, steps, token):
        """Run stages in order (translation, then the summary), stopping at the first that does not finish."""
        for index, (key, command) in enumerate(steps):
            if self.run_stage(job_id, key, command, token):
                continue
            with self.lock:
                job = self.jobs.get(job_id)
                later = [key for key, _ in steps[index + 1 :] if self.tasks.get((job_id, key)) == token]
                for key in later:
                    del self.tasks[(job_id, key)]
            if job and later:
                for key in later:
                    self.set_stage(job, key, status="idle", progress=None, message="")
                self.site.catalogue.finish_pending(job["run_dir"], set(later))
            return

    def stage_view(self, job, key):
        """Stage state for the browser; files already on disk count as complete (e.g. after a server restart)."""
        state = dict(job.get(key) or {})
        if state.get("status") in {"queued", "running", "error"}:
            return state
        if job.get("json") and self.output_exists(job, key):
            return {"status": "complete", "progress": 100, "message": "Ready"}
        return state or {"status": "idle"}

    def output_exists(self, job, key) -> bool:
        """Whether the stage's output is on disk: known from the catalogue when trusted, else checked."""
        return key in job.get("done", ()) if self.trusted else stage_output(job["json"], key).exists()

    def gemini_ready(self) -> bool:
        # Hosted sites use Gemini only when the owner allows it, because it runs on the owner's key.
        return gemini_available() and (not self.settings.hosted or self.settings.allow_gemini)

    def gemini_off(self) -> str:
        """Why a step that needs Gemini cannot run here."""
        if self.settings.hosted:
            return "Translation and summaries are not enabled on this site."
        return "Set GEMINI_API_KEY in the terminal before starting the app (see the README)."

    @get("/api/capabilities")
    def capabilities(self):
        # Whether translation/summaries can run. The key itself stays in the server's environment.
        return jsonify(hosted=self.settings.hosted, gemini=self.gemini_ready())

    def start_stage(self, job_id, *keys, engine="auto"):
        with self.lock:
            self.site.catalogue.find_job(job_id)
        if any(needs_gemini(key, engine) for key in keys) and not self.gemini_ready():
            return jsonify(error=self.gemini_off()), 400
        with self.lock:
            job = self.site.catalogue.find_job(job_id)
            if job.get("status") != "complete" or not job.get("json"):
                return jsonify(error="Finish the transcript first."), 409
            if keys in {("summary",), ("captions",)} and self.stage_view(job, "translation")["status"] != "complete":
                return jsonify(error="Translate the transcript first."), 409
            if busy(job, *keys):
                return jsonify(error="This step is already running."), 409
        self.queue_stages(job_id, keys, engine)
        return jsonify(id=job_id), 202

    @post("/api/jobs/<job_id>/translate")
    def translate_job(self, job_id):
        return self.start_stage(job_id, "translation", "captions")

    @post("/api/jobs/<job_id>/captions")
    def captions_job(self, job_id):
        """Re-break and re-time the English subtitles, e.g. for a translation made before this step existed."""
        return self.start_stage(job_id, "captions")

    @post("/api/jobs/<job_id>/summarize")
    def summarize_job(self, job_id):
        return self.start_stage(job_id, "summary")

    @post("/api/jobs/<job_id>/english")
    def english_job(self, job_id):
        """Translate, then write the summary and YouTube details: the step you take once the words are right."""
        return self.start_stage(job_id, "translation", "captions", "summary")

    @post("/api/jobs/<job_id>/gujlish")
    def gujlish_job(self, job_id):
        engine = (request.get_json(silent=True) or {}).get("engine", "auto")
        if engine not in {"auto", "gemini"}:
            return jsonify(error="Choose a valid Gujlish engine."), 400
        return self.start_stage(job_id, "gujlish", engine=engine)

    @post("/api/jobs/<job_id>/stop")
    def stop_stage(self, job_id):
        """Stop the Gujlish, or the English and summary. Finished parts are kept, so starting again continues."""
        keys = {"gujlish": ("gujlish",), "english": ("translation", "captions", "summary")}.get(
            (request.get_json(silent=True) or {}).get("stage")
        )
        if not keys:
            return jsonify(error="Choose a step to stop."), 400
        running = []
        with self.lock:
            job = self.site.catalogue.find_job(job_id)
            for key in keys:
                state = job.get(key) or {}
                if state.get("status") == "running":
                    self.stopping[(job_id, key)] = "stop"
                    state["message"] = "Stopping…"
                    if (job_id, key) in self.workers:
                        running.append(self.workers[(job_id, key)])
                elif state.get("status") == "queued":
                    self.tasks.pop((job_id, key), None)
                    job[key] = {"status": "idle", "progress": None, "message": STOPPED}
        for worker in running:
            stop_worker(worker)
        self.site.catalogue.finish_pending(job["run_dir"], set(keys))
        return jsonify(stopped=True)
