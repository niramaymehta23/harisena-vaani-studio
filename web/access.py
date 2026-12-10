"""Who may use the site: the password, the checks on every request, and the headers on every answer."""

import hmac
import time
from collections import deque
from threading import Lock
from urllib.parse import urlparse

from flask import abort, jsonify, redirect, render_template, request, session, url_for

from web.bucket import HOST as BUCKET_HOST
from web.parts import Part, get, post, route
from web.uploads import UPLOAD_CHUNK_BYTES, browser_tag

SIGN_IN_FAILURES = 20  # wrong passwords on the whole site (SignInLimit) per this many seconds
SIGN_IN_SECONDS = 15 * 60
# Sent with every response: no framing (clickjacking), no MIME sniffing, and only this site's own scripts, styles,
# fonts and media (the page has no inline script or style; word and moment audio play from blob: URLs). Pages of
# other sites can neither keep a hold on a window of this one nor load its answers into theirs.
SECURITY_HEADERS = {
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; media-src 'self' blob:; object-src 'none'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
}
# The names a local site answers to. A page on any other name pointed at 127.0.0.1 (DNS rebinding) is another site,
# even though the browser treats the answers as its own.
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def host_name(netloc: str) -> str | None:
    """The host of a "host[:port]", in lower case and an IPv6 address without its brackets; None when malformed."""
    try:
        return urlparse(f"//{netloc}").hostname
    except ValueError:
        return None


class SignInLimit:
    """Wrong passwords the whole site allows per `seconds`: past `failures`, no password is checked until the oldest
    of them is that old, so the password can't be guessed at speed. For the whole site, as visitors' addresses can't
    be told apart reliably behind Cloud Run. A browser already signed in stays signed in meanwhile."""

    def __init__(self, failures: int, seconds: float, clock=time.monotonic):
        self.failures, self.seconds, self.clock = failures, seconds, clock
        self.times: deque[float] = deque()
        self.lock = Lock()

    def reached(self) -> bool:
        with self.lock:
            now = self.clock()
            while self.times and now - self.times[0] >= self.seconds:
                self.times.popleft()
            return len(self.times) >= self.failures

    def failed(self) -> None:
        with self.lock:
            self.times.append(self.clock())


class Access(Part):
    """Sign-in, request checks and response headers."""

    def __init__(self, site):
        super().__init__(site)
        self.headers = dict(SECURITY_HEADERS)
        if site.uploads.bucket:  # the page sends recordings there, and reaches no address but that one and this site
            self.headers["Content-Security-Policy"] += f"; connect-src 'self' {BUCKET_HOST};"
        self.sign_in = SignInLimit(SIGN_IN_FAILURES, SIGN_IN_SECONDS)
        # A signed-in browser keeps a mark of the password it signed in with, keyed with the secret key (so the cookie
        # reveals nothing about the password). Changing the password signs every browser out.
        key, password = site.app.secret_key.encode(), self.settings.password.encode()
        self.password_mark = hmac.new(key, password, "sha256").hexdigest()

    def guard_requests(self):
        if not self.settings.hosted and host_name(request.host) not in LOCAL_HOSTS:
            abort(400)  # DNS rebinding: see LOCAL_HOSTS
        # Reject changes asked for by other sites' pages: by the Origin the browser names, or, where it names none,
        # by where it says the request came from.
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if request.headers.get("Origin"):
                if urlparse(request.headers["Origin"]).netloc.lower() != request.host.lower():
                    abort(403)
            if request.headers.get("Sec-Fetch-Site", "same-origin") not in {"same-origin", "none"}:
                abort(403)
        if request.endpoint == "wake":
            return None  # Cloud Tasks, with its own token: the site does nothing for it before that is checked
        if self.settings.password and not self.signed_in():
            if request.endpoint in {"login", "static", "health"}:
                return None  # these need no talks: a visitor without the password does not start the server's work
            if request.path.startswith("/api/"):
                return jsonify(error="Sign in again: your session has ended."), 401
            return redirect(url_for("login"))
        self.site.upkeep.recover()

    def signed_in(self) -> bool:
        mark = session.get("authed")
        return isinstance(mark, str) and hmac.compare_digest(mark, self.password_mark)

    def secure_headers(self, response):
        for name, value in self.headers.items():
            response.headers.setdefault(name, value)
        # Answers about talks are kept by no cache, the browser's included; only short audio says how long it keeps.
        if request.path.startswith("/api/") and "max-age" not in response.headers.get("Cache-Control", ""):
            response.headers["Cache-Control"] = "no-store"
        return response

    @get("/health")  # Cloud Run reserves /healthz
    def health(self):
        return "ok"

    @route("/login", methods=["GET", "POST"])
    def login(self):
        if not self.settings.password:
            return redirect(url_for("index"))
        error = None
        if request.method == "POST":
            if self.sign_in.reached():
                error = "Too many wrong passwords were tried just now. Try again in a few minutes."
                return render_template("login.html", error=error), 429
            if hmac.compare_digest(request.form.get("password", "").encode(), self.settings.password.encode()):
                session.permanent = True
                session["authed"] = self.password_mark
                browser_tag()  # see index
                return redirect(url_for("index"))
            self.sign_in.failed()  # guesses are limited by count on the whole site, without holding one of its threads
            error = "That password is not right."
        return render_template("login.html", error=error), 401 if error else 200

    @post("/logout")
    def logout(self):
        """Sign this browser out: the whole session goes, so the site asks for the password again, and so does what
        the page kept in the browser (the talk open, the activity log, the last search; app.js clears it too)."""
        session.clear()
        response = redirect(url_for("login"))
        response.headers["Clear-Site-Data"] = '"storage"'
        return response

    @get("/")
    def index(self):
        # Made here, before the page asks for anything: two requests at once would each make one, the browser would keep
        # the last, and a file sent under the other would not be found again.
        browser_tag()
        return render_template(
            "index.html",
            hosted=self.settings.hosted,
            has_password=bool(self.settings.password),
            models=self.settings.models,
            max_upload_mb=round(self.settings.max_upload_mb),
            upload_limit=f"{self.settings.max_upload_mb / 1024:g} GB"
            if self.settings.max_upload_mb >= 1024
            else f"{self.settings.max_upload_mb:g} MB",
            max_minutes=round(self.settings.max_minutes),
            retention_hours=round(self.settings.retention_hours),
            chunk_bytes=UPLOAD_CHUNK_BYTES,
        )

    def too_large(self, _error):
        return self.site.uploads.too_large()
