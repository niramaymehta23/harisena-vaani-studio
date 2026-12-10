"""The upload server. Transcription runs on a GPU queue, one recording at a time; Gujlish, English and summaries run
on a separate queue, so a translation never waits for a transcription or the reverse.

Each run keeps a small state file in its folder (RUN_FILE). A restarted server still lists every run, opens it by the
same id, and picks up work a restart cut short. Hosted on Cloud Run, the machine can be replaced at any time.

Hosted, the folders sit in a storage bucket where every file check, listing and read is a network request. There the
server keeps a catalogue of every run in memory, saved to one file, and keeps finished talks' files in a memory cache, so
opening the talk list or a finished talk touches no files.

Here the site is only put together. Each part has its own module: web/site.py names them all."""

import os
from datetime import timedelta

from flask import Flask

from web.settings import Settings
from web.site import Site


def create_app(
    *, executor=None, settings: Settings | None = None, gpu_jobs=None, embedder=None, answer_llm=None
) -> Flask:
    """`embedder` and `answer_llm` stand in for Gemini in search (tests); otherwise Gemini is used where allowed."""
    settings = settings or Settings.from_env()
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = int(settings.max_upload_mb * 1024**2) + 1024**2
    app.config.update(
        SECRET_KEY=settings.secret_key or os.urandom(32).hex(),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=settings.hosted,
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    )
    site = Site(app, settings, executor, gpu_jobs, embedder, answer_llm)
    app.extensions["asr_search"] = site.searcher
    app.extensions["asr_jobs"] = site.jobs
    app.extensions["asr_settings"] = settings
    app.extensions["asr_reconcile"] = None  # the thread checking the catalogue against the folders after a start
    app.extensions["asr_sign_in"] = site.access.sign_in
    app.before_request(site.access.guard_requests)
    app.after_request(site.access.secure_headers)
    app.teardown_request(site.transcriptions.free_place)
    app.register_error_handler(413, site.access.too_large)
    for part in site.parts:
        part.add_routes(app)
    return app
