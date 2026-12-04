"""An uploaded recording is read by FFmpeg, and a file can be a playlist naming other addresses (HLS). On the hosted
site such an address could be the metadata server, which hands out the site's Google token. FFmpeg opens only
local files for a local playlist, so every way this project reads a recording must stay that way."""

import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from transcriber.speech import align, audio_stream, dictionary
from web.server import probe_audio


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs FFmpeg")
class TestPlaylistsStayLocal(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        self.asked = []
        asked = self.asked

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append(self.path)
                self.send_response(404)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.upload = folder / "talk.wav"  # what an upload is saved as, whatever is in it
        address = f"http://127.0.0.1:{server.server_port}/segment.wav"
        self.upload.write_text(f"#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXTINF:5,\n{address}\n#EXT-X-ENDLIST\n")

    def test_no_reader_fetches_an_address_a_recording_names(self):
        readers = {
            "the upload check": lambda: probe_audio(self.upload),
            "transcription": lambda: subprocess.run(
                audio_stream._command(self.upload, False), capture_output=True, timeout=60
            ),
            "word timing": lambda: align.read_audio(self.upload, 0, 1),
            "a word's audio": lambda: dictionary.clip_audio(self.upload, 0, 1),
        }
        for name, read in readers.items():
            with self.subTest(name):
                try:
                    read()
                except (ValueError, RuntimeError, OSError):
                    pass  # not a recording it can read: as it should be
                self.assertEqual(self.asked, [])
