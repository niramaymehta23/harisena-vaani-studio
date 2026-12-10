"""Uploads that go from the browser straight to the storage bucket, so a recording does not pass through the website.

The site opens an upload session with Cloud Storage and hands its address to the page. That address is the permission
to write this one object, of this size, for up to a week, and nothing else: the bucket itself stays private. The page
sends the file there, the site can ask how much has arrived, and ends the session when the upload is cancelled.
See https://docs.cloud.google.com/storage/docs/performing-resumable-uploads."""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.parse
import urllib.request

from web.googleapi import GoogleApi

HOST = "https://storage.googleapis.com"
RESUME_INCOMPLETE = 308  # a session's answer while bytes are missing; its Range header says which arrived
CANCELLED = {499, 404, 410}  # a cancelled session's answer, and those for one that has ended already


class Bucket(GoogleApi):
    def __init__(self, name: str, opener=None, clock=time):
        super().__init__(opener, clock)
        self.name = name

    def open_session(self, name: str, size: int, content_type: str, origin: str) -> str:
        """The address to send the object `name` to: exactly `size` bytes, from a page of `origin`."""
        bucket, name = (urllib.parse.quote(part, safe="") for part in (self.name, name))
        headers = {"X-Upload-Content-Length": str(size), "X-Upload-Content-Type": content_type}
        if origin:
            headers["Origin"] = origin  # Cloud Storage then lets that origin's pages read the session's answers
        url = f"{HOST}/upload/storage/v1/b/{bucket}/o?uploadType=resumable&name={name}"
        with self._send("POST", url, {"contentType": content_type}, headers) as response:
            session = response.headers.get("Location") or ""
        if not session.startswith(f"{HOST}/"):  # the page may reach no other address (its Content-Security-Policy)
            raise ValueError("Cloud Storage gave no address to send the recording to")
        return session

    def received(self, session: str, size: int) -> int:
        """How many of the `size` bytes have arrived. Raises OSError when the session has ended or can't be asked."""
        try:
            self._ask(session, "PUT", {"Content-Range": f"bytes */{size}"})
        except urllib.error.HTTPError as error:
            error.close()
            if error.code != RESUME_INCOMPLETE:
                raise
            last = re.fullmatch(r"bytes=0-(\d+)", error.headers.get("Range") or "")
            return int(last[1]) + 1 if last else 0
        return size

    def cancel(self, session: str) -> None:
        try:
            self._ask(session, "DELETE", {})
        except urllib.error.HTTPError as error:
            error.close()
            if error.code not in CANCELLED:
                raise

    def _ask(self, session: str, method: str, headers: dict) -> None:
        """One request about a session. Its address is the permission, so no token goes with it."""
        request = urllib.request.Request(session, data=b"", method=method, headers=headers)
        with self.open(request, timeout=30):
            pass
