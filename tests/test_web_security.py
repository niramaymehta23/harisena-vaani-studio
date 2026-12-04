"""The web server against hostile pages and visitors: other sites' pages, DNS rebinding, edits racing a delete, and
the folder where recordings sent in pieces wait."""

import os
import stat
from pathlib import Path
from unittest.mock import patch

from tests.test_hosted import HostedBase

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
