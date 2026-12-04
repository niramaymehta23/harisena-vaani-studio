#!/usr/bin/env python3
"""The studio's exact work: folders and names, clip limits, cutting on real pauses, storyboard checks and rendering.

Claude Code makes the judgement calls (which clips, what story to tell) and writes them as JSON. This tool checks those
files instead of trusting them, so a clip can't run past its limit and a storyboard can't leave a gap. CLAUDE.md, next
to this folder, describes the whole workflow. Only the Python standard library and ffmpeg are needed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

HOME = Path(os.environ.get("STUDIO_HOME") or Path(__file__).resolve().parents[1])
REMOTION = Path(__file__).resolve().parents[1] / "remotion"
INBOX = HOME / "inbox"
TALKS = HOME / "talks"
OUTBOX = HOME / "outbox"  # finished clips waiting to be handed on; emptied by hand once they have
SPEAKERS_FILE = HOME / "rules" / "speakers.txt"  # the channel's speakers, one a line; kept out of Git

AUDIO_TYPES = {".m4a", ".mp3", ".wav", ".aac", ".flac", ".ogg", ".opus"}
VIDEO_TYPES = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
SENTENCE_END = ".?!…"
QUOTES = "\"'”’)]"
LINE_GAP_SECONDS = 1.2  # a silence this long in the subtitles also ends a line

# Hard limits: Reels and Shorts allow at most 3:00, and shorter than 0:30 is not worth posting.
LIMITS = {"short": (30.0, 180.0), "long": (180.0, 600.0)}
SNAP_WINDOW_SECONDS = 2.5  # how far a cut may move to land on a real pause
SNAP_THRESHOLDS_DB = (-35, -30, -25, -20)  # a quiet room first, then a noisier hall
JOIN_BREATH_SECONDS = 0.35  # of the pause at a cut around skipped lines, each side keeps up to this much
OVERLAP_SHARE = 0.5  # two clips of one format sharing more than this of the shorter one are the same clip
CAPTION_CHARS = {"short": 60, "long": 84}
FPS = 30
SIZES = {"short": (1080, 1920), "long": (1920, 1080)}

TITLE_LIMIT = 100  # YouTube
DESCRIPTION_LIMIT = 5000  # YouTube
INSTAGRAM_LIMIT = 2200

# Scene types: text fields with their length limits, and list fields with (fewest, most, limit per item).
SCENES = {
    "hook": {"required": {"headline": 70}, "optional": {"kicker": 30}},
    "punch": {"required": {"text": 32}, "optional": {"sub": 50}},
    "quote": {"required": {"text": 130}, "optional": {"sub": 40}},
    "compare": {"required": {"title": 50}, "optional": {}, "rows": (2, 5, 26)},
    "list": {"required": {"title": 50}, "optional": {}, "items": (2, 5, 52)},
    "agna": {"required": {"text": 90}, "optional": {"label": 20}},
    "story": {"required": {}, "optional": {"place": 40}, "lines": (1, 5, 72)},
    "speaker": {"required": {}, "optional": {"label": 40}},
    "end": {"required": {"text": 60}, "optional": {"sub": 60}},
    "picture": {"required": {}, "optional": {"kicker": 30, "title": 50, "stamp": 18}, "chips": (1, 6, 26)},
}
SETTINGS = ("city", "palace", "water", "hills", "arch", "sky")  # drawn in remotion/src/picture.tsx
EFFECTS = ("rays", "fall")
MIN_SCENE_SECONDS = 2.0
# Pacing, as warnings: a graphic alone on screen goes stale fast, one beside the speaker lasts a little longer, the hook
# must land at once, and a long stretch of the speaker alone wants a graphic to lift it.
HOLD_SECONDS = {"full": 8.0, "split": 15.0, "hook": 4.5, "speaker": 15.0, "picture": 12.0}
# Layout holds, as warnings: how long one of the three pictures (the speaker full screen, a split, a full graphic) stays
# before the next, however many scenes it spans. Clips that changed layout every two seconds felt jumpy. The opening
# hook, a full graphic covering a join and the end card are exempt.
MIN_LAYOUT_SECONDS = {"short": 4.0, "long": 5.0}
MAX_LAYOUT_CHANGES_A_MINUTE = 8  # aim for about six
# He speaks slowly and pauses long, so scene timing is judged by when he actually talks, from the clip's own sound: a
# shot six seconds long can be five seconds of pause with his next words only starting as it ends. A silence this long
# is him pausing, not the rhythm of his words; a blip shorter than PAUSE_BLIP_SECONDS (a cough, a creak) doesn't end it.
TALK_PAUSE_SECONDS = 1.0
PAUSE_BLIP_SECONDS = 0.15
SILENT_HOLD_SHARE = 0.5  # a hold he talks in for under this share of the hold floor is, by his speech, a short cut
STILL_PAUSE_SECONDS = 3.0  # a full graphic held through a pause this long hides the pause his face would carry
# the art directions in remotion/src/looks.ts, all light
STYLES = ("paper", "engraving", "editorial", "pixel", "folk", "watercolour", "riso", "sketchbook", "clay")
LAYOUTS = ("full", "split")
ICON_INDEX = REMOTION / "node_modules" / "@phosphor-icons" / "react" / "dist" / "index.d.ts"
MOTIONS = REMOTION / "src" / "motions"  # the studio's moving pictures, drawn by motions.py
MOTION_BYTES = 1_000_000  # it becomes part of the clip's props
MOTION_LAYERS = (0, 1, 3, 4)  # Lottie's nested drawing, solid, empty and shape layers
KEBAB = r"[a-z0-9]+(-[a-z0-9]+)*"
# Generated illustrations (Gemini). The key comes from GEMINI_API_KEY, or the macOS Keychain item below; never a file.
GEMINI_API = "https://generativelanguage.googleapis.com/v1beta"
KEYCHAIN_ITEM = "harisena-gemini"
# The models that make every picture, cheapest first: the first one this key can use. Dollars a picture on
# 24 Nov 2026: 2.1 and Flash-Lite 0.034, 2.5 Flash 0.039, 3.1 Flash 0.067; Pro 0.134.
CHEAP_IMAGE_MODELS = (
    "gemini-nano-banana-2.1",
    "gemini-3.1-flash-lite-image",
    "gemini-2.5-flash-image",
    "gemini-3.1-flash-image",
)
# Only for a picture marked complex, or one the cheap model failed on. Keep old names: the notes on kept pictures use them.
PRO_IMAGE_MODELS = ("gemini-3-pro-image",)
# How many pictures a run may move to Pro by itself. Past that the cheap model is down, not the pictures too hard for it.
PRO_FALLBACKS = 2
PICTURE_DESCRIPTION = (12, 300)
COMPLEX_REASON = (5, 160)
# Words that would put a person in a generated picture. The only images of people are from the talk's own video.
PEOPLE_WORDS = (
    "man",
    "men",
    "woman",
    "women",
    "person",
    "people",
    "boy",
    "girl",
    "child",
    "children",
    "king",
    "queen",
    "saint",
    "sadhu",
    "swami",
    "swamiji",
    "guru",
    "god",
    "krishna",
    "arjuna",
    "arjun",
    "akbar",
    "birbal",
    "bhagwan",
    "maharaj",
    "devotee",
    "face",
    "faces",
    "hand",
    "hands",
    "figure",
    "portrait",
    "student",
    "students",
    "crowd",
    "farmer",
    "merchant",
)
PICTURE_STYLES = {
    "paper": "a handmade cut-paper craft illustration: layered coloured card with visible paper grain and soft shadows "
    "between the layers, warm colours (terracotta, mustard, sage, cream)",
    "editorial": "a flat, bold, modern editorial vector illustration: clean geometric shapes, a few flat colours "
    "(warm orange, sunny yellow, cream, deep green), minimal shading",
    "engraving": "a classic engraved print illustration: fine cross-hatching and line work in dark sepia ink with a "
    "few washes of muted gold and red, like an old book plate",
    "pixel": "clean, light pixel art like a 16-bit game sprite: crisp, clearly visible square pixels, a dark navy "
    "pixel outline, simple shading in a few flat tones, soft daylight colours (cream, soft blue, light green, sunny "
    "yellow, warm orange)",
    "folk": "an Indian folk painting in the manner of Pichwai and Madhubani cloths: flat colours inside fine, even dark "
    "maroon outlines, the larger shapes filled with delicate patterns of lines and dots, in lotus pink, leaf green, "
    "muted gold and cream, with no shading",
    "watercolour": "a storybook watercolour painting: soft transparent washes with blooms of pigment and darker dried "
    "edges, loose thin blue-grey ink lines, the object in its own natural colours kept light and warm",
    "riso": "a two-ink risograph print: flat pink and flat teal with visible halftone dots, printed slightly out of "
    "register, thick dark blue-green outlines, the object's palest parts left as cream paper, and no other inks",
    "sketchbook": "a doodle in a school notebook, coloured in: confident, slightly wobbly dark navy marker outlines, "
    "filled with visible diagonal pencil strokes in the object's own natural colours, kept bright and light",
    "clay": "a small soft clay model in gentle studio light, like a stop-motion set: rounded, puffy shapes, smooth matte "
    "clay, the object in its own colours softened to warm pastels, with no added decoration",
}
LOOK_GROUNDS = {
    "paper": "#ece3d1",
    "engraving": "#efe7d6",
    "editorial": "#f4ecdc",
    "pixel": "#f5f0df",
    "folk": "#f8efdc",
    "watercolour": "#faf6ec",
    "riso": "#f6efdf",
    "sketchbook": "#fbf6e9",
    "clay": "#fbeee3",
}


class StudioError(Exception):
    pass


class NoPicture(StudioError):
    """Gemini answered, but with no picture in it."""


# ---- Text and timing ---------------------------------------------------------------------------------------------


def fmt(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 60}:{whole % 60:02d}"


def stamp(seconds: float) -> str:
    tenths = round(seconds * 10)
    return f"{tenths // 600:02d}:{tenths % 600 / 10:04.1f}"


def parse_srt(text: str) -> list[dict]:
    """The cues of an SRT file, skipping any block that has no valid time line."""
    cues = []
    pattern = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")
    for block in re.split(r"\n\s*\n", text.replace("﻿", "").replace("\r\n", "\n").strip()):
        lines = block.split("\n")
        for index, line in enumerate(lines):
            found = pattern.search(line)
            if found:
                h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(value) for value in found.groups())
                words = " ".join(" ".join(lines[index + 1 :]).split())
                # the translation sometimes marks a term in Markdown (*mise en place*); captions show words only
                words = re.sub(r"\*{1,2}([^*]+?)\*{1,2}", r"\1", words)
                if words:
                    start = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000
                    cues.append({"start": start, "end": h2 * 3600 + m2 * 60 + s2 + ms2 / 1000, "text": words})
                break
    return cues


def timed_words(cues: list[dict]) -> list[dict]:
    """Each word with an estimated time: a cue's time is shared out by word length. Subtitles carry no word timings."""
    words = []
    for cue in cues:
        parts = cue["text"].split()
        total = sum(len(part) for part in parts) or 1
        used = 0
        span = max(0.0, cue["end"] - cue["start"])
        for part in parts:
            start = cue["start"] + span * used / total
            used += len(part)
            words.append({"start": start, "end": cue["start"] + span * used / total, "text": part})
    return words


def speech_words(cues: list[dict], pauses: list[tuple[float, float]]) -> list[dict]:
    """Each word with a time that follows the real speech: a cue's words are shared out over the stretches where he is
    actually speaking (the cue minus the pauses inside it), not evenly over the whole cue. So a caption starts when he
    starts talking, and a cue split across a pause splits there."""
    words = []
    for cue in cues:
        parts = cue["text"].split()
        if not parts:
            continue
        runs, at = [], cue["start"]
        for low, high in sorted(pauses):
            if high <= at or low >= cue["end"]:
                continue
            if low - at >= 0.15:
                runs.append((at, low))
            at = max(at, high)
        if cue["end"] - at >= 0.15:
            runs.append((at, cue["end"]))
        if not runs:
            runs = [(cue["start"], cue["end"])]
        speech = sum(high - low for low, high in runs)

        def place(share: float, starting: bool) -> float:
            """The moment `share` of the cue's speech has been said. A word starting exactly at a pause starts
            when he speaks again; one ending there ends as he stops."""
            left = share * speech
            for low, high in runs:
                if left < high - low - 1e-9 or (not starting and left <= high - low + 1e-9):
                    return low + left
                left -= high - low
            return runs[-1][1]

        total = sum(len(part) for part in parts)
        span = max(0.0, cue["end"] - cue["start"])
        used = 0
        for part in parts:
            start = place(used / total, True)
            # where timed_words puts the word's middle: the sentence lines a clip is chosen by are cut on those
            # times, so a clip takes exactly the words of its lines, whatever their speech timing
            mid = cue["start"] + span * (used + len(part) / 2) / total
            used += len(part)
            # a word ends where its own run ends, never across a pause
            end = place(used / total, False)
            run_end = next((high for low, high in runs if low - 1e-9 <= start < high), end)
            words.append({"start": start, "end": min(end, run_end), "text": part, "mid": mid})
    return words


def speech_pauses(media: Path) -> list[tuple[float, float]]:
    """The pauses in the whole recording, at the quietest threshold that finds a natural share of them."""
    length = media_duration(media)
    for threshold in SNAP_THRESHOLDS_DB:
        pauses = silences(media, 0.0, length, threshold)
        if sum(high - low for low, high in pauses) >= 0.08 * length:
            return pauses
    return pauses


def ends_sentence(word: str) -> bool:
    mark = word.rstrip(QUOTES)[-1:]
    return bool(mark) and mark in SENTENCE_END


def sentence_lines(words: list[dict]) -> list[dict]:
    """Whole sentences with their times, numbered from 1, so a clip can begin where a thought begins. The subtitles
    themselves break mid-sentence."""
    lines: list[dict] = []
    current: list[dict] = []

    def close():
        if current:
            lines.append(
                {
                    "line": len(lines) + 1,
                    "start": round(current[0]["start"], 3),
                    "end": round(current[-1]["end"], 3),
                    "text": " ".join(word["text"] for word in current),
                }
            )
            current.clear()

    for word in words:
        if current and word["start"] - current[-1]["end"] > LINE_GAP_SECONDS:
            close()
        current.append(word)
        if ends_sentence(word["text"]):
            close()
    close()
    return lines


# Small words that lean on the word after them; a caption page never ends on one.
HANGING_WORDS = frozenset(
    "a an the of to in on at by for from with and but or nor so as than that this these those is are was were be "
    "been has have had my your his her its our their just very not no".split()
)


def piece_words(words: list[dict], start: float, end: float, span: tuple[float, float] | None = None) -> list[dict]:
    """The words of one piece of a clip: those of its own sentence lines (`span`) that are spoken inside the piece, so
    nothing cut away (past the clip's end, or across a trimmed pause) is shown."""
    low, high = span or (start, end)
    return [
        word
        for word in words
        if low - 0.01 <= word.get("mid", (word["start"] + word["end"]) / 2) <= high + 0.01
        and start - 0.3 <= (word["start"] + word["end"]) / 2 <= end + 0.3
    ]


def clip_words(words: list[dict], clip: dict) -> list[dict]:
    """Every word of a clip with when he says it, in clip time: what graphics are timed to."""
    timed, offset = [], 0.0
    for segment in segments_of(clip):
        span = (segment["line_start"], segment["line_end"])
        for word in piece_words(words, segment["start"], segment["end"], span):
            at = max(0.0, word["start"] - segment["start"]) + offset
            timed.append({"text": word["text"], "at": round(at, 3)})
        offset += segment["end"] - segment["start"]
    return timed


MIN_PAGE_SECONDS = 1.0  # the shortest a caption page stays up, when the pause after it leaves room
PHRASE_PAUSE_SECONDS = 3.0  # a shorter silence breaks a page only where the phrase itself breaks
PHRASE_RUN_SECONDS = 10.0  # a phrase runs on over such pauses only this long; past it a pause ends the page anyway
BOUNDARY_REACH = 4  # how many words back such a break may move, to the phrase's own punctuation
FRAGMENT_WORDS = 2  # a page this short that ends no phrase ("Sitting") runs on over a long silence too
PHRASE_MARKS = ",;:—–" + SENTENCE_END
OPEN_QUOTES = '"“‘'


def leans_on_next(word: dict) -> bool:
    """A small word that leans on the word after it ("just | an hour"): a page never ends on one."""
    return word["text"].lower().strip("\"'“”‘’") in HANGING_WORDS


def readable(page: list[dict], kept: int, begin: float) -> bool:
    """Whether the first `kept` words of a page are up long enough to read before the rest start. The page shows from
    its first word, or from the start of the clip's piece if that word comes before it."""
    return kept == len(page) or page[kept]["start"] - max(page[0]["start"], begin) >= MIN_PAGE_SECONDS


def fragment(page: list[dict]) -> bool:
    """A word or two that ends no phrase ("Sitting", "Those without"): never a page on its own."""
    mark = page[-1]["text"].rstrip(QUOTES)[-1:] if page else ""
    return 0 < len(page) <= FRAGMENT_WORDS and not (mark and mark in PHRASE_MARKS)


def lean_back(page: list[dict], begin: float) -> int:
    """How many of a page's words to keep when a pause ends it where it falls: small words leaning on the next go over
    with it, unless that leaves too little to read."""
    kept = len(page)
    while kept > 1 and leans_on_next(page[kept - 1]):
        kept -= 1
    return kept if readable(page, kept, begin) else len(page)


def phrase_end(page: list[dict], following: dict, begin: float) -> int | None:
    """How many of a page's words to keep when he pauses before `following`: up to the last punctuation, or the last
    opening quote, within BOUNDARY_REACH words of the pause. Never a page ending on a small word that leans on the
    next, nor one too short to read before the words carried over start. None when there is no such place."""
    for kept in range(len(page), max(1, len(page) - BOUNDARY_REACH) - 1, -1):
        after = page[kept] if kept < len(page) else following
        mark = page[kept - 1]["text"].rstrip(QUOTES)[-1:]
        if not ((mark and mark in PHRASE_MARKS) or after["text"].startswith(tuple(OPEN_QUOTES))):
            continue
        if leans_on_next(page[kept - 1]) or not readable(page, kept, begin):
            continue
        return kept
    return None


def caption_pages(
    words: list[dict], start: float, end: float, max_chars: int, span: tuple[float, float] | None = None
) -> list[dict]:
    """Caption pages for one clip, in clip time. A page ends at a sentence, or when full, and stays up across a short
    pause so captions don't flicker. `span` is where the clip's own sentences run: a cut moved onto a pause can reach
    past them, and the neighbouring words must not show up in its captions."""
    inside = piece_words(words, start, end, span)
    pages: list[list[dict]] = [[]]
    for word in inside:
        silence = word["start"] - pages[-1][-1]["end"] if pages[-1] else 0.0
        if silence >= PHRASE_PAUSE_SECONDS and not (
            fragment(pages[-1]) and word["start"] - pages[-1][0]["start"] < PHRASE_RUN_SECONDS
        ):
            # a long silence ends the page, so no caption is up seconds before its words are said; a small word that
            # leans on the next one ("just | an hour") goes over with it. Only a word or two that ends no phrase
            # ("Then", then 3s, "out in the rain, she waited.") runs on into its clause, as one page
            kept = lean_back(pages[-1], start)
            pages[-1], carried = pages[-1][:kept], pages[-1][kept:]
            pages.append(carried)
        elif silence >= LINE_GAP_SECONDS:
            # his English is shared out over his Gujarati, so where a shorter pause falls among the words is a guess:
            # break at the phrase's own punctuation near it ("a target: | "I want…"), or let the phrase run on, for a
            # while; a phrase that has run on too long ends where he pauses, as at a long silence
            kept = phrase_end(pages[-1], word, start)
            if kept is None and word["start"] - pages[-1][0]["start"] >= PHRASE_RUN_SECONDS:
                kept = lean_back(pages[-1], start)
            if kept is not None:
                pages[-1], carried = pages[-1][:kept], pages[-1][kept:]
                pages.append(carried)
        page = pages[-1]
        size = sum(len(w["text"]) + 1 for w in page)
        if page and size + len(word["text"]) > max_chars:
            # break where he pauses if there is such a place in the page's second half, else after a comma or dash
            def good(at: int, test) -> bool:
                return test(at) and sum(len(w["text"]) + 1 for w in page[:at]) >= max_chars // 2

            def pause(at: int) -> bool:
                return page[at]["start"] - page[at - 1]["end"] >= 0.2

            def comma(at: int) -> bool:
                mark = page[at - 1]["text"].rstrip(QUOTES)[-1:]
                return bool(mark) and mark in ",;:—–"

            def loose(at: int) -> bool:
                """A page may not end on a word that leans on the next one ("just an | hour")."""
                return page[at - 1]["text"].lower().strip("\"'“”‘’") in HANGING_WORDS

            def finishes(at: int, test) -> bool:
                """The sentence's last word doesn't fit: break earlier, so the rest of the sentence ends on the next
                page with it, instead of a page that starts with the word and runs on into the next sentence."""
                rest = sum(len(w["text"]) + 1 for w in page[at:]) + len(word["text"])
                kept = sum(len(w["text"]) + 1 for w in page[:at])
                return rest <= max_chars and kept >= max_chars // 4 and test(at)

            cut = None
            if ends_sentence(word["text"]):
                for test in (comma, lambda at: pause(at) and not loose(at)):
                    cut = next((at for at in range(len(page) - 1, 0, -1) if finishes(at, test)), None)
                    if cut is not None:
                        break
            if cut is None:
                cut = next((at for at in range(len(page) - 1, 0, -1) if good(at, comma)), None)
            if cut is None:
                cut = next((at for at in range(len(page) - 1, 0, -1) if good(at, pause) and not loose(at)), None)
            if cut is None:
                cut = len(page)
                while cut > 1 and loose(cut) and sum(len(w["text"]) + 1 for w in page[: cut - 1]) >= max_chars // 3:
                    cut -= 1
            pages[-1], page = page[:cut], page[cut:]
            pages.append(page)
        page.append(word)
        if ends_sentence(word["text"]) and sum(len(w["text"]) + 1 for w in page) >= max_chars // 3:
            pages.append([])
    pages = [page for page in pages if page]
    result = []
    for page in pages:
        result.append(
            {
                "text": " ".join(w["text"] for w in page),
                "from": round(max(0.0, page[0]["start"] - start), 3),
                "to": round(min(end - start, page[-1]["end"] - start), 3),
            }
        )
    for current, following in zip(result, result[1:]):
        if following["from"] - current["to"] < 0.6:
            current["to"] = following["from"]
    # a page cut short by a long pause ("Well?", then silence) stays up long enough to read, as far as the pause allows
    for index, current in enumerate(result):
        limit = result[index + 1]["from"] if index + 1 < len(result) else round(end - start, 3)
        if current["to"] - current["from"] < MIN_PAGE_SECONDS:
            current["to"] = round(min(current["from"] + MIN_PAGE_SECONDS, limit), 3)
    return result


def safe_name(title: str, limit: int = 90) -> str:
    """A title as a file or folder name: readable, with nothing a filesystem or a shell would trip over."""
    name = re.sub(r"[^\w '()&,.\-]", " ", title, flags=re.UNICODE)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:limit].rstrip(" .") or "Untitled"


def youtube_title(summary_text: str) -> str | None:
    """The suggested title in a summary downloaded from the web tool."""
    found = re.search(r"^## YouTube title\s*\n+(.+)$", summary_text, flags=re.MULTILINE)
    return found.group(1).strip() if found else None


def looks_english(cues: list[dict]) -> bool:
    letters = [char for cue in cues for char in cue["text"] if char.isalpha()]
    return bool(letters) and sum(char.isascii() for char in letters) / len(letters) > 0.8


# ---- Clips -------------------------------------------------------------------------------------------------------


def check_candidate(item: object, lines: list[dict]) -> dict:
    """One proposed clip with its times from the transcript; `problem` says why it can't be used (None when it can)."""
    item = item if isinstance(item, dict) else {}
    clip = {key: str(item.get(key) or "").strip() for key in ("type", "title", "hook", "why", "concerns", "caption")}
    clip["format"] = item.get("format")
    try:
        clip["score"] = max(0, min(10, int(item.get("score", 0))))
    except (TypeError, ValueError):
        clip["score"] = 0
    clip["problem"] = None
    if clip["format"] not in LIMITS:
        clip["problem"] = f"format must be short or long, not {clip['format']!r}"
        return clip
    first, last = item.get("start_line"), item.get("end_line")
    if not (isinstance(first, int) and isinstance(last, int) and 1 <= first <= last <= len(lines)):
        clip["problem"] = f"not a real line range ({first!r} to {last!r})"
        return clip
    kept, problem = kept_ranges(first, last, item.get("skip"))
    if problem:
        clip["problem"] = problem
        return clip
    clip.update(first_line=first, last_line=last, start=lines[first - 1]["start"], end=lines[last - 1]["end"])
    clip.update(line_start=clip["start"], line_end=clip["end"])
    clip["segments"] = [
        {"start": lines[a - 1]["start"], "end": lines[b - 1]["end"], "first_line": a, "last_line": b} for a, b in kept
    ]
    for segment in clip["segments"]:
        segment.update(line_start=segment["start"], line_end=segment["end"])
    clip["skipped"] = [[a, b] for a, b in skipped_ranges(kept)]
    clip["text"] = " … ".join(" ".join(line["text"] for line in lines[a - 1 : b]) for a, b in kept)
    clip["duration"] = segments_length(clip["segments"])
    clip["problem"] = limit_problem(clip)
    return clip


def kept_ranges(first: int, last: int, skip: object) -> tuple[list[tuple[int, int]], str | None]:
    """The line ranges a clip keeps once its `skip` ranges (lines to leave out from inside it) are taken away."""
    if skip in (None, []):
        return [(first, last)], None
    if not isinstance(skip, list) or not all(
        isinstance(pair, list) and len(pair) == 2 and all(isinstance(n, int) for n in pair) for pair in skip
    ):
        return [], "skip must be a list of [first_line, last_line] pairs"
    kept, at = [], first
    for low, high in sorted(skip):
        if not first < low <= high < last:
            return [], f"skip {low}-{high} must be inside the clip, leaving its first and last lines"
        if low < at:
            return [], f"skip {low}-{high} overlaps another skip"
        kept.append((at, low - 1))
        at = high + 1
    kept.append((at, last))
    return kept, None


def skipped_ranges(kept: list[tuple[int, int]]) -> list[tuple[int, int]]:
    return [(a[1] + 1, b[0] - 1) for a, b in zip(kept, kept[1:])]


def segments_length(segments: list[dict]) -> float:
    return round(sum(segment["end"] - segment["start"] for segment in segments), 3)


def segments_of(clip: dict) -> list[dict]:
    """A clip's pieces of the recording. Clips listed before skips existed are one piece."""
    return clip.get("segments") or [
        {"start": clip["start"], "end": clip["end"], "line_start": clip["line_start"], "line_end": clip["line_end"]}
    ]


EMPHASIS_SMALL_WORDS = frozenset(
    "a an the of to in on at by for from with and but or so as is are was were be it this that he she we you they i "
    "his her our your their my me him them us what how".split()
)


def repeated_phrases(pages: list[dict]) -> list[dict]:
    """Phrases he says more than once in a clip, with each time he says them: repetition is how he marks a big point,
    and the storyboard should make it a big moment on screen. Longest first; shorter phrases inside a reported one
    are left out."""
    words = []
    for index, page in enumerate(pages):
        for word in page["text"].split():
            clean = re.sub(r"[^\w'-]", "", word.lower())
            if clean:
                words.append((clean, index, page["from"]))
    found: dict[str, list[float]] = {}
    for size in range(6, 1, -1):
        for at in range(len(words) - size + 1):
            gram = words[at : at + size]
            if len({page for _, page, _ in gram}) > 1:
                continue  # a phrase across two pages isn't one phrase
            if sum(word not in EMPHASIS_SMALL_WORDS for word, _, _ in gram) < 2:
                continue
            times = found.setdefault(" ".join(word for word, _, _ in gram), [])
            if gram[0][2] not in times:
                times.append(gram[0][2])
    kept: dict[str, list[float]] = {}
    for text, times in sorted(found.items(), key=lambda item: -len(item[0].split())):
        if len(times) > 1 and not any(text in longer and len(times) <= len(more) for longer, more in kept.items()):
            kept[text] = times
    repeated = [{"text": text, "times": times} for text, times in kept.items()]
    return sorted(repeated, key=lambda item: (-len(item["text"].split()), item["times"][0]))


def trim_long_pauses(segments: list[dict], pauses: list[tuple[float, float]]) -> list[dict]:
    """The pieces of a clip with any long silence inside them cut out, such as a pause to drink water. Each side keeps
    a short breath of the pause, so the speech doesn't run together."""
    trimmed = []
    for segment in segments:
        at = segment["start"]
        for low, high in sorted(pauses):
            if high - low >= LONG_PAUSE_SECONDS and segment["start"] + 1 < low and high < segment["end"] - 1:
                trimmed.append({**segment, "start": at, "end": round(low + PAUSE_KEPT_SECONDS, 3)})
                at = round(high - PAUSE_KEPT_SECONDS, 3)
        trimmed.append({**segment, "start": at})
    return trimmed


def clip_captions(words: list[dict], clip: dict, max_chars: int) -> list[dict]:
    """Caption pages for a clip in clip time, each piece's captions following on from the last piece's."""
    pages, offset = [], 0.0
    for segment in segments_of(clip):
        span = (segment["line_start"], segment["line_end"])
        for page in caption_pages(words, segment["start"], segment["end"], max_chars, span):
            pages.append({**page, "from": round(page["from"] + offset, 3), "to": round(page["to"] + offset, 3)})
        offset += segment["end"] - segment["start"]
    return pages


def joins_of(clip: dict) -> list[float]:
    """Clip times where one piece of the recording ends and the next begins."""
    joins, at = [], 0.0
    for segment in segments_of(clip)[:-1]:
        at += segment["end"] - segment["start"]
        joins.append(round(at, 3))
    return joins


def limit_problem(clip: dict) -> str | None:
    low, high = LIMITS[clip["format"]]
    if clip["duration"] < low:
        return f"too short for {clip['format']} ({fmt(clip['duration'])}; the minimum is {fmt(low)})"
    if clip["duration"] > high:
        return f"too long for {clip['format']} ({fmt(clip['duration'])}; the maximum is {fmt(high)})"
    return None


def select(candidates: list[dict]) -> tuple[list[dict], list[dict]]:
    """Valid clips, best first, one of each passage per format; and the rejected ones with their reasons."""
    rejected = [clip for clip in candidates if clip["problem"]]
    kept: list[dict] = []
    for clip in sorted((c for c in candidates if not c["problem"]), key=lambda c: (-c["score"], c["start"])):
        twin = next(
            (
                other
                for other in kept
                if other["format"] == clip["format"]
                and max(0.0, min(clip["end"], other["end"]) - max(clip["start"], other["start"]))
                / min(clip["duration"], other["duration"])
                > OVERLAP_SHARE
            ),
            None,
        )
        if twin:
            rejected.append({**clip, "problem": f"same passage as the higher-scoring “{twin['title']}”"})
        else:
            kept.append(clip)
    return kept, rejected


def run(command: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(command, capture_output=True, text=True, **kwargs)


def media_info(path: Path) -> dict:
    data = run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height", "-of", "json"]
        + [str(path)]
    )
    if data.returncode:
        raise StudioError(f"Could not read {path.name}: {data.stderr.strip()}")
    return json.loads(data.stdout)


def long_pauses(pauses: list[tuple[float, float]], duration: float) -> list[tuple[float, float]]:
    """His pauses of TALK_PAUSE_SECONDS or more within a clip of `duration` seconds, in clip time. Two pauses split
    only by a blip are one pause."""
    joined: list[tuple[float, float]] = []
    for low, high in sorted(pauses):
        low, high = max(0.0, low), min(duration, high)
        if high <= low:
            continue
        if joined and low - joined[-1][1] < PAUSE_BLIP_SECONDS:
            joined[-1] = (joined[-1][0], max(high, joined[-1][1]))
        else:
            joined.append((low, high))
    return [(round(low, 2), round(high, 2)) for low, high in joined if high - low >= TALK_PAUSE_SECONDS]


def clip_pauses(target: Path, duration: float) -> list[tuple[float, float]] | None:
    """His long pauses in a clip, from the clip's own sound, or None before prepare has cut it. Sound that can't be read
    gives None too: timing is then judged by the clock, as the check advises and never blocks."""
    audio = target / "public" / "audio.m4a"
    if not audio.exists():
        return None
    try:
        return long_pauses(speech_pauses(audio), duration)
    except (StudioError, OSError):
        return None


def paused_for(pauses: list[tuple[float, float]], begin: float, end: float) -> float:
    """Seconds of his long pauses between begin and end."""
    return sum(max(0.0, min(high, end) - max(low, begin)) for low, high in pauses)


def media_duration(path: Path) -> float:
    return float(media_info(path).get("format", {}).get("duration", 0))


def silences(media: Path, start: float, seconds: float, threshold: int) -> list[tuple[float, float]]:
    """(start, end) of the pauses in a stretch of the recording, in recording time."""
    begin = max(0.0, start)
    output = run(
        ["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{begin:.3f}", "-t", f"{seconds:.3f}", "-i", str(media)]
        + ["-vn", "-af", f"silencedetect=noise={threshold}dB:d=0.2", "-f", "null", "-"]
    ).stderr
    pauses, opened = [], None
    for found in re.finditer(r"silence_(start|end): (-?[\d.]+)", output):
        at = float(found.group(2)) + begin
        if found.group(1) == "start":
            opened = at
        elif opened is not None:
            pauses.append((opened, at))
            opened = None
    if opened is not None:
        pauses.append((opened, begin + seconds))
    return pauses


def snap_cut(media: Path, at: float, *, starting: bool, breath: float = 0.0) -> tuple[float, bool]:
    """Move a cut to the nearest real pause: a start to where the pause ends, an end to where it begins. `breath` keeps
    up to that much of the pause (never more than half of it), so speech either side of a join doesn't run together."""
    for threshold in SNAP_THRESHOLDS_DB:
        pauses = silences(media, at - SNAP_WINDOW_SECONDS, SNAP_WINDOW_SECONDS * 2, threshold)
        near = [pause for pause in pauses if abs((pause[1] if starting else pause[0]) - at) <= SNAP_WINDOW_SECONDS]
        if near:
            low, high = min(near, key=lambda pause: abs((pause[1] if starting else pause[0]) - at))
            keep = max(0.06 if starting else 0.12, min(breath, (high - low) / 2 - 0.01))
            return round(max(0.0, high - keep if starting else low + keep), 3), True
    return at, False


def snap_clip(clip: dict, media: Path) -> None:
    """Move every cut of a clip, including the ones around skipped lines, onto a real pause. At a join each side keeps
    a breath of the pause, so the two pieces meet like a natural pause in his speech."""
    moved, all_ok = [], True
    pieces = segments_of(clip)
    for index, segment in enumerate(pieces):
        start, start_ok = snap_cut(
            media, segment["start"], starting=True, breath=JOIN_BREATH_SECONDS if index > 0 else 0.0
        )
        end, end_ok = snap_cut(
            media, segment["end"], starting=False, breath=JOIN_BREATH_SECONDS if index < len(pieces) - 1 else 0.0
        )
        moved.append({**segment, "start": start, "end": end})
        all_ok = all_ok and start_ok and end_ok
    ordered = all(a["end"] < b["start"] for a, b in zip(moved, moved[1:])) and all(m["end"] > m["start"] for m in moved)
    trial = {**clip, "duration": segments_length(moved)}
    if ordered and limit_problem(trial) is None:
        clip.update(
            segments=moved,
            start=moved[0]["start"],
            end=moved[-1]["end"],
            duration=trial["duration"],
            snapped=all_ok,
        )
    else:
        clip["snapped"] = False


def render_clip_list(kept: list[dict], rejected: list[dict], title: str) -> str:
    lines = [
        f"# Clips: {title}",
        "",
        "Tell Claude which numbers to make, for example “make 1, 3 and 7”.",
        "",
    ]
    for label, name in (("short", "Shorts and Reels (0:30 to 3:00)"), ("long", "Long format (over 3:00)")):
        clips = [clip for clip in kept if clip["format"] == label]
        lines += [f"## {name}", ""]
        if not clips:
            lines += ["None found.", ""]
        for clip in clips:
            lines += [
                f"### {clip['number']}. {clip['title'] or 'Untitled clip'}",
                "",
                f"**{fmt(clip['start'])} to {fmt(clip['end'])}** ({fmt(clip['duration'])}) · {clip['type']} · "
                f"score {clip['score']}/10"
                + "".join(
                    f" · leaves out {fmt(a['end'])} to {fmt(b['start'])}"
                    for a, b in zip(segments_of(clip), segments_of(clip)[1:])
                )
                + ("" if clip.get("snapped", True) else " · cut not on a clear pause, listen to the edges"),
                "",
            ]
            for name_, key in (("Hook", "hook"), ("Why it fits", "why"), ("Check", "concerns")):
                if clip[key]:
                    lines += [f"- **{name_}:** {clip[key]}"]
            lines += ["", f"> {clip['text']}", ""]
    if rejected:
        lines += ["## Not used", ""]
        for clip in rejected:
            where = f"{fmt(clip['start'])} to {fmt(clip['end'])} " if "start" in clip else ""
            lines += [f"- {where}{clip['title'] or clip['type'] or 'Untitled'}: {clip['problem']}"]
        lines += [""]
    return "\n".join(lines)


# ---- Storyboards -------------------------------------------------------------------------------------------------


def icon_names() -> set[str] | None:
    """The Phosphor icon names Remotion can draw, in kebab-case, or None when Remotion isn't installed."""
    if not ICON_INDEX.exists():
        return None
    names = re.findall(r"export \* from '\./csr/(\w+)'", ICON_INDEX.read_text(encoding="utf-8"))
    return {re.sub(r"(?<!^)(?=[A-Z0-9])", "-", name).lower() for name in names}


def motion_files(folder: Path) -> dict[str, Path]:
    """The moving pictures a talk's storyboards can name: the studio's own, and any Lottie file in its motions folder."""
    return {path.stem: path for place in (MOTIONS, folder / "motions") for path in sorted(place.glob("*.json"))}


def read_motion(path: Path) -> dict:
    """A moving picture's Lottie data, if a clip can play it."""

    def refuse(why: str = "it isn't a Lottie JSON file, or it is damaged."):
        raise StudioError(f"{path.name} can't be used as a moving picture: {why}")

    def objects(value) -> bool:
        return isinstance(value, list) and all(isinstance(item, dict) for item in value)

    if path.stat().st_size > MOTION_BYTES:
        refuse(f"it is over {MOTION_BYTES // 1_000_000} MB.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        json.dumps(data, allow_nan=False)  # the clip's props can't hold an endless number
    except (ValueError, RecursionError):
        refuse()
    numbers = ("fr", "ip", "op", "w", "h")
    if not isinstance(data, dict) or not all(isinstance(data.get(key), (int, float)) for key in numbers):
        refuse()
    if not objects(data.get("layers")) or not objects(data.get("assets", [])) or not isinstance(data.get("v", ""), str):
        refuse()
    if re.match(r"[0-3]\.|4\.0|4\.1\.[0-8]$", data.get("v", "")):
        refuse("it is from a version of Lottie too old to play. Export it again.")
    if min(data["fr"], data["w"], data["h"]) <= 0 or data["op"] - data["ip"] < 1 or not data["layers"]:
        refuse("it has nothing to play.")
    if data.get("segments"):
        refuse("it comes in several files. Export it as one.")
    # the player fetches the fonts and pictures a file names, even those it never draws, so only the drawings are kept
    for key in ("fonts", "chars"):
        data.pop(key, None)
    if "assets" in data:
        data["assets"] = [asset for asset in data["assets"] if "layers" in asset]
    drawings = [asset.get("id") for asset in data.get("assets", [])]
    waiting = [data]
    while waiting:
        value = waiting.pop()
        if isinstance(value, list):
            waiting += value
        elif isinstance(value, dict):
            waiting += value.values()
            # a property's expression is code, run as the clip renders; the player runs one inside a list too
            x = value.get("x")
            if isinstance(x, str) or isinstance(x, list) and not all(isinstance(n, (int, float)) for n in x):
                refuse("it has expressions. Export it with them baked into keyframes.")
            if not all(objects(value.get(key, [])) for key in ("layers", "shapes", "it")):
                refuse()
            for layer in value.get("layers", []):
                if layer.get("ty") not in MOTION_LAYERS:
                    refuse("it has text, images or sound. Use drawn shapes only, with text turned into shapes.")
                if not isinstance(layer.get("ks"), dict) or layer["ty"] == 0 and layer.get("refId") not in drawings:
                    refuse()
    return data


def _check_motions(motions: object, pictures: object, files: dict[str, Path]) -> tuple[set[str], list[str]]:
    """The names of the storyboard's moving pictures, which are a list, and any errors."""
    if motions is None:
        return set(), []
    if not isinstance(motions, list) or not all(isinstance(name, str) for name in motions):
        return set(), ["motions must be a list of names."]
    errors = []
    for name in motions:
        if isinstance(pictures, dict) and name in pictures:
            errors.append(f"{name!r} is a picture and a motion. Give the picture another name.")
        elif name not in files:
            errors.append(
                f"There is no motion called {name!r}. There are: {', '.join(sorted(files))}. A talk's own Lottie files go "
                "in its motions folder."
            )
        elif files[name].parent != MOTIONS and (MOTIONS / files[name].name).exists():
            errors.append(f"The talk's motion {name!r} has the name of one of the studio's. Give it another name.")
        elif not re.fullmatch(KEBAB, name):
            errors.append(f"Motion name {name!r} must be kebab-case, such as oil-lamp.")
        else:
            try:
                read_motion(files[name])
            except StudioError as exc:
                errors.append(str(exc))
    return set(motions), errors


def drawn_names(scene: dict) -> list[str]:
    """The icons, pictures and moving pictures a scene names."""
    art = scene.get("art")
    names = [scene.get("hero"), *(art if isinstance(art, list) else [])]
    for field in ("rows", "items", "lines"):
        for entry in scene.get(field) or []:
            if isinstance(entry, dict):
                names += [entry.get("left_icon"), entry.get("icon")]
    return [name for name in names if name is not None]


def _check_icons(scene: dict, name: str, known: set[str] | None, drawn: set[str] = frozenset()) -> list[str]:
    if scene.get("icon") is not None:
        return [
            f"{name}: a scene no longer takes an icon (a lone badge read as a stray mark). Show the object as art with "
            "one of the storyboard's pictures, or leave it out."
        ]
    art = scene.get("art")
    if art is not None:
        if not isinstance(art, list) or not 1 <= len(art) <= 3:
            return [f"{name}: art must be a list of one to three picture or icon names."]
        if scene.get("type") == "speaker":
            return [f"{name}: a speaker scene takes no art."]
    errors = []
    for icon in drawn_names(scene):
        if not isinstance(icon, str) or not re.fullmatch(KEBAB, icon):
            errors.append(f"{name}: icon {icon!r} must be a kebab-case Phosphor name, such as hands-praying.")
        elif known is not None and icon not in known and icon not in drawn:
            near = sorted(k for k in known if icon.split("-")[0] in k)[:6]
            hint = f" Close ones: {', '.join(near)}." if near else ""
            errors.append(f"{name}: there is no icon called {icon!r}.{hint}")
    return errors


def check_storyboard(
    board: object,
    clip: dict,
    motions: dict[str, Path] | None = None,
    pauses: list[tuple[float, float]] | None = None,
) -> tuple[list[str], list[str]]:
    """(errors, warnings) for a storyboard against its clip. A storyboard with errors can't be rendered. `motions` is
    where the moving pictures it can name are (see motion_files). `pauses` are his long pauses in the clip (see
    clip_pauses); with them, timing is judged by when he actually talks."""
    errors: list[str] = []
    warnings: list[str] = []
    scenes = board.get("scenes") if isinstance(board, dict) else None
    if not isinstance(scenes, list) or not scenes:
        return ["The storyboard has no scenes."], warnings
    if board.get("style") not in STYLES:
        errors.append(f"The storyboard needs a style: one of {', '.join(STYLES)}.")
    known = icon_names()
    pictures, picture_errors = _check_pictures(board.get("pictures"))
    moving, motion_errors = _check_motions(board.get("motions"), board.get("pictures"), motions or {})
    errors += picture_errors + motion_errors
    used: set[str] = set()
    expected = 0.0
    previous = None
    for number, scene in enumerate(scenes, 1):
        name = f"Scene {number}"
        if not isinstance(scene, dict):
            errors.append(f"{name} is not an object.")
            continue
        kind = scene.get("type")
        spec = SCENES.get(kind)
        if not spec:
            errors.append(f"{name} has unknown type {kind!r}. Use one of: {', '.join(SCENES)}.")
            continue
        name = f"Scene {number} ({kind})"
        begin, end = scene.get("from"), scene.get("to")
        if not all(isinstance(value, (int, float)) for value in (begin, end)):
            errors.append(f"{name} needs numeric from and to.")
            continue
        if abs(begin - expected) > 0.01:
            errors.append(f"{name} starts at {begin}, but the previous scene ended at {expected}. No gaps or overlaps.")
        if end - begin < MIN_SCENE_SECONDS:
            errors.append(f"{name} lasts {end - begin:.1f}s; the minimum is {MIN_SCENE_SECONDS:.0f}s.")
        layout = scene.get("layout", "full")
        if kind == "speaker":
            if "layout" in scene:
                errors.append(f"{name}: a speaker scene is always full screen, so it takes no layout.")
        elif layout not in LAYOUTS:
            errors.append(f"{name}: layout must be one of {', '.join(LAYOUTS)}.")
        elif layout == "split" and not clip.get("has_video"):
            errors.append(f"{name}: this talk has no video, so a split scene can't be shown.")
        hold = HOLD_SECONDS.get("speaker" if kind == "speaker" else layout, HOLD_SECONDS["full"])
        opening = number == 1 and kind == "hook"
        if opening:
            hold = HOLD_SECONDS["hook"]
        elif kind == "picture":
            hold = HOLD_SECONDS["picture"]
        length = end - begin
        # the opening hook must land at once, so it keeps the clock; every other limit counts the time he talks
        talking = length - (paused_for(pauses, begin, end) if pauses is not None and not opening else 0.0)
        if talking > hold:
            advice = "Cut to a graphic or a split scene." if kind == "speaker" else "Split it, or cut to the speaker."
            said = f"{length:.0f}s"
            if f"{talking:.0f}" != f"{length:.0f}":
                said += f", {talking:.0f}s of it while he speaks"
            warnings.append(f"{name} stays up for {said}; keep it under {hold:g}s. {advice}")
        if kind == previous and kind != "speaker":
            warnings.append(f"{name} repeats the scene type before it.")
        expected, previous = end, kind
        errors += _check_icons(scene, name, known, pictures | moving)
        used.update(n for n in drawn_names(scene) if isinstance(n, str))
        for field, limit in spec["required"].items():
            value = scene.get(field)
            if not isinstance(value, str) or not value.strip():
                errors.append(f"{name} needs {field}.")
            elif len(value) > limit:
                errors.append(f"{name}: {field} is {len(value)} characters; the limit is {limit}.")
        for field, limit in spec["optional"].items():
            value = scene.get(field)
            if value is not None and (not isinstance(value, str) or len(value) > limit):
                errors.append(f"{name}: {field} must be text of at most {limit} characters.")
        for field in ("rows", "items", "lines", "chips"):
            if field in spec and (field != "chips" or "chips" in scene):
                errors += _check_list(scene.get(field), field, spec[field], name, begin, end)
        if kind == "picture":
            if scene.get("setting") not in SETTINGS:
                errors.append(f"{name} needs a setting: one of {', '.join(SETTINGS)}.")
            if scene.get("effect") is not None and scene.get("effect") not in EFFECTS:
                errors.append(f"{name}: effect must be one of {', '.join(EFFECTS)}.")
            if not any(scene.get(field) for field in ("hero", "title", "chips", "stamp")):
                errors.append(f"{name} needs something on it: a hero, a title, chips or a stamp.")
            if "backdrop" in scene:
                if scene["backdrop"] not in pictures:
                    errors.append(f"{name}: its backdrop must be one of the storyboard's pictures.")
                else:
                    used.add(scene["backdrop"])
        if kind == "speaker":
            if not clip.get("has_video"):
                errors.append(f"{name}: this talk has no video, so a speaker scene can't be shown.")
            focus = scene.get("focus", 0.5)
            if not isinstance(focus, (int, float)) or not 0 <= focus <= 1:
                errors.append(f"{name}: focus must be between 0 and 1.")
        emphasis = scene.get("emphasis", [])
        words = str(scene.get("headline") or scene.get("text") or "").casefold()
        if not isinstance(emphasis, list) or any(str(e).casefold() not in words for e in emphasis):
            errors.append(f"{name}: every emphasis word must appear in its text.")
        if kind == "quote" and any(mark in str(scene.get("text") or "") for mark in '"“”'):
            warnings.append(
                f"{name}: the card draws its own big quote mark, so its text needs none of its own. Put only the "
                "spoken words in it, without narration such as 'she said:'."
            )
    if scenes and isinstance(scenes[-1], dict) and abs(expected - clip["duration"]) > 0.05:
        errors.append(f"The last scene ends at {expected}, but the clip is {clip['duration']} seconds long.")
    for join in clip.get("joins", []):
        for scene in scenes:
            if not isinstance(scene, dict) or not isinstance(scene.get("from"), (int, float)):
                continue
            shows_video = scene.get("type") == "speaker" or scene.get("layout") == "split"
            if shows_video and scene["from"] + 0.3 < join < scene.get("to", 0) - 0.3:
                warnings.append(
                    f"The {scene['type']} scene at {scene['from']}s shows his video across the join at {join}s, so the "
                    "jump will show. Put a full-screen graphic over the join."
                )
    on_video = [s for s in scenes if isinstance(s, dict) and (s.get("type") == "speaker" or s.get("layout") == "split")]
    if clip.get("has_video") and not on_video:
        warnings.append("A video is available but no scene shows the speaker.")
    for number, scene in enumerate(scenes, 1):
        rows = scene.get("rows") if isinstance(scene, dict) else None
        marks = [r.get(f) for r in rows or [] if isinstance(r, dict) for f in ("left_icon", "icon") if r.get(f)]
        kinds = {"pictures" if m in pictures else "motions" if m in moving else "icons" for m in marks}
        if len(kinds) > 1:
            mixed = " and ".join(sorted(kinds, reverse=True))
            warnings.append(f"Scene {number} mixes {mixed} in one table; use one kind so the rows match.")
    if both := sorted(backdrop_names(board) & {n for s in scenes if isinstance(s, dict) for n in drawn_names(s)}):
        errors.append(
            f"{', '.join(both)} is drawn as a backdrop and as a sticker. A backdrop is a whole scene, so give the sticker "
            "a picture of its own."
        )
    for kind, names in (("picture", pictures), ("motion", moving)):
        for unused in sorted(names - used):
            warnings.append(f"The {kind} {unused!r} isn't used by any scene.")
    if marked := sorted(n for n in pictures if picture_specs(board)[n].get("complex")):
        warnings.append(
            f"Marked complex, so made with the Pro model at about four times the price: {', '.join(marked)}. Keep it for "
            "pictures the cheap model can't draw."
        )
    errors += _check_post(board.get("post"), clip)

    def well_formed(scene: object) -> bool:
        if not isinstance(scene, dict) or scene.get("type") not in SCENES:
            return False
        if scene["type"] != "speaker" and scene.get("layout", "full") not in LAYOUTS:
            return False
        return all(isinstance(scene.get(field), (int, float)) for field in ("from", "to"))

    if all(well_formed(scene) for scene in scenes):
        warnings += layout_warnings(scenes, clip, pauses)
    return errors, warnings


LAYOUT_NAMES = {"speaker": "the speaker full screen", "split": "the split", "full": "a full-screen graphic"}


def layout_holds(scenes: list[dict], clip: dict) -> list[dict]:
    """Scenes in a row with the same layout, as one hold each: the video stays where it is and only the graphic
    changes, so that reads as calm, not as a jump. The opening hook, a full graphic covering a join and the end card
    are exempt from the hold rules."""
    holds: list[dict] = []
    for number, scene in enumerate(scenes, 1):
        layout = "speaker" if scene["type"] == "speaker" else scene.get("layout", "full")
        if holds and holds[-1]["layout"] == layout:
            holds[-1]["to"] = scene["to"]
        else:
            holds.append(
                {"layout": layout, "from": scene["from"], "to": scene["to"], "number": number, "kind": scene["type"]}
            )
            holds[-1]["scenes"] = []
        holds[-1]["last"] = scene["type"]
        holds[-1]["scenes"].append((number, scene))
    joins = clip.get("joins", [])
    for index, hold in enumerate(holds):
        hold["exempt"] = (
            (index == 0 and hold["kind"] == "hook")
            or (hold["layout"] == "full" and any(hold["from"] <= join <= hold["to"] for join in joins))
            or (index == len(holds) - 1 and hold["last"] == "end")
        )
    return holds


def layout_warnings(scenes: list[dict], clip: dict, pauses: list[tuple[float, float]] | None = None) -> list[str]:
    """Warnings for layouts that change too soon or too often. With his long pauses, also for a hold he barely speaks
    in, and for a full graphic held still through a long pause."""
    holds = layout_holds(scenes, clip)
    floor = MIN_LAYOUT_SECONDS.get(clip.get("format"), MIN_LAYOUT_SECONDS["short"])
    warnings = []
    for index, hold in enumerate(holds):
        if pauses is not None and hold["layout"] == "full":
            warnings += still_through_pauses(hold["scenes"], pauses, clip.get("joins", []), len(scenes))
        if hold["exempt"]:
            continue
        length = hold["to"] - hold["from"]
        if length < floor:
            flip = 0 < index < len(holds) - 1 and holds[index - 1]["layout"] == holds[index + 1]["layout"]
            advice = (
                f"It cuts away from {LAYOUT_NAMES[holds[index - 1]['layout']]} and straight back, which reads as a jump."
                if flip
                else "Join it to the layout beside it."
            )
            warnings.append(
                f"Scene {hold['number']}: {LAYOUT_NAMES[hold['layout']]} holds only {length:.1f}s before the layout "
                f"changes; hold each layout at least {floor:g}s. {advice} Keep the layout across the beat, such as "
                "staying in split and changing only the graphic for a punchline."
            )
        elif pauses is not None:
            talking = length - paused_for(pauses, hold["from"], hold["to"])
            if talking < floor * SILENT_HOLD_SHARE:
                gaps = ", ".join(
                    f"{max(low, hold['from']):.1f}-{min(high, hold['to']):.1f}s"
                    for low, high in pauses
                    if high > hold["from"] and low < hold["to"]
                )
                warnings.append(
                    f"Scene {hold['number']}: {LAYOUT_NAMES[hold['layout']]} is up {length:.1f}s but he speaks for only "
                    f"{talking:.1f}s of it; he pauses at {gaps}. By his speech it is a short cut, ending as he starts "
                    "or stops. Hold it on into what he says next, or keep the layout beside it through his pause."
                )
    minutes = clip["duration"] / 60
    changes = len(holds) - 1
    if minutes >= 0.5 and changes / minutes > MAX_LAYOUT_CHANGES_A_MINUTE:
        warnings.append(
            f"The layout changes {changes} times in {clip['duration']:.0f}s, {changes / minutes:.1f} a minute; aim for "
            f"about six and no more than {MAX_LAYOUT_CHANGES_A_MINUTE}. Plan fewer, longer holds."
        )
    return warnings


def still_through_pauses(
    scenes: list[tuple[int, dict]], pauses: list[tuple[float, float]], joins: list[float], last: int
) -> list[str]:
    """Full graphics, given as (number, scene), that stay still through a long pause. His pause is part of his
    delivery, and a still card hides it. A row or chip appearing inside the pause breaks it into still stretches. The
    opening hook, a graphic covering a join and the end card (scene `last`) must stay full screen, so they may."""
    found = []
    for number, scene in scenes:
        if (
            (number == 1 and scene["type"] == "hook")
            or (number == last and scene["type"] == "end")
            or any(scene["from"] <= join <= scene["to"] for join in joins)
        ):
            continue
        shown = [
            entry.get("at")
            for field in ("rows", "items", "lines", "chips")
            for entry in scene.get(field) or []
            if isinstance(entry, dict) and isinstance(entry.get("at"), (int, float))
        ]
        for low, high in pauses:
            low, high = max(low, scene["from"]), min(high, scene["to"])
            if high - low < STILL_PAUSE_SECONDS:
                continue
            marks = [low] + sorted(at for at in shown if low < at < high) + [high]
            still = max(after - before for before, after in zip(marks, marks[1:]))
            if still < STILL_PAUSE_SECONDS:
                continue
            found.append(
                f"Scene {number} ({scene['type']}) stays up through a {high - low:.1f}s pause ({low:.1f}-{high:.1f}s) "
                f"with nothing new on screen for {still:.1f}s. His pause carries the moment: show him for it, with "
                "the graphic in split, or cut to him."
            )
    return found


def backdrop_names(board: dict) -> set[str]:
    """The pictures that picture scenes use as their backdrop: drawn full-frame behind the scene, not as stickers."""
    return {
        scene["backdrop"]
        for scene in board.get("scenes") or []
        if isinstance(scene, dict) and scene.get("type") == "picture" and isinstance(scene.get("backdrop"), str)
    }


SHAPES = {"short": "tall", "long": "wide"}  # a backdrop is made at its clip's own shape
ASPECTS = {"tall": "9:16", "wide": "16:9"}


def picture_files(board: dict, clip_format: str | None) -> list[tuple[str, str, str | None]]:
    """(the file it is kept as, the picture's name, its shape when it is a backdrop) for each of a storyboard's pictures.
    A backdrop is kept once per shape, so a Short and a long clip of one look can share its name and words."""
    backdrops = backdrop_names(board)
    return [
        (f"{name}.{SHAPES[clip_format]}", name, SHAPES[clip_format]) if name in backdrops else (name, name, None)
        for name in picture_specs(board)
    ]


def picture_specs(board: dict) -> dict[str, dict]:
    """The storyboard's pictures as {name: {"description": ..., "complex": why, when marked}}. A plain description is
    an ordinary picture."""
    return {
        name: value if isinstance(value, dict) else {"description": value}
        for name, value in (board.get("pictures") or {}).items()
    }


def _check_pictures(pictures: object) -> tuple[set[str], list[str]]:
    """The storyboard's generated pictures: {name: description}, or {name: {description, complex}} for one that needs
    the Pro model. Returns the valid names and any errors."""
    person_words = set(PEOPLE_WORDS) | {w for name in known_speakers() for w in re.findall(r"[a-z]+", name.casefold())}
    if pictures is None:
        return set(), []
    if not isinstance(pictures, dict):
        return set(), ["pictures must be an object of name: description."]
    errors, names = [], set()
    low, high = PICTURE_DESCRIPTION
    for key, value in pictures.items():
        if not re.fullmatch(KEBAB, key):
            errors.append(f"Picture name {key!r} must be kebab-case, such as pocket-watch.")
            continue
        text = value
        if isinstance(value, dict):
            text, why = value.get("description"), value.get("complex")
            if set(value) != {"description", "complex"} or not isinstance(why, str):
                errors.append(f"Picture {key!r} takes a description and complex (why it needs the Pro model), no more.")
                continue
            if not COMPLEX_REASON[0] <= len(why.strip()) <= COMPLEX_REASON[1]:
                errors.append(
                    f"Picture {key!r}: say in complex why it needs the Pro model, in {COMPLEX_REASON[0]} to "
                    f"{COMPLEX_REASON[1]} characters."
                )
                continue
        if not isinstance(text, str) or not low <= len(text.strip()) <= high:
            errors.append(f"Picture {key!r} needs a description of {low} to {high} characters.")
            continue
        people = sorted(set(re.findall(r"[a-z]+", text.casefold())) & person_words)
        if people:
            errors.append(
                f"Picture {key!r} would show a person ({', '.join(people)}). Generated pictures show objects and places "
                "only; people come from the talk's own video."
            )
            continue
        names.add(key)
    return names, errors


def _check_list(values, field, limits, name, begin, end) -> list[str]:
    fewest, most, each = limits
    if not isinstance(values, list) or not fewest <= len(values) <= most:
        return [f"{name} needs {fewest} to {most} {field}."]
    errors = []
    for entry in values:
        if not isinstance(entry, dict):
            errors.append(f"{name}: each of its {field} must be an object.")
            continue
        texts = [entry.get("left"), entry.get("right")] if field == "rows" else [entry.get("text")]
        if not all(isinstance(text, str) and text.strip() for text in texts):
            errors.append(f"{name}: one of its {field} is missing text.")
        elif any(len(text) > each for text in texts):
            errors.append(f"{name}: one of its {field} is over {each} characters.")
        at = entry.get("at")
        if at is not None and not (isinstance(at, (int, float)) and begin <= at < end):
            errors.append(f"{name}: `at` must be a clip time inside the scene, in seconds.")
    return errors


def _check_post(post: object, clip: dict) -> list[str]:
    if not isinstance(post, dict):
        return ["The storyboard needs a post section with youtube_title, youtube_description and instagram_caption."]
    errors = []
    limits = (
        ("youtube_title", TITLE_LIMIT),
        ("youtube_description", DESCRIPTION_LIMIT),
        ("instagram_caption", INSTAGRAM_LIMIT),
    )
    for field, limit in limits:
        if field == "instagram_caption" and clip["format"] == "long":
            continue
        value = post.get(field)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"post needs {field}.")
        elif len(value) > limit:
            errors.append(f"post: {field} is {len(value)} characters; the limit is {limit}.")
        elif field.startswith("youtube") and re.search(r"[<>]", value):
            errors.append(f"post: YouTube rejects < and > in {field}.")
    return errors


def render_post(post: dict, clip: dict) -> str:
    lines = [
        f"# {post['youtube_title']}",
        "",
        f"From {fmt(clip['source_start'])} to {fmt(clip['source_end'])} of the talk ({fmt(clip['duration'])})"
        + "".join(
            f", leaving out {fmt(a[1])} to {fmt(b[0])}"
            for a, b in zip(clip.get("segments", []), clip.get("segments", [])[1:])
        )
        + ".",
        "",
        "## YouTube title",
        "",
        post["youtube_title"],
        "",
        "## YouTube description",
        "",
        post["youtube_description"],
        "",
    ]
    if clip["format"] == "short":
        lines += ["## Instagram caption", "", post["instagram_caption"], ""]
    return "\n".join(lines)


# ---- Commands ----------------------------------------------------------------------------------------------------


def talk_folder(name: str) -> Path:
    path = Path(name)
    if not path.is_absolute():
        path = TALKS / name
    if not (path / "talk.json").exists():
        known = sorted(p.name for p in TALKS.glob("*") if (p / "talk.json").exists())
        raise StudioError(f"No talk called {name!r}. Talks: {', '.join(known) or 'none yet'}")
    return path


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise StudioError(f"{path} doesn't exist yet.") from None
    except ValueError as error:
        raise StudioError(f"{path.name} isn't valid JSON: {error}") from None


def write_json(path: Path, data) -> None:
    write_whole(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def write_whole(path: Path, data: bytes) -> None:
    """Write a file all at once, so a run that stops half way never leaves half a file."""
    part = path.with_name(path.name + ".part")
    part.write_bytes(data)
    part.replace(path)


def cmd_new(args) -> None:
    """Move the files in the inbox into a new talk folder, named after the YouTube title."""
    about: dict = {}
    set_about(about, args.link, args.speaker, args.label)  # checked before anything moves
    files = [p for p in INBOX.iterdir() if p.is_file() and not p.name.startswith(".")] if INBOX.exists() else []
    subtitles = [p for p in files if p.suffix.lower() == ".srt"]
    if len(subtitles) != 1:
        found = ", ".join(p.name for p in subtitles) or "none"
        raise StudioError(f"The inbox needs exactly one English .srt file. Found: {found}")
    srt = subtitles[0]
    text = srt.read_text(encoding="utf-8", errors="replace")
    cues = parse_srt(text)
    if not cues:
        raise StudioError(f"{srt.name} has no subtitles in it.")
    if "gujlish" in srt.name.casefold() or not looks_english(cues):
        raise StudioError(f"{srt.name} doesn't look like the English SRT. Use the one from the English tab.")
    summaries = [p for p in files if p.suffix.lower() == ".md"]
    audios = [p for p in files if p.suffix.lower() in AUDIO_TYPES]
    videos = [p for p in files if p.suffix.lower() in VIDEO_TYPES]
    for label, group in (("summary .md", summaries), ("audio", audios), ("video", videos)):
        if len(group) > 1:
            raise StudioError(f"The inbox has more than one {label} file: {', '.join(p.name for p in group)}")
    title = args.title or (youtube_title(summaries[0].read_text(encoding="utf-8")) if summaries else None)
    if not title:
        raise StudioError("No YouTube title found. Write one from the SRT and pass it with --title.")
    name = safe_name(title)
    folder = TALKS / name
    suffix = 2
    while folder.exists():
        folder = TALKS / f"{name} ({suffix})"
        suffix += 1
    source = folder / "source"
    source.mkdir(parents=True)
    record = {"title": title, "duration": cues[-1]["end"], "warnings": [], **about}
    moves = [("srt", srt, ".srt")]
    moves += [("summary", summaries[0], ".summary.md")] if summaries else []
    moves += [("audio", audios[0], audios[0].suffix.lower())] if audios else []
    moves += [("video", videos[0], videos[0].suffix.lower())] if videos else []
    for key, path, ending in moves:
        target = source / f"{name}{ending}"
        shutil.move(str(path), target)
        record[key] = str(target.relative_to(folder))
    lengths = {key: media_duration(folder / record[key]) for key in ("audio", "video") if key in record}
    if len(lengths) == 2 and abs(lengths["audio"] - lengths["video"]) > 2:
        record["warnings"].append(
            f"The audio ({fmt(lengths['audio'])}) and video ({fmt(lengths['video'])}) differ in length, so speaker "
            "scenes may be out of sync with the sound."
        )
    if lengths and cues[-1]["end"] > max(lengths.values()) + 5:
        record["warnings"].append("The subtitles run past the end of the media. Is this the right recording?")
    write_json(folder / "talk.json", record)
    build_lines(folder)
    print(f"Talk: {folder.name}")
    print(f"Audio: {'yes' if 'audio' in record else 'no'} · Video: {'yes' if 'video' in record else 'no'}")
    for warning in record["warnings"]:
        print(f"Warning: {warning}")
    print(f"Read {folder / 'lines.txt'}")


def build_lines(folder: Path) -> list[dict]:
    record = read_json(folder / "talk.json")
    cues = parse_srt((folder / record["srt"]).read_text(encoding="utf-8", errors="replace"))
    lines = sentence_lines(timed_words(cues))
    write_json(folder / "lines.json", lines)
    (folder / "lines.txt").write_text(
        "\n".join(f"#{ln['line']} [{stamp(ln['start'])}-{stamp(ln['end'])}] {ln['text']}" for ln in lines) + "\n",
        encoding="utf-8",
    )
    return lines


def recording(folder: Path, record: dict) -> Path | None:
    """The file to take sound from. With a video, its own soundtrack: a separate audio download can be offset from the
    picture (one talk's MP3 ran 36 ms ahead), which shows as lips out of sync. Else the audio file."""
    if "video" in record:
        video = folder / record["video"]
        if not video.exists() or has_sound(video):
            return video
    return folder / record["audio"] if "audio" in record else None


def has_sound(path: Path) -> bool:
    return any(stream.get("codec_type") == "audio" for stream in media_info(path).get("streams", []))


def cmd_check(args) -> None:
    """Check candidates.json against the limits, move the cuts onto real pauses, and write the numbered clip list."""
    folder = talk_folder(args.talk)
    record = read_json(folder / "talk.json")
    lines = read_json(folder / "lines.json")
    raw = read_json(folder / "candidates.json")
    items = raw.get("clips") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        raise StudioError('candidates.json must be {"clips": [...]}.')
    candidates = [check_candidate(item, lines) for item in items]
    media = recording(folder, record)
    if media:
        for clip in candidates:
            if not clip["problem"]:
                snap_clip(clip, media)
    kept, rejected = select(candidates)
    kept.sort(key=lambda clip: (clip["format"] != "short", -clip["score"], clip["start"]))
    for number, clip in enumerate(kept, 1):
        clip["number"] = number
    write_json(folder / "clips.json", {"clips": kept, "rejected": rejected})
    (folder / "clips.md").write_text(render_clip_list(kept, rejected, record["title"]), encoding="utf-8")
    shorts = sum(clip["format"] == "short" for clip in kept)
    print(f"{shorts} short and {len(kept) - shorts} long clips kept, {len(rejected)} not used.")
    for clip in kept:
        print(f"  {clip['number']}. [{clip['format']}] {fmt(clip['start'])}-{fmt(clip['end'])} ({fmt(clip['duration'])}) "
              f"{clip['score']}/10 {clip['title']}")  # fmt: skip
    for clip in rejected:
        print(f"  Not used: {clip['title'] or clip['type']}: {clip['problem']}")
    print(f"List: {folder / 'clips.md'}")


def clip_folder(folder: Path, number: int) -> Path:
    found = sorted((folder / "clips").glob(f"{number:02d}-*"))
    if not found:
        raise StudioError(f"Clip {number} hasn't been prepared. Run: prepare {folder.name!r} {number}")
    return found[0]


def cut(command: list[str], label: str) -> None:
    result = run(command)
    if result.returncode:
        raise StudioError(f"Cutting {label} failed: {result.stderr.strip()[-400:]}")


def cmd_prepare(args) -> None:
    """Make a clip's folder: its sound and video cut from the talk, and its captions in clip time."""
    folder = talk_folder(args.talk)
    record = read_json(folder / "talk.json")
    clips = {clip["number"]: clip for clip in read_json(folder / "clips.json")["clips"]}
    media = recording(folder, record)
    if not media:
        raise StudioError("This talk has no audio or video. Put the file in its source folder and add it to talk.json.")
    video = folder / record["video"] if "video" in record else None
    cues = parse_srt((folder / record["srt"]).read_text(encoding="utf-8", errors="replace"))
    pauses = speech_pauses(media)
    words = speech_words(cues, pauses)
    for number in args.numbers:
        clip = clips.get(number)
        if not clip:
            raise StudioError(f"There is no clip {number} in clips.md.")
        start, end = clip["start"], clip["end"]
        segments = trim_long_pauses(segments_of(clip), pauses)
        trims = len(segments) - len(segments_of(clip))
        clip = {**clip, "segments": segments}
        target = folder / "clips" / f"{number:02d}-{safe_name(clip['title'], 60)}"
        public = target / "public"
        public.mkdir(parents=True, exist_ok=True)
        cut(audio_command(media, segments, public / "audio.m4a"), "the audio")
        if video:
            cut(video_command(video, segments, public / "video.mp4"), "the video")
        duration = round(media_duration(public / "audio.m4a"), 3)
        info = {
            **{key: clip.get(key) for key in ("format", "type", "title", "hook", "caption", "text", "concerns")},
            "number": number,
            "source_start": start,
            "source_end": end,
            "segments": [[segment["start"], segment["end"]] for segment in segments],
            "joins": joins_of(clip),
            "duration": duration,
            "has_video": bool(video),
        }
        write_json(target / "clip.json", info)
        pages = clip_captions(words, clip, CAPTION_CHARS[clip["format"]])
        write_json(target / "captions.json", pages)
        write_json(target / "words.json", clip_words(words, clip))
        emphasis = repeated_phrases(pages)
        if emphasis:
            info["emphasis"] = emphasis
            write_json(target / "clip.json", info)
        print(f"Clip {number}: {target}")
        print(f"  {fmt(duration)} ({duration}s), {clip['format']}, {'with' if video else 'no'} speaker video")
        for item in emphasis[:5]:
            said = ", ".join(f"{t:.1f}s" for t in item["times"])
            print(f'  He repeats "{item["text"]}" ({said}): make it a big moment on screen.')
        if trims:
            print(
                f"  Cut {trims} long pause{'s' if trims > 1 else ''} (over {LONG_PAUSE_SECONDS:g}s of silence) out of it."
            )
        for join in info["joins"]:
            print(f"  Joins two pieces at {join}s: cover it with a full-screen graphic, or the cut shows on his video.")


SCALE = "scale='if(gt(ih,1080),-2,iw)':'if(gt(ih,1080),1080,ih)',fps=30,format=yuv420p"
LOUDNESS = "loudnorm=I=-14:TP=-1.5:LRA=11"
JOIN_CROSSFADE_SECONDS = 0.2  # the sound either side of a join blends over this long, so the room tone doesn't jump
LONG_PAUSE_SECONDS = 5.0  # a silence this long inside a clip (a drink of water, a break) is cut out
PAUSE_KEPT_SECONDS = 0.5  # of such a pause, this much stays on each side


def _inputs(path: Path, segments: list[dict]) -> list[str]:
    command = []
    for segment in segments:
        command += ["-ss", f"{segment['start']:.3f}", "-to", f"{segment['end']:.3f}", "-i", str(path)]
    return command


def audio_command(media: Path, segments: list[dict], output: Path) -> list[str]:
    """ffmpeg command for a clip's sound: its pieces blended into each other at each join, then evened out in loudness.
    Each piece reaches half a crossfade further into the pause on its joined sides, so the blend is centred on the join
    and the sound stays exactly as long as the picture, in sync on both sides of it."""
    tail = ["-ar", "48000", "-c:a", "aac", "-b:a", "192k", str(output)]
    if len(segments) == 1:
        return ["ffmpeg", "-y", "-hide_banner", *_inputs(media, segments), "-vn", "-af", LOUDNESS] + tail
    half, last = JOIN_CROSSFADE_SECONDS / 2, len(segments) - 1
    stretched = [
        {
            **segment,
            "start": round(segment["start"] - (half if index > 0 else 0.0), 3),
            "end": round(segment["end"] + (half if index < last else 0.0), 3),
        }
        for index, segment in enumerate(segments)
    ]
    parts, previous = [], "0:a"
    for index in range(1, len(segments)):
        parts.append(f"[{previous}][{index}:a]acrossfade=d={JOIN_CROSSFADE_SECONDS}:c1=qsin:c2=qsin[x{index}]")
        previous = f"x{index}"
    graph = ";".join(parts) + f";[{previous}]{LOUDNESS}[out]"
    head = ["ffmpeg", "-y", "-hide_banner", *_inputs(media, stretched), "-vn"]
    return head + ["-filter_complex", graph, "-map", "[out]"] + tail


def video_command(video: Path, segments: list[dict], output: Path) -> list[str]:
    """ffmpeg command for a clip's picture: its pieces joined back to back, with no sound."""
    head = ["ffmpeg", "-y", "-hide_banner", *_inputs(video, segments), "-an"]
    tail = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-g", "15", str(output)]
    if len(segments) == 1:
        return head + ["-vf", SCALE] + tail
    parts = [f"[{index}:v]{SCALE},setpts=PTS-STARTPTS[v{index}]" for index in range(len(segments))]
    joined = "".join(f"[v{index}]" for index in range(len(segments)))
    graph = ";".join(parts) + f";{joined}concat=n={len(segments)}:v=1:a=0[out]"
    return head + ["-filter_complex", graph, "-map", "[out]"] + tail


def load_board(folder: Path, number: int) -> tuple[Path, dict, dict, list[str]]:
    target = clip_folder(folder, number)
    clip = read_json(target / "clip.json")
    board = read_json(target / "storyboard.json")
    errors, warnings = check_storyboard(board, clip, motion_files(folder), clip_pauses(target, clip["duration"]))
    if errors:
        raise StudioError("The storyboard isn't ready:\n  " + "\n  ".join(errors))
    return target, clip, board, warnings


def clip_word_times(target: Path) -> list[dict] | None:
    """The clip's words with the moment each is said, when prepare has written them."""
    path = target / "words.json"
    return read_json(path) if path.exists() else None


def write_props(folder: Path, target: Path, clip: dict, board: dict) -> Path:
    files = motion_files(folder)
    props = {
        "format": clip["format"],
        "fps": FPS,
        "duration": clip["duration"],
        "hasAudio": True,
        "hasVideo": clip["has_video"],
        "style": board["style"],
        "scenes": board["scenes"],
        "captions": shown_captions(board["scenes"], read_json(target / "captions.json"), clip_word_times(target)),
        "pictures": sorted(board.get("pictures") or {}),
        "motions": {name: read_motion(files[name]) for name in sorted(set(board.get("motions") or []))},
        "joins": clip.get("joins") or [],
    }
    backdrops = backdrop_names(board)
    missing = [
        n
        for n in props["pictures"]
        if not (target / "public" / "pictures" / f"{n}.{'jpg' if n in backdrops else 'png'}").exists()
    ]
    if missing:
        raise StudioError(f"Pictures not made yet: {', '.join(missing)}. Run the pictures command first.")
    path = target / "props.json"
    write_json(path, props)
    return path


# ---- Which captions show -----------------------------------------------------------------------------------------

CAPTION_FLASH_SECONDS = 1.0  # a caption that would show for less than this around a graphic repeating it is dropped
CAPTION_SMALL_WORDS = frozenset(
    "the and but for not you your are was were has had his her its our their this that with from into than then they "
    "them what when who how why all any can will just".split()
)
NUMBER_WORDS = {
    word: str(number)
    for number, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
        "seventeen eighteen nineteen twenty".split()
    )
} | {"thirty": "30", "forty": "40", "fifty": "50", "hundred": "100", "thousand": "1000", "half": "½"}


def caption_tokens(text: str) -> list[str]:
    """The words of a caption or a graphic, compared as a viewer reads them: case and punctuation aside, and numbers
    the same whether spelled out or written ("two and a half" and "2½" share 2 and ½)."""
    text = re.sub(r"(\d)\.5\b", r"\1 ½", text.lower())
    text = re.sub(r"(\d)½", r"\1 ½", text)
    return [NUMBER_WORDS.get(word, word) for word in re.sub(r"[^\w\s'’-]|_", " ", text).split()]


def _meaningful(word: str) -> bool:
    return word.isdigit() or word == "½" or (len(word) > 2 and word not in CAPTION_SMALL_WORDS)


def _graphic_words(scene: dict) -> set[str]:
    """Every word a graphic shows."""
    parts = [str(scene.get(field) or "") for field in ("headline", "text", "title", "sub", "kicker", "stamp")]
    parts += [str(row.get(side) or "") for row in scene.get("rows") or [] for side in ("left", "right")]
    parts += [str(item.get("text") or "") for field in ("items", "lines", "chips") for item in scene.get(field) or []]
    return set(caption_tokens(" ".join(parts)))


def _big_words(text: str) -> list[str]:
    """The words that carry a line's meaning; all of them when it is only small words ("Who are you?")."""
    words = caption_tokens(text)
    return [word for word in words if _meaningful(word)] or words


def _says(page_words: list[str], text: str) -> bool:
    """Whether a caption says most of a line's big words."""
    big, heard = _big_words(text), set(page_words)
    return bool(big) and sum(word in heard for word in big) / len(big) >= 0.6


def _sentence_pages(scene: dict, pages: list[dict], near: list[int]) -> set[int]:
    """The pages that together say the graphic's sentence, when it runs over several of them. Each of the graphic's big
    words is matched once, in the order he says them, so a later sentence reusing a word isn't caught."""
    big = _big_words(str(scene.get("headline") or scene.get("text") or ""))
    left: dict[str, int] = {}
    for word in big:
        left[word] = left.get(word, 0) + 1
    credit: dict[int, int] = {}
    for index in near:
        for word in caption_tokens(pages[index]["text"]):
            if left.get(word):
                left[word] -= 1
                credit[index] = credit.get(index, 0) + 1
    if not big or sum(credit.values()) / len(big) < 0.6:
        return set()
    return {
        index
        for index, count in credit.items()
        if count >= 2 or count == sum(_meaningful(w) for w in caption_tokens(pages[index]["text"]))
    }


CLAUSE_ENDS = (",", ";", ":", ".", "!", "?", "—", "–", "…")


def _phrases(scene: dict) -> list[tuple[list[str], set[tuple[int, int]], float]]:
    """Each phrase a graphic shows: its words, where its clauses lie among them, and when it is up (a timed row,
    item, line or chip from its `at`)."""
    up = scene["from"]
    phrases = [(scene.get(field), up) for field in ("headline", "text", "title", "sub", "kicker", "stamp")]
    phrases += [(row.get(side), row.get("at", up)) for row in scene.get("rows") or [] for side in ("left", "right")]
    phrases += [
        (item.get("text"), item.get("at", up))
        for field in ("items", "lines", "chips")
        for item in scene.get(field) or []
        if isinstance(item, dict)
    ]
    found = []
    for text, at in phrases:
        if not text:
            continue
        words, clauses = [], set()
        for clause in re.split("[" + "".join(CLAUSE_ENDS) + "]", str(text)):
            tokens = caption_tokens(clause)
            if tokens:
                clauses.add((len(words), len(words) + len(tokens)))
                words += tokens
        found.append((words, clauses, at))
    return found


def _repeats(said: list[str], shown: list[str], clauses: set[tuple[int, int]]) -> list[tuple[int, int]]:
    """The runs of a caption's words, as (first, end), that repeat a phrase on the graphic word for word: two words
    that both carry meaning ("silver watch"), or a whole clause of three words or more with one that does ("I am
    here,"). A few words shared inside a different sentence ("the one who") and small pairs ("and stories") aren't."""
    runs = []
    for first in range(len(said)):
        for start in range(len(shown)):
            size = 0
            while first + size < len(said) and start + size < len(shown) and said[first + size] == shown[start + size]:
                size += 1
            if sum(_meaningful(word) for word in said[first : first + size]) >= 2:
                runs.append((first, first + size))
                continue
            runs += [
                (first + begin - start, first + end - start)
                for begin, end in clauses
                if start <= begin
                and end <= start + size
                and end - begin >= 3
                and any(_meaningful(word) for word in shown[begin:end])
            ]
    return runs


def _emphasis_repeats(said: list[str], scene: dict) -> list[tuple[int, int]]:
    """The runs of a caption's words that say one of the graphic's emphasised phrases ("shortfall")."""
    runs = []
    for phrase in scene.get("emphasis") or []:
        words = caption_tokens(str(phrase))
        if words and any(_meaningful(word) for word in words):
            runs += [
                (i, i + len(words)) for i in range(len(said) - len(words) + 1) if said[i : i + len(words)] == words
            ]
    return runs


def _repeated_clauses(scene: dict, page: dict, spoken: list[dict] | None) -> list[tuple[float, float]]:
    """When, within the page, its clauses that repeat the graphic's words are said: a caption reading "and you are
    mine. I have taken full responsibility" under a card saying "and you are mine" drops its first clause only. With
    no word times the whole page is such a clause."""
    if not spoken:
        said = caption_tokens(page["text"])
        found = _emphasis_repeats(said, scene) or any(_repeats(said, *phrase[:2]) for phrase in _phrases(scene))
        return [(page["from"], page["to"])] if found else []
    said, owner = [], []
    for index, word in enumerate(spoken):
        for token in caption_tokens(str(word["text"])):
            said.append(token)
            owner.append(index)
    runs = [(run, scene["from"]) for run in _emphasis_repeats(said, scene)]
    runs += [(run, up) for shown, clauses, up in _phrases(scene) for run in _repeats(said, shown, clauses)]

    def ends_clause(index: int) -> bool:
        return str(spoken[index]["text"]).rstrip("\"'”’)").endswith(CLAUSE_ENDS)

    spans = []
    for (first, end), up in runs:
        start, last = owner[first], owner[end - 1]
        while start > 0 and not ends_clause(start - 1):
            start -= 1
        while last < len(spoken) - 1 and not ends_clause(last):
            last += 1
        begin = page["from"] if start == 0 else spoken[start]["at"]
        finish = page["to"] if last == len(spoken) - 1 else spoken[last + 1]["at"]
        spans.append((max(begin, up), finish))
    return spans


def _said_between(words: list[dict], begin: float, end: float) -> str:
    """The words said from begin until end, with a quote mark dropped when its partner is outside the piece."""
    text = " ".join(str(w["text"]) for w in words if begin - 0.01 <= w["at"] < end)
    if text.count('"') % 2:
        text = text.replace('"', "")
    if text.count("“") != text.count("”"):
        text = text.replace("“", "").replace("”", "")
    return text.strip()


def shown_captions(scenes: list[dict], pages: list[dict], words: list[dict] | None = None) -> list[dict]:
    """The caption pages as they show under the storyboard's graphics. A caption steps aside while the graphic on
    screen shows the same words: when most of the caption is on the graphic, when the caption says the graphic's big
    words (on one page or over several), or when a chip that is up says what the caption says. A clause of a caption
    that repeats a phrase of the graphic word for word, or its emphasised words, steps aside on its own, and the rest
    of the page shows. Never during a speaker scene, and always during a scene set to show no captions. What is left
    of a page beside such a graphic shows only if it lasts long enough to read, so nothing flashes up for half a
    second, and, given the clip's word times, it shows only the words said while it is up ("Then the coach said," and
    then the card with his words)."""
    graphics = [s for s in scenes if s.get("type") != "speaker"]
    near = {
        id(scene): [i for i, p in enumerate(pages) if p["from"] < scene["to"] and p["to"] > scene["from"]]
        for scene in graphics
    }
    sentences = {id(scene): _sentence_pages(scene, pages, near[id(scene)]) for scene in graphics}
    pieces = []
    for index, page in enumerate(pages):
        said = caption_tokens(page["text"])
        spoken = [w for w in words if page["from"] - 0.01 <= w["at"] < page["to"]] if words else None
        hidden: list[tuple[float, float]] = []
        for scene in graphics:
            low, high = max(page["from"], scene["from"]), min(page["to"], scene["to"])
            if low >= high:
                continue
            on_graphic = _graphic_words(scene)
            if (
                scene.get("captions") is False
                or (said and sum(word in on_graphic for word in said) / len(said) >= 0.75)
                or _says(said, str(scene.get("headline") or scene.get("text") or ""))
                or (scene.get("type") == "picture" and _says(said, str(scene.get("title") or "")))
                or index in sentences[id(scene)]
            ):
                hidden.append((low, high))
                continue
            # a chip, a story line or a list item says it from the moment it is up
            for item in [*(scene.get("chips") or []), *(scene.get("lines") or []), *(scene.get("items") or [])]:
                if not isinstance(item, dict):
                    continue
                up = max(low, item.get("at", low))
                if up < high and _says(said, str(item.get("text") or "")):
                    hidden.append((up, high))
            for begin, finish in _repeated_clauses(scene, page, spoken):
                if max(low, begin) < min(high, finish):
                    hidden.append((max(low, begin), min(high, finish)))
        at, visible = page["from"], []
        for low, high in sorted(hidden):
            if low > at:
                visible.append((at, low))
            at = max(at, high)
        if at < page["to"]:
            visible.append((at, page["to"]))
        if not hidden:
            pieces.append(page)
            continue
        for low, high in visible:
            if high - low < CAPTION_FLASH_SECONDS:
                continue
            text = _said_between(words, low, high) if words else page["text"]
            if text:
                pieces.append({**page, "text": text, "from": round(low, 3), "to": round(high, 3)})
    return pieces


def remotion(command: list[str]) -> None:
    if not (REMOTION / "node_modules").exists():
        raise StudioError(f"Remotion isn't installed. Run: cd {REMOTION} && npm install")
    try:
        result = subprocess.run(["npx", "--no-install", "remotion", *command], cwd=REMOTION)
    finally:
        close_leftover_chrome()
    if result.returncode:
        raise StudioError("Remotion stopped with an error (see above).")


def leftover_chrome(ps_output: str, chrome_dir: str) -> list[int]:
    """The main Chrome processes a finished Remotion run left behind, from `ps -Ao pid=,ppid=,command=` output.

    Each `remotion still` or `render` starts its own Chrome for Testing and leaves it running when it exits (seen with
    4.0.541): the browser is handed to launchd (parent 1), in a process group of its own. A Chrome still in use has its
    node process as parent, so only those with parent 1 are taken. Stopping the main browser (the one with a
    `--user-data-dir`) takes its renderer, GPU and crash-handler processes with it.
    """
    found = []
    for line in ps_output.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[1] == "1" and chrome_dir in parts[2] and "--user-data-dir=" in parts[2]:
            if "--type=" not in parts[2]:
                found.append(int(parts[0]))
    return found


def close_leftover_chrome() -> None:
    """Stop the Chrome for Testing processes this studio's Remotion runs left behind, so they don't pile up."""
    import signal

    listing = subprocess.run(["ps", "-Ao", "pid=,ppid=,command="], capture_output=True, text=True)
    for pid in leftover_chrome(listing.stdout, str(REMOTION / "node_modules" / ".remotion" / "chrome-for-testing")):
        try:
            os.kill(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass


GRAPHIC_LEAD_SECONDS = 0.15  # a graphic appears this much before its first word, as he starts to say it
EARLY_GRAPHIC_SECONDS = 1.0  # the check warns when a graphic is up this long before its words are said
JOIN_COVER_SECONDS = 0.5  # a graphic covering a join comes up at least this long before it, so the cut is blurred away


def _tokens(text: str) -> list[str]:
    return [t for t in re.sub(r"[^\w\s'-]", " ", text.lower()).split() if t]


def scene_phrase(scene: dict) -> str:
    """The words a graphic shows that he says aloud: what it should appear with."""
    return str(scene.get("headline") or scene.get("text") or scene.get("title") or "")


def spoken_at(phrase: str, words: list[dict], low: float, high: float, near: float | None = None) -> float | None:
    """When he starts saying `phrase`, searching the words spoken between `low` and `high`: the start of the stretch
    that says most of its words in order. None when the phrase isn't really said there (a paraphrase)."""
    wanted = [t for t in _tokens(phrase) if t not in EMPHASIS_SMALL_WORDS] or _tokens(phrase)
    if not wanted:
        return None
    heard = [(t, w["at"]) for w in words if low <= w["at"] <= high for t in _tokens(w["text"])[:1]]
    found = []
    for at, (token, when) in enumerate(heard):
        if token not in wanted:
            continue
        window = {t for t, _ in heard[at : at + len(_tokens(phrase)) + 4]}
        found.append((sum(t in window for t in wanted) / len(wanted), when))
    if not found or max(score for score, _ in found) < 0.6:
        return None
    best = max(score for score, _ in found)
    # said more than once (he repeats a point): the saying nearest where the graphic was put is the one it marks
    return min((when for score, when in found if score >= best - 1e-9), key=lambda when: abs(when - (near or low)))


def align_graphics(
    board: dict, words: list[dict], duration: float, joins: list[float] = (), min_hold: float = 4.0
) -> list[str]:
    """Move each graphic to start as he says its words, and each table row, list item or story line to appear as it
    is said. A graphic moved later leaves its old start to the speaker when that is long enough to be a layout of its
    own (`min_hold`), so the graphic before it doesn't overstay; a shorter gap stays with the scene before, because a
    cut to him for a second or two and straight back reads as a jump. A full-screen graphic covering a join (`joins`)
    never moves past it, or the jump in his video would show. Returns what moved."""
    scenes, moved = board["scenes"], []
    index = 1
    while index < len(scenes):
        scene, before = scenes[index], scenes[index - 1]
        if scene["type"] != "speaker":
            said = spoken_at(scene_phrase(scene), words, scene["from"] - 8, scene["to"] + 4, scene["from"])
            if said is not None:
                target = max(round(said - GRAPHIC_LEAD_SECONDS, 2), before["from"] + MIN_SCENE_SECONDS)
                if scene.get("layout", "full") == "full":
                    covered = [j for j in joins if scene["from"] <= j < target + JOIN_COVER_SECONDS]
                    if covered:
                        target = min(target, max(scene["from"], round(min(covered) - JOIN_COVER_SECONDS, 2)))
                after = scenes[index + 1] if index + 1 < len(scenes) else None
                # moving later, the graphic keeps its length: the speaker after it gives up the time
                stretch = target > scene["from"] and after is not None and after["type"] == "speaker"
                end = scene["to"]
                if stretch:
                    end = min(scene["to"] + target - scene["from"], after["to"] - MIN_SCENE_SECONDS)
                target = round(min(target, end - MIN_SCENE_SECONDS), 2)
                if abs(target - scene["from"]) >= 0.3:
                    moved.append(f'{scene["type"]} "{scene_phrase(scene)[:40]}": {scene["from"]}s -> {target}s')
                    later = target - scene["from"]
                    if stretch:
                        scene["to"] = after["from"] = round(min(scene["to"] + later, end), 2)
                    if later >= max(min_hold, MIN_SCENE_SECONDS) and before["type"] != "speaker":
                        scenes.insert(index, {"type": "speaker", "from": scene["from"], "to": target})
                        index += 1
                    else:
                        before["to"] = target
                    scene["from"] = target
            for field in ("rows", "items", "lines", "chips"):
                for entry in scene.get(field) or []:
                    if not isinstance(entry, dict):
                        continue
                    text = entry.get("left") or entry.get("text") or ""
                    when = spoken_at(text, words, scene["from"], scene["to"], entry.get("at"))
                    at = when - GRAPHIC_LEAD_SECONDS if when is not None else entry.get("at")
                    if at is not None:
                        entry["at"] = round(min(max(at, scene["from"] + 0.2), scene["to"] - 0.5), 2)
        index += 1
    scenes[-1]["to"] = duration
    return moved


def early_graphics(board: dict, words: list[dict]) -> list[str]:
    """Graphics that come up well before he says their words."""
    found = []
    for index, scene in enumerate(board["scenes"][1:], 2):
        if scene["type"] == "speaker":
            continue
        said = spoken_at(scene_phrase(scene), words, scene["from"] - 8, scene["to"] + 4, scene["from"])
        if said is not None and said - scene["from"] > EARLY_GRAPHIC_SECONDS:
            found.append(
                f"Scene {index} ({scene['type']}) is up {said - scene['from']:.1f}s before he says its words. Run align."
            )
    return found


def cmd_align(args) -> None:
    """Time each graphic, and each row of a table or list, to when he says its words."""
    folder = talk_folder(args.talk)
    for number in args.numbers:
        target = clip_folder(folder, number)
        clip, board = read_json(target / "clip.json"), read_json(target / "storyboard.json")
        if not (target / "words.json").exists():
            raise StudioError(f"Clip {number} has no words.json yet. Run prepare again.")
        hold = MIN_LAYOUT_SECONDS.get(clip["format"], MIN_LAYOUT_SECONDS["short"])
        moved = align_graphics(board, read_json(target / "words.json"), clip["duration"], clip.get("joins", []), hold)
        write_json(target / "storyboard.json", board)
        print(f"Clip {number}: {len(moved)} graphic{'s' if len(moved) != 1 else ''} moved to their words")
        for line in moved:
            print(f"  {line}")


def cmd_storyboard(args) -> None:
    """Check a storyboard and write the frames to look at."""
    folder = talk_folder(args.talk)
    for number in args.numbers:
        _, clip, board, warnings = load_board(folder, number)
        speaker = sum(s["to"] - s["from"] for s in board["scenes"] if s["type"] == "speaker")
        print(
            f"Clip {number}: storyboard is valid, {len(board['scenes'])} scenes, speaker on screen {speaker:.0f}s of {clip['duration']:.0f}s"
        )
        words_file = clip_folder(folder, number) / "words.json"
        if words_file.exists():
            warnings = warnings + early_graphics(board, read_json(words_file))
        for warning in warnings:
            print(f"  Warning: {warning}")


def cmd_preview(args) -> None:
    """Render one frame from near the end of each scene, for checking the look before the full render."""
    folder = talk_folder(args.talk)
    target, clip, board, warnings = load_board(folder, args.number)
    for warning in warnings:
        print(f"Warning: {warning}")
    props = write_props(folder, target, clip, board)
    frames_dir = target / "preview"
    shutil.rmtree(frames_dir, ignore_errors=True)
    frames_dir.mkdir()
    last = round(clip["duration"] * FPS) - 1
    for index, scene in enumerate(board["scenes"], 1):
        # late in the scene, so everything has appeared; tables and lists build row by row, so at their very end
        share = 0.95 if any(scene.get(field) for field in ("rows", "items", "lines", "chips")) else 0.8
        frame = min(last, max(0, round((scene["from"] + (scene["to"] - scene["from"]) * share) * FPS)))
        remotion(
            ["still", "src/index.ts", "Clip", str(frames_dir / f"scene-{index:02d}-{scene['type']}.jpg")]
            + [f"--frame={frame}", f"--props={props}", f"--public-dir={target / 'public'}", "--log=error"]
        )
    print(f"Look at the frames in {frames_dir}")


def gemini_key() -> str:
    """The Gemini key from the environment, or from the macOS Keychain. Never printed or written anywhere."""
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if key:
        return key
    if shutil.which("security"):
        found = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_ITEM, "-w"], capture_output=True, text=True
        )
        if found.returncode == 0 and found.stdout.strip():
            return found.stdout.strip()
    raise StudioError(
        "No Gemini key. Set GEMINI_API_KEY, or store it once in the Keychain from your own terminal:\n"
        f'  security add-generic-password -s {KEYCHAIN_ITEM} -a "$USER" -w'
    )


def _gemini(path: str, key: str, body: dict | None = None) -> dict:
    import http.client
    import urllib.error
    import urllib.request

    request = urllib.request.Request(
        f"{GEMINI_API}/{path}",
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    request.add_unredirected_header("x-goog-api-key", key)  # never passed on to where a redirect points
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        with error:
            detail = error.read().decode(errors="replace")[:400]
        raise StudioError(f"Gemini said {error.code}: {detail}") from None
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise StudioError(f"No usable reply from Gemini: {error}") from None


def image_models(key: str) -> dict[str, str | None]:
    """The models this key can use: the cheap one that makes every picture (STUDIO_IMAGE_MODEL, or the first of
    CHEAP_IMAGE_MODELS) and the Pro one (None without it). With no cheap one it stops: Pro is never the everyday model."""
    usable = {
        m["name"].removeprefix("models/")
        for m in _gemini("models?pageSize=1000", key).get("models", [])
        if "generateContent" in m.get("supportedGenerationMethods", [])
    }
    cheap = os.environ.get("STUDIO_IMAGE_MODEL") or next((m for m in CHEAP_IMAGE_MODELS if m in usable), None)
    if not cheap:
        raise StudioError(
            f"This Gemini key has none of the cheap image models ({', '.join(CHEAP_IMAGE_MODELS)}). Set "
            "STUDIO_IMAGE_MODEL to another cheap one that it can use."
        )
    if cheap in PRO_IMAGE_MODELS or "pro" in cheap.split("-"):
        raise StudioError(f"STUDIO_IMAGE_MODEL is {cheap}, a Pro model. It makes every picture, so set a cheap one.")
    return {"cheap": cheap, "pro": next((m for m in PRO_IMAGE_MODELS if m in usable), None)}


def picture_prompt(description: str, style: str, shape: str | None = None) -> str:
    if shape:
        return (
            f"{description.strip().rstrip('.')}. Drawn as {PICTURE_STYLES[style]}. Make it a full-frame background scene "
            f"for a {'tall 9:16' if shape == 'tall' else 'wide 16:9'} video, painted edge to edge with no border or frame. "
            "Keep it light, airy and soft: pale, low-contrast colours, so dark words read clearly over it. Leave the "
            "middle open and calm (plain sky, wall or floor), because an object and a title are placed over it; put the "
            "detail toward the sides and the lower part. No text, letters or numbers, no people, no animals, no hands, "
            "no faces."
        )
    return (
        f"{description.strip().rstrip('.')}. Drawn as {PICTURE_STYLES[style]}. "
        "Make it a single die-cut sticker: the object alone, whole and centred, filling most of the square, with a thick "
        "clean white border that follows its outline. Put it on a perfectly flat, solid pure green (#00FF00) background "
        "with nothing else on it. No text, letters or numbers, no people, no hands, no faces, no frame, no shadow on the "
        "background."
    )


def fit_backdrop(raw: bytes, size: tuple[int, int]):
    """A backdrop at exactly the frame's size, cropped from the middle where the model's shape is a little off."""
    import io

    from PIL import Image, ImageOps

    return ImageOps.fit(Image.open(io.BytesIO(raw)).convert("RGB"), size, Image.LANCZOS)


def key_out(raw: bytes):
    """A transparent PNG from a sticker on a flat green background: clear the background (what touches the edges, and
    any key green left inside, such as the hole of a coiled chain), drop stray specks, soften the cut and trim."""
    import io

    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter

    image = Image.open(io.BytesIO(raw)).convert("RGBA")
    width, height = image.size
    seeds = [(0, 0), (width - 1, 0), (0, height - 1), (width - 1, height - 1)]
    seeds += [(width // 2, 0), (width // 2, height - 1), (0, height // 2), (width - 1, height // 2)]
    ground = np.median([image.getpixel(seed)[:3] for seed in seeds], axis=0)
    for seed in seeds:
        if image.getpixel(seed)[3]:
            ImageDraw.floodfill(image, seed, (0, 0, 0, 0), thresh=90)
    rgba = np.array(image).astype(np.int16)
    r, g, b = rgba[..., 0], rgba[..., 1], rgba[..., 2]
    # only the background's own green: a leaf inside the sticker is a different, darker green
    near = np.sqrt(((rgba[..., :3] - ground) ** 2).sum(axis=-1)) < 70
    key = near & (g - np.maximum(r, b) > 80)
    rgba[..., 3][key] = 0
    solid = rgba[..., 3] > 0
    solid &= _main_parts(solid)
    alpha = Image.fromarray((solid * 255).astype(np.uint8))
    alpha = alpha.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.8))
    rgba[..., 3] = np.array(alpha)
    # take the green cast off the soft edge
    edge = (rgba[..., 3] < 250) & (g > np.maximum(r, b))
    rgba[..., 1][edge] = np.maximum(r, b)[edge]
    image = Image.fromarray(rgba.clip(0, 255).astype(np.uint8), "RGBA")
    box = image.getbbox()
    if not box:
        raise StudioError("A picture came back empty after removing its background.")
    image = image.crop(box)
    side = max(image.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
    return square.resize((1024, 1024), Image.LANCZOS)


def _main_parts(solid):
    """The sticker's own pieces: connected areas at least a twentieth the size of the biggest, without stray specks."""
    import numpy as np

    height, width = solid.shape
    step = max(1, max(height, width) // 256)
    small = solid[::step, ::step]
    labels = np.zeros(small.shape, dtype=np.int32)
    sizes = [0]
    for start in zip(*np.nonzero(small)):
        if labels[start]:
            continue
        label = len(sizes)
        labels[start] = label
        stack, size = [start], 0
        while stack:
            y, x = stack.pop()
            size += 1
            for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= ny < small.shape[0] and 0 <= nx < small.shape[1] and small[ny, nx] and not labels[ny, nx]:
                    labels[ny, nx] = label
                    stack.append((ny, nx))
        sizes.append(size)
    if len(sizes) == 1:
        return solid
    keep = np.array([size >= max(sizes) / 20 for size in sizes])
    keep[0] = False
    big = np.repeat(np.repeat(keep[labels], step, axis=0), step, axis=1)[:height, :width]
    return big


def generate_picture(description: str, style: str, key: str, model: str, shape: str | None = None) -> bytes:
    import base64

    reply = _gemini(
        f"models/{model}:generateContent",
        key,
        {
            "contents": [{"parts": [{"text": picture_prompt(description, style, shape)}]}],
            "generationConfig": {
                "responseModalities": ["IMAGE"],
                "imageConfig": {"aspectRatio": ASPECTS[shape] if shape else "1:1"},
            },
        },
    )
    for candidate in reply.get("candidates") or []:
        for part in (candidate.get("content") or {}).get("parts") or []:
            data = (part.get("inlineData") or part.get("inline_data") or {}).get("data")
            if data:
                return base64.b64decode(data)
    reason = (reply.get("candidates") or [{}])[0].get("finishReason") or reply.get("promptFeedback")
    raise NoPicture(f"Gemini returned no image ({reason}).")


def picture_uses(board: dict, captions: list[dict]) -> dict[str, list[str]]:
    """For each picture: where it appears ("0:12 punch, on screen: ...") and what is said there."""
    uses: dict[str, list[str]] = {name: [] for name in board.get("pictures") or {}}
    for scene in board["scenes"]:
        shown = scene.get("headline") or scene.get("text") or scene.get("title") or ""
        said = " ".join(c["text"] for c in captions if c["to"] > scene["from"] and c["from"] < scene["to"])
        for name in dict.fromkeys(n for n in drawn_names(scene) if n in uses):
            line = f"{fmt(scene['from'])} {scene['type']}"
            if shown:
                line += f", on screen: {shown}"
            uses[name].append(line)
            uses[name].append(f"    said: {said[:150]}{'...' if len(said) > 150 else ''}")
    return uses


def picture_sheet(board: dict, captions: list[dict], folder: Path, output: Path, clip_format: str | None) -> None:
    """Every picture of a clip on its look's background, with its description, where it appears and what is said
    there, so the user can judge each one in context."""
    import textwrap

    from PIL import Image, ImageDraw, ImageFont

    style = board["style"]
    uses = picture_uses(board, captions)
    cell, width, pad = 320, 1500, 24
    ink, soft = "#2a2218", "#6b5f4e"
    title, body = ImageFont.load_default(size=34), ImageFont.load_default(size=23)
    rows = []
    files = {name: (file, shape) for file, name, shape in picture_files(board, clip_format)}
    for name, spec in picture_specs(board).items():
        lines = textwrap.wrap(spec["description"], 80) + [""]
        if files[name][1]:
            lines.insert(0, "(backdrop)")
        uses[name] = [
            u.replace("\u2014", " - ").replace("\u2013", " - ") for u in uses[name]
        ]  # the sheet's font has no dashes
        for use in uses[name] or ["(not used)"]:
            lines += textwrap.wrap(use, 92, subsequent_indent="      ")
        rows.append((name, lines, max(cell, 70 + 30 * len(lines))))
    sheet = Image.new("RGB", (width, sum(h for *_, h in rows) + pad), LOOK_GROUNDS[style])
    draw = ImageDraw.Draw(sheet)
    y = pad
    for name, lines, height in rows:
        file, shape = files[name]
        picture = Image.open(folder / f"{file}.{'jpg' if shape else 'png'}").convert("RGBA")
        picture.thumbnail((cell - 2 * pad, cell - 2 * pad))
        sheet.paste(picture, (pad, y), picture)
        draw.text((cell + pad, y + 6), name, fill=ink, font=title)
        for i, line in enumerate(lines):
            draw.text(
                (cell + pad, y + 56 + 30 * i),
                line,
                fill=ink if line.startswith(("0", "1", "2", "3", "4", "5", "6", "7", "8", "9")) else soft,
                font=body,
            )
        y += height
        draw.line((pad, y - 6, width - pad, y - 6), fill=soft, width=1)
    sheet.save(output, quality=88)


def make_picture(
    spec: dict, style: str, key: str, models: dict, *, pro: bool, fallbacks: int
) -> tuple[bytes, str, str]:
    """One picture: (its bytes, the model that made it, why it needed Pro). The cheap model gets two tries; only its
    coming back with no picture at all moves this picture to Pro, and only while the run has `fallbacks` left. A network
    or quota error stops the run instead."""
    description, failure, shape = spec["description"], None, spec.get("shape")
    if pro:
        return generate_picture(description, style, key, models["pro"], shape), models["pro"], spec.get("complex") or ""
    for _try in range(2):
        try:
            return generate_picture(description, style, key, models["cheap"], shape), models["cheap"], ""
        except NoPicture as error:
            failure = error
    if not models["pro"]:
        raise failure
    if fallbacks < 1:
        raise StudioError(
            f"{models['cheap']} has returned no picture for more than {PRO_FALLBACKS} pictures in this run, so it may be "
            f"down. Last one: {failure} Try again later; pictures already made are kept."
        )
    return generate_picture(description, style, key, models["pro"], shape), models["pro"], f"cheap model: {failure}"


def log_picture(folder: Path, *parts: str) -> None:
    """One line in the talk's pictures-log.md: date, clip, style, picture, new or redo, model, and why."""
    path = folder / "pictures-log.md"
    if not path.exists():
        path.write_text(
            "# Pictures log\n\nOne line per generated picture: date, clip, style, picture, new or redo, model, and why if "
            "it was made again or needed the Pro model.\n\n",
            encoding="utf-8",
        )
    with path.open("a", encoding="utf-8") as log:
        log.write("- " + " · ".join(part for part in (date.today().isoformat(), *parts) if part) + "\n")


def described_twice(folder: Path, boards: list) -> list[str]:
    """Pictures that clips of one look describe differently. A look's pictures are kept once for the whole talk, by name,
    so the two would replace each other on every run."""
    asked = {(board["style"], name) for _n, _target, _clip, board, _w in boards for name in picture_specs(board)}
    ways: dict[tuple[str, str], dict[str, list[str]]] = {}
    for path in sorted((folder / "clips").glob("*/storyboard.json")):
        try:
            board = json.loads(path.read_text(encoding="utf-8"))
            style, specs = board["style"], picture_specs(board)
            prompts = {name: picture_prompt(spec["description"], style) for name, spec in specs.items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue  # not finished yet: its own check says what is wrong with it
        for name in prompts.keys() & {name for look, name in asked if look == style}:
            ways.setdefault((style, name), {}).setdefault(prompts[name], []).append(path.parent.name.split("-")[0])
    return [
        f"{name} ({style}, clips {', '.join(sorted(clip for clips in found.values() for clip in clips))})"
        for (style, name), found in sorted(ways.items())
        if len(found) > 1
    ]


def plan_pictures(folder: Path, boards: list, redo: set[str], pro: set[str], why: str | None) -> dict:
    """The pictures this run has to make, as {(style, name): (whether Pro makes it straight away, its spec)}. Everything
    wrong with the request is refused here, before anything is paid for."""
    asked = {name for _number, _target, _clip, board, _warnings in boards for name in picture_specs(board)}
    if unknown := sorted((redo | pro) - asked):
        raise StudioError(f"These storyboards have no picture called {', '.join(unknown)}.")
    if pro and not why:
        raise StudioError("--pro needs --why: say what the cheap model got wrong, for the log.")
    if twice := described_twice(folder, boards):
        raise StudioError(
            "A look's pictures are shared by name across the talk, and these clips describe the same one differently: "
            f"{'; '.join(twice)}. Use the same words in each, or another name."
        )
    jobs = {}
    for _number, _target, clip, board, _warnings in boards:
        style, specs = board["style"], picture_specs(board)
        for file, name, shape in picture_files(board, clip.get("format")):
            spec = {**specs[name], "shape": shape} if shape else specs[name]
            store = folder / "pictures" / style
            note = store / f"{file}.json"
            known = read_json(note) if note.exists() else {}
            same = known.get("prompt") == picture_prompt(spec["description"], style, shape)
            made = same and (store / f"{file}.raw.png").exists()
            by_pro = made and known.get("model") in PRO_IMAGE_MODELS
            if name in pro and spec.get("complex"):
                raise StudioError(f"{name} is marked complex, so Pro makes it. Use --redo to make it again.")
            if name in pro and not (same and known.get("cheap_tries")):
                raise StudioError(
                    f"The cheap model hasn't made {name} from this description yet. Make it first, reword the "
                    "description if it comes out wrong, and ask for --pro only if it still does."
                )
            straight = name in pro or bool(spec.get("complex"))
            if name in redo or not made or (straight and not by_pro):
                before = jobs.get((style, file))  # two clips share it: the one marked complex says why
                if before is None or (straight and not before[0]):
                    jobs[style, file] = (straight, spec)
    return jobs


def keep_picture(store: Path, name: str, image: bytes, prompt: str, model: str, *, cheap_tried: bool) -> None:
    """Keep a picture just made, with a note of its words, its model and how often the cheap one has tried those words."""
    note = store / f"{name}.json"
    known = read_json(note) if note.exists() else {}
    tries = known.get("cheap_tries", 0) if known.get("prompt") == prompt else 0
    write_whole(store / f"{name}.raw.png", image)
    write_json(note, {"prompt": prompt, "model": model, "cheap_tries": tries + int(cheap_tried)})


def cmd_pictures(args) -> None:
    """Make each clip's generated pictures with Gemini (once per talk and look), and a sheet to approve them by."""
    folder = talk_folder(args.talk)
    boards = [(number, *load_board(folder, number)) for number in args.numbers]
    redo, pro = set(args.redo or []), set(args.pro or [])
    jobs = plan_pictures(folder, boards, redo, pro, args.why)
    key = models = None
    if jobs:
        key = gemini_key()
        models = image_models(key)
        hard = sorted({name for (_style, name), (straight, _spec) in jobs.items() if straight})
        if hard and not models["pro"]:
            raise StudioError(f"Pro has to make {', '.join(hard)}, and this Gemini key has no Pro model.")
    done: list[tuple[str, str]] = []  # (model, name) of each picture made, for the summary
    moved = 0  # pictures moved to Pro because the cheap model returned none
    try:
        for number, target, clip, board, _warnings in boards:
            style, wanted = board["style"], picture_files(board, clip.get("format"))
            if not wanted:
                print(f"Clip {number}: the storyboard asks for no pictures.")
                continue
            store = folder / "pictures" / style
            store.mkdir(parents=True, exist_ok=True)
            public = target / "public" / "pictures"
            public.mkdir(parents=True, exist_ok=True)
            for file, name, shape in wanted:
                straight, spec = jobs.pop((style, file), (None, None))  # a picture two clips share is made once
                if spec:
                    print(f"  {file}: making")
                    again = (store / f"{file}.json").exists()
                    image, model, reason = make_picture(
                        spec, style, key, models, pro=straight, fallbacks=PRO_FALLBACKS - moved
                    )
                    done.append((model, name))
                    moved += model in PRO_IMAGE_MODELS and not straight
                    why = "; ".join(part for part in (reason, args.why if again else None) if part)
                    log_picture(folder, f"clip {number}", style, file, "redo" if again else "new", model, why)
                    prompt = picture_prompt(spec["description"], style, shape)
                    keep_picture(store, file, image, prompt, model, cheap_tried=not straight)
                    print(f"  {file}: made with {model}" + (f" ({why})" if why else ""))
                else:
                    print(f"  {file}: already made")
                raw = (store / f"{file}.raw.png").read_bytes()
                if shape:  # a backdrop fills the frame as it is
                    fit_backdrop(raw, SIZES[clip["format"]]).save(store / f"{file}.jpg", quality=92)
                    shutil.copyfile(store / f"{file}.jpg", public / f"{name}.jpg")
                else:  # cutting out is free, so redo it every time
                    key_out(raw).save(store / f"{file}.png")
                    shutil.copyfile(store / f"{file}.png", public / f"{name}.png")
            sheet = target / "pictures.jpg"
            picture_sheet(board, read_json(target / "captions.json"), store, sheet, clip.get("format"))
            print(f"Clip {number}: look at {sheet}")
    finally:
        for model in sorted({model for model, _name in done}):
            names = [name for made_by, name in done if made_by == model]
            print(f"Made {len(names)} with {model}: {', '.join(names)}")
        if done:
            print(f"Logged in {folder / 'pictures-log.md'}")


RENDER_FLAGS = ["--codec=h264", "--audio-codec=aac", "--crf=18", "--log=error"]  # the same on this Mac and on Daytona


def video_file(target: Path, post: dict) -> Path:
    """Where a clip's video goes: named after its YouTube title, without hashtags (no #Shorts in the file name)."""
    return target / f"{safe_name(re.sub(r'#[^ #]+', '', post['youtube_title']))}.mp4"


def check_video(output: Path, clip: dict) -> None:
    """Stop unless the rendered video is the right size and length, with sound."""
    problems = verify_video(output, clip)
    if problems:
        raise StudioError(f"{output.name} came out wrong: " + "; ".join(problems))


def cmd_render(args) -> None:
    """Render finished videos and check them: right size, right length, with sound."""
    folder = talk_folder(args.talk)
    for number in args.numbers:
        target, clip, board, warnings = load_board(folder, number)
        for warning in warnings:
            print(f"Warning: {warning}")
        props = write_props(folder, target, clip, board)
        output = video_file(target, board["post"])
        remotion(
            ["render", "src/index.ts", "Clip", str(output), f"--props={props}", f"--public-dir={target / 'public'}"]
            + RENDER_FLAGS
        )
        check_video(output, clip)
        (target / "post.md").write_text(render_post(board["post"], clip), encoding="utf-8")
        size = output.stat().st_size / 1024**2
        print(f"Clip {number}: {output} ({fmt(clip['duration'])}, {size:.0f} MB)")


YOUTUBE_SECTIONS = ("YouTube title", "YouTube description", "YouTube tags")


def full_video_youtube(summary_text: str, title: str) -> str | None:
    """The YouTube parts of a talk's summary (title, description, tags), for uploading the whole talk."""
    sections = re.split(r"^(?=## )", summary_text, flags=re.MULTILINE)
    kept = [part.strip() for part in sections if part.startswith(tuple(f"## {name}" for name in YOUTUBE_SECTIONS))]
    return f"# {title}: the full video\n\n" + "\n\n".join(kept) + "\n" if kept else None


def copy_whole(source: Path, target: Path) -> None:
    """Copy all at once, so the outbox never shows half a video while it is being dragged away."""
    part = target.with_name(target.name + ".part")
    shutil.copyfile(source, part)
    part.replace(target)


HAND_WRITTEN_YOUTUBE = "full video youtube (hand-written).md"
YOUTUBE_LINK = r"https://(www\.)?(youtube\.com/watch\?v=|youtu\.be/)[\w-]{11}"


def known_speakers() -> list[str]:
    """The names rules/speakers.txt allows, spelled as the channel spells them. With no list, any name will do."""
    if not SPEAKERS_FILE.exists():
        return []
    lines = (line.strip() for line in SPEAKERS_FILE.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def set_about(record: dict, link: str | None, speaker: str | None, label: str | None) -> None:
    """Note where a talk came from, so every clip can be traced: the original video's link, who speaks, a short name."""
    if link is not None:
        if not re.fullmatch(YOUTUBE_LINK + r"([&?][\w=&-]*)?", link):
            raise StudioError(f"{link!r} isn't a YouTube video link.")
        record["link"] = link
    if speaker is not None:
        speakers = known_speakers()
        if speakers and speaker not in speakers:
            raise StudioError(f"The speaker is one of: {', '.join(speakers)} (rules/speakers.txt)")
        if not speaker.strip():
            raise StudioError("The speaker can't be empty.")
        record["speaker"] = speaker.strip()
    if label is not None:
        if not label.strip():
            raise StudioError("The label can't be empty.")
        record["label"] = label.strip()


def outbox_name(record: dict, folder: Path) -> str:
    """The talk's folder in the outbox: its short name first ("Guest - 2019 Lecture"), then the studio's title."""
    title = record.get("title") or folder.name
    return safe_name(f"{record['label']} ({title})", limit=140) if record.get("label") else folder.name


def about_text(record: dict) -> str:
    lines = [f"Talk: {record.get('title', '')}"]
    lines += [f"Speaker: {record['speaker']}"] if record.get("speaker") else []
    lines += [f"Original video: {record['link']}"] if record.get("link") else []
    return "\n".join(lines) + "\n"


def cmd_about(args) -> None:
    """Note a talk's original YouTube link, its speaker and a short name it is known by."""
    folder = talk_folder(args.talk)
    record = read_json(folder / "talk.json")
    set_about(record, args.link, args.speaker, args.label)
    write_json(folder / "talk.json", record)
    print(about_text(record) + f"Outbox folder: {outbox_name(record, folder)}")


def cmd_deliver(args) -> None:
    """Copy checked clips, with their post, the talk's SRT and its full-video YouTube text, into outbox/ to hand on."""
    folder = talk_folder(args.talk)
    record = read_json(folder / "talk.json")
    missing = [key for key in ("link", "speaker", "label") if not record.get(key)]
    if missing:
        raise StudioError(f"Note the talk's {', '.join(missing)} first, so its clips can be traced: run about.")
    targets = sorted((folder / "clips").glob("*/"))
    if args.numbers:
        targets = [clip_folder(folder, number) for number in args.numbers]
    box = OUTBOX / outbox_name(record, folder)
    sent = []
    for target in targets:
        videos = sorted(target.glob("*.mp4"))
        if not (videos and (target / "post.md").exists()):
            if args.numbers:
                raise StudioError(f"{target.name} has no finished video and post.md yet. Render and check it first.")
            continue
        if len(videos) > 1:
            raise StudioError(f"{target.name} has more than one video: {', '.join(v.name for v in videos)}")
        box.mkdir(parents=True, exist_ok=True)
        name = f"{target.name.split('-', 1)[0]} - {videos[0].stem}"
        copy_whole(videos[0], box / f"{name}.mp4")
        copy_whole(target / "post.md", box / f"{name}.post.md")
        sent.append(name)
    if not sent:
        raise StudioError(f"{folder.name} has no finished clips to deliver.")
    if not record.get("delivered_talk"):  # the whole talk's files go once; whoever receives them keeps them
        name = safe_name(record.get("title") or folder.name)
        write_whole(box / "Original video.txt", about_text(record).encode("utf-8"))
        copy_whole(folder / record["srt"], box / f"{name}.srt")
        summary = folder / record["summary"] if record.get("summary") else None
        title = record.get("title") or folder.name
        written = folder / "source" / HAND_WRITTEN_YOUTUBE  # the user's own text wins over the summary's
        if written.exists():
            text = written.read_text(encoding="utf-8")
        else:
            text = full_video_youtube(summary.read_text(encoding="utf-8"), title) if summary else None
        if text:
            write_whole(box / f"{name} - full video YouTube.md", text.encode("utf-8"))
        else:
            print("Warning: the talk's summary has no YouTube title or description, so the full video has none.")
        record["delivered_talk"] = True
        write_json(folder / "talk.json", record)
        sent.append("the full talk's SRT" + (" and YouTube text" if text else ""))
    print(f"In {box}:\n  " + "\n  ".join(sent))


def verify_video(path: Path, clip: dict) -> list[str]:
    info = media_info(path)
    streams = info.get("streams", [])
    width, height = SIZES[clip["format"]]
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    problems = []
    if (video.get("width"), video.get("height")) != (width, height):
        problems.append(f"it is {video.get('width')}x{video.get('height')}, not {width}x{height}")
    if not any(s.get("codec_type") == "audio" for s in streams):
        problems.append("it has no sound")
    length = float(info.get("format", {}).get("duration", 0))
    if abs(length - clip["duration"]) > 0.25:
        problems.append(f"it is {length:.2f}s long, not {clip['duration']:.2f}s")
    low, high = LIMITS[clip["format"]]
    if not low <= length <= high + 0.05:
        problems.append(f"{fmt(length)} is outside the {clip['format']} limits")
    return problems


def cmd_status(_args) -> None:
    """Every talk and how far it has got."""
    talks = sorted(p for p in TALKS.glob("*") if (p / "talk.json").exists()) if TALKS.exists() else []
    inbox = [p.name for p in INBOX.glob("*") if p.is_file() and not p.name.startswith(".")] if INBOX.exists() else []
    print(f"Inbox: {', '.join(inbox) or 'empty'}")
    if not talks:
        print("No talks yet.")
    for folder in talks:
        print(f"\n{folder.name}")
        if not (folder / "clips.json").exists():
            print("  Clips not chosen yet.")
            continue
        clips = read_json(folder / "clips.json")["clips"]
        print(f"  {len(clips)} clips listed in clips.md")
        for target in sorted((folder / "clips").glob("*/")):
            done = [p.name for p in target.glob("*.mp4")]
            state = (
                "rendered"
                if done
                else "storyboard written"
                if (target / "storyboard.json").exists()
                else "waiting for a storyboard"
            )
            print(f"  {target.name}: {state}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name, handler, *, talk=True):
        command = commands.add_parser(name, help=handler.__doc__)
        command.set_defaults(handler=handler)
        if talk:
            command.add_argument("talk", help="The talk's folder name")
        return command

    def about_options(command, required: bool) -> None:
        command.add_argument("--link", required=required, help="The original talk's YouTube link")
        command.add_argument("--speaker", required=required, help="Who gives the talk (rules/speakers.txt lists them)")
        command.add_argument("--label", required=required, help='A short name it is known by, "Guest - 2019 Lecture"')

    new = add("new", cmd_new, talk=False)
    new.add_argument("--title", help="The title, if there is no summary to take it from")
    about_options(new, required=True)
    about_options(add("about", cmd_about), required=False)
    add("check", cmd_check)
    add("prepare", cmd_prepare).add_argument("numbers", type=int, nargs="+")
    add("storyboard", cmd_storyboard).add_argument("numbers", type=int, nargs="+")
    add("align", cmd_align).add_argument("numbers", type=int, nargs="+")
    pictures = add("pictures", cmd_pictures)
    pictures.add_argument("numbers", type=int, nargs="+")
    pictures.add_argument(
        "--redo",
        nargs="+",
        metavar="NAME",
        help="Make these pictures again, with the cheap model (Pro for one marked complex)",
    )
    pictures.add_argument(
        "--pro",
        nargs="+",
        metavar="NAME",
        help="Make these again with the Pro model, after the cheap one got them wrong",
    )
    pictures.add_argument("--why", help="What was wrong with the ones being made again, for the pictures log")
    add("preview", cmd_preview).add_argument("number", type=int)
    add("render", cmd_render).add_argument("numbers", type=int, nargs="+")
    add("deliver", cmd_deliver).add_argument("numbers", type=int, nargs="*", help="Default: every finished clip")
    add("status", cmd_status, talk=False)
    args = parser.parse_args(argv)
    try:
        args.handler(args)
    except StudioError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
