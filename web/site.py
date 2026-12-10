"""One running site: its talks and the parts that look after them."""

from threading import Lock

from flask import Flask

from web.access import Access
from web.bucket import Bucket
from web.catalogue import Catalogue
from web.cloudjobs import CloudRunJobs
from web.dictionary_pages import DictionaryPages
from web.fixes import Fixes
from web.listening import Listening
from web.searching import Searching
from web.settings import Settings
from web.steps import Steps
from web.talkfiles import VIEW_CACHE_CHARS, ViewCache
from web.talks import Talks
from web.transcriptions import Transcriptions
from web.upkeep import Upkeep
from web.uploads import Uploads
from web.wakeups import WakeUps


class Site:
    """What the parts share (web/parts.py has the order its locks are taken in), and the parts themselves."""

    def __init__(
        self, app: Flask, settings: Settings, executor=None, *, gpu_jobs=None, bucket=None, wake_tasks=None,
        embedder=None, answer_llm=None,
    ):  # fmt: skip
        self.app, self.settings = app, settings
        # Hosted with a GPU job: transcription runs there and this website needs no GPU (web/cloudjobs.py).
        if gpu_jobs is None and settings.gpu_job:
            gpu_jobs = CloudRunJobs(settings.project, settings.region, settings.gpu_job)
        self.gpu_jobs = gpu_jobs
        # Trusted: the folders change only through this server, and through its GPU job, which the server follows to the
        # end. So the server can know every run and every finished talk's files from memory: the catalogue and `views`.
        # A hosted site is trusted. Locally the command line writes to the same folders, so they are read live.
        self.trusted = settings.hosted
        self.jobs: dict[str, dict] = {}  # every run known, by id
        self.lock = Lock()
        # One word fix at a time: each rewrites the transcript files and may save the dictionary. A delete takes it too,
        # so no fix writes into a talk's folder as it goes (see Fixes.unless_deleted).
        self.edit_lock = Lock()
        self.views = ViewCache(VIEW_CACHE_CHARS)

        self.catalogue = Catalogue(self)
        self.steps = Steps(self, executor)
        self.transcriptions = Transcriptions(self, executor)
        self.wakeups = WakeUps(self, wake_tasks)
        self.upkeep = Upkeep(self)
        self.uploads = Uploads(self, bucket or (Bucket(settings.bucket) if settings.bucket else None))
        self.talks = Talks(self)
        self.fixes = Fixes(self)
        self.listening = Listening(self)
        self.dictionary_pages = DictionaryPages(self)
        self.searching = Searching(self, embedder, answer_llm)
        self.access = Access(self)
        self.searcher = self.searching.index()
        self.parts = (
            self.access, self.catalogue, self.upkeep, self.talks, self.uploads, self.transcriptions, self.wakeups,
            self.steps, self.fixes, self.listening, self.dictionary_pages, self.searching,
        )  # fmt: skip
