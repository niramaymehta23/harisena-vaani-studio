"""The site's outside, as one table: every address it answers, what each says to a visitor who is not signed in, and what
each says about a talk that isn't there or a request without its details. Uses only `create_app`, so it holds whatever
the server is made of."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import transcriber.files.storage as storage
from web.server import create_app
from web.settings import Settings

TALK = "0" * 32  # a talk nobody has
WITHOUT_SIGN_IN = {"login": 200, "health": 200, "wake": 403}  # answered to everyone; "static" too
# Every address: methods, endpoint, and the answer to an empty request from someone signed in, about a talk that isn't
# there. An answer is its status and its JSON error, or None where it has none.
NO_TALK = (404, None)
WORDS = "Choose the words to play."
ADDRESSES = [
    ("/", "GET", "index", (200, None)),
    ("/api/ask", "POST", "ask_endpoint", (400, "Type a question.")),
    ("/api/capabilities", "GET", "capabilities", (200, None)),
    ("/api/dictionary", "GET", "dictionary_entries", (200, None)),
    ("/api/dictionary/forget", "POST", "dictionary_forget", NO_TALK),
    ("/api/dictionary/mode", "POST", "dictionary_mode", NO_TALK),
    ("/api/history", "GET", "history", (200, None)),
    ("/api/jobs", "POST", "create_job", (400, "Choose an audio file first.")),
    ("/api/jobs/<job_id>", "GET", "job_status", NO_TALK),
    ("/api/jobs/<job_id>/captions", "POST", "captions_job", NO_TALK),
    ("/api/jobs/<job_id>/changes", "POST", "save_changes", NO_TALK),
    ("/api/jobs/<job_id>/delete", "POST", "delete_job", NO_TALK),
    ("/api/jobs/<job_id>/dismiss", "POST", "dismiss_suggestion", NO_TALK),
    ("/api/jobs/<job_id>/download/<kind>", "GET", "download", NO_TALK),
    ("/api/jobs/<job_id>/edit", "POST", "edit_job", NO_TALK),
    ("/api/jobs/<job_id>/english", "POST", "english_job", NO_TALK),
    ("/api/jobs/<job_id>/gujlish", "POST", "gujlish_job", NO_TALK),
    ("/api/jobs/<job_id>/moment", "GET", "moment_audio", NO_TALK),
    ("/api/jobs/<job_id>/pause", "POST", "pause_job", NO_TALK),
    ("/api/jobs/<job_id>/rename", "POST", "rename_job", (400, "Type a name for this talk.")),
    ("/api/jobs/<job_id>/resume", "POST", "resume_job", NO_TALK),
    ("/api/jobs/<job_id>/retry", "POST", "resume_job", NO_TALK),
    ("/api/jobs/<job_id>/stop", "POST", "stop_stage", (400, "Choose a step to stop.")),
    ("/api/jobs/<job_id>/summarize", "POST", "summarize_job", NO_TALK),
    ("/api/jobs/<job_id>/translate", "POST", "translate_job", NO_TALK),
    ("/api/jobs/<job_id>/word-audio", "GET", "word_audio", NO_TALK),
    ("/api/recordings/<sha>", "GET", "recording_status", (200, None)),
    ("/api/search", "GET", "search_endpoint", (200, None)),
    ("/api/transliterate", "GET", "transliterate_text", (400, None)),
    ("/api/uploads", "POST", "start_upload", (201, None)),
    ("/api/uploads/<upload_id>", "DELETE", "cancel_upload", (200, None)),
    ("/api/uploads/<upload_id>", "GET", "upload_status", NO_TALK),
    ("/api/uploads/<upload_id>", "PUT", "upload_chunk", NO_TALK),
    ("/api/usage", "GET", "gpu_usage", (200, None)),
    ("/api/wake/<job_id>", "POST", "wake", (403, "Not a wake-up this site booked.")),
    ("/health", "GET", "health", (200, None)),
    ("/login", "GET POST", "login", (401, None)),
    ("/logout", "POST", "logout", (302, None)),
    ("/static/<path:filename>", "GET", "static", NO_TALK),
]


class TestSiteShape(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for name in ("DATA", "RECORDINGS", "TRANSCRIPTS"):
            place = root if name == "DATA" else root / name.lower()
            change = patch.object(storage, name, place)
            change.start()
            self.addCleanup(change.stop)
        nowhere = patch("tempfile.gettempdir", return_value=str(root / "tmp"))
        nowhere.start()
        self.addCleanup(nowhere.stop)
        without_gemini = patch.dict(os.environ)
        without_gemini.start()
        self.addCleanup(without_gemini.stop)
        for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
            os.environ.pop(name, None)
        self.app = create_app(settings=Settings(hosted=True, password="pw", secret_key="s" * 32))
        self.addCleanup(self.app.extensions["asr_search"].stop)  # else its worker runs on into the other tests

    def ask(self, client, method: str, rule: str):
        path = rule.replace("<path:filename>", "nothing.js").replace("<job_id>", TALK).replace("<kind>", "txt")
        path = path.replace("<sha>", "f" * 64).replace("<upload_id>", TALK)
        return client.open(path, method=method, base_url="https://localhost")

    def test_every_address_is_where_it_was(self):
        found = [
            (rule.rule, " ".join(sorted(rule.methods - {"HEAD", "OPTIONS"})), rule.endpoint)
            for rule in self.app.url_map.iter_rules()
        ]
        self.assertEqual(sorted(found), sorted(address[:3] for address in ADDRESSES))

    def test_a_visitor_without_the_password_gets_nothing(self):
        for rule, methods, endpoint, _ in ADDRESSES:
            for method in methods.split():
                with self.subTest(rule=rule, method=method):
                    response = self.ask(self.app.test_client(), method, rule)
                    if endpoint == "login" and method == "POST":
                        self.assertEqual(response.status_code, 401)
                    elif endpoint in WITHOUT_SIGN_IN:
                        self.assertEqual(response.status_code, WITHOUT_SIGN_IN[endpoint])
                    elif endpoint == "static":
                        self.assertEqual(response.status_code, 404)
                    elif rule.startswith("/api/"):
                        self.assertEqual(response.status_code, 401)
                        self.assertEqual(response.json, {"error": "Sign in again: your session has ended."})
                    else:
                        self.assertEqual((response.status_code, response.headers["Location"]), (302, "/login"))
                    self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
                    self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    def test_an_empty_request_is_answered_as_before(self):
        for rule, methods, _, expected in ADDRESSES:
            with self.subTest(rule=rule, methods=methods):
                client = self.app.test_client()
                client.post("/login", data={"password": "pw"}, base_url="https://localhost")
                method = methods.split()[-1]
                response = self.ask(client, method, rule)
                said = json.loads(response.data).get("error") if response.is_json and "error" in response.text else None
                self.assertEqual((response.status_code, said), expected)
                if rule.startswith("/api/"):
                    self.assertEqual(response.headers["Cache-Control"], "no-store")


if __name__ == "__main__":
    unittest.main()
