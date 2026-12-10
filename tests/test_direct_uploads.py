"""Recordings sent from the browser straight to the storage bucket. The site opens an upload session with Cloud Storage
and gives the page its address; the finished file waits in `uploads/`, which the site sees as a folder beside
recordings, and is checked and moved from there. The bucket is a stand-in: no test reaches Google."""

import errno
import json
import os
import time
import unittest
import urllib.error
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from tests.helpers import DeferredExecutor, stop_search_at_end, wait_for_background_check
from tests.test_hosted import SECRET, HostedBase
from web import recordings, uploads
from web.bucket import Bucket
from web.server import create_app
from web.settings import Settings

SESSION = "https://storage.googleapis.com/upload/storage/v1/b/talks/o?uploadType=resumable&upload_id=s"


class FakeBucket:
    """Stands in for web.bucket.Bucket: keeps what it was asked, and the bytes a session has received."""

    def __init__(self, root: Path):
        self.root, self.opened, self.cancelled, self.got = root, [], [], {}
        self.fails = False

    def open_session(self, name, size, content_type, origin):
        if self.fails:
            raise urllib.error.HTTPError(SESSION, 403, "Forbidden", {}, None)
        session = f"{SESSION}{len(self.opened) + 1}"
        self.opened.append({"name": name, "size": size, "type": content_type, "origin": origin, "session": session})
        return session

    def received(self, session, size):
        return self.got.get(session, 0)

    def cancel(self, session):
        self.cancelled.append(session)

    def send(self, data: bytes, index=-1):
        """The browser's side: the whole file arrives, and appears in the bucket under its name."""
        opened = self.opened[index]
        path = self.root / opened["name"]
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
        self.got[opened["session"]] = len(data)
        return path


class DirectBase(HostedBase):
    def app(self, **overrides):
        options = dict(
            hosted=True, secret_key=SECRET, max_upload_mb=5, max_minutes=90, retention_hours=24, allow_gemini=False
        )
        options.update(overrides)
        self.executor = DeferredExecutor()
        self.bucket = FakeBucket(self.root)
        app = create_app(executor=self.executor, settings=Settings(**options), bucket=self.bucket)
        app.config["SESSION_COOKIE_SECURE"] = False
        wait_for_background_check(self, app)
        stop_search_at_end(self, app)
        return app

    def open(self, client, size, **more):
        return client.post("/api/uploads", json={"size": size, "type": "audio/wav", **more})

    def start(self, client, upload_id, name="talk.wav"):
        return client.post("/api/jobs", data={"upload_id": upload_id, "name": name, "model": "flex"})


class TestSendingToTheBucket(DirectBase):
    def test_a_file_sent_to_the_bucket_becomes_a_talk(self):
        audio = self.source.read_bytes()
        app = self.app()
        client = app.test_client()
        opened = client.post(
            "/api/uploads", json={"size": len(audio), "type": "audio/wav"}, headers={"Origin": "http://localhost"}
        )
        self.assertEqual(opened.status_code, 201)
        self.assertEqual(opened.json["url"], self.bucket.opened[0]["session"])
        asked = self.bucket.opened[0]
        self.assertEqual((asked["size"], asked["type"], asked["origin"]), (len(audio), "audio/wav", "http://localhost"))
        self.assertRegex(asked["name"], r"^uploads/[0-9a-f]{32}-[0-9a-f]{32}\.part$")
        waiting = self.bucket.send(audio)
        started = self.start(client, opened.json["id"])
        self.assertEqual(started.status_code, 202, started.json)
        self.assertEqual((self.root / "recordings" / "talk.wav").read_bytes(), audio)
        self.assertFalse(waiting.exists())
        self.assertEqual(len(self.executor.tasks), 1)

    def test_the_file_is_moved_not_copied_through_the_site(self):
        audio = self.source.read_bytes()
        client = self.app().test_client()
        upload_id = self.open(client, len(audio)).json["id"]
        self.bucket.send(audio)
        with patch("web.uploads.shutil.copyfileobj", side_effect=AssertionError("copied")):
            self.assertEqual(self.start(client, upload_id).status_code, 202)

    def test_a_name_already_taken_gets_a_number_and_the_same_audio_is_kept_once(self):
        audio = self.source.read_bytes()
        (self.root / "recordings").mkdir()
        (self.root / "recordings" / "talk.wav").write_bytes(b"another recording")
        client = self.app().test_client()
        for _ in range(2):
            upload_id = self.open(client, len(audio)).json["id"]
            self.bucket.send(audio)
            self.assertEqual(self.start(client, upload_id).status_code, 202)
        kept = sorted(path.name for path in (self.root / "recordings").glob("*.wav"))
        self.assertEqual(kept, ["talk-2.wav", "talk.wav"])
        self.assertEqual((self.root / "recordings" / "talk.wav").read_bytes(), b"another recording")
        self.assertEqual(list((self.root / "uploads").iterdir()), [])

    def test_how_much_arrived_can_be_asked(self):
        client = self.app().test_client()
        upload_id = self.open(client, 1000).json["id"]
        self.bucket.got[self.bucket.opened[0]["session"]] = 400
        self.assertEqual(client.get(f"/api/uploads/{upload_id}").json, {"received": 400, "complete": False})
        self.bucket.got[self.bucket.opened[0]["session"]] = 1000
        self.assertEqual(client.get(f"/api/uploads/{upload_id}").json, {"received": 1000, "complete": True})
        with patch.object(self.bucket, "received", side_effect=OSError("no answer")):
            self.assertEqual(client.get(f"/api/uploads/{upload_id}").status_code, 503)

    def test_an_upload_stays_with_its_browser(self):
        app = self.app()
        phone, laptop = app.test_client(), app.test_client()
        audio = self.source.read_bytes()
        upload_id = self.open(phone, len(audio)).json["id"]
        self.bucket.send(audio)
        self.assertEqual(laptop.get(f"/api/uploads/{upload_id}").status_code, 404)
        self.assertEqual(self.start(laptop, upload_id).status_code, 400)
        self.assertEqual(laptop.delete(f"/api/uploads/{upload_id}").status_code, 200)  # nothing of its own to drop
        self.assertEqual(self.bucket.cancelled, [])
        self.assertEqual(self.start(phone, upload_id).status_code, 202)

    def test_files_opened_at_the_same_moment_all_stay_with_the_browser(self):
        """A page dropped three files on sends its first requests together, and the browser keeps the cookie of
        whichever answer comes last."""
        for password in ("", "jai"):
            with self.subTest(password=password):
                app = self.app(password=password)
                page = app.test_client()
                if password:
                    self.assertEqual(page.post("/login", data={"password": password}).status_code, 302)
                else:
                    self.assertEqual(page.get("/").status_code, 200)
                cookie, opened, kept = page.get_cookie("session").value, [], []
                for _ in range(3):
                    request = app.test_client()  # each sent before the others were answered
                    request.set_cookie("session", cookie)
                    opened.append(self.open(request, 1000).json["id"])
                    kept.append(request.get_cookie("session").value)
                page.set_cookie("session", kept[0])
                for upload_id in opened:
                    self.assertEqual(page.get(f"/api/uploads/{upload_id}").status_code, 200)

    def test_a_recording_removed_while_another_is_looked_up_is_passed_over(self):
        (self.root / "recordings").mkdir()
        (self.root / "recordings" / "kept.wav").write_bytes(self.source.read_bytes())
        gone = self.root / "recordings" / "a gone.wav"
        read = recordings.fingerprint

        def removing(path):
            if path == gone:
                gone.unlink()
                if stale:
                    raise OSError(errno.ESTALE, "Stale file handle")  # as the mounted bucket may put it
            return read(path)

        for stale in (False, True):
            gone.write_bytes(b"deleted with its talk")
            with patch("web.recordings.fingerprint", side_effect=removing):
                self.assertEqual(recordings.fingerprints(), {"kept.wav": read(self.source)})
        with patch("web.recordings.fingerprint", side_effect=OSError("the bucket did not answer")):
            (self.root / "recordings" / "new.wav").write_bytes(b"still there")
            with self.assertRaises(OSError):
                recordings.fingerprints()

    def test_a_file_that_is_not_the_size_it_said_is_turned_down(self):
        client = self.app().test_client()
        for size in (len(self.source.read_bytes()) + 1, 10):
            upload_id = self.open(client, size).json["id"]
            waiting = self.bucket.send(self.source.read_bytes())
            self.assertEqual(self.start(client, upload_id).status_code, 400)
            self.assertFalse(waiting.exists())
        self.assertEqual(list((self.root / "recordings").glob("*.wav")), [])

    def test_the_size_limit_is_said_before_anything_is_sent(self):
        client = self.app(max_upload_mb=1).test_client()
        refused = self.open(client, 1024**2 + 1)
        self.assertEqual(refused.status_code, 413)
        self.assertIn("1 MB", refused.json["error"])
        self.assertEqual(self.bucket.opened, [])

    def test_a_file_that_is_not_audio_is_not_kept(self):
        client = self.app().test_client()
        upload_id = self.open(client, 9).json["id"]
        waiting = self.bucket.send(b"not audio")
        self.assertEqual(self.start(client, upload_id).status_code, 400)
        self.assertFalse(waiting.exists())
        self.assertEqual(list((self.root / "recordings").glob("*.wav")), [])

    def test_a_restart_of_the_site_does_not_lose_a_file_that_arrived(self):
        audio = self.source.read_bytes()
        client = self.app().test_client()
        upload_id = self.open(client, len(audio)).json["id"]
        self.bucket.send(audio)
        cookie = client.get_cookie("session").value
        again = self.app().test_client()
        again.set_cookie("session", cookie)
        self.assertEqual(self.start(again, upload_id).status_code, 202)


class TestFallingBack(DirectBase):
    def pieces(self, client, opened) -> int:
        self.assertEqual((opened.status_code, sorted(opened.json)), (201, ["id"]))  # no address: send it in pieces
        upload_id, data = opened.json["id"], self.source.read_bytes()
        self.assertEqual(client.put(f"/api/uploads/{upload_id}?offset=0", data=data).json["received"], len(data))
        return self.start(client, upload_id).status_code

    def test_without_a_session_the_file_goes_through_the_site(self):
        client = self.app().test_client()
        self.bucket.fails = True
        with patch("builtins.print"):
            self.assertEqual(self.pieces(client, self.open(client, 1000)), 202)

    def test_the_page_can_ask_for_pieces(self):
        client = self.app().test_client()
        self.assertEqual(self.pieces(client, client.post("/api/uploads")), 202)
        self.assertEqual(self.bucket.opened, [])

    def test_a_site_without_a_bucket_works_in_pieces(self):
        app = HostedBase.app(self)
        client = app.test_client()
        self.assertEqual(self.pieces(client, self.open(client, 1000)), 202)
        self.assertNotIn("googleapis", client.get("/").headers["Content-Security-Policy"])


class TestClearingUp(DirectBase):
    def test_a_cancelled_upload_is_ended_and_removed(self):
        client = self.app().test_client()
        upload_id = self.open(client, 9).json["id"]
        waiting = self.bucket.send(b"123456789")
        self.assertEqual(client.delete(f"/api/uploads/{upload_id}").status_code, 200)
        self.assertEqual(self.bucket.cancelled, [self.bucket.opened[0]["session"]])
        self.assertFalse(waiting.exists())
        piece = client.post("/api/uploads").json["id"]
        self.assertEqual(client.delete(f"/api/uploads/{piece}").status_code, 200)
        self.assertEqual(client.put(f"/api/uploads/{piece}?offset=0", data=b"a").status_code, 404)

    def test_files_nobody_claimed_go_after_an_hour(self):
        client = self.app().test_client()
        self.open(client, 9)
        old = self.bucket.send(b"123456789")
        os.utime(old, (time.time() - 3700,) * 2)
        self.open(client, 9)
        new = self.bucket.send(b"123456789")
        self.open(client, 9)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())

    def test_a_browser_keeps_a_few_open_and_its_oldest_makes_way(self):
        client = self.app().test_client()
        for _ in range(uploads.OPEN_UPLOADS_PER_BROWSER + 1):
            self.assertEqual(self.open(client, 1000).status_code, 201)
        self.assertEqual(self.bucket.cancelled, [self.bucket.opened[0]["session"]])

    def test_only_so_many_wait_on_the_site(self):
        app = self.app()
        for _ in range(uploads.OPEN_UPLOADS):
            self.assertEqual(self.open(app.test_client(), 1000).status_code, 201)
        self.assertEqual(self.open(app.test_client(), 1000).status_code, 429)


class TestThePageMayReachTheBucket(DirectBase):
    def test_its_address_is_the_only_one_added(self):
        policy = self.app().test_client().get("/").headers["Content-Security-Policy"]
        self.assertIn("connect-src 'self' https://storage.googleapis.com;", policy)


class TestBucketRequests(unittest.TestCase):
    """What web/bucket.py asks Cloud Storage, and how it reads the answers (Google's "Perform resumable uploads")."""

    def bucket(self, answer):
        self.asked = []

        def opener(request, timeout=None):
            if "metadata" in request.full_url:
                return BytesIO(b'{"access_token": "secret-token", "expires_in": 3600}')
            self.asked.append(request)
            status, headers = answer
            if status >= 300:
                raise urllib.error.HTTPError(request.full_url, status, "", headers, BytesIO(b""))
            response = BytesIO(b"")
            response.headers, response.status = headers, status
            return response

        return Bucket("talks", opener=opener)

    def headers(self) -> dict:
        request = self.asked[0]
        return {name.lower(): value for name, value in (*request.headers.items(), *request.unredirected_hdrs.items())}

    def test_opening_a_session(self):
        bucket = self.bucket((200, {"Location": SESSION}))
        url = bucket.open_session("uploads/a b.part", 1000, "audio/mpeg", "https://site.example")
        self.assertEqual(url, SESSION)
        request, headers = self.asked[0], self.headers()
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(
            request.full_url,
            "https://storage.googleapis.com/upload/storage/v1/b/talks/o?uploadType=resumable&name=uploads%2Fa%20b.part",
        )
        self.assertEqual(headers["origin"], "https://site.example")  # so the browser's own requests are let in
        self.assertEqual(headers["x-upload-content-length"], "1000")
        self.assertEqual(json.loads(request.data), {"contentType": "audio/mpeg"})
        self.assertEqual(headers["authorization"], "Bearer secret-token")

    def test_an_address_anywhere_else_is_not_handed_to_the_page(self):
        for location in (None, "https://elsewhere.example/upload", "https://storage.googleapis.com.example/"):
            with self.subTest(location=location), self.assertRaises(ValueError):
                self.bucket((200, {"Location": location} if location else {})).open_session("a", 1, "audio/mpeg", "")

    def test_how_much_a_session_has_received(self):
        for answer, received in (
            ((308, {"Range": "bytes=0-399"}), 400),
            ((308, {}), 0),
            ((200, {}), 1000),
            ((201, {}), 1000),
        ):
            with self.subTest(answer=answer):
                self.assertEqual(self.bucket(answer).received(SESSION, 1000), received)
                self.assertEqual(self.asked[0].get_method(), "PUT")
                self.assertEqual(self.headers()["content-range"], "bytes */1000")
                self.assertNotIn("authorization", self.headers())  # the address itself is the permission
        with self.assertRaises(OSError):
            self.bucket((404, {})).received(SESSION, 1000)

    def test_cancelling_a_session(self):
        for status in (499, 404, 410):  # Cloud Storage answers 499 when it worked
            self.bucket((status, {})).cancel(SESSION)
            self.assertEqual(self.asked[0].get_method(), "DELETE")


if __name__ == "__main__":
    unittest.main()
