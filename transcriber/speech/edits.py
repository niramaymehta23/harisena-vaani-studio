"""Word fixes made in the browser: replace words in a finished transcript and keep its Gujlish in step."""

from __future__ import annotations

import json
from pathlib import Path

from transcriber.files.subtitles import write_srt
from transcriber.files.textutil import write_files, write_json
from transcriber.speech.dictionary import shift_fixes, with_edges
from transcriber.speech.gujlish import gujarati_words, latin_token
from transcriber.speech.postprocess import _key


def transcript_text(segments: list[dict]) -> str:
    """The transcript as one line, as the CLI writes it (segment texts joined by spaces)."""
    return " ".join(text for text in (segment.get("text", "").strip() for segment in segments) if text)


def save_transcript(json_path: Path, data: dict, pool=None) -> list:
    """Write the transcript's .json, .txt and .srt: in turn, or with `pool` at the same time (see write_files)."""
    writes = [
        lambda: write_json(json_path, data),
        lambda: json_path.with_suffix(".txt").write_text(transcript_text(data["segments"]) + "\n", encoding="utf-8"),
        lambda: write_srt(json_path.with_suffix(".srt"), data["segments"]),
    ]
    return write_files(writes, pool)


def load_gujlish(path: Path, segments: list[dict]) -> tuple[list[list[str]] | None, str]:
    """Gujlish words per segment and the engine that wrote them; None when there are none or they no longer line up
    with the Gujarati."""
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, ValueError):  # ValueError: not UTF-8
        return None, ""
    return gujlish_from(raw, segments)


def gujlish_from(raw: str | None, segments: list[dict]) -> tuple[list[list[str]] | None, str]:
    """load_gujlish, for the Gujlish file's text already read (None when it could not be)."""
    try:
        data = json.loads(raw)
        tokens = [segment["tokens"] for segment in data["segments"]]
    except (ValueError, KeyError, TypeError):
        return None, ""
    if len(tokens) != len(segments) or any(len(t) != len(s.get("text", "").split()) for t, s in zip(tokens, segments)):
        return None, ""
    return tokens, data.get("engine", "")


def matches(segments: list[dict], heard: str) -> list[tuple[int, int]]:
    """(segment, start) of every non-overlapping occurrence of the words `heard` (punctuation and case ignored)."""
    key = tuple(_key(word) for word in heard.split())
    found = []
    for number, segment in enumerate(segments):
        keys, index = [_key(token) for token in segment.get("text", "").split()], 0
        while key and index + len(key) <= len(keys):
            if tuple(keys[index : index + len(key)]) == key:
                found.append((number, index))
                index += len(key)
            else:
                index += 1
    return found


def replace_words(
    segments: list[dict],
    gujlish: list[list[str]] | None,
    places: list[tuple[int, int]],
    size: int,
    correct: str,
    correct_gujlish: str,
    transliterator=None,
) -> list[str]:
    """Replace `size` words at each (segment, start) with `correct`, editing the Gujlish words alongside. Returns the
    Gujlish used for the new words (yours when it has one word per Gujarati word, otherwise transliterated)."""
    new = correct.split()
    latin = correct_gujlish.split()
    if len(latin) != len(new):
        spellings = transliterator.spellings(gujarati_words(correct)) if transliterator else {}
        latin = [latin_token(word, spellings) for word in new]
    for number, start in sorted(places, reverse=True):  # right to left, so earlier positions stay valid
        segment, end = segments[number], start + size
        tokens = segment["text"].split()
        replacement = with_edges(tokens[start:end], new)
        if gujlish is not None:
            gujlish[number][start:end] = with_edges(gujlish[number][start:end], latin)
        tokens[start:end] = replacement
        segment["text"] = " ".join(tokens)
        shift_fixes(segment, start, end, len(replacement))
    return latin
