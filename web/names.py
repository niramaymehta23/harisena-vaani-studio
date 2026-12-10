"""Names as the site keeps and shows them: a recording's file name, a talk's title, a length in words."""

import json
import math
import unicodedata
from pathlib import Path

from transcriber.english.summarize import UNTITLED
from transcriber.english.youtube import shorten
from transcriber.files.storage import stage_paths

# Bytes (UTF-8) in a recording's file name. Linux allows 255 a name, and the files of a talk's steps add up to 35 to
# its stem (".<stem>.gujlish.en.captions.partial.jsonl"), and a copy's number 3 more.
FILENAME_BYTES = 200
TITLE_LIMIT = 120  # characters in a talk's name
# Direction overrides and isolates: in a name they would turn the text shown after it around.
BIDI_CONTROLS = frozenset("‪‫‬‭‮⁦⁧⁨⁩")


def clean_filename(name: str) -> str:
    """Preserve Gujarati/English filenames, stripping paths and unsafe characters, within 180 characters and
    FILENAME_BYTES bytes: a longer name keeps its extension, and its end is cut between letters, never between a
    letter and its vowel sign."""
    raw_name = unicodedata.normalize("NFC", Path(name.replace("\\", "/")).name)
    cleaned = "".join(
        char if char in " .()-_" or unicodedata.category(char)[0] in "LNM" else "_" for char in raw_name
    ).strip(" .")[:180]
    if len(cleaned.encode()) <= FILENAME_BYTES:
        return cleaned
    suffix = Path(cleaned).suffix if len(Path(cleaned).suffix) <= 10 else ""
    stem, room = cleaned[: len(cleaned) - len(suffix)], FILENAME_BYTES - len(suffix.encode())
    cut = len(stem)
    while cut and (len(stem[:cut].encode()) > room or unicodedata.category(stem[cut : cut + 1] or " ")[0] == "M"):
        cut -= 1
    stem = stem[:cut].rstrip(" .")
    return stem + suffix if stem else ""


def clean_title(text: str) -> str:
    """A talk's name as it is kept, shown and searched: NFC, control characters and lone surrogates as spaces, no
    direction overrides, single spaces, and empty when nothing in it shows. Joiners and other format characters stay,
    as Gujarati spelling needs them."""
    text = unicodedata.normalize("NFC", text)
    kept = "".join(
        " " if unicodedata.category(char) in {"Cc", "Cs"} else "" if char in BIDI_CONTROLS else char for char in text
    )
    if not any(unicodedata.category(char)[0] in "LNPS" for char in kept):  # only spaces, joiners or marks
        return ""
    return " ".join(kept.split())


def spoken_length(seconds: float) -> str:
    """A recording's length as people say it: "2 h 21 min", "2 h", "45 min" or "12 seconds". Rounded up, so a talk
    seconds over a limit never reads as exactly the limit."""
    if seconds < 60:
        return f"{math.ceil(seconds)} seconds"
    minutes = math.ceil(seconds / 60)
    hours, minutes = divmod(minutes, 60)
    if not hours:
        return f"{minutes} min"
    return f"{hours} h {minutes} min" if minutes else f"{hours} h"


def summary_title(transcript_json) -> str | None:
    """The short title the Gemini summary gave the talk (transcriber.english.summarize), as a name for it: None when
    there is no summary, it can't be read, or the model gave no title."""
    try:
        data = json.loads(stage_paths(Path(transcript_json))["summary_json"].read_text(encoding="utf-8"))
        title = clean_title(data["summary"]["title"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return shorten(title, TITLE_LIMIT) if title and title != UNTITLED else None


def given_title(meta: dict) -> str | None:
    """The name you gave a run, from its RUN_FILE."""
    title = meta.get("title")
    return title if isinstance(title, str) and title else None


def shown_title(job: dict) -> tuple[str | None, str | None]:
    """The name a talk shows and where it came from: the one you gave it ("user"), else its summary's ("summary").
    With neither, (None, None): the page shows the file name."""
    if job.get("title"):
        return job["title"], "user"
    if job.get("auto_title"):
        return job["auto_title"], "summary"
    return None, None
