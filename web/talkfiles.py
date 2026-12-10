"""A finished talk's files as its page shows them, and the memory cache that keeps them."""

import json
import os
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from pathlib import Path
from threading import Lock

from transcriber.english.captions import captions_match
from transcriber.files.storage import stage_paths
from transcriber.speech.edits import gujlish_from
from web import undo
from web.search import service as search_service

# Characters of finished talks' files kept in memory; parsed, they take about twice that in bytes (Nov 2026 talks).
VIEW_CACHE_CHARS = 64 * 1024**2
READER_THREADS = "talk-files"  # the name of the threads that read a talk's files (side_by_side)


class ViewCache:
    """Finished talks' files (talk_files), least recently used dropped first once they pass `budget` characters.

    Each talk has a generation, raised whenever the talk changes. A load passes the generation it started at to put(),
    which keeps the files only if nothing changed meanwhile: otherwise they may be from before the change."""

    def __init__(self, budget: int):
        self.budget, self.used = budget, 0
        self.entries: OrderedDict[str, dict] = OrderedDict()
        # One number per talk that ever changed while this server ran, so it grows only as fast as the catalogue.
        self.generations: dict[str, int] = {}
        self.lock = Lock()

    def get(self, key: str) -> tuple[dict | None, int]:
        """The talk's cached files (or None) and its generation, for put() after loading them."""
        with self.lock:
            files = self.entries.get(key)
            if files is not None:
                self.entries.move_to_end(key)
            return files, self.generations.get(key, 0)

    def put(self, key: str, generation: int, files: dict) -> None:
        with self.lock:
            if self.generations.get(key, 0) != generation or files["size"] > self.budget:
                return
            self._drop(key)
            self.entries[key] = files
            self.used += files["size"]
            while self.used > self.budget:
                self._drop(next(iter(self.entries)))

    def forget(self, key: str) -> None:
        self.swap(key, -1, None)

    def swap(self, key: str, generation: int, files: dict | None) -> None:
        """The talk changed: raise its generation, and keep `files` (new, never the cached dict changed in place, as
        requests may be reading it) as its files if it was still at `generation`, so nothing else changed it since
        they were made. Otherwise, or with None, it is dropped, to be read again."""
        with self.lock:
            current = self.generations.get(key, 0)
            self.generations[key] = current + 1
            self._drop(key)
            if files is None or current != generation or files["size"] > self.budget:
                return
            self.entries[key] = files
            self.used += files["size"]
            while self.used > self.budget:
                self._drop(next(iter(self.entries)))

    def _drop(self, key: str) -> None:
        files = self.entries.pop(key, None)
        if files is not None:
            self.used -= files["size"]


def read_if_there(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError):  # ValueError: not UTF-8
        return None


def view_segments(segments: list[dict]) -> list[dict]:
    """A transcript's segments as its page shows them."""
    return [
        {
            "start": s["start"],
            "end": s["end"],
            "text": s.get("text", ""),
            "fixes": s.get("fixes", []),
            "suggestions": s.get("suggestions", []),
        }
        for s in segments
    ]


def talk_rev(transcript_json: Path, with_gujlish: bool) -> str:
    """rev_of the talk's files as they are now."""
    paths = [transcript_json, stage_paths(transcript_json)["gujlish_json"]] if with_gujlish else [transcript_json]
    stamps = []
    for path in paths:
        try:
            stamps.append(path.stat())
        except FileNotFoundError:
            pass
    return rev_of(stamps)


def rev_of(stamps: list[os.stat_result]) -> str:
    """When the transcript (and its Gujlish) were last written, for the page to tell a newer version."""
    return "-".join(str(stamp.st_mtime_ns) for stamp in stamps)


def read_file(path: Path) -> tuple[str, os.stat_result]:
    """The file's text, and the size and times of the version it was read from."""
    with path.open(encoding="utf-8") as file:
        return file.read(), os.fstat(file.fileno())


def side_by_side(asks: dict) -> dict[str, Future]:
    """Calls every function in `asks` at the same time, and returns when all have ended: result() then gives what one
    returned, or raises its error. Hosted, each file takes several requests to the storage bucket, a third of a second
    in all, so a talk's files read one after another take seconds."""
    with ThreadPoolExecutor(len(asks), thread_name_prefix=READER_THREADS) as readers:
        return {name: readers.submit(ask) for name, ask in asks.items()}


# What the page needs of each stage's output (stage_paths).
STAGE_FILES = {
    "gujlish": ("gujlish_json", "gujlish_txt"),
    "translation": ("translation_txt", "translation_json"),
    "captions": ("captions_json",),
    "summary": ("summary_md", "youtube_json"),
}


def talk_files(job: dict, made) -> dict:
    """Everything a finished talk's page shows from its files, read once: the transcript, and the outputs of the stages
    in `made` (no others are read). `size` counts the characters read, for the cache."""
    asks = {"txt": partial(read_file, Path(job["txt"]))}
    if job.get("json"):
        transcript_json = Path(job["json"])
        paths = stage_paths(transcript_json)
        asks["json"] = partial(read_file, transcript_json)
        # A fix saved between these two reads can show without its undo, until the next answer: views keeps neither.
        asks["history"] = partial(undo.read_history, transcript_json)
        asks.update({name: partial(read_file, paths[name]) for stage in made for name in STAGE_FILES[stage]})
        if "summary" in made:  # only the time of English that is being made again: a summary from before it is old
            asks.setdefault("translation_json", lambda: (None, paths["translation_json"].stat()))
    asked, sizes = side_by_side(asks), []

    def text(name: str) -> str:
        content = asked[name].result()[0]
        sizes.append(len(content))
        return content

    def optional(name: str) -> tuple[str, os.stat_result] | tuple[None, None]:
        try:
            return asked[name].result()
        except FileNotFoundError:
            return None, None

    files = {"text": text("txt"), "translation_text": None, "english": {}, "captions_current": False}
    files.update(summary=None, cacheable=True)
    if not job.get("json"):
        files["size"] = sum(sizes)
        return files
    segments = json.loads(text("json")).get("segments", [])
    gujlish, stamps = None, [asked["json"].result()[1]]
    if "gujlish" in made:
        try:
            raw, stamp = asked["gujlish_json"].result()
            gujlish = gujlish_from(raw, segments)[0]
            stamps.append(stamp)
        except (OSError, ValueError):  # ValueError: not UTF-8
            pass
    files.update(
        segments=view_segments(segments),
        gujlish_tokens=gujlish,
        rev=rev_of(stamps),
        gujlish_text=None if gujlish is None else text("gujlish_txt"),
    )
    if gujlish is not None:
        sizes.append(sum(len(token) for tokens in gujlish for token in tokens))
    # Output that should be there but did not load or match may be a passing read error: not cached, read next time.
    files["cacheable"] = "gujlish" not in made or gujlish is not None
    files["undo"] = []
    try:
        files["undo"] = undo.for_page(undo.made(asked["history"].result(), segments))
        sizes.append(len(json.dumps(files["undo"])))
    except OSError:  # the talk still opens, without undo for now
        files["cacheable"] = False
    if "translation" in made:
        files["translation_text"] = text("translation_txt")
        raw = optional("translation_json")[0]
        if raw is not None:
            sizes.append(len(raw))
            # The page shows each line's English under it (None where there is none).
            english = json.loads(raw).get("segments", [])
            lines, stale = search_service.english_lines(segments, english)
            files["english"] = {"english_stale": stale, "english_segments": lines}
            # What each English line was made from, so a word fix can tell whether the English still matches.
            files["english_made_from"] = [{"text": s.get("text", ""), "source": s.get("source")} for s in english]
            if "captions" in made:
                try:
                    files["captions_current"] = captions_match(raw, asked["captions_json"].result()[0])
                except (OSError, ValueError):
                    pass
        files["cacheable"] &= "captions" not in made or files["captions_current"]
    if "summary" in made:
        markdown, summary_at = text("summary_md"), asked["summary_md"].result()[1]
        youtube = optional("youtube_json")[0]  # missing for a summary from before this step wrote them
        if youtube is not None:
            sizes.append(len(youtube))
            youtube = json.loads(youtube)
            youtube = {key: youtube.get(key, "") for key in ("title", "description")}
        english_at = optional("translation_json")[1]
        older = english_at is not None and summary_at.st_mtime < english_at.st_mtime
        files["summary"] = {"markdown": markdown, "youtube": youtube, "older": older}
    files["size"] = sum(sizes)
    return files


def transcript_view(files: dict, state: dict) -> dict:
    """Segments for the word editor, the Gujlish words lined up with them, the English and summary texts, and whether
    those were made before the latest word fixes: `files` (talk_files) as far as the stages' states in `state` allow."""
    view = {key: files[key] for key in ("segments", "gujlish_tokens", "rev", "undo")}
    if files["gujlish_tokens"] is not None:
        view["gujlish_text"] = files["gujlish_text"]
    if state["translation"]["status"] == "complete":
        view["translation_text"] = files["translation_text"]
        view.update(files["english"])
        # A translation made before the caption step, or whose captions were not redone after it changed.
        view["captions_stale"] = state["captions"]["status"] != "running" and not files["captions_current"]
    summary = files["summary"]
    if state["summary"]["status"] == "complete" and summary is not None:
        view["summary_markdown"] = summary["markdown"]
        view["youtube_missing"] = summary["youtube"] is None
        view["summary_stale"] = view.get("english_stale", False) or view["youtube_missing"] or summary["older"]
        if summary["youtube"] is not None:
            view["youtube"] = summary["youtube"]
    return view
