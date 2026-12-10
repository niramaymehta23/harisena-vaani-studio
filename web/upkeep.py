"""Looking after the runs between requests: picking up what a restart cut short, checking the catalogue against the
folders, merging duplicate recordings, and removing what has expired."""

import subprocess
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock, Thread

import transcriber.files.storage as storage
from transcriber.files.storage import RUN_STAMP
from web.names import given_title
from web.parts import ACTIVE, Part
from web.recordings import fingerprints
from web.reports import site_crashed, talk_failed
from web.runfiles import (
    LEFTOVER_SECONDS,
    holds_run,
    leftover,
    mark_deleted,
    marked_deleted,
    read_meta,
    remove_folder,
    run_id,
    unsettled,
)
from web.steps import busy, needs_gemini
from web.workers import STAGES, STOP_GRACE_SECONDS

SWEEP_EVERY_SECONDS = 600
MAX_RESUMES = 3  # restarts in a row after which cut-short work waits for you instead of resuming itself


class Upkeep(Part):
    """The work nobody asks for by hand."""

    def __init__(self, site):
        super().__init__(site)
        self.last_sweep = 0.0
        self.recovered = False
        self.recover_lock = Lock()

    def reconcile(self, root: Path) -> None:
        """After a start from the catalogue file, bring it in line with the run folders, in the background. Then a start
        ends where the old folder scan did even when the file missed something (a save that failed, two versions of
        the site running during a deploy, or an older version run in between): add the runs it lacks and pick up their
        work, refresh the runs it has, drop the runs whose folders are gone, and remove leftover run folders. A folder
        that can't be listed raises OSError before anything changes: a partial listing would drop the runs it missed."""
        cutoff = time.time() - LEFTOVER_SECONDS
        listed = set()
        for run_dir in self.site.catalogue.run_dirs(root, strict=True):
            job_id = run_id(run_dir)
            listed.add(job_id)
            with self.lock:
                job = self.jobs.get(job_id)
            if job is not None:
                self.refresh(job, run_dir)
                continue
            record = self.site.catalogue.load_run(run_dir)
            if record is None:
                if marked_deleted(run_dir) or leftover(run_dir, cutoff):
                    remove_folder(run_dir)  # a removal cut short is finished
                continue
            with self.lock:
                added = (
                    str(run_dir) not in self.site.catalogue.deleted and self.jobs.setdefault(job_id, record) is record
                )
            if added and record["status"] == "complete":
                self.site.searcher.touch(job_id)
            if added and record["unsettled"]:
                self.pick_up(run_dir)  # nobody could see it until now, so nothing else can be doing its work
        with self.lock:
            unlisted = [
                job for job_id, job in self.jobs.items() if job_id not in listed and job["status"] not in ACTIVE
            ]
        # Confirmed one by one: a run made after the listing began is not in it either.
        gone = [job for job in unlisted if not Path(job["run_dir"]).is_dir()]
        with self.lock:
            for job in gone:
                if self.jobs.get(job["id"]) is job:
                    del self.jobs[job["id"]]
        for job in gone:
            self.site.views.forget(job["run_dir"])
            self.site.searcher.forget(job["id"])
        self.site.catalogue.save_catalogue()

    def refresh(self, job: dict, run_dir: Path) -> None:
        """Take in what changed in a known run's folder without this server: the name you gave it, which stage outputs
        it has (and so its summary's name), and work its RUN_FILE says a restart should pick up. A run with work under
        way is left alone."""
        with self.lock:
            if self.jobs.get(job["id"]) is not job or job["status"] in ACTIVE or busy(job, *STAGES):
                return
            settled = not job.get("unsettled")
        with self.site.catalogue.meta_lock:  # so a rename made meanwhile is not undone by the name read before it
            meta = read_meta(run_dir)
            if meta:  # else unreadable for now: keep what the catalogue knows
                with self.lock:
                    renamed = job.get("title") != given_title(meta)
                    job["title"] = given_title(meta)
                if renamed:
                    self.site.searcher.rename(job["id"])
        if job["status"] == "complete" and self.site.catalogue.note_outputs(job)[1]:
            self.site.views.forget(job["run_dir"])
            self.site.searcher.touch(job["id"])
            self.site.catalogue.name_from_summary(job)
        if settled and unsettled(meta, job["status"]):
            with self.lock:
                job["unsettled"] = True
            self.pick_up(run_dir)

    def check_catalogue(self, root: Path) -> None:
        """The background half of a start from the catalogue file: reconcile it, then merge duplicate recordings, which
        must know every run first so that no recording a run uses is taken for unused."""
        try:
            self.reconcile(root)
        except OSError as error:  # the storage did not answer: the catalogue stays as loaded, the next start checks
            print(f"Could not check the talk catalogue against the run folders ({error}).", flush=True)
            return
        self.tidy_recordings()

    def tidy_recordings(self) -> None:
        """merge_recordings() on a hosted site. A storage error leaves everything as it is until the next start."""
        if not self.settings.hosted:
            return
        try:
            self.merge_recordings()
        except OSError as error:  # e.g. a recording removed meanwhile, or a folder that could not be listed
            print(f"Could not merge duplicate recordings ({error}).", flush=True)

    def every_run_known(self) -> bool:
        """Whether every run in the storage is in the catalogue. Checked on a hosted site before a recording is removed,
        so that a run whose folder could not be read just now (a passing storage error) never loses its recording.
        Folders that hold no run (holds_run) don't count. False, saying which folder, when one can't be checked."""
        try:
            listed = self.site.catalogue.run_dirs(strict=True)
            with self.lock:
                unknown = [
                    run
                    for run in listed
                    if run_id(run) not in self.jobs and str(run) not in self.site.catalogue.deleted
                ]
            for run_dir in unknown:
                if holds_run(run_dir):
                    print(f"Recordings kept for now: the run in {run_dir} could not be read.", flush=True)
                    return False
        except OSError as error:
            print(f"Recordings kept for now: the run folders could not all be listed ({error}).", flush=True)
            return False
        return True

    def sweep(self):
        """Delete the talks older than the retention period as a delete does (delete_job, remove_run): one with work
        under way waits for a later sweep, no word fix or RUN_FILE write is under way as its folder goes, and its
        recording goes only once no other talk uses it. Then stored recordings no talk uses, and files of uploads no
        talk was made of, once older than the retention period too."""
        if not self.settings.retention_hours or time.time() - self.last_sweep < SWEEP_EVERY_SECONDS:
            return
        self.last_sweep = time.time()
        cutoff = datetime.now() - timedelta(hours=self.settings.retention_hours)
        expired = []
        for run_dir in self.site.catalogue.run_dirs():
            try:
                if datetime.strptime(run_dir.name, RUN_STAMP) >= cutoff:
                    continue
            except ValueError:
                continue
            with self.lock:
                job = self.jobs.get(run_id(run_dir))
            expired.append(
                job or self.site.catalogue.load_run(run_dir) or {"id": run_id(run_dir), "run_dir": str(run_dir)}
            )
        removing = []
        with self.edit_lock, self.site.catalogue.meta_lock, self.lock:
            for record in expired:
                job_id = record["id"]
                job = self.jobs.get(job_id, record)
                steps = [(job_id, step) for step in ("transcribe", *STAGES)]
                if (
                    job.get("status") in ACTIVE
                    or busy(job, *STAGES)
                    or any(s in self.site.steps.workers or s in self.site.steps.tasks for s in steps)
                ):
                    continue  # work under way: a later sweep removes it
                self.jobs.pop(job_id, None)
                self.site.catalogue.deleted.add(job["run_dir"])
                removing.append(job)
        for job in removing:
            mark_deleted(Path(job["run_dir"]))
            self.site.views.forget(job["run_dir"])
            self.site.searcher.forget(job["id"])
        if removing:
            self.site.catalogue.save_catalogue()
        for job in removing:
            self.remove_run(job, [])
        for folder in [*storage.TRANSCRIPTS.glob("*/*/"), *storage.TRANSCRIPTS.glob("*/")]:
            try:
                folder.rmdir()  # only succeeds once empty
            except OSError:
                pass
        used = {job.get("source") for job in self.site.catalogue.all_runs()}
        # Hosted, kept while a run could not be read: it may use one (as remove_run).
        recordings = storage.RECORDINGS.glob("*") if not self.settings.hosted or self.every_run_known() else []
        uploads = self.site.uploads
        for path in [*recordings, *uploads.upload_folder().glob("*"), *uploads.arrivals().glob("*")]:
            try:
                old = datetime.fromtimestamp(path.stat().st_mtime) < cutoff
            except OSError:
                continue
            if old and path.is_file() and str(path) not in used and not path.name.startswith("."):
                path.unlink(missing_ok=True)

    def merge_recordings(self):
        """Keep one stored copy of each recording. Runs that used a duplicate point at the kept copy instead. Run
        folders left by uploads whose transcription never started, and recordings no run uses, are removed once they
        are LEFTOVER_SECONDS old. Copies an unfinished run still reads from are left alone. A recording is removed only
        while no run uses it, runs made meanwhile included, as this can run alongside requests. (Leftover run folders
        go while the catalogue is built or checked, just before this.)

        Nothing is merged or removed unless every run folder is in the catalogue: a run missing from it (its folder
        could not be read at the start) would lose its recording. It is tried again at the next start."""
        cutoff = time.time() - LEFTOVER_SECONDS

        def unused(path: Path) -> bool:
            with self.lock:
                return all(job.get("source") != str(path) for job in self.jobs.values())

        if not self.every_run_known():
            return
        users = {}
        for job in self.site.catalogue.all_runs():
            users.setdefault(job.get("source"), []).append(job)
        copies = {}
        for name, value in fingerprints().items():
            copies.setdefault(value, []).append(storage.RECORDINGS / name)
        for paths in copies.values():
            if len(paths) < 2 or any(job["status"] != "complete" for p in paths for job in users.get(str(p), [])):
                continue
            keep = max(paths, key=lambda path: (len(users.get(str(path), [])), -path.stat().st_mtime))
            for path in paths:
                if path == keep:
                    continue
                for job in users.pop(str(path), []):
                    self.site.catalogue.update_meta(job["run_dir"], lambda meta: meta.update(recording=keep.name))
                    with self.lock:
                        job["source"] = str(keep)
                    self.site.views.forget(job["run_dir"])
                    users.setdefault(str(keep), []).append(job)
                if unused(path):
                    path.unlink(missing_ok=True)
        for name in fingerprints():
            path = storage.RECORDINGS / name
            try:
                old = path.stat().st_mtime < cutoff
            except FileNotFoundError:
                continue  # removed meanwhile
            if old and str(path) not in users and unused(path):
                path.unlink(missing_ok=True)

    def checking(self) -> bool:
        """Whether the runs are still being checked against their folders after a start (check_catalogue)."""
        thread = self.site.app.extensions["asr_reconcile"]
        return thread is not None and thread.is_alive()

    def recover(self):
        """Once per server start, before the first request from someone who may use the site is answered (it passed
        guard_requests), load the runs (the catalogue, when trusted) and resume the work a restart cut short. Requests
        that arrive meanwhile wait, so none sees the runs half loaded."""
        if self.recovered:
            return
        with self.recover_lock:
            if self.recovered:
                return
            try:
                self.resume_work()
            finally:
                self.recovered = True
                self.site.searcher.start()  # in the background: restores the saved index and catches up with the talks

    def resume_work(self):
        """Resume the work a restart cut short. Hosted sites also merge duplicate recordings.

        A trusted server looks only at the runs its catalogue says need it. When the catalogue came from its file, a
        background thread then checks it against the folders, picks up what it finds, and only then merges."""
        checked = self.trusted and self.site.catalogue.open_catalogue()
        if not checked:
            self.tidy_recordings()
        if self.trusted:
            with self.lock:
                waiting = [Path(job["run_dir"]) for job in self.jobs.values() if job.get("unsettled")]
        else:
            waiting = self.site.catalogue.run_dirs()
        # The talks on the GPU job first, as each holds a place there already; then the others in the order added.
        for run_dir in sorted(waiting, key=lambda run: (not read_meta(run).get("execution"), run.name)):
            self.pick_up(run_dir)
        if self.trusted:
            self.site.catalogue.save_catalogue()
        if checked:
            thread = Thread(
                target=self.check_catalogue, args=(self.site.catalogue.transcripts,), daemon=True, name="asr-reconcile"
            )
            self.site.app.extensions["asr_reconcile"] = thread
            thread.start()

    def pick_up(self, run_dir: Path) -> None:
        """resume_run(), so that one talk it fails on holds up no other: that one is tried again at the next start."""
        try:
            self.resume_run(run_dir)
        except Exception as error:
            traceback.print_exc()
            site_crashed(self.settings, "resuming a talk after a restart", error)

    def resume_run(self, run_dir: Path) -> None:
        """Pick up what a restart cut short in one run, from its RUN_FILE. After MAX_RESUMES restarts in a row it waits
        for you instead, so a recording that brings the server down cannot keep doing so. A talk that only waits for a
        place on the GPU job brings nothing down, so it waits through any number of restarts."""
        meta = read_meta(run_dir)
        execution = meta.get("execution")
        if execution and (meta.get("paused") or meta.get("failed")):
            # Paused or failed, but its GPU job may still be running (this website restarted mid-stop): end it.
            if self.site.transcriptions.gpu_job_running(execution):
                self.site.transcriptions.end_execution(execution, run_dir)
            else:
                self.site.catalogue.drop_meta(run_dir, "execution")
            return
        unfinished = meta.get("source") and not meta.get("paused") and not meta.get("failed")
        if not meta.get("pending") and not unfinished:
            return
        with self.lock:
            job = self.jobs.get(run_id(run_dir)) or self.site.catalogue.restore(run_id(run_dir))
        if not job:
            return
        if execution and job["status"] == "complete":
            # Its GPU job finished while this website was asleep: carry on as if it had just finished here.
            self.site.catalogue.took_in(job)
            self.site.catalogue.drop_meta(run_dir, "execution", "resumes", "failed", "paused")
            if not self.site.steps.output_exists(job, "gujlish"):
                self.site.steps.queue_stages(job["id"], ("gujlish",))
            return
        transcribe = job["status"] == "error"
        if transcribe and execution and self.site.transcriptions.gpu_job_running(execution):
            # Still transcribing on the GPU job: follow it again. Not a restart of the work, so not counted.
            self.site.transcriptions.queue_transcription(job["id"], "Transcribing", following=execution)
            return
        cut_short = meta.get("resumes", 0)
        if transcribe and self.gpu_jobs and not execution and cut_short < MAX_RESUMES:
            self.site.transcriptions.queue_transcription(job["id"], "Queued for transcription")
            return
        pending = [key for key in meta.get("pending", []) if key in STAGES] if job["status"] == "complete" else []
        # The rule a step started by hand keeps (start_stage): Gemini only where it is allowed. A step that may not go
        # on says why.
        off = (
            [key for key in pending if needs_gemini(key, meta.get("engine", "auto"))]
            if not self.site.steps.gemini_ready()
            else []
        )
        if off:
            self.site.catalogue.update_meta(
                run_dir, lambda meta: meta.update(pending=[k for k in meta.get("pending", []) if k not in off])
            )
            with self.lock:
                for key in off:
                    job[key] = {"status": "error", "message": self.site.steps.gemini_off()}
            pending = [key for key in pending if key not in off]
        if not transcribe and not pending:
            return
        if cut_short >= MAX_RESUMES:
            self.give_up(job, run_dir, transcribe, pending)
            return
        self.site.catalogue.update_meta(run_dir, lambda meta: meta.update(resumes=meta.get("resumes", 0) + 1))
        if transcribe:
            self.site.transcriptions.queue_transcription(job["id"], "Continuing after a server restart")
        else:
            self.site.steps.queue_stages(job["id"], pending, meta.get("engine", "auto"))

    def give_up(self, job: dict, run_dir: Path, transcribe: bool, pending: list[str]) -> None:
        """Leave a run's unfinished work until you start it again. Its RUN_FILE says so, so no later restart looks at
        it again."""
        message = "Stopped after several server restarts. Start it again."
        if transcribe:
            message = f"Stopped after {MAX_RESUMES} server restarts in a row. Resume to try again."

        def change(meta):
            meta.pop("pending", None)
            if transcribe:
                meta["failed"] = message

        self.site.catalogue.update_meta(run_dir, change)
        with self.lock:
            if transcribe:
                job["message"] = message
            for key in pending:
                job[key] = {"status": "error", "message": message}
        step = "Transcription" if transcribe else ", ".join(STAGES[key].verb for key in pending)
        talk_failed(self.settings, job["id"], step, message)

    def remove_run(self, job: dict, running: list) -> None:
        """Wait for the run's processes to stop, then delete its folder and, if no other run uses it, its recording."""
        for worker in running:
            try:
                worker.wait(timeout=STOP_GRACE_SECONDS + 5)
            except subprocess.TimeoutExpired:
                pass
        run_dir = Path(job["run_dir"])
        remove_folder(run_dir)
        for folder in (run_dir.parent, run_dir.parent.parent):
            try:
                folder.rmdir()  # only succeeds once empty
            except OSError:
                pass
        recording = Path(job.get("source") or "")
        if recording.is_file() and all(
            other.get("source") != str(recording) for other in self.site.catalogue.all_runs()
        ):
            # Hosted, kept while a run could not be read: it may use it (the next start's merge removes it if not).
            if not self.settings.hosted or self.every_run_known():
                recording.unlink(missing_ok=True)
