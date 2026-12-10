"""Waking this website when a GPU job ends, so finished talks get their Gujlish and waiting ones start with every page
closed. Cloud Run switches the website off when nobody is using it, and only a request switches it on again.

Before each GPU job starts, a Cloud Tasks task is booked: one request to /api/wake/<talk>, at the latest time the job can
run to. The job runs the task itself as it ends (scripts/run_job.py), so that time only matters when the job was killed.
Cloud Tasks asks again later until the site answers that the talk is settled. Nothing runs in between, and nothing is
paid for but the site's time while it answers."""

from __future__ import annotations

import hmac
import time
from datetime import datetime, timezone

from flask import jsonify, request

from web.googleapi import TASKS_API, GoogleApi
from web.parts import Part, post
from web.reports import site_crashed

TOKEN_HEADER = "X-Vaani-Wake"
LATE_SECONDS = 120  # how long after a job's time limit its wake-up is booked for
# One answer takes at most both of these, within the 10 minutes Cloud Tasks waits for it.
SETTLE_SECONDS = 60  # for the talk's result to be taken in
HOLD_SECONDS = 480  # and then for the work that only goes on while this site runs: see WakeUps.work_left
CHECK_SECONDS = 0.5


class CloudTasks(GoogleApi):
    """Books requests to this website on one Cloud Tasks queue."""

    def __init__(self, project: str, region: str, queue: str, opener=None, clock=time):
        super().__init__(opener, clock)
        self.queue = f"projects/{project}/locations/{region}/queues/{queue}"

    def book(self, url: str, headers: dict[str, str], at: float) -> str:
        """Book a POST to `url` for `at` (seconds since 1970); returns the task's name."""
        when = datetime.fromtimestamp(int(at), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        ask = {"url": url, "httpMethod": "POST", "headers": headers}
        task = {"scheduleTime": when, "httpRequest": ask}
        return self._call("POST", f"{TASKS_API}/{self.queue}/tasks", {"task": task})["name"]


class WakeUps(Part):
    """Booking the wake-ups, and answering them."""

    def __init__(self, site, tasks=None):
        super().__init__(site)
        if tasks is None and self.settings.wake_queue:
            tasks = CloudTasks(self.settings.project, self.settings.region, self.settings.wake_queue)
        self.tasks = tasks if self.settings.site_url else None

    def headers(self, job_id: str) -> dict[str, str]:
        """What proves a wake-up for this talk was booked here: only this site can make it from its secret key."""
        key = self.site.app.secret_key.encode()
        return {TOKEN_HEADER: hmac.new(key, f"wake {job_id}".encode(), "sha256").hexdigest()}

    def book(self, job_id: str, ends_by: float) -> dict[str, str]:
        """Book the wake-up for a GPU job that ends by then. Returns what the job's environment needs to run it early,
        or nothing when none could be booked: the talk is transcribed all the same, and taken in when a page opens."""
        if self.tasks is None:
            return {}
        url = f"{self.settings.site_url}/api/wake/{job_id}"
        try:
            return {"VAANI_JOB_WAKE": self.tasks.book(url, self.headers(job_id), ends_by + LATE_SECONDS)}
        except (OSError, ValueError, KeyError) as error:
            print(f"Could not book a wake-up for run {job_id} ({error}).", flush=True)
            site_crashed(self.settings, "booking a wake-up", error)  # with a page open nothing else would show it
            return {}

    @post("/api/wake/<job_id>")
    def wake(self, job_id):
        """Cloud Tasks asking the site to take in a talk. It signs in with its own token, checked before any work
        (guard_requests leaves this address to it), and learns nothing but whether to ask again."""
        token = request.headers.get(TOKEN_HEADER, "")
        if not hmac.compare_digest(token.encode(), self.headers(job_id)[TOKEN_HEADER].encode()):
            return jsonify(error="Not a wake-up this site booked."), 403
        self.site.upkeep.recover()
        taken_in = self.wait(
            lambda: not self.site.upkeep.checking() and self.site.transcriptions.settled(job_id), SETTLE_SECONDS
        )
        if taken_in and self.wait(lambda: not self.work_left(), HOLD_SECONDS):
            return jsonify(settled=True)
        # Asked again later, as after any answer but 2xx. Not a 429 or a 5xx: after those Cloud Tasks takes this site
        # for overloaded and slows down every other talk's wake-up too.
        return jsonify(error="Still being worked on."), 409

    def work_left(self) -> bool:
        """Whether something goes on that stops when this site is switched off: a step after transcription, or the start
        of the next talk's GPU job. Once that job runs, its own wake-up brings the site back."""
        return self.site.steps.under_way() or self.site.transcriptions.start_due()

    def wait(self, condition, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while not condition():
            if time.monotonic() >= deadline:
                return False
            time.sleep(CHECK_SECONDS)
        return True
