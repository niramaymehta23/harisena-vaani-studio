"""The cost ledger: one small JSON file per paid event, under <data>/usage/costs/<YYYY-MM>/.

A record keeps what was used (tokens, seconds), never a price, so prices are applied when the records are read and a
price change re-prices every record. One file per event, never appended to, because the hosted site's data folder is a
Cloud Storage bucket mounted as a folder, where appends don't work and two writers to one file would overwrite each
other (web/usage.py keeps GPU runs the same way).

Writing a record must never fail the paid call it describes: a failed write prints one warning and is skipped. On the
bucket each file operation is a request to Google, so a record is one plain write (a file that can't be finished is
removed, and a reader skips any it can't read), and a call someone is waiting on (the search box) writes its record
on another thread (`soon`).
"""

from __future__ import annotations

import json
import secrets
import sys
import threading
import time
from contextlib import contextmanager, suppress
from datetime import datetime, timezone
from pathlib import Path

import transcriber.files.storage as storage

VERSION = 1
_made: set[Path] = set()  # month folders this process has made, so each record is one request to the bucket
_local = threading.local()
_writers: set[threading.Thread] = set()  # records being written on other threads (`soon`)
_writing = threading.Lock()


def costs_dir() -> Path:
    return storage.DATA / "usage" / "costs"


def record_failed(service: str, error: BaseException) -> None:
    """Say on stderr that a record couldn't be kept (one line), and carry on."""
    with suppress(Exception):  # noqa: BLE001 - not even a broken stderr may stop the paid work this record describes
        print(f"Warning: could not keep a {service} cost record: {error}", file=sys.stderr, flush=True)


def record(service: str, fields: dict, *, folder: Path | None = None, now: float | None = None) -> Path | None:
    """Write one record, {**fields, "version", "time", "service"}, to a new file named by its UTC time; return its
    path, or None (after one warning on stderr) when it can't be written."""
    now = time.time() if now is None else now
    month = path = None
    try:
        text = json.dumps({**fields, "version": VERSION, "time": now, "service": service}, ensure_ascii=False)
        moment = datetime.fromtimestamp(now, timezone.utc)
        month = Path(folder or costs_dir()) / moment.strftime("%Y-%m")
        if month not in _made:
            month.mkdir(parents=True, exist_ok=True)
            _made.add(month)
        path = month / f"{moment:%Y%m%d-%H%M%S}-{secrets.token_hex(4)}.json"
        path.write_text(text + "\n", encoding="utf-8")
        return path
    except (OSError, TypeError, ValueError, OverflowError, RecursionError) as error:
        if path is not None:
            with suppress(OSError):
                path.unlink(missing_ok=True)  # never leave half a record
        _made.discard(month)  # the folder may have gone: make it again next time
        record_failed(service, error)
        return None


@contextmanager
def soon():
    """Within this block, this thread's records (`keep`) are written on another thread, so a person waiting for the
    call doesn't also wait for its record to reach the bucket."""
    before = getattr(_local, "soon", False)
    _local.soon = True
    try:
        yield
    finally:
        _local.soon = before


def keep(service: str, fields: dict) -> threading.Thread | None:
    """Record a paid call: now, or on another thread inside `soon()` (returned, so a test can wait for it). The folder
    and time are the call's, fixed before the other thread starts."""
    if not getattr(_local, "soon", False):
        record(service, fields)
        return None
    writer = threading.Thread(target=_write_later, args=(service, fields, costs_dir(), time.time()), daemon=True)
    with _writing:
        _writers.add(writer)
    try:
        writer.start()
    except BaseException:
        with _writing:
            _writers.discard(writer)
        raise
    return writer


def _write_later(service: str, fields: dict, folder: Path, now: float) -> None:
    try:
        record(service, fields, folder=folder, now=now)
    finally:
        with _writing:
            _writers.discard(threading.current_thread())


def settle(timeout: float = 5.0) -> None:
    """Wait, up to `timeout` seconds in all, for records still being written on other threads."""
    deadline = time.monotonic() + timeout
    with _writing:
        pending = list(_writers)
    for writer in pending:
        writer.join(max(0.0, deadline - time.monotonic()))


def run_tags(transcript_json: Path) -> dict:
    """{"run", "recording"} for the records of a website run: its folder (relative to the transcripts folder) and the
    recording it came from, so they can be joined to the talk."""
    transcript_json = Path(transcript_json)
    run = transcript_json.parent
    try:
        run_name = run.resolve().relative_to(storage.TRANSCRIPTS.resolve()).as_posix()
    except (OSError, ValueError):
        run_name = run.name
    recording = transcript_json.stem
    try:
        source = json.loads(transcript_json.read_text(encoding="utf-8")).get("source")
        if isinstance(source, str) and source.strip():
            recording = Path(source).name
    except (OSError, ValueError, AttributeError):
        pass
    return {"run": run_name, "recording": recording}
