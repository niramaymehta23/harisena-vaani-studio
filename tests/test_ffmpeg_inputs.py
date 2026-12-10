"""An uploaded recording is read by FFmpeg, and a file can be a list naming other files or addresses: an HLS playlist
(an upload may keep the name talk.m3u8) or an FFmpeg concat list. Read as such, an upload would let a visitor hear
another file on the server (word audio and moments send the cut audio back), or make the server fetch an address such
as the metadata server, which hands out the site's Google token. Every way this project reads a recording opens only
local files, as an audio or video container, and FFmpeg never sees the site's secrets."""

import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from transcriber.speech import align, audio_stream, dictionary
from web.uploads import probe_audio


def readers(upload: Path, output: Path) -> dict:
    """Each way the project reads a recording, as a function that returns what it read (or raises)."""
    return {
        "the upload check": lambda: probe_audio(upload),
        "transcription": lambda: subprocess.run(
            audio_stream._command(upload, False), capture_output=True, timeout=60
        ).stdout,
        "word timing": lambda: align.read_audio(upload, 0, 1).size,
        "a word's audio": lambda: dictionary.clip_audio(upload, 0, 1),
        "a saved clip": lambda: dictionary.save_clip(upload, 0, 1, output),
    }


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs FFmpeg")
class TestRecordingsAreReadAsThemselves(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        (self.folder / "recordings").mkdir()
        (self.folder / "elsewhere").mkdir()
        self.output = self.folder / "clip.opus"

    def tone(self, path: Path) -> Path:
        command = ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2"]
        subprocess.run([*command, "-ar", "16000", str(path)], check=True, timeout=60)
        return path

    def assert_nothing_read(self, upload: Path):
        for name, read in readers(upload, self.output).items():
            with self.subTest(name, upload=upload.name):
                try:
                    result = read()
                except (ValueError, RuntimeError, OSError):
                    continue  # not a recording it can read: as it should be
                self.assertFalse(bool(result), f"{name} read another file through {upload.name}")
                self.assertFalse(self.output.exists())

    def test_a_playlist_naming_another_file_on_the_server_is_not_read(self):
        other = self.tone(self.folder / "elsewhere" / "private.wav")
        for kind in ("mp3", "m4a"):
            hidden = other.with_suffix(f".{kind}")
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(other), str(hidden)], check=True)
            upload = self.folder / "recordings" / f"talk-{kind}.m3u8"
            upload.write_text(f"#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXTINF:2,\n{hidden}\n#EXT-X-ENDLIST\n")
            self.assert_nothing_read(upload)

    def test_a_concat_list_naming_another_recording_is_not_read(self):
        self.tone(self.folder / "recordings" / "neighbour.wav")
        upload = self.folder / "recordings" / "talk.wav"
        upload.write_text("ffconcat version 1.0\nfile neighbour.wav\n")
        self.assert_nothing_read(upload)

    def test_no_reader_fetches_an_address_a_recording_names(self):
        asked = []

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
        address = f"http://127.0.0.1:{server.server_port}/segment.mp3"
        for name in ("talk.wav", "talk.m3u8"):
            upload = self.folder / "recordings" / name
            upload.write_text(f"#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXTINF:5,\n{address}\n#EXT-X-ENDLIST\n")
            self.assert_nothing_read(upload)
        self.assertEqual(asked, [])

    def test_the_formats_people_upload_still_read(self):
        tone = self.tone(self.folder / "elsewhere" / "tone.wav")
        for suffix in (
            ".wav",
            ".mp3",
            ".m4a",
            ".opus",
            ".ogg",
            ".flac",
            ".aac",
            ".webm",
            ".mkv",
            ".mp4",
            ".mov",
            ".aiff",
            ".wma",
        ):
            with self.subTest(suffix):
                recording = self.folder / "recordings" / f"talk{suffix}"
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(tone), str(recording)], check=True)
                self.assertAlmostEqual(probe_audio(recording), 2, delta=0.2)
                self.assertTrue(dictionary.clip_audio(recording, 0, 1))


class TestFFmpegSeesNoSecrets(unittest.TestCase):
    SECRETS = {
        "VAANI_ACCESS_PASSWORD": "example-password",
        "VAANI_SECRET_KEY": "example-secret-key-of-thirty-two-characters",
        "GEMINI_API_KEY": "example-gemini-key",
        "GOOGLE_API_KEY": "example-google-key",
    }

    def test_ffmpeg_and_ffprobe_never_see_the_sites_secrets(self):
        environments = []

        def run(command, **options):
            environments.append((command[0], options.get("env")))
            return subprocess.CompletedProcess(command, 1, "" if options.get("text") else b"", b"")

        def popen(command, **options):
            environments.append((command[0], options.get("env")))
            raise OSError("not started in this test")

        upload = Path("talk.wav")
        with patch.dict(os.environ, self.SECRETS), patch("subprocess.run", run), patch("subprocess.Popen", popen):
            with patch.object(audio_stream, "require_ffmpeg", lambda: None):
                for name, read in readers(upload, Path("clip.opus")).items():
                    if name == "transcription":  # this test's own run of the command: audio_chunks runs it below
                        continue
                    try:
                        read()
                    except (ValueError, RuntimeError, OSError):
                        pass
                with self.assertRaises(OSError):
                    next(audio_stream.audio_chunks(upload, chunking="fixed"))
        self.assertEqual(len(environments), 5)
        for program, environment in environments:
            with self.subTest(program):
                self.assertIsNotNone(environment, "inherits the whole environment")
                self.assertFalse(set(self.SECRETS) & set(environment))
                self.assertIn("PATH", environment)


if __name__ == "__main__":
    unittest.main()
