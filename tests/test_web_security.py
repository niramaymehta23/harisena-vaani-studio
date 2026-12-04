"""The web server against hostile pages and visitors: other sites' pages, DNS rebinding, edits racing a delete, and
the folder where recordings sent in pieces wait."""

import io
import json
import os
import shutil
import stat
import subprocess
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from threading import Event, Thread
from unittest.mock import patch

from flask import Request

import web.server as server
from tests.test_hosted import HostedBase
from tests.test_web_catalogue import CatalogueBase

ROOT = Path(__file__).resolve().parents[1]
REBOUND = "http://rebind.example:8765"  # a name an attacker points at 127.0.0.1 once their page has loaded


class TestHostNames(HostedBase):
    def test_a_local_site_answers_only_to_its_own_names(self):
        client = self.app(hosted=False).test_client()
        # A page on another name that now resolves to this computer may neither read nor change anything.
        self.assertEqual(client.get("/api/history", base_url=REBOUND).status_code, 400)
        self.assertEqual(client.post("/api/uploads", base_url=REBOUND, headers={"Origin": REBOUND}).status_code, 400)
        self.assertEqual(client.get("/", base_url=REBOUND).status_code, 400)
        for base in ("http://localhost:8765", "http://127.0.0.1:8765", "http://[::1]:8765", "http://LOCALHOST"):
            with self.subTest(base):
                self.assertEqual(client.get("/api/history", base_url=base).status_code, 200)
                same = {"Origin": base.lower()}
                self.assertEqual(client.post("/api/uploads", base_url=base, headers=same).status_code, 201)
        # Another program on this computer, on another port, is another site.
        other = {"Origin": "http://localhost:9999"}
        self.assertEqual(client.post("/api/uploads", base_url="http://localhost:8765", headers=other).status_code, 403)

    def test_a_hosted_site_answers_to_any_name(self):
        client = self.app().test_client()  # Cloud Run's own address, or a domain mapped to it
        site = "https://talks.example.org"
        self.assertEqual(client.get("/api/history", base_url=site).status_code, 200)
        self.assertEqual(client.post("/api/uploads", base_url=site, headers={"Origin": site}).status_code, 201)
        other = {"Origin": "https://other.example"}
        self.assertEqual(client.post("/api/uploads", base_url=site, headers=other).status_code, 403)


class TestLongNames(HostedBase):
    def test_a_long_gujarati_name_is_cut_to_what_file_systems_allow(self):
        """Gujarati takes three bytes a letter, and file systems allow 255 bytes a name, which every file the talk's
        steps write adds to (".gujlish.en.captions.partial.jsonl" and the like)."""
        client = self.app().test_client()
        started = self.start_job(client, name="કિ" * 80 + ".wav")  # 160 letters, 484 bytes
        self.assertEqual(started.status_code, 202, started.json)
        name = client.get(f"/api/jobs/{started.json['id']}").json["name"]
        self.assertLessEqual(len(name.encode()), server.FILENAME_BYTES)
        self.assertTrue(name.endswith("કિ.wav"), name)  # its extension kept, and no letter cut from its mark
        longest = f".{Path(name).stem}-99.gujlish.en.captions.partial.jsonl"
        self.assertLessEqual(len(longest.encode()), 255)

    def test_names_that_fit_are_kept(self):
        for name in ("Satsang 4 April.mp3", "x" * 176 + ".wav", "આજે વાત.m4a"):
            with self.subTest(name):
                self.assertEqual(server.clean_filename(name), name)


class TestOtherSites(HostedBase):
    def test_changes_from_another_site_are_refused_even_without_an_origin(self):
        client = self.app().test_client()
        for fetched_from, status in (("cross-site", 403), ("same-site", 403), ("same-origin", 201), ("none", 201)):
            with self.subTest(fetched_from):
                answer = client.post("/api/uploads", headers={"Sec-Fetch-Site": fetched_from})
                self.assertEqual(answer.status_code, status)
        self.assertEqual(client.get("/api/history", headers={"Sec-Fetch-Site": "cross-site"}).status_code, 200)

    def test_answers_are_not_stored_or_shared_with_other_sites(self):
        client = self.app().test_client()
        for path in ("/", "/api/history", "/api/capabilities", "/health"):
            with self.subTest(path):
                headers = client.get(path).headers
                self.assertEqual(headers["Cross-Origin-Opener-Policy"], "same-origin")
                self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
                if path.startswith("/api/"):
                    self.assertEqual(headers["Cache-Control"], "no-store")


class TestSignIn(HostedBase):
    PASSWORD = "a long shared password"

    def test_wrong_passwords_are_limited_on_the_whole_site(self):
        app = self.app(password=self.PASSWORD)
        limit = app.extensions["asr_sign_in"]
        now = [1000.0]
        limit.clock = lambda: now[0]
        with patch("web.server.time.sleep"):
            for attempt in range(server.SIGN_IN_FAILURES):
                guess = app.test_client().post("/login", data={"password": f"guess {attempt}"})  # any browser
                self.assertEqual(guess.status_code, 401)
            refused = app.test_client().post("/login", data={"password": self.PASSWORD})
            self.assertEqual(refused.status_code, 429)  # not even checked: no more guesses for now
            self.assertIn("Try again", refused.get_data(as_text=True))
            now[0] += server.SIGN_IN_SECONDS
            self.assertEqual(app.test_client().post("/login", data={"password": self.PASSWORD}).status_code, 302)

    def test_signing_out_clears_what_the_page_kept(self):
        client = self.app(password=self.PASSWORD).test_client()
        self.assertEqual(client.post("/login", data={"password": self.PASSWORD}).status_code, 302)
        self.assertIn('"storage"', client.post("/logout").headers["Clear-Site-Data"])

    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_the_page_forgets_its_session_when_signed_out(self):
        """app.js keeps the open talk, the activity log and the last search in sessionStorage."""
        app_js = (ROOT / "web" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("$('sign-out')?.form.addEventListener('submit', forgetSession);", app_js)
        harness = r"""
const src = require('fs').readFileSync(process.argv[1], 'utf8');
const line = name => src.split('\n').find(l => l.startsWith(`const ${name} =`));
let cleared = 0;
const sessionStorage = { clear: () => { cleared++; } }, location = { href: '/' };
eval(line('forgetSession') + line('signedOut').replace('const signedOut', 'globalThis.signedOut'));
const kept = signedOut({ status: 200 });
const ended = signedOut({ status: 401 });
console.log(JSON.stringify({ kept, ended, cleared, href: location.href }));
"""
        result = subprocess.run(
            ["node", "-e", harness, str(ROOT / "web" / "static" / "app.js")],
            capture_output=True, text=True, timeout=30, check=True,
        )  # fmt: skip
        self.assertEqual(json.loads(result.stdout), {"kept": False, "ended": True, "cleared": 1, "href": "/login"})


class TestUploadFolder(HostedBase):
    """Recordings sent in pieces wait in the temporary folder, which other users of the computer share (/tmp)."""

    def folder(self) -> Path:
        return self.root / "tmp" / "vaani-uploads"

    def piece(self, upload_id) -> Path:
        return next(self.folder().glob(f"*-{upload_id}.part"))

    def test_pieces_wait_in_a_folder_only_this_user_can_open(self):
        self.folder().mkdir(parents=True)
        self.folder().chmod(0o777)  # as an older version left it, or anyone could add to it
        client = self.app().test_client()
        upload_id = self.upload(client, b"abc")
        self.assertEqual(stat.S_IMODE(self.folder().stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.piece(upload_id).stat().st_mode) & 0o077, 0)

    def test_a_folder_that_is_a_link_or_someone_elses_is_not_used(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        self.folder().parent.mkdir(parents=True)
        self.folder().symlink_to(elsewhere)  # planted by another user of a shared /tmp
        client = self.app().test_client()
        self.upload(client, b"abc")
        self.assertEqual(list(elsewhere.iterdir()), [])
        self.folder().unlink()
        self.folder().mkdir(mode=0o700)
        with patch("web.server.os.getuid", return_value=os.getuid() + 1):  # the folder is another user's
            client = self.app().test_client()
            self.upload(client, b"abc")
        self.assertEqual(list(self.folder().iterdir()), [])

    def test_a_piece_replaced_by_a_link_is_never_written_or_read_through(self):
        client = self.app().test_client()
        upload_id = self.upload(client, b"abc")
        target = self.root / "target.wav"
        target.write_bytes(self.source.read_bytes())
        piece = self.piece(upload_id)
        piece.unlink()
        piece.symlink_to(target)
        offset = target.stat().st_size  # as if the link were the piece
        self.assertEqual(client.put(f"/api/uploads/{upload_id}?offset={offset}", data=b"abc").status_code, 404)
        self.assertEqual(target.read_bytes(), self.source.read_bytes())
        form = {"upload_id": upload_id, "name": "talk.wav", "model": "flex"}
        self.assertEqual(client.post("/api/jobs", data=form).status_code, 400)
        self.assertEqual(list((self.root / "recordings").glob("*")), [])


class TestUploadLimits(HostedBase):
    """On Cloud Run the temporary folder is memory, so what waits there is limited, per browser and for everyone."""

    def put(self, client, upload_id, data, offset=0):
        return client.put(f"/api/uploads/{upload_id}?offset={offset}", data=data)

    def test_a_browser_keeps_a_few_uploads_open_and_its_oldest_makes_way(self):
        client = self.app().test_client()
        ids = [client.post("/api/uploads").json["id"] for _ in range(server.OPEN_UPLOADS_PER_BROWSER)]
        oldest = next((self.root / "tmp" / "vaani-uploads").glob(f"*-{ids[0]}.part"))
        os.utime(oldest, (time.time() - 60,) * 2)  # e.g. an upload cancelled a minute ago
        self.assertEqual(client.post("/api/uploads").status_code, 201)
        self.assertEqual(self.put(client, ids[0], b"a").status_code, 404)
        for upload_id in ids[1:]:
            self.assertEqual(self.put(client, upload_id, b"a").status_code, 200)

    def test_only_so_many_uploads_wait_on_the_site(self):
        app = self.app()
        for _ in range(server.OPEN_UPLOADS):
            self.assertEqual(app.test_client().post("/api/uploads").status_code, 201)
        refused = app.test_client().post("/api/uploads")  # each a new browser, or one that dropped its cookie
        self.assertEqual(refused.status_code, 429)
        self.assertIn("Try again", refused.json["error"])

    def test_all_uploads_together_stay_within_a_budget(self):
        app = self.app(max_upload_mb=1)  # so two recordings' worth, 2 MB, may wait at once
        piece = b"x" * (900 * 1024)
        for _ in range(2):
            client = app.test_client()
            self.assertEqual(self.put(client, client.post("/api/uploads").json["id"], piece).status_code, 200)
        client = app.test_client()
        upload_id = client.post("/api/uploads").json["id"]
        refused = self.put(client, upload_id, piece)
        self.assertEqual(refused.status_code, 413)
        self.assertIn("Try again", refused.json["error"])
        self.assertEqual(self.put(client, upload_id, b"a").status_code, 404)  # removed: sent again later

    def test_a_piece_sent_twice_at_once_is_added_once(self):
        app = self.app()
        first = app.test_client()
        upload_id = first.post("/api/uploads").json["id"]
        second = app.test_client()
        second.set_cookie("session", first.get_cookie("session").value)  # the same browser, e.g. a retry
        reading, go_on = Event(), Event()
        read = Request.get_data

        def held(request, *args, **kwargs):
            if not reading.is_set():
                reading.set()
                go_on.wait(5)
            return read(request, *args, **kwargs)

        answers = []
        with patch.object(Request, "get_data", held):
            slow = Thread(target=lambda: answers.append(self.put(first, upload_id, b"abc")))
            slow.start()
            self.assertTrue(reading.wait(5))
            answers.append(self.put(second, upload_id, b"abc"))
            go_on.set()
            slow.join(5)
        self.assertEqual(sorted(answer.status_code for answer in answers), [200, 409])
        self.assertEqual(next((self.root / "tmp" / "vaani-uploads").glob("*.part")).read_bytes(), b"abc")


class TestErrorsShown(CatalogueBase):
    # What a Gemini failure prints (transcriber.english.llm.LLMError): Google's answer word for word.
    DETAIL = (
        "HTTP 429 from https://generativelanguage.googleapis.com/v1beta/openai/chat/completions: "
        '{"error": {"message": "Quota exceeded for consumer project_number:000000000000"}}'
    )

    def fail_translation(self, hosted: bool) -> tuple[str, str]:
        """A translation whose Gemini call failed: what its page shows, and what the server logged."""
        self.use_new_storage()
        self.add_talk(1, stages=("gujlish",))
        self.start(hosted=hosted)
        job_id = self.history()[0]["id"]
        with patch.dict("os.environ", {"GEMINI_API_KEY": "g"}):
            self.assertEqual(self.client.post(f"/api/jobs/{job_id}/translate").status_code, 202)
        function, args = self.executor.tasks.pop(0)
        log = io.StringIO()
        with patch("web.server.run_worker", return_value=(1, [f"Error: {self.DETAIL}"])), redirect_stdout(log):
            function(*args)
        return self.open(job_id)["translation"]["message"], log.getvalue()

    def test_a_hosted_site_shows_a_gemini_failure_plainly_and_logs_it_in_full(self):
        shown, logged = self.fail_translation(hosted=True)
        self.assertNotIn("project_number", shown)
        self.assertNotIn("googleapis", shown)
        self.assertIn("Try again", shown)
        self.assertIn(self.DETAIL, logged)

    def test_a_local_site_shows_the_owner_the_detail(self):
        self.assertEqual(self.fail_translation(hosted=False)[0], self.DETAIL)
