"""Adding a recording: the file in pieces or whole, reusing a stored copy of the same audio, and starting its run."""

import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import time
from pathlib import Path
from threading import Lock
from uuid import uuid4

from flask import abort, jsonify, request, session

import transcriber.files.storage as storage
from transcriber.files.storage import RUN_FILE, new_run
from transcriber.files.textutil import write_json
from transcriber.speech.media import INPUT_OPTIONS, ffmpeg_env
from web.names import clean_filename, shown_title, spoken_length
from web.parts import HEX_ID, Part, get, post, put
from web.recordings import FINGERPRINT, fingerprint
from web.recordings import find as find_recording
from web.runfiles import LEFTOVER_SECONDS, run_id, started
from web.transcriptions import BUSY_MESSAGE, GPU_LIMIT_MESSAGE

UPLOAD_CHUNK_BYTES = 8 * 1024**2  # Cloud Run caps a request body at 32 MiB, so large files arrive in pieces
UPLOADS_FOLDER = "vaani-uploads"  # in the temporary folder (local disk, not the mounted bucket): see private_folder
NO_LINKS = getattr(os, "O_NOFOLLOW", 0)  # an open that fails on a link instead of following it
# Cloud Run's temporary folder is memory, so what waits there is limited. A browser sends one recording at a time:
# it keeps at most this many uploads open, its oldest making way (an upload cancelled leaves its pieces behind).
OPEN_UPLOADS_PER_BROWSER = 3
OPEN_UPLOADS = 20  # on the whole site
UPLOADS_BUDGET = 2  # and all of them together at most this many times the upload limit
UPLOADS_FULL = "Too many recordings are being sent to this site just now. Try again in a few minutes."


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
    """A per-browser id kept in the signed session cookie, so that only the browser sending a recording in pieces
    can add to it. Talks themselves are everyone's: on a site with a password, being signed in is the account."""
    if "visitor" not in session:
        session.permanent = True
        session["visitor"] = uuid4().hex
    return hashlib.sha256(session["visitor"].encode()).hexdigest()[:32]


def store_upload(upload, partial, filename) -> tuple[Path, bool, str]:
    """Save an uploaded recording, or reuse the stored copy of the same audio. Returns the file, whether it is
    new, and its fingerprint."""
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
                else:
                    with partial.open("rb") as handle:
                        shutil.copyfileobj(handle, target, 1024**2)
            break
        except FileExistsError:
            source = base.with_name(f"{base.stem}-{suffix}{base.suffix}")
            suffix += 1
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
    """Adding recordings."""

    def __init__(self, site):
        super().__init__(site)
        self.uploads_dir: Path | None = None  # where pieces of uploads wait (upload_folder), made at the first upload
        self.uploads_lock = Lock()
        self.pieces_lock = Lock()  # the waiting pieces are checked and added to one request at a time

    def upload_folder(self) -> Path:
        with self.uploads_lock:
            if self.uploads_dir is None:
                self.uploads_dir = private_folder(Path(tempfile.gettempdir()) / UPLOADS_FOLDER)
            return self.uploads_dir

    def upload_path(self, upload_id: str) -> Path:
        if not HEX_ID.fullmatch(upload_id):
            abort(404)
        return self.upload_folder() / f"{browser_tag()}-{upload_id}.part"

    @post("/api/uploads")
    def start_upload(self):
        if self.settings.hosted:  # said before the file is sent, not after
            with self.lock:
                full = self.site.transcriptions.site_busy()
            if full:
                return jsonify(error=BUSY_MESSAGE), 429
        self.drop_stale_uploads()
        upload_id = uuid4().hex
        mine = f"{browser_tag()}-"
        with self.pieces_lock:
            waiting = sorted(self.waiting_pieces(), key=lambda piece: piece[1])  # oldest first
            own = [path for path, _, _ in waiting if path.name.startswith(mine)]
            for path in own[: max(0, len(own) - OPEN_UPLOADS_PER_BROWSER + 1)]:
                path.unlink(missing_ok=True)
                waiting = [piece for piece in waiting if piece[0] != path]
            if len(waiting) >= OPEN_UPLOADS:
                return jsonify(error=UPLOADS_FULL), 429
            os.close(os.open(self.upload_path(upload_id), os.O_WRONLY | os.O_CREAT | os.O_EXCL | NO_LINKS, 0o600))
        return jsonify(id=upload_id), 201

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
        """Remove pieces of uploads that stopped coming in an hour ago. On Cloud Run this folder is in memory, and the
        retention sweep, which also clears it, is off when recordings are kept."""
        cutoff = time.time() - LEFTOVER_SECONDS
        for path in self.upload_folder().glob("*.part"):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink(missing_ok=True)
            except OSError:
                pass  # finished or removed meanwhile

    @put("/api/uploads/<upload_id>")
    def upload_chunk(self, upload_id):
        """Append one piece. `offset` must equal the bytes received so far, so a resent piece is never doubled."""
        path = self.upload_path(upload_id)
        limit = self.settings.max_upload_mb * 1024**2
        too_large = jsonify(error=f"This file exceeds the {round(self.settings.max_upload_mb)} MB upload limit."), 413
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
            """Turn the request down, removing the file it sent in pieces: to try again, the browser sends it again."""
            if upload_id and not upload and HEX_ID.fullmatch(upload_id):
                self.upload_path(upload_id).unlink(missing_ok=True)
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
        if self.site.transcriptions.gpu_limit_reached():
            return refuse(GPU_LIMIT_MESSAGE.format(hours=self.settings.gpu_hours_per_month), 429)
        if not self.site.transcriptions.take_the_place():
            return refuse(BUSY_MESSAGE, 429)
        partial = self.upload_path(upload_id) if upload_id and not upload else None
        if partial is not None and not plain_file(partial):
            return jsonify(error="The upload did not finish. Please try again."), 400
        storage.RECORDINGS.mkdir(parents=True, exist_ok=True)
        if upload or partial is not None:
            source, new, sha = store_upload(upload, partial, filename)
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
