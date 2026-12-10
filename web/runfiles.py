"""One run's folder: its state file (RUN_FILE), what its files say about it, and removing it safely."""

import hashlib
import json
import os
import shutil
from datetime import datetime
from pathlib import Path

from transcriber.files.storage import RUN_FILE, RUN_STAMP, run_paths
from transcriber.files.textutil import fmt_time
from web.workers import STAGES, stage_output

DELETED_FILE = ".deleted"  # in a run folder being removed, which no start then takes for a run (remove_folder)
LEFTOVER_SECONDS = 3600  # unused recordings and empty run folders younger than this may belong to an upload under way


def run_id(run_dir: Path) -> str:
    """A run's id comes from its folder, so it is the same after a restart and a page opened before one still works."""
    return hashlib.sha256("/".join(Path(run_dir).parts[-3:]).encode()).hexdigest()[:32]


def read_run_file(run_dir: Path) -> dict | None:
    """The run's RUN_FILE: {} for a run from before RUN_FILE, None when it is there but can't be read just now."""
    try:
        meta = json.loads((Path(run_dir) / RUN_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    return meta if isinstance(meta, dict) else None


def read_meta(run_dir: Path) -> dict:
    """The run's RUN_FILE for reading only, {} when it can't be read: never write it back (update_meta does that)."""
    try:
        return json.loads((Path(run_dir) / RUN_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def started(run_dir: Path) -> str | None:
    """When the run began, with the server's time zone, so the browser can show it in yours."""
    try:
        return datetime.strptime(Path(run_dir).name, RUN_STAMP).astimezone().isoformat(timespec="seconds")
    except ValueError:
        return None


def find_transcript(run_dir: Path, meta: dict) -> Path | None:
    """The run's transcript JSON once transcription has finished, else None."""
    if meta.get("source") and meta.get("model"):
        txt, data = run_paths(Path(meta["source"]), meta["model"], run_dir)[:2]
        return data if data.exists() and txt.exists() else None
    # Runs from before RUN_FILE: the transcript has the shortest name, since stage files add to it.
    candidates = [p for p in run_dir.glob("*.json") if not p.name.startswith(".") and p.with_suffix(".txt").exists()]
    for path in sorted(candidates, key=lambda p: len(p.name)):
        try:
            if not json.loads(path.read_text(encoding="utf-8")).get("kind"):
                return path
        except (OSError, ValueError):
            continue
    return None


def stopped_at(job: dict) -> str:
    done, total = job.get("processed") or 0, job.get("duration")
    return f"{fmt_time(done)} of {fmt_time(total)}" if total else fmt_time(done)


def paused_message(job: dict) -> str:
    return f"Paused at {stopped_at(job)}. Resume continues from there."


def unsettled(meta: dict, status: str | None) -> bool:
    """Whether recover() has to look at a run after a restart: steps still to run, a GPU job to follow or end, or a
    transcription that was cut short. `meta` is its RUN_FILE."""
    cut_short = status != "complete" and not meta.get("paused") and not meta.get("failed")
    return bool(meta.get("pending") or meta.get("execution") or cut_short)


def outputs(transcript_json) -> tuple[str, ...]:
    """The stages whose output is on disk for a finished transcript (one file check each)."""
    if not transcript_json:
        return ()
    return tuple(key for key in STAGES if stage_output(transcript_json, key).exists())


def holds_run(run_dir: Path) -> bool:
    """Whether a folder holds a run, judged by its file names alone, so that a file which is there but can't be read
    just now (a passing storage error) still counts: its state file (RUN_FILE), a transcription checkpoint, or a
    transcript (a .json beside a .txt of the same name). Raises OSError when the folder can't be listed.

    A folder without any of these (an upload whose transcription never started, or what a delete cut short left)
    names no recording and has nothing to resume."""
    with os.scandir(run_dir) as entries:
        names = {entry.name for entry in entries}
    return DELETED_FILE not in names and (
        RUN_FILE in names
        or any(name.endswith(".partial.json") for name in names)
        or any(name.endswith(".json") and f"{name[:-5]}.txt" in names for name in names)
    )


def mark_deleted(run_dir: Path) -> None:
    """Mark a run's folder as being removed, before anything in it is: whatever a removal cut short (a restart, a
    storage error) leaves is then never taken for a run, and the next start finishes the removal."""
    try:
        (run_dir / DELETED_FILE).touch()
    except OSError:
        pass  # gone already, or the storage is failing: it is removed all the same


def marked_deleted(run_dir: Path) -> bool:
    return (run_dir / DELETED_FILE).exists()


def remove_folder(run_dir: Path) -> None:
    """Remove a run's folder, marked first (mark_deleted) and with the mark removed last."""
    if not run_dir.is_dir():
        return
    mark_deleted(run_dir)
    try:
        with os.scandir(run_dir) as entries:
            found = [(Path(entry.path), entry.is_dir(follow_symlinks=False)) for entry in entries]
    except OSError:
        found = []
    for path, folder in found:
        if path.name == DELETED_FILE:
            continue
        if folder:
            shutil.rmtree(path, ignore_errors=True)
            continue
        try:
            path.unlink()
        except OSError:
            pass  # left to the rmtree below, as before
    shutil.rmtree(run_dir, ignore_errors=True)


def leftover(run_dir: Path, cutoff: float) -> bool:
    """A run folder made before `cutoff` that holds no run (holds_run): left by an upload whose transcription never
    started, or by a delete cut short. A folder that can't be listed just now is never taken for one."""
    began = started(run_dir)
    if not began or datetime.fromisoformat(began).timestamp() >= cutoff:
        return False
    try:
        return not holds_run(run_dir)
    except OSError:
        return False


def relative(path, base: Path) -> str | None:
    """`path` relative to `base` when it is inside it (so a catalogue survives the storage moving), else as it is."""
    if not path:
        return None
    try:
        return str(Path(path).relative_to(base))
    except ValueError:
        return str(path)
