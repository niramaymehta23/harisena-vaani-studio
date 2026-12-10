"""Undoing word fixes. A talk keeps what each saved fix or dismissal replaced in a small file beside its transcript, so
the latest can be taken back, then the one before it, however long ago they were made. The page sends an undo with its
other changes, so web/fixes.py makes it in its turn and saves it with them."""

from __future__ import annotations

import copy
import json
import os
import re
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from transcriber.files.textutil import write_json
from transcriber.speech.dictionary import unlearn
from transcriber.speech.gujlish import gujarati_words, latin_token

SHOWN = 10  # of a talk's latest changes, how many the page has at hand to undo; each answer brings the ones before
SHOWN_LINES = 100  # and at most this many lines between them, but for the latest change's: one fix can touch them all
UNDONE = 100  # how many undone changes are still known by their ids
CHANGE_ID = re.compile(r"[\w-]{8,64}", re.ASCII)
NEWER = "A newer fix was made since. Undo that one first."
MOVED = "Its line has changed since."


def history_path(transcript_json: Path) -> Path:
    return transcript_json.with_name(f".{transcript_json.stem}.fixes.json")


def read_history(transcript_json: Path) -> dict:
    """The talk's "changes", oldest first, and those "undone" lately. A history that is there but can't be read raises:
    taken for an empty one, the next save would write over it. A damaged one is set aside, for the same reason."""
    path = history_path(transcript_json)
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        return {"changes": list(saved["changes"]), "undone": list(saved["undone"])}
    except FileNotFoundError:
        pass
    except (ValueError, KeyError, TypeError) as error:
        print(f"{path.name} is damaged and was set aside ({error!r}).", flush=True)
        os.replace(path, path.with_name(f"{path.name}.damaged"))
    return {"changes": [], "undone": []}


def made(history: dict, segments: list[dict]) -> dict:
    """The history without its latest changes that the transcript doesn't have: a write that failed can leave them
    (Fixes.write_changes). Those are the ones whose lines all read as they did before the first of them."""
    changes = history["changes"]
    before, after, kept = {}, {}, len(changes)
    for index in reversed(range(len(changes))):
        for line in changes[index]["lines"]:
            before[line["segment"]] = line["text"]
            after.setdefault(line["segment"], line["now"])
        if all(_text(segments, number) == text != after[number] for number, text in before.items()):
            kept = index
    return {**history, "changes": changes[:kept]}


def _text(segments: list[dict], number: int) -> str | None:
    return segments[number].get("text", "") if 0 <= number < len(segments) else None


def write_history(transcript_json: Path, history: dict) -> None:
    write_json(history_path(transcript_json), history, indent=None)  # it only grows, and goes out with every fix


def for_page(history: dict) -> list[dict]:
    """The latest changes as the page takes them back: what each was, and its lines before it."""
    fields = ("id", "kind", "segment", "start", "heard", "correct", "remembered")
    shown = ("segment", "text", "fixes", "suggestions", "gujlish")
    latest, count = [], 0
    for entry in reversed(history["changes"][-SHOWN:]):
        count += len(entry["lines"])
        if latest and count > SHOWN_LINES:
            break
        lines = [{key: line[key] for key in shown} for line in entry["lines"]]
        latest.insert(0, {**{key: entry[key] for key in fields}, "lines": lines})
    return latest


def with_ids(changes: list, ids) -> list:
    """The changes a page saves together, each with its id: the page sends those beside them, in the same order."""
    if not isinstance(ids, list) or len(ids) != len(changes):
        return changes
    return [{"id": name, **item} if isinstance(item, dict) else item for item, name in zip(changes, ids, strict=True)]


def change_id(body: dict) -> str | None:
    """The change's id, when the page gave it one: it can then be undone before it is saved, and what it taught can be
    taken back. The page always does; one opened before this version doesn't, and for it only the lines go back."""
    given = body.get("id")
    return given if isinstance(given, str) and CHANGE_ID.fullmatch(given) else None


def parse_undo(body: dict) -> dict:
    """An undo as the page sends it, checked (see fixes.parse_fix)."""
    given = body.get("id")
    if not isinstance(given, str) or not CHANGE_ID.fullmatch(given):
        return {"error": "Choose the fix to undo."}
    return {"kind": "undo", "id": given}


def lines_now(talk: dict, numbers) -> list[dict]:
    """Copies of these lines as they are, to note with the change about to be made in them."""
    lines = []
    for number in sorted(set(numbers)):
        segment, gujlish = talk["data"]["segments"][number], talk["gujlish"]
        line = {"segment": number, "text": segment.get("text", ""), "fixes": segment.get("fixes", [])}
        line.update(suggestions=segment.get("suggestions", []), gujlish=gujlish[number] if gujlish else None)
        lines.append(copy.deepcopy(line))
    return lines


def note_change(talk: dict, change: dict, outcome: dict, before: list[dict], result: dict, **words) -> None:
    """Add a change just made to the talk's history. `words`: what was heard, and what replaced it."""
    segments = talk["data"]["segments"]
    lines = [{**line, "now": segments[line["segment"]].get("text", "")} for line in before]
    entry = {"id": change["id"] or uuid4().hex, **{key: change[key] for key in ("kind", "segment", "start")}}
    entry.update(words, remembered=bool(change.get("remember")), at=datetime.now().isoformat(timespec="seconds"))
    entry.update(result=result, lines=lines)
    talk["history"]["changes"].append(entry)
    outcome["history"] = True


def find(entries: list[dict], change: dict) -> dict | None:
    return next((entry for entry in entries if entry["id"] == change["id"]), None)


def settled(talk: dict, change: dict, outcome: dict) -> dict | None:
    """The result of a change sent before, or None. The page sends one again when its answer was lost; by then another
    device may have undone it. The answer brings its lines as they are now."""
    history, undoing = talk["history"], change["kind"] == "undo"
    entry = find(history["undone"], change) or (None if undoing else find(history["changes"], change))
    if entry is None:
        return None
    outcome["shown"].update(line["segment"] for line in entry["lines"])
    return dict(entry["undo" if undoing else "result"])


def make_undo(talk: dict, change: dict, outcome: dict, transliterator) -> dict:
    """Take back the talk's latest change: its lines as they were, and what it taught. Answers its result.
    `transliterator()` spells words in Gujlish."""
    history, segments, gujlish = talk["history"], talk["data"]["segments"], talk["gujlish"]
    entry = find(history["changes"], change)
    if entry is None:  # undone, so long ago that `settled` no longer knows it
        return {"ok": True, "undone": True}
    numbers = {line["segment"] for line in entry["lines"]}
    if entry is not history["changes"][-1]:
        outcome["held"] |= numbers
        return {"ok": False, "error": NEWER}
    moved = any(_text(segments, line["segment"]) != line["now"] for line in entry["lines"])
    result = {"ok": False, "error": MOVED} if moved else {"ok": True, "undone": True}
    # Out of the changes even when its line is left alone, so it doesn't stand in the way of the ones before it.
    history["changes"].pop()
    gone = {"id": entry["id"], "result": entry["result"], "undo": result, "lines": [{"segment": n} for n in numbers]}
    history["undone"] = [*history["undone"], gone][-UNDONE:]
    outcome["history"] = outcome["undid"] = True
    if moved:
        outcome["held"] |= numbers
        return result
    unlearn(talk["dictionary"], entry["id"], outcome["dropped"])
    outcome["dictionary"] = True
    for line in entry["lines"]:
        segment, text = segments[line["segment"]], line["text"]
        segment["text"] = text
        for field in ("fixes", "suggestions"):
            if line[field]:
                segment[field] = line[field]
            else:
                segment.pop(field, None)
        if gujlish is not None:
            tokens = line["gujlish"]
            if tokens is None:  # the Gujlish was written after the change
                spellings = transliterator().spellings(gujarati_words(text))
                tokens = [latin_token(word, spellings) for word in text.split()]
            gujlish[line["segment"]] = tokens
    outcome["changed"] |= numbers
    outcome["fixed"] = True
    return result
