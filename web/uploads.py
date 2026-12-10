"""Adding a recording: its file straight to the storage bucket, in pieces through this site or whole, reusing a stored
copy of the same audio, and starting its run."""

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from uuid import uuid4

from flask import abort, jsonify, request, session

import transcriber.files.storage as storage
from transcriber.files.storage import RUN_FILE, new_run
from transcriber.files.textutil import write_json
from transcriber.speech.media import INPUT_OPTIONS, ffmpeg_env
from web.names import clean_filename, shown_title, spoken_length
from web.parts import HEX_ID, Part, delete, get, post, put
from web.recordings import FINGERPRINT, fingerprint
from web.recordings import find as find_recording
from web.runfiles import LEFTOVER_SECONDS, run_id, started

UPLOAD_CHUNK_BYTES = 8 * 1024**2  # Cloud Run caps a request body at 32 MiB, so large files arrive in pieces
UPLOADS_FOLDER = "vaani-uploads"  # in the temporary folder (local disk, not the mounted bucket): see private_folder
NO_LINKS = getattr(os, "O_NOFOLLOW", 0)  # an open that fails on a link instead of following it
ARRIVALS_FOLDER = "uploads"  # in the storage, beside the recordings: files sent straight to the bucket wait there
# A page sends three recordings at a time. A browser keeps at most this many uploads open (two pages' worth), its oldest
# making way: a page that was closed leaves its uploads behind.
OPEN_UPLOADS_PER_BROWSER = 6
OPEN_UPLOADS = 20  # on the whole site
UPLOADS_BUDGET = 2  # Cloud Run's temporary folder is memory: the most pieces waiting there, in times the upload limit
DIRECT_SECONDS = 6 * 3600  # an upload to the bucket still not finished after this is forgotten
ARRIVAL_SECONDS = 10  # how long a file the bucket says is complete may take to show up in the mounted folder
CONTENT_TYPE = re.compile(r"[\w.+-]{1,60}/[\w.+-]{1,60}", re.ASCII)
UPLOADS_FULL = "Too many recordings are being sent to this site just now. Try again in a few minutes."
NOT_FINISHED = "The upload did not finish. Please try again."


@dataclass
class Direct:
    """One upload going straight to the bucket (web/bucket.py)."""

    size: int
    opened: float
    session: str = ""  # the address it is sent to, once the bucket has given one


def probe_audio(path: Path) -> float | None:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=index:format=duration",
            "-of",
            "json",
            *INPUT_OPTIONS,
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        env=ffmpeg_env(),
    )
    if result.returncode:
        raise ValueError("This file could not be decoded. Choose a supported audio or video file.")
    data = json.loads(result.stdout)
    if not data.get("streams"):
        raise ValueError("This file does not contain an audio track.")
    try:
        duration = float(data.get("format", {}).get("duration", 0))
        return duration if duration > 0 else None
    except (TypeError, ValueError):
        return None


def private_folder(path: Path) -> Path:
    """`path` as a folder only this user can open (mode 0700), made if need be: the temporary folder may be shared with
    the computer's other users, who must not read the recordings waiting there or swap a file for a link to elsewhere.
    A folder already there is used only if it is a real folder (not a link) of this user's, its mode narrowed to 0700
    (an older version left it open to reading). Otherwise a new private folder beside it is used. One process uses the
    folder (`gunicorn --workers 1`, or `python app.py`), so all the pieces of an upload land in the same one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        pass
    info = os.lstat(path)
    if stat.S_ISDIR(info.st_mode) and (not hasattr(os, "getuid") or info.st_uid == os.getuid()):
        if stat.S_IMODE(info.st_mode) != 0o700:
            os.chmod(path, 0o700)
        return path
    print(f"{path} is a link or another user's folder, so uploads wait in a new private folder instead.", flush=True)
    return Path(tempfile.mkdtemp(prefix=f"{path.name}-", dir=path.parent))


def plain_file(path: Path) -> bool:
    """Whether `path` is a file itself, not a link to one (nor anything else)."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def browser_tag() -> str:
    """A per-browser id kept in the signed session cookie, so that only the browser sending a recording can add to it
    and claim it. Made when the page opens (Access.index). Talks themselves are everyone's: on a site with a password,
    being signed in is the account."""
    if "visitor" not in session:
        session.permanent = True
        session["visitor"] = uuid4().hex
    return hashlib.sha256(session["visitor"].encode()).hexdigest()[:32]


def store_upload(upload, partial, filename, arrived=False) -> tuple[Path, bool, str]:
    """Save an uploaded recording, or reuse the stored copy of the same audio. Returns the file, whether it is
    new, and its fingerprint. A file that `arrived` is in the storage already, so it is moved, not copied."""
    if partial is not None:
        sha = fingerprint(partial)
        same = find_recording(sha)
        if same:
            partial.unlink(missing_ok=True)
            return same, False, sha
    source = storage.RECORDINGS / filename
    base = source
    suffix = 2
    while True:
        try:
            with source.open("xb") as target:
                if upload:
                    upload.save(target)
                elif not arrived:
                    with partial.open("rb") as handle:
                        shutil.copyfileobj(handle, target, 1024**2)
            break
        except FileExistsError:
            source = base.with_name(f"{base.stem}-{suffix}{base.suffix}")
            suffix += 1
    if arrived:
        try:
            os.replace(partial, source)  # over the empty file made above, which kept the name for it
        except OSError:
            source.unlink(missing_ok=True)
            raise
        return source, True, sha
    if partial is not None:
        partial.unlink(missing_ok=True)
        return source, True, sha
    sha = fingerprint(source)
    same = find_recording(sha, exclude=source.name)
    if same:
        source.unlink()
        return same, False, sha
    return source, True, sha


class Uploads(Part):
    """Adding recordings. With a bucket the page sends each file straight to it; without one, or when the bucket can't
    be reached, in pieces through this site. Either way the file is named after its browser (browser_tag) and its
    upload, and becomes a talk with POST /api/jobs."""

    def __init__(self, site, bucket=None):
        super().__init__(site)
        self.bucket = bucket
        self.uploads_dir: Path | None = None  # where pieces of uploads wait (upload_folder), made at the first upload
        self.uploads_lock = Lock()
        self.pieces_lock = Lock()  # the waiting uploads are checked and added to one request at a time
        # File name -> an upload going to the bucket. A restart forgets them: a file that has arrived is still found by
        # its name, and one under way starts over.
        self.direct: dict[str, Direct] = {}

    def upload_folder(self) -> Path:
        with self.uploads_lock:
            if self.uploads_dir is None:
                self.uploads_dir = private_folder(Path(tempfile.gettempdir()) / UPLOADS_FOLDER)
            return self.uploads_dir

    def arrivals(self) -> Path:
        """Where the bucket's uploads/ folder is mounted."""
        return storage.RECORDINGS.parent / ARRIVALS_FOLDER

    def file_name(self, upload_id: str) -> str:
        if not HEX_ID.fullmatch(upload_id):
            abort(404)
        return f"{browser_tag()}-{upload_id}.part"

    def upload_path(self, upload_id: str) -> Path:
        return self.upload_folder() / self.file_name(upload_id)

    def too_large(self):
        return jsonify(error=f"This file exceeds the {round(self.settings.max_upload_mb)} MB upload limit."), 413

    @post("/api/uploads")
    def start_upload(self):
        """Open an upload. A page that says the file's size gets an address in the bucket to send it to, when there is
        one; otherwise it sends the file here in pieces."""
        reason = self.site.transcriptions.gpu_limit()
        if reason:  # said before the file is sent, not after
            return jsonify(error=reason), 429
        asked = request.get_json(silent=True)
        size, kind = (asked.get("size"), asked.get("type")) if isinstance(asked, dict) else (None, None)
        direct = self.bucket is not None and type(size) is int and size > 0
        if direct and size > self.settings.max_upload_mb * 1024**2:
            return self.too_large()
        self.drop_stale_uploads()
        upload_id = uuid4().hex
        path = self.upload_path(upload_id)
        with self.pieces_lock:
            ended, full = self.make_room()
            if not full and direct:
                self.direct[path.name] = Direct(size, time.time())
            elif not full:
                self.open_pieces(path)
        self.end_sessions(ended)
        if full:
            return jsonify(error=UPLOADS_FULL), 429
        session = self.open_session(path.name, size, kind) if direct else ""
        if session:
            return jsonify(id=upload_id, url=session), 201
        if direct:
            self.open_pieces(path)
        return jsonify(id=upload_id), 201

    def make_room(self) -> tuple[list[Direct], bool]:
        """Drop this browser's oldest uploads past its share. Returns those that were going to the bucket, for
        end_sessions, and whether the site has no room for one more. The caller holds pieces_lock."""
        mine = f"{browser_tag()}-"
        waiting = [(changed, path.name, path) for path, changed, _ in self.waiting_pieces()]
        waiting += [(upload.opened, name, None) for name, upload in self.direct.items()]
        own = sorted(entry for entry in waiting if entry[1].startswith(mine))
        dropped = own[: max(0, len(own) - OPEN_UPLOADS_PER_BROWSER + 1)]
        for _, _, path in dropped:
            if path:
                path.unlink(missing_ok=True)
        ended = [self.direct.pop(name) for _, name, path in dropped if not path]
        return ended, len(waiting) - len(dropped) >= OPEN_UPLOADS

    @staticmethod
    def open_pieces(path: Path) -> None:
        """The empty file the pieces of an upload are added to."""
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NO_LINKS, 0o600))

    def open_session(self, name: str, size: int, kind) -> str:
        """The bucket's address for the upload `name`, or "" when the bucket gives none: it then goes in pieces."""
        if not isinstance(kind, str) or not CONTENT_TYPE.fullmatch(kind):
            kind = "application/octet-stream"
        try:
            self.arrivals().mkdir(parents=True, exist_ok=True)  # so the mount shows what arrives in it
            address = f"{ARRIVALS_FOLDER}/{name}"
            session = self.bucket.open_session(address, size, kind, request.headers.get("Origin", ""))
        except (OSError, ValueError, KeyError) as error:
            print(f"Could not open an upload to the bucket ({error}); it goes through this site.", flush=True)
            session = ""
        with self.pieces_lock:
            if not session:
                self.direct.pop(name, None)
            elif name in self.direct:  # else it made way for a newer one meanwhile
                self.direct[name].session = session
        return session

    def end_sessions(self, uploads: list[Direct]) -> None:
        """End uploads to the bucket nobody waits for any more. One that can't be ended just expires, unfinished."""
        for upload in uploads:
            if upload.session:
                try:
                    self.bucket.cancel(upload.session)
                except OSError:
                    pass

    def waiting_pieces(self) -> list[tuple[Path, float, int]]:
        """The pieces of uploads waiting: each file, when it was last added to, and its size."""
        found = []
        for path in self.upload_folder().glob("*.part"):
            try:
                info = os.lstat(path)
            except OSError:
                continue  # finished or removed meanwhile
            found.append((path, info.st_mtime, info.st_size))
        return found

    def drop_stale_uploads(self) -> None:
        """Remove the files of uploads that stopped coming in, or arrived and were never claimed, an hour ago. On Cloud
        Run the pieces are in memory, and the retention sweep, which also clears both folders, is off when recordings
        are kept."""
        now = time.time()
        for path in [*self.upload_folder().glob("*.part"), *self.arrivals().glob("*.part")]:
            try:
                if path.stat().st_mtime < now - LEFTOVER_SECONDS:
                    path.unlink(missing_ok=True)
            except OSError:
                pass  # finished or removed meanwhile
        with self.pieces_lock:
            old = [name for name, upload in self.direct.items() if upload.opened < now - DIRECT_SECONDS]
            ended = [self.direct.pop(name) for name in old]
        self.end_sessions(ended)

    @get("/api/uploads/<upload_id>")
    def upload_status(self, upload_id):
        """How much of a file sent to the bucket has arrived, so after a lost connection the page sends only the rest."""
        name = self.file_name(upload_id)
        upload, path = self.direct.get(name), self.arrivals() / name
        if upload and upload.session:
            try:
                received = self.bucket.received(upload.session, upload.size)
                return jsonify(received=received, complete=received == upload.size)
            except OSError as error:
                print(f"Could not ask the bucket about an upload ({error}).", flush=True)
        if plain_file(path):
            return jsonify(received=path.stat().st_size, complete=True)
        if upload:
            return jsonify(error="The upload could not be checked just now. Try again."), 503
        abort(404)

    @delete("/api/uploads/<upload_id>")
    def cancel_upload(self, upload_id):
        self.discard(upload_id)
        return jsonify(removed=True)

    def discard(self, upload_id: str) -> None:
        """Drop an upload of this browser, whatever has arrived of it."""
        name = self.file_name(upload_id)
        with self.pieces_lock:
            upload = self.direct.pop(name, None)
        self.end_sessions([upload] if upload else [])
        for folder in (self.upload_folder(), self.arrivals()):
            (folder / name).unlink(missing_ok=True)

    def arrived(self, name: str) -> Path | None:
        """The file sent to the bucket as `name`, once all of it is there. The mount can take a few seconds to show a
        file it was asked about just before it arrived."""
        path, upload = self.arrivals() / name, self.direct.get(name)
        deadline = time.monotonic() + ARRIVAL_SECONDS
        while not plain_file(path):
            if not upload or not upload.session or time.monotonic() >= deadline:
                return None
            try:
                if self.bucket.received(upload.session, upload.size) < upload.size:
                    return None
            except OSError:
                return None
            time.sleep(1)
        return path if not upload or path.stat().st_size == upload.size else None

    @put("/api/uploads/<upload_id>")
    def upload_chunk(self, upload_id):
        """Append one piece. `offset` must equal the bytes received so far, so a resent piece is never doubled."""
        path = self.upload_path(upload_id)
        limit = self.settings.max_upload_mb * 1024**2
        too_large = self.too_large()
        if (request.content_length or 0) > UPLOAD_CHUNK_BYTES:  # said before it is read
            path.unlink(missing_ok=True)
            return too_large
        data = request.get_data(cache=False)  # read before the lock: a slow sender holds up no one else
        with self.pieces_lock:  # so two copies of a piece sent at once are both checked against the same offset
            try:
                handle = os.fdopen(os.open(path, os.O_WRONLY | os.O_APPEND | NO_LINKS), "ab")
            except OSError:  # not there, or a link
                abort(404)
            with handle:
                if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                    abort(404)
                size = os.fstat(handle.fileno()).st_size
                offset = request.args.get("offset", type=int)
                if offset != size:
                    return jsonify(error="Upload out of order.", received=size), 409
                if len(data) > UPLOAD_CHUNK_BYTES or size + len(data) > limit:
                    path.unlink(missing_ok=True)
                    return too_large
                if sum(piece[2] for piece in self.waiting_pieces()) + len(data) > UPLOADS_BUDGET * limit:
                    path.unlink(missing_ok=True)  # sent again later, from the start
                    return jsonify(error=UPLOADS_FULL), 413
                handle.write(data)
        return jsonify(received=size + len(data))

    @get("/api/recordings/<sha>")
    def recording_status(self, sha):
        """Whether this audio is stored already (so it need not be uploaded), and the runs of it."""
        stored = find_recording(sha) if FINGERPRINT.fullmatch(sha) else None
        runs = []
        for job in self.site.catalogue.all_runs():
            with self.lock:
                if stored and (job.get("sha256") == sha or job.get("source") == str(stored)):
                    runs.append({key: job.get(key) for key in ("id", "name", "started", "status")})
                    runs[-1]["title"] = shown_title(job)[0]
        return jsonify(stored=stored is not None, runs=runs)

    @post("/api/jobs")
    def create_job(self):
        self.site.upkeep.sweep()
        model, mode = request.form.get("model", self.settings.models[0]), request.form.get("mode", "mixed")
        upload, upload_id = request.files.get("audio"), request.form.get("upload_id")

        def refuse(message, status=400):
            """Turn the request down, removing the file it sent: to try again, the browser sends it again."""
            if upload_id and not upload and HEX_ID.fullmatch(upload_id):
                self.discard(upload_id)
            return jsonify(error=message), status

        known = request.form.get("fingerprint", "")  # a recording already stored: nothing was uploaded
        name = upload.filename if upload else request.form.get("name", "")
        if model not in self.settings.models or mode not in {"mixed", "native"}:
            return refuse("Choose a valid model and output mode.")
        if not (upload or upload_id or known) or not name:
            return refuse("Choose an audio file first.")
        filename = clean_filename(name)
        if not filename:
            return refuse("Choose a file with a valid filename.")
        reason = self.site.transcriptions.gpu_limit()
        if reason:
            return refuse(reason, 429)
        partial, arrived = self.upload_path(upload_id) if upload_id and not upload else None, False
        if partial is not None and not plain_file(partial):
            name, arrived = partial.name, True
            partial = self.arrived(name)
            if partial is None:
                return refuse(NOT_FINISHED)
            with self.pieces_lock:
                self.direct.pop(name, None)  # all of it is here, and it becomes a talk now
        storage.RECORDINGS.mkdir(parents=True, exist_ok=True)
        if upload or partial is not None:
            source, new, sha = store_upload(upload, partial, filename, arrived)
        else:
            source, new, sha = find_recording(known) if FINGERPRINT.fullmatch(known) else None, False, known
            if source is None:
                return jsonify(error="This recording is not stored here yet.", upload=True), 409
        try:
            duration = probe_audio(source)
            if self.settings.max_minutes and duration and duration > self.settings.max_minutes * 60:
                raise ValueError(
                    f"This recording is {spoken_length(duration)} long, and recordings up to "
                    f"{round(self.settings.max_minutes)} minutes are accepted here. Split it into shorter parts to "
                    "transcribe it."
                )
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            if new:
                source.unlink(missing_ok=True)
            return jsonify(error=str(error)), 400
        run_dir = new_run(source, model, mode)
        size = source.stat().st_size
        meta = {"source": source.name, "name": filename, "model": model, "mode": mode, "duration": duration}
        write_json(run_dir / RUN_FILE, {**meta, "size": size, "sha256": sha})
        job_id = run_id(run_dir)
        with self.lock:
            self.jobs[job_id] = {
                "id": job_id,
                "name": filename,
                "sha256": sha,
                "model": model,
                "mode": mode,
                "status": "queued",
                "progress": 0,
                "duration": duration,
                "processed": 0,
                "message": "Queued for transcription",
                "source": str(source),
                "run_dir": str(run_dir),
                "size": size,
                "started": started(run_dir),
                "title": None,
                "auto_title": None,
            }
            if self.trusted:
                self.jobs[job_id].update(done=(), unsettled=True)
        self.site.catalogue.save_catalogue()
        self.site.transcriptions.queue_transcription(job_id, "Queued for transcription")
        return jsonify(id=job_id), 202
