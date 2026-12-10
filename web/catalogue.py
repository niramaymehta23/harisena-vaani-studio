"""Every run the site knows. Trusted (hosted), it is kept in memory and saved to one file, so a start reads that file
instead of every run folder; otherwise it is read from the folders, which the command line may change."""

import json
import os
import time
from pathlib import Path
from threading import Lock

from flask import abort

import transcriber.files.storage as storage
from transcriber.files.storage import RUN_FILE, run_paths
from transcriber.files.textutil import write_json
from web.names import given_title, summary_title
from web.parts import ACTIVE, HEX_ID, Part
from web.runfiles import (
    LEFTOVER_SECONDS,
    find_transcript,
    leftover,
    marked_deleted,
    outputs,
    paused_message,
    read_run_file,
    relative,
    remove_folder,
    run_id,
    started,
    stopped_at,
    unsettled,
)
from web.workers import STAGES

CATALOGUE_FILE = ".catalogue.json"  # every run, in the transcripts folder (Catalogue)
# A catalogue file of any other version is rebuilt from the run folders. Version 2 added the talks' names.
CATALOGUE_VERSION = 2
WRITE_WAITS = (0.2, 1)  # seconds before a RUN_FILE the storage did not take is written again
# What the catalogue keeps of each run as it is, besides its paths and the fields catalogue_entry() adds.
CATALOGUE_FIELDS = ("name", "model", "mode", "status", "progress", "message", "duration", "processed", "size")
CATALOGUE_FIELDS += ("sha256", "started")


class Catalogue(Part):
    """The runs, their records and their RUN_FILEs."""

    def __init__(self, site):
        super().__init__(site)
        self.meta_lock = Lock()  # RUN_FILE is read, changed and written back from several threads
        self.deleted = set()  # run folders being removed in the background
        # The catalogue is `jobs`, saved after each change of state (not of progress) to one file, so a start reads one
        # file instead of every run folder. Its place is fixed here, so a late background save cannot land elsewhere.
        self.transcripts = storage.TRANSCRIPTS
        self.catalogue_path = self.transcripts / CATALOGUE_FILE
        self.save_lock = Lock()
        self.saving = {"dirty": False, "writing": False}
        self.outputs_lock = Lock()  # one run's stage outputs checked and noted at a time (note_outputs)

    def run_dirs(self, root: Path | None = None, strict: bool = False) -> list[Path]:
        """transcripts/<recording>/<model>/<run>/ folders. Listed level by level, so one deleted in the meantime is
        skipped (Python 3.10's glob fails on it instead). Any other listing error leaves that folder's runs out, or,
        when `strict`, raises OSError: for decisions that must not miss a run."""

        def folders(parent):
            try:
                if strict:  # a folder entry that can't be checked raises here too, instead of reading as "no folder"
                    with os.scandir(parent) as entries:
                        return [Path(entry.path) for entry in entries if entry.is_dir()]
                return [path for path in parent.iterdir() if path.is_dir()]
            except FileNotFoundError:
                return []
            except OSError:
                if strict:
                    raise
                return []

        runs = [
            run for name in folders(root or storage.TRANSCRIPTS) for label in folders(name) for run in folders(label)
        ]
        return [run for run in runs if str(run) not in self.deleted]

    def load_run(self, run_dir: Path) -> dict | None:
        """A job record rebuilt from a run folder: finished, paused, or cut short by a restart. None when there is no
        run, or its RUN_FILE is there but can't be read just now: read without it, a run would lose its name and
        which stored recording it uses (after a merge), and a later merge could remove that recording. None too for
        a folder being removed (mark_deleted)."""
        if marked_deleted(Path(run_dir)):
            return None
        meta = read_run_file(run_dir)
        if meta is None:
            return None
        record = {"id": run_id(run_dir), "run_dir": str(run_dir), "started": started(run_dir)}
        try:
            transcript = find_transcript(run_dir, meta)
            if transcript:
                data = json.loads(transcript.read_text(encoding="utf-8"))
                record.update(name=data["source"], model=data["model"], mode=data.get("mode"))
                record.update(duration=data["duration"], status="complete", progress=100, message="Transcript ready")
                record.update(txt=str(transcript.with_suffix(".txt")), json=str(transcript))
            elif meta.get("source"):
                record.update(name=meta["source"], model=meta["model"], mode=meta.get("mode"))
                checkpoint = run_paths(Path(meta["source"]), meta["model"], run_dir)[3]
                done = json.loads(checkpoint.read_text(encoding="utf-8"))["segments"] if checkpoint.exists() else []
                record.update(duration=meta.get("duration"), processed=done[-1]["end"] if done else 0)
                if record["duration"]:
                    record["progress"] = min(99, round(record["processed"] / record["duration"] * 100))
                if meta.get("paused"):
                    record.update(status="paused", message=paused_message(record))
                else:
                    reason = meta.get("failed") or f"Stopped at {stopped_at(record)} when the server restarted."
                    record.update(status="error", message=reason)
            else:
                return None
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            return None
        # "name" is what you called the file; "recording" points at the stored copy when duplicates were merged.
        recording = storage.RECORDINGS / (meta.get("recording") or record["name"])
        record.update(name=meta.get("name") or record["name"], source=str(recording), sha256=meta.get("sha256"))
        record["size"] = meta.get("size") or (recording.stat().st_size if recording.is_file() else None)
        if self.trusted:
            record.update(done=outputs(record.get("json")), unsettled=unsettled(meta, record["status"]))
        # Its names: the one you gave it, from RUN_FILE, and its summary's (read only when there is a summary).
        summarised = "summary" in record["done"] if self.trusted else bool(record.get("json"))
        record.update(title=given_title(meta), auto_title=summary_title(record["json"]) if summarised else None)
        return record

    def restore(self, job_id: str) -> dict | None:
        """Load a run this server has not seen yet, e.g. one a page opened before a restart. The caller holds the lock.
        A trusted server has every run in its catalogue, so there is nothing to look for."""
        if self.trusted:
            return None
        for run_dir in self.run_dirs():
            if run_id(run_dir) == job_id:
                record = self.load_run(run_dir)
                if record:
                    self.jobs[job_id] = record
                return record
        return None

    def find_job(self, job_id: str) -> dict:
        """The job dict (the caller holds the lock), or 404 for an unknown run. Everyone who may use the site may open
        every run (guard_requests)."""
        job = self.jobs.get(job_id) or (self.restore(job_id) if HEX_ID.fullmatch(job_id) else None)
        if not job:
            abort(404)
        return job

    def all_runs(self) -> list[dict]:
        """Every run, newest first: from the catalogue when trusted, else from disk, loading the ones this server has
        not seen yet."""
        if self.trusted:
            with self.lock:
                return sorted(self.jobs.values(), key=lambda job: os.path.basename(job["run_dir"]), reverse=True)
        found = []
        for run_dir in sorted(self.run_dirs(), key=lambda path: path.name, reverse=True):
            job_id = run_id(run_dir)
            with self.lock:
                job = self.jobs.get(job_id)
            if job is None:
                record = self.load_run(run_dir)
                if not record:
                    continue
                with self.lock:
                    job = self.jobs.setdefault(job_id, record)
            found.append(job)
        return found

    def write_run_file(self, run_dir, meta: dict) -> None:
        """A write the storage did not take is tried again: a GPU job whose name isn't kept is started twice after a
        restart."""
        for wait in (*WRITE_WAITS, None):
            try:
                return write_json(Path(run_dir) / RUN_FILE, meta)
            except OSError:
                if wait is None:
                    raise
                time.sleep(wait)

    def update_meta(self, run_dir, change) -> bool:
        """Read the run's RUN_FILE, let `change` edit it, write it back; False when skipped because the run is being
        deleted, its folder is gone, or its RUN_FILE is there but can't be read just now (written back from nothing,
        it would lose the run's recording, model and pending work). The run's record follows the file (follow_meta),
        and the catalogue is saved when that changed it."""
        with self.meta_lock:
            if str(run_dir) in self.deleted or not Path(run_dir).is_dir():
                return False
            meta = read_run_file(run_dir)
            if meta is None:
                return False
            change(meta)
            self.write_run_file(run_dir, meta)
            changed = self.follow_meta(run_dir, meta)
        if changed:
            self.save_catalogue()
        return True

    def follow_meta(self, run_dir, meta: dict) -> bool:
        """Bring the run's record in line with its RUN_FILE, as just read or written (the caller holds meta_lock, so
        no other change of the file comes in between): the name you gave it and, when trusted, whether a restart
        must look at it. True when the catalogue changed."""
        with self.lock:
            job = self.jobs.get(run_id(run_dir))
            if job is None:
                return False
            before = (job.get("title"), job.get("unsettled"))
            job["title"] = given_title(meta)
            if job["title"] != before[0]:
                self.site.searcher.rename(job["id"])
            if self.trusted:
                job["unsettled"] = unsettled(meta, job.get("status"))
            return self.trusted and (job.get("title"), job.get("unsettled")) != before

    def save_catalogue(self) -> None:
        """Write the catalogue file (trusted only). A save asked for while another is being written is left to that
        writer, which writes once more when it is done: a burst of changes costs two writes, never a queue of them.
        A failed write is retried by the next save; each write holds every run, so none is lost meanwhile."""
        if not self.trusted:
            return
        with self.save_lock:
            self.saving["dirty"] = True
            if self.saving["writing"]:
                return
            self.saving["writing"] = True
        while True:
            with self.save_lock:
                if not self.saving["dirty"]:
                    self.saving["writing"] = False
                    return
                self.saving["dirty"] = False
            try:
                with self.lock:
                    runs = [self.catalogue_entry(job) for job in self.jobs.values()]
                catalogue = {"version": CATALOGUE_VERSION, "runs": runs}
                try:
                    write_json(self.catalogue_path, catalogue)
                except FileNotFoundError:  # a new site has no transcripts folder until its first run
                    self.catalogue_path.parent.mkdir(exist_ok=True)  # not its parents: they are the storage itself
                    write_json(self.catalogue_path, catalogue)
            except BaseException as error:
                with self.save_lock:
                    self.saving.update(dirty=True, writing=False)
                if not isinstance(error, OSError):
                    raise
                print(f"Could not save the talk catalogue ({error}); the next change saves it again.", flush=True)
                return

    def catalogue_entry(self, job: dict) -> dict:
        """What the catalogue keeps of a run: what history and the run's page show without opening its folder, and
        whether recover() has to look at it after a restart. Paths are kept relative to their folders."""
        run_dir = Path(job["run_dir"])
        entry = {key: job[key] for key in CATALOGUE_FIELDS if key in job}
        if entry.get("status") == "complete":
            entry.pop("processed", None)  # as for a finished run read from its folder (load_run)
        entry.update(
            run=relative(run_dir, self.transcripts),
            source=relative(job.get("source"), storage.RECORDINGS),
            txt=relative(job.get("txt"), run_dir),
            json=relative(job.get("json"), run_dir),
            done=list(job.get("done", ())),
            unsettled=bool(job.get("unsettled", True)) or job.get("status") in ACTIVE,
            # Its names, as plain NFC text for search: the one you gave it (also in RUN_FILE) and its summary's.
            title=job.get("title"),
            auto_title=job.get("auto_title"),
        )
        return entry

    def catalogue_record(self, entry: dict) -> dict:
        """A job record from a catalogue entry. Anything malformed raises, and the file is rebuilt."""
        if not isinstance(entry.get("run"), str) or not entry["run"] or not isinstance(entry.get("status"), str):
            raise ValueError("a run without a folder or a status")
        if entry["status"] == "complete" and not (entry.get("txt") and entry.get("json")):
            raise ValueError("a finished run without its transcript")
        if any(not isinstance(entry.get(key), (str, type(None))) for key in ("title", "auto_title")):
            raise ValueError("a name that is not text")
        run_dir = self.transcripts / entry["run"]
        record = {key: entry[key] for key in CATALOGUE_FIELDS if key in entry}
        record.update(id=run_id(run_dir), run_dir=str(run_dir), title=entry.get("title") or None)
        record["auto_title"] = entry.get("auto_title") or None
        record["done"] = tuple(key for key in entry["done"] if key in STAGES)
        record["unsettled"] = bool(entry["unsettled"]) or entry["status"] in ACTIVE  # cut short if it was running
        for key, base in (("source", storage.RECORDINGS), ("txt", run_dir), ("json", run_dir)):
            record[key] = str(base / entry[key]) if entry.get(key) else None
        return record

    def open_catalogue(self) -> bool:
        """Load every run from the catalogue file; True when it could be used. A missing or damaged file, or one of
        another version, is rebuilt from the run folders instead (False). Runs recover() has to look at are read again
        from their folders, as their state may have moved on after the file was saved."""
        try:
            data = json.loads(self.catalogue_path.read_text(encoding="utf-8"))
            if data.get("version") != CATALOGUE_VERSION:
                raise ValueError(f"version {data.get('version')!r}, not {CATALOGUE_VERSION}")
            records = [self.catalogue_record(entry) for entry in data["runs"]]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            print(f"Building the talk catalogue from the run folders ({type(error).__name__}: {error}).", flush=True)
            self.rebuild_catalogue()
            return False
        for record in records:
            if record["unsettled"]:
                record = self.load_run(Path(record["run_dir"]))
                if record is None:
                    continue  # its folder is gone or unreadable; reconcile() adds it back if it is there after all
            with self.lock:
                self.jobs.setdefault(record["id"], record)
        return True

    def rebuild_catalogue(self) -> None:
        """Fill the catalogue by reading every run folder, and save it. Run folders left by uploads whose transcription
        never started are removed on the way."""
        cutoff = time.time() - LEFTOVER_SECONDS
        for run_dir in self.run_dirs(self.transcripts):
            record = self.load_run(run_dir)
            if record:
                with self.lock:
                    self.jobs.setdefault(record["id"], record)
            elif marked_deleted(run_dir) or leftover(run_dir, cutoff):
                remove_folder(run_dir)  # a removal cut short is finished
        self.save_catalogue()

    def note_outputs(self, job: dict) -> tuple[tuple[str, ...], bool]:
        """Check which stage outputs the run has and, when trusted, note them; also whether that changed. One run at a
        time, so two stages ending together cannot each note the other's output as missing."""
        with self.outputs_lock:
            made = outputs(job.get("json"))
            with self.lock:
                changed = job.get("done") != made
                if self.trusted:
                    job["done"] = made
        return made, changed

    def took_in(self, job: dict) -> tuple[str, ...]:
        """The run's files changed under it: a transcript or a stage's output came in. Note which stage outputs it has
        now and drop what is cached of it, both before its new state shows, so no page sees the state without the
        files. Returns the outputs."""
        made = self.note_outputs(job)[0]
        self.site.views.forget(job["run_dir"])
        self.site.searcher.touch(job["id"])
        return made

    def name_from_summary(self, job: dict) -> None:
        """Take the talk's name from its summary, after the summary changed. Only its summary's name: the one you gave
        it is kept apart (in RUN_FILE) and shows first, so this never replaces it."""
        title = (
            summary_title(job["json"]) if job.get("json") and self.site.steps.output_exists(job, "summary") else None
        )
        with self.lock:
            job["auto_title"] = title
        self.site.searcher.rename(job["id"])

    def drop_meta(self, run_dir, *keys):
        self.update_meta(run_dir, lambda meta: [meta.pop(key, None) for key in keys])

    def finish_pending(self, run_dir, keys, progressed=False):
        def change(meta):
            meta["pending"] = [key for key in meta.get("pending", []) if key not in keys]
            if not meta["pending"]:
                del meta["pending"]
            if progressed:
                meta.pop("resumes", None)

        self.update_meta(run_dir, change)
