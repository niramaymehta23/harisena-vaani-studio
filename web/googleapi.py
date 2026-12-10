"""Asking Google's APIs as the service account this site, or its GPU job, runs as: web/cloudjobs.py (the GPU job),
web/wakeups.py (Cloud Tasks) and web/bucket.py (Cloud Storage)."""

from __future__ import annotations

import http.client
import json
import time
import urllib.request
from contextlib import contextmanager

TASKS_API = "https://cloudtasks.googleapis.com/v2"  # also asked by the GPU job (scripts/run_job.py)
TOKEN_URL = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token"


@contextmanager
def asking():
    """An answer cut off part-way is a lost connection to whoever asked, like any other."""
    try:
        yield
    except http.client.HTTPException as error:
        raise ConnectionError(f"Google's answer was cut off ({error!r}).") from error


class GoogleApi:
    def __init__(self, opener=None, clock=time):
        self.open = opener or urllib.request.urlopen
        self.clock = clock
        self._token = ("", 0.0)

    def _auth(self) -> str:
        token, expires = self._token
        if not token or self.clock.time() > expires - 60:
            request = urllib.request.Request(TOKEN_URL, headers={"Metadata-Flavor": "Google"})
            with self.open(request, timeout=10) as response:
                data = json.loads(response.read())
            token, expires = data["access_token"], self.clock.time() + float(data.get("expires_in", 300))
            self._token = (token, expires)
        return token

    def _send(self, method: str, url: str, body: dict | None = None, headers: dict | None = None):
        """The open response. Any answer that is not a success raises urllib's HTTPError."""
        request = urllib.request.Request(
            url,
            data=json.dumps(body).encode() if body is not None else None,
            method=method,
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        with asking():
            # Never on to a redirect's address.
            request.add_unredirected_header("Authorization", f"Bearer {self._auth()}")
            return self.open(request, timeout=30)

    def _call(self, method: str, url: str, body: dict | None = None) -> dict:
        with asking(), self._send(method, url, body) as response:
            return json.loads(response.read() or b"{}")
