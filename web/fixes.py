"""Word fixes and dismissed suggestions: checking them, making them in a talk, and teaching the dictionary. Undoing one
(web/undo.py) is one more kind of change, saved with the others."""

import json
import time
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from threading import Lock, Thread
from uuid import uuid4

from flask import abort, jsonify, request

from transcriber.files.storage import stage_paths
from transcriber.files.textutil import write_files
from transcriber.speech.dictionary import clips_dir, reject, remember, save_clip
from transcriber.speech.dictionary import load as load_dictionary
from transcriber.speech.dictionary import save as save_dictionary
from transcriber.speech.edits import gujlish_from, matches, replace_words, save_transcript, transcript_text
from transcriber.speech.gujlish import (
    KnownWordsOnly,
    Transliterator,
    XlitEngine,
    gujlish_text,
    gujlish_writes,
    xlit_installed,
)
from web import undo
from web.parts import Part, get, post
from web.search import service as search_service
from web.steps import busy
from web.talkfiles import read_if_there, talk_rev, transcript_view, view_segments
from web.workers import STAGES

EDIT_LIMIT = 1000  # characters a word fix may put in: a whole passage at most
# characters of a fix the dictionary remembers (what was heard, and what replaces it), as many as the editor suggests
# spellings for: every later transcription applies each one
RULE_LIMIT = 200
CHANGES_LIMIT = 50  # word fixes and dismissals saved together (POST /api/jobs/<id>/changes)
CHANGED = "This part of the transcript has changed. Reload the page and try again."
HELD_BACK = "An earlier fix in this line wasn't saved."
# A word fix's reads and writes go to the storage at the same time: on a bucket each file is a round trip.
FILE_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="asr-files")


class Refused(Exception):
    """A request refused as a whole: its message, and the HTTP status to answer with."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


def parse_fix(body) -> dict:
    """A word fix as the page sends it, checked: the change for make_changes, or {"error": why not}."""
    try:
        if not isinstance(body, dict):
            raise TypeError
        number, start, end = int(body["segment"]), int(body["start"]), int(body["end"])
        heard = str(body["heard"])
        correct = " ".join(str(body["correct"]).split())
        correct_gujlish = " ".join(str(body.get("correct_gujlish") or "").split())
    except (KeyError, TypeError, ValueError):
        return {"error": "Choose the words to replace."}
    if not correct:
        return {"error": "Type the correct word."}
    if max(len(correct), len(correct_gujlish)) > EDIT_LIMIT:
        return {"error": f"Keep a fix to {EDIT_LIMIT} characters."}
    remembered = bool(body.get("remember", True))
    if remembered and max(len(heard), len(correct), len(correct_gujlish)) > RULE_LIMIT:
        message = f"Fixes of up to {RULE_LIMIT} characters are remembered. Untick Remember to fix a longer passage."
        return {"error": message}
    return {
        "kind": "fix", "id": undo.change_id(body), "segment": number, "start": start, "end": end, "heard": heard, "correct": correct,
        "correct_gujlish": correct_gujlish, "everywhere": bool(body.get("everywhere")), "remember": remembered,
        "always": bool(body.get("always")), "line": None,
    }  # fmt: skip


def parse_dismiss(body) -> dict:
    """A dismissed suggestion as the page sends it, checked (see parse_fix)."""
    try:
        if not isinstance(body, dict):
            raise TypeError
        number, start, end, rule_id = int(body["segment"]), int(body["start"]), int(body["end"]), str(body["rule"])
    except (KeyError, TypeError, ValueError):
        return {"error": "Choose the suggestion to dismiss."}
    name = undo.change_id(body)
    return {"kind": "dismiss", "id": name, "segment": number, "start": start, "end": end, "rule": rule_id, "line": None}


def parse_change(item) -> dict:
    """One of /changes' items: a fix or a dismissal, with `line`, the text of its line as the page saw it; or the undo
    of one."""
    kind = item.get("kind") if isinstance(item, dict) else None
    if kind == "undo":
        return undo.parse_undo(item)
    if kind not in ("fix", "dismiss"):
        return {"error": "Choose the words to replace."}
    change = parse_fix(item) if kind == "fix" else parse_dismiss(item)
    line = item.get("line")
    if "error" in change or line is None:
        return change
    if not isinstance(line, str):
        return {"error": "Choose the words to replace." if kind == "fix" else "Choose the suggestion to dismiss."}
    return {**change, "line": line}


def named_clips(dictionary: dict) -> set:
    return {example.get("clip") for rule in dictionary["corrections"]
            for example in (*rule.get("examples", []), *rule.get("rejected", []))}  # fmt: skip


def make_dismissal(talk: dict, change: dict, outcome: dict) -> dict | str:
    """Drop the suggestion, and keep this place in the dictionary as a time it was wrong. Its result, or why not."""
    segment = talk["data"]["segments"][change["segment"]]
    suggestions = segment.get("suggestions", [])
    place = (change["start"], change["end"], change["rule"])
    found = next((s for s in suggestions if (s["start"], s["end"], s.get("rule")) == place), None)
    if found is None:
        return CHANGED
    before = undo.lines_now(talk, [change["segment"]])
    suggestions.remove(found)
    if not suggestions:
        segment.pop("suggestions", None)
    example = evidence(talk["data"], talk["json"], segment, segment.get("text", ""), change["start"])
    rule = reject(talk["dictionary"], change["rule"], example, outcome["dropped"], fix=change["id"])
    if rule:
        outcome["clips"] += [clip for clip in [keep_clip(talk["job"], rule, example)] if clip]
        outcome["dictionary"] = True
    outcome["changed"].add(change["segment"])
    result = {"ok": True, "dismissed": True}
    heard = " ".join(segment.get("text", "").split()[change["start"] : change["end"]])
    undo.note_change(talk, change, outcome, before, result, heard=heard, correct=found.get("correct", ""))
    return result


def files_after(cached: dict | None, talk: dict) -> dict | None:
    """The talk's files for the cache after a save (talk_files, made from what was just written and the cached
    files for the rest), or None to read them again: when it was not cached, or its Gujlish didn't load."""
    gujlish = talk["gujlish"]
    if cached is None or (cached["gujlish_tokens"] is None) != (gujlish is None):
        return None
    segments = talk["data"]["segments"]
    files = {**cached, "text": transcript_text(segments) + "\n", "segments": view_segments(segments)}
    files["rev"] = talk_rev(talk["json"], gujlish is not None)
    files["undo"] = undo.for_page(talk["history"])
    if gujlish is not None:
        files.update(gujlish_tokens=gujlish, gujlish_text=gujlish_text(gujlish))
    if "english_made_from" in cached:
        lines, stale = search_service.english_lines(segments, cached["english_made_from"])
        files["english"] = {"english_stale": stale, "english_segments": lines}

    def characters(entry):  # what changes in the size talk_files counts: the transcript (twice), Gujlish and undo
        tokens, saved = entry["gujlish_tokens"] or [], len(json.dumps(entry["undo"]))
        latin = len(entry["gujlish_text"] or "") + sum(len(t) for ts in tokens for t in ts)
        return 2 * len(entry["text"]) + latin + saved

    files["size"] = cached["size"] - characters(cached) + characters(files)
    return files


def evidence(data: dict, transcript_json: Path, segment: dict, context: str, start: int) -> dict:
    """Where a fix (or a rejected suggestion) happened: the recording, the sentence as heard and roughly when the
    word was said (estimated from its place in the sentence: the recognizer gives no word times)."""
    tokens, seconds = context.split(), segment["end"] - segment["start"]
    return {
        "recording": data.get("source"),
        "run": transcript_json.parent.name,
        "start": segment["start"],
        "end": segment["end"],
        "at": round(segment["start"] + seconds * len(" ".join(tokens[:start])) / max(1, len(context)), 2),
        "context": context,
    }


def keep_clip(job: dict, rule: dict, example: dict):
    """Name the audio clip for this example and return what save_clip needs to cut it, or None."""
    recording = Path(job.get("source") or "")
    if not rule or not recording.is_file():
        return None
    example["clip"] = f"{rule['id']}-{uuid4().hex[:6]}.ogg"
    return recording, example["start"], example["end"], clips_dir() / example["clip"]


class Fixes(Part):
    """Changes to a talk's words."""

    def __init__(self, site):
        super().__init__(site)
        # Remembered fixes' audio clips are cut one at a time: a batch could start dozens of FFmpegs.
        self.clip_turn = Lock()
        self.xlit: XlitEngine | None = None  # the IndicXlit engine for editor suggestions, loaded on first use

    def transliterator(self, overrides):
        if self.xlit is None and xlit_installed():
            self.xlit = XlitEngine()
        return Transliterator(self.xlit or KnownWordsOnly(), overrides)

    @post("/api/jobs/<job_id>/changes")
    def save_changes(self, job_id):
        """Word fixes and dismissed suggestions made on the page, saved together and in order: see make_changes. The
        answer gives each change's result, and the lines they touched as the talk now shows them."""
        with self.lock:
            self.site.catalogue.find_job(job_id)
        body = request.get_json(silent=True)
        changes = body.get("changes") if isinstance(body, dict) else None
        if not isinstance(changes, list) or not 1 <= len(changes) <= CHANGES_LIMIT:
            return jsonify(error=f"Send between 1 and {CHANGES_LIMIT} changes."), 400
        changes = undo.with_ids(changes, body.get("ids"))
        busy_answer = ("Gujlish is still being written. Your fixes will be saved when it finishes.", 503)
        try:
            return jsonify(self.make_changes(job_id, [parse_change(item) for item in changes], busy_answer))
        except Refused as refusal:
            return jsonify(error=str(refusal)), refusal.status

    @post("/api/jobs/<job_id>/edit")
    def edit_job(self, job_id):
        """Replace words in the transcript (and the same words elsewhere in it, if asked), keep the Gujlish in step,
        and remember the fix for future recordings unless told not to."""
        with self.lock:
            self.site.catalogue.find_job(job_id)
        return self.one_change(job_id, parse_fix(request.get_json(silent=True) or {}))

    @post("/api/jobs/<job_id>/dismiss")
    def dismiss_suggestion(self, job_id):
        """Reject a dictionary suggestion in one place: the words stay as heard, and the dictionary keeps this place
        (sentence and audio clip) as a time the fix was wrong."""
        with self.lock:
            self.site.catalogue.find_job(job_id)
        return self.one_change(job_id, parse_dismiss(request.get_json(silent=True) or {}))

    def one_change(self, job_id: str, change: dict):
        """/edit and /dismiss: one change, answered as they always were."""
        if "error" in change:
            return jsonify(error=change["error"]), 400
        busy_answer = ("Gujlish is still being written. Try again in a moment.", 409)
        try:
            (result,) = self.make_changes(job_id, [change], busy_answer, with_lines=False)["results"]
        except Refused as refusal:
            return jsonify(error=str(refusal)), refusal.status
        if not result["ok"]:
            return jsonify(error=result["error"]), 409
        return jsonify({key: value for key, value in result.items() if key != "ok"})

    def make_changes(
        self, job_id: str, changes: list[dict], busy_answer: tuple[str, int], with_lines: bool = True
    ) -> dict:
        """Make `changes` (parse_change's) to a finished talk, in order, under one hold of edit_lock, each on the words
        and dictionary the ones before it left. A change whose words are no longer there, or whose line the page saw
        differently, is refused, and so are later ones in the lines it would have changed, as the page made those on
        top of it. It is all then saved once (write_changes), the dictionary last, so a fix that could not be saved
        teaches nothing. A change made already, sent again as its answer was lost, is known by its id and
        not made twice. Raises Refused for a request refused as a whole, which changes nothing: `busy_answer` while the
        Gujlish is being written and the changes include a fix or an undo. Answers each change's result and,
        `with_lines`, the lines they touched (changed_lines)."""
        began = time.monotonic()
        with self.lock:
            job = dict(self.site.catalogue.find_job(job_id))
        if job.get("status") != "complete" or not job.get("json"):
            raise Refused("Finish the transcript first.", 409)
        with self.edit_lock:
            locked = time.monotonic()
            self.unless_deleted(job)
            with self.lock:
                gujlish_busy = busy(self.jobs.get(job_id) or job, "gujlish")
            if gujlish_busy and any(change.get("kind") in {"fix", "undo"} for change in changes):
                raise Refused(*busy_answer)
            cached, generation = self.site.views.get(job["run_dir"])
            transcript_json = Path(job["json"])
            paths = stage_paths(transcript_json)
            reads = [
                FILE_POOL.submit(transcript_json.read_text, encoding="utf-8"),
                FILE_POOL.submit(read_if_there, paths["gujlish_json"]),
                FILE_POOL.submit(load_dictionary),
                FILE_POOL.submit(undo.read_history, transcript_json),
            ]
            data = json.loads(reads[0].result())
            gujlish, engine = gujlish_from(reads[1].result(), data["segments"])
            dictionary, history = reads[2].result(), undo.made(reads[3].result(), data["segments"])
            read = time.monotonic()
            talk = {"data": data, "gujlish": gujlish, "dictionary": dictionary, "history": history}
            talk.update(json=transcript_json, job=job)
            # The lines changed, those held back by a refused change, and those of changes made already; whether a fix,
            # the dictionary or the history changed, and whether by an undo; the audio clips the dictionary's new
            # examples name, and those of examples it no longer keeps.
            outcome = {"changed": set(), "held": set(), "shown": set(), "fixed": False, "dictionary": False}
            outcome.update(history=False, undid=False, clips=[], dropped=[])
            results = [self.apply_change(talk, change, outcome) for change in changes]
            applied = time.monotonic()
            if outcome["changed"] or outcome["history"]:
                self.write_changes(talk, outcome, engine)
                if self.trusted:
                    try:
                        after = files_after(cached, talk)
                    except Exception as error:  # saved all the same: the talk is read again next time
                        print(f"word changes saved · the talk is read again next time: {error!r}", flush=True)
                        after = None
                    self.site.views.swap(job["run_dir"], generation, after)
            written = time.monotonic()
            answer = {"results": results, **(self.changed_lines(job, talk, outcome) if with_lines else {})}
            saved = sum(result["ok"] for result in results)
            print(
                f"word changes saved · {saved} saved, {len(results) - saved} refused · read {read - locked:.2f} s · "
                f"apply {applied - read:.2f} s · write {written - applied:.2f} s · total {time.monotonic() - began:.2f} s",
                flush=True,
            )
        kept = named_clips(dictionary)
        for clip in outcome["clips"]:  # those still kept: a later change may have dropped an earlier one's example
            if clip[-1].name in kept:
                Thread(target=self.cut_clip, args=clip, daemon=True).start()
        return answer

    def cut_clip(self, *clip) -> None:
        """Cut a new example's clip, one at a time. A later save may drop the example while it waits its turn or is
        being cut (and delete its clip before there is one): the dictionary is read again after, and a clip it no
        longer names goes."""
        with self.clip_turn:
            save_clip(*clip)
        try:
            if clip[-1].name not in named_clips(load_dictionary()):
                clip[-1].unlink(missing_ok=True)
        except OSError:  # unread: the clip stays, unused
            pass

    def changed_lines(self, job: dict, talk: dict, outcome: dict) -> dict:
        """The lines the changes touched, with `rev` and the stale flags, as the talk's next GET shows them. Should the
        talk's files not read (when they weren't in memory), the lines are what was just written."""
        segments = talk["data"]["segments"]
        with self.lock:
            state = {key: self.site.steps.stage_view(self.jobs.get(job["id"]) or job, key) for key in STAGES}
        try:
            view = transcript_view(self.site.talks.finished_files(job, state), state)
        except (OSError, ValueError):
            view = {"segments": view_segments(segments), "gujlish_tokens": talk["gujlish"]}
        tokens = view["gujlish_tokens"]
        lines = [
            {
                "segment": number,
                **{key: view["segments"][number][key] for key in ("text", "fixes", "suggestions")},
                "gujlish": None if tokens is None else tokens[number],
            }
            for number in sorted(outcome["changed"] | outcome["held"] | outcome["shown"])
            if 0 <= number < len(segments)
        ]
        flags = {key: view[key] for key in ("rev", "english_stale", "captions_stale", "summary_stale") if key in view}
        return {"lines": lines, "undo": undo.for_page(talk["history"]), **flags}

    def apply_change(self, talk: dict, change: dict, outcome: dict) -> dict:
        """Make one change to the talk in memory (make_changes), noting what it changed in `outcome`; its result."""
        if "error" in change:
            return {"ok": False, "error": change["error"]}
        segments = talk["data"]["segments"]
        known = undo.settled(talk, change, outcome)
        if known:
            return known
        if change["kind"] == "undo":
            return undo.make_undo(talk, change, outcome, lambda: self.transliterator(talk["dictionary"]["gujlish"]))
        number = change["segment"]
        segment = segments[number] if 0 <= number < len(segments) else None
        if number in outcome["held"]:
            result = HELD_BACK
        elif segment is None or change["line"] not in (None, segment.get("text", "")):
            result = CHANGED
        else:
            result = (self.make_fix if change["kind"] == "fix" else make_dismissal)(talk, change, outcome)
        if isinstance(result, dict):
            return result
        outcome["held"].add(number)
        if change["kind"] == "fix" and change["everywhere"]:
            outcome["held"].update(n for n, _ in matches(segments, change["heard"]))
        return {"ok": False, "error": result}

    def make_fix(self, talk: dict, change: dict, outcome: dict) -> dict | str:
        """Replace the words (everywhere, if asked), keep the Gujlish in step, and remember the fix unless told not to.
        Its result, or why it can't be made."""
        segments, gujlish, dictionary = talk["data"]["segments"], talk["gujlish"], talk["dictionary"]
        number, start, end, heard = change["segment"], change["start"], change["end"], change["heard"]
        segment = segments[number]
        tokens = segment.get("text", "").split()
        if not 0 <= start < end <= len(tokens) or " ".join(tokens[start:end]) != heard:
            return CHANGED
        context = segment["text"]
        heard_gujlish = " ".join(gujlish[number][start:end]) if gujlish else ""
        places = [(number, start)]
        if change["everywhere"]:
            size = end - start
            places += [(n, s) for n, s in matches(segments, heard) if n != number or s + size <= start or s >= end]
        before = undo.lines_now(talk, [n for n, _ in places])
        # The transliterator is made for each fix: it holds the spellings the fixes before it remembered.
        words = self.transliterator(dictionary["gujlish"])
        correct = change["correct"]
        latin = replace_words(segments, gujlish, places, end - start, correct, change["correct_gujlish"], words)
        if change["remember"]:
            example = evidence(talk["data"], talk["json"], segment, context, start)
            latin, always, dropped = " ".join(latin), change["always"], outcome["dropped"]
            rule = remember(
                dictionary, heard, correct, heard_gujlish, latin, example, always, dropped, fix=change["id"]
            )
            outcome["clips"] += [clip for clip in [keep_clip(talk["job"], rule, example)] if clip]
            outcome["dictionary"] = True
        outcome["changed"].update(n for n, _ in places)
        outcome["fixed"] = True
        result = {"ok": True, "replaced": len(places), "remembered": change["remember"]}
        undo.note_change(talk, change, outcome, before, result, heard=heard, correct=correct)
        return result

    def write_changes(self, talk: dict, outcome: dict, engine: str) -> None:
        """Save what the changes changed. A write can fail and leave the ones before it, so they go in an order that can
        be gone on from: a fix is noted in the history, then made in the talk's files, then taught to the dictionary. One
        noted but not made is passed over (undo.made). An undo goes the other way round, and unlearning twice is
        unlearning once. The first write that failed is raised, and the talk is read again next time."""
        writes = [self.write_history, self.write_files, self.write_dictionary]
        try:
            for write in reversed(writes) if outcome["undid"] else writes:
                write(talk, outcome, engine)
        except BaseException:
            self.site.views.forget(talk["job"]["run_dir"])  # also after a write that failed partway
            raise
        finally:
            self.site.searcher.touch(talk["job"]["id"])

    def write_history(self, talk: dict, outcome: dict, engine: str) -> None:
        if outcome["history"]:
            undo.write_history(talk["json"], talk["history"])

    def write_files(self, talk: dict, outcome: dict, engine: str) -> None:
        """The transcript and its Gujlish, every file at the same time. All the writes have ended when this returns."""
        futures = []
        try:
            if outcome["changed"]:
                futures += save_transcript(talk["json"], talk["data"], FILE_POOL)
            if outcome["fixed"] and talk["gujlish"] is not None:
                writes = gujlish_writes(talk["json"], talk["data"], talk["gujlish"], engine)
                futures += write_files(writes, FILE_POOL)
        finally:
            wait(futures)
        for future in futures:
            future.result()

    def write_dictionary(self, talk: dict, outcome: dict, engine: str) -> None:
        if outcome["dictionary"]:
            save_dictionary(talk["dictionary"])
            for name in outcome["dropped"]:  # only now: had the dictionary not been saved, it would still name them
                (clips_dir() / name).unlink(missing_ok=True)

    def unless_deleted(self, job: dict) -> None:
        """404 when the talk was deleted after the request found it. The caller holds edit_lock, which a delete takes
        as it begins, so a fix that gets past this one writes before the folder goes."""
        if job["run_dir"] in self.site.catalogue.deleted:
            abort(404)

    @get("/api/transliterate")
    def transliterate_text(self):
        """Suggestions for the word editor: Gujarati for typed Gujlish (to=gu), or Gujlish for typed Gujarati."""
        text, to = request.args.get("text", "")[:200], request.args.get("to")
        if to not in {"gu", "latin"}:
            abort(400)
        try:
            words = self.transliterator(load_dictionary()["gujlish"])
            options = words.gujarati_options(text) if to == "gu" else [words.latin_text(text)] if text.strip() else []
        except (ImportError, OSError, RuntimeError, ValueError):
            options = []
        return jsonify(options=[option for option in options if option.strip()])
