"""Short pieces of a recording: the moment chosen words are said, and a search result's moment."""

import json
import math
from io import BytesIO
from pathlib import Path
from threading import Lock

from flask import jsonify, request, send_file

from transcriber.speech import align
from transcriber.speech.dictionary import clip_audio
from web.parts import Part, get

WORD_PAD = 0.4  # seconds of audio played around words whose times are known (a little of the next word helps)
ROUGH_PAD = 1.0  # and around words whose times are estimated
MOMENT_SECONDS = 30  # audio played for a search result when the page names no end
MOMENT_LIMIT = 45  # and never more


class Listening(Part):
    """Audio of a word or a moment."""

    def __init__(self, site):
        super().__init__(site)
        self.align_lock = Lock()  # one line aligned at a time, on the CPU, with one copy of the model
        self.aligner: dict = {}  # "model": the Aligner (None when it can't load), loaded the first time a word is played
        self.aligned: dict = {}  # word times of lines aligned here, by transcript and line

    def line_word_times(self, transcript_json: Path, segment: dict, recording: Path) -> list[dict] | None:
        """When each word of a transcript line is said: from the caption step's alignment, else by aligning the line
        now (about half a second on the CPU, plus loading the model the first time), else None."""
        saved = align.load_word_times(transcript_json, [segment])[0]
        if saved:
            return saved
        key = json.dumps([str(transcript_json), segment["start"], segment["end"], segment["text"]], ensure_ascii=False)
        with self.align_lock:
            if key not in self.aligned:
                if "model" not in self.aligner:
                    try:
                        self.aligner["model"] = align.Aligner()
                    except (ImportError, OSError, RuntimeError, ValueError):
                        self.aligner["model"] = None
                times = None
                if self.aligner["model"] is not None:
                    start, end = float(segment["start"]), float(segment["end"])
                    try:
                        samples = align.read_audio(recording, start, end)
                        times = self.aligner["model"].align(samples, start, end, segment["text"])
                    except (OSError, RuntimeError, ValueError):
                        times = None
                if len(self.aligned) >= 1000:
                    self.aligned.clear()
                self.aligned[key] = times
            return self.aligned[key]

    @get("/api/jobs/<job_id>/word-audio")
    def word_audio(self, job_id):
        """The moment words [start, end) of a line are said, as a short WAV, so a fix or a dictionary suggestion can
        be judged by ear. When the words can't be timed, their place in the line is estimated and more audio is
        kept around them (the X-Word-Timing header says which)."""
        with self.lock:
            job = dict(self.site.catalogue.find_job(job_id))
        try:
            number, start, end = (int(request.args[name]) for name in ("segment", "start", "end"))
        except (KeyError, ValueError):
            return jsonify(error="Choose the words to play."), 400
        recording = Path(job.get("source") or "")
        if job.get("status") != "complete" or not job.get("json") or not recording.is_file():
            return jsonify(error="The recording isn't available."), 404
        transcript_json = Path(job["json"])
        segments = json.loads(transcript_json.read_text(encoding="utf-8")).get("segments", [])
        segment = segments[number] if 0 <= number < len(segments) else {}
        if not 0 <= start < end <= len(segment.get("text", "").split()):
            return jsonify(error="This part of the transcript has changed. Reload the page and try again."), 409
        times = self.line_word_times(transcript_json, segment, recording)
        exact = times is not None
        if not exact:
            times = align.estimate_times(segment["text"], float(segment["start"]), float(segment["end"]))
        pad = WORD_PAD if exact else ROUGH_PAD
        first, last = max(0.0, round(times[start]["start"] - pad, 3)), round(times[end - 1]["end"] + pad, 3)
        audio = clip_audio(recording, first, last)
        if audio is None:
            return jsonify(error="Could not cut this part of the recording."), 500
        response = send_file(BytesIO(audio), mimetype="audio/wav", download_name="words.wav")
        response.headers["X-Word-Timing"] = "aligned" if exact else "estimated"
        response.headers["Cache-Control"] = "private, max-age=300"
        return response

    @get("/api/jobs/<job_id>/moment")
    def moment_audio(self, job_id):
        """A moment of a finished talk, as a short WAV, for a search result's play button: from `start` to `end`
        seconds, at most MOMENT_LIMIT seconds and never past the talk's end."""
        with self.lock:
            job = dict(self.site.catalogue.find_job(job_id))
        try:
            start = float(request.args["start"])
            end = float(request.args.get("end", start + MOMENT_SECONDS))
        except (KeyError, ValueError):
            return jsonify(error="Choose the moment to play."), 400
        if not (math.isfinite(start) and math.isfinite(end)) or start < 0 or end <= start:
            return jsonify(error="Choose the moment to play."), 400
        recording = Path(job.get("source") or "")
        if job.get("status") != "complete" or not recording.is_file():
            return jsonify(error="The recording isn't available."), 404
        end = min(end, start + MOMENT_LIMIT, float(job.get("duration") or math.inf))
        if end <= start:
            return jsonify(error="This moment is past the end of the talk."), 400
        audio = clip_audio(recording, start, end)
        if audio is None:
            return jsonify(error="Could not cut this part of the recording."), 500
        response = send_file(BytesIO(audio), mimetype="audio/wav", download_name="moment.wav")
        response.headers["Cache-Control"] = "private, max-age=300"
        return response
