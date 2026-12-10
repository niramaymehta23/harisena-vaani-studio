"""Worker scripts: the steps after a transcription, running a script and following it, and what its failure says."""

import json
import os
import re
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path
from threading import Thread

from transcriber.files.storage import ROOT, stage_paths
from transcriber.files.textutil import EVENT_PREFIX
from web.cloudjobs import RemoteRun

LOG_TAIL_LINES = 12  # recent subprocess output kept for error messages
# The last line of a Python traceback: the exception's name, then its message if any ("KeyError: 'summary_md'").
CRASH_LINE = re.compile(r"(?:[A-Za-z_]\w*\.)*[A-Za-z_]\w*(?:Error|Exception|Exit|Interrupt)(?:: .*)?")
STOP_GRACE_SECONDS = 10  # a stopped worker is killed if it is still running after this


@dataclass(frozen=True)
class Stage:
    """One stage after transcription. Each goes by several names: job key ("translation"), URL (/translate), worker
    script, output file, and progress event ("translating")."""

    script: str
    output: str  # key in transcriber.files.storage.stage_paths
    verb: str


STAGES = {
    "gujlish": Stage("scripts/transliterate.py", "gujlish_json", "Writing Gujlish"),
    "translation": Stage("scripts/translate.py", "translation_txt", "Translating"),
    "captions": Stage("scripts/captions.py", "captions_json", "Timing the English captions"),
    "summary": Stage("scripts/summarize.py", "summary_md", "Writing the summary & YouTube details"),
}
PROGRESS_EVENTS = {"transliterating", "translating", "aligning", "captioning", "summarizing"}
SITE_SECRETS = ("VAANI_ACCESS_PASSWORD", "VAANI_SECRET_KEY")  # the website's own: no worker needs them
GEMINI_KEYS = ("GEMINI_API_KEY", "GOOGLE_API_KEY")  # only the steps after transcription use Gemini


def stage_output(transcript_json: str, key: str) -> Path:
    return stage_paths(Path(transcript_json))[STAGES[key].output]


def worker_env(command: list[str]) -> dict[str, str]:
    """The environment a worker script runs in: the server's, without the site's secrets, and without the Gemini key
    unless it is a stage's script (STAGES). A transcription uses no Gemini, and runs the Flex model's own code."""
    gemini = Path(command[1]).name in {Path(stage.script).name for stage in STAGES.values()}
    dropped = {*SITE_SECRETS, *(() if gemini else GEMINI_KEYS)}
    return {name: value for name, value in os.environ.items() if name not in dropped}


def run_worker(command: list[str], on_event, on_start=None) -> tuple[int, list[str]]:
    """Run a worker script, passing each progress event to `on_event`; return its exit code and last log lines.
    `on_start` gets the process as soon as it exists, so it can be stopped."""
    logs: list[str] = []
    with subprocess.Popen(
        command,
        cwd=ROOT,
        env=worker_env(command),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        start_new_session=True,  # its own process group, so stopping it also stops the ffmpeg it starts
    ) as worker:
        if on_start:
            on_start(worker)
        for line in worker.stdout:
            logs = [*logs, line.strip()][-LOG_TAIL_LINES:]
            if line.startswith(EVENT_PREFIX):
                on_event(json.loads(line[len(EVENT_PREFIX) :]))
        return worker.wait(), logs


def stop_worker(worker) -> None:
    """Stop a worker and everything it started; kill them if they are still running after a grace period."""
    if isinstance(worker, RemoteRun):  # a Cloud Run GPU job: cancelling it stops the worker inside
        Thread(target=worker.stop, daemon=True).start()
        return

    def send(sig):
        try:
            os.killpg(worker.pid, sig)
        except OSError:
            pass  # already finished

    send(signal.SIGTERM)

    def force():
        try:
            worker.wait(timeout=STOP_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            send(signal.SIGKILL)

    Thread(target=force, daemon=True).start()


def last_error(logs: list[str], fallback: str) -> str:
    """The worker's final "Error: ..." line. When it printed none, `fallback`, followed by the crash when it crashed
    (the last line of a Python traceback, such as "KeyError: 'summary_md'")."""
    for line in reversed(logs):
        if line.startswith("Error:"):
            return line.removeprefix("Error: ")
    crash = next((line for line in reversed(logs) if CRASH_LINE.fullmatch(line)), None)
    return f"{fallback} ({crash})" if crash else fallback


# How a Gemini failure's message begins (transcriber.english.llm.LLMError). The rest can be Google's answer word for
# word (quota names, the project's number), so a hosted site shows its visitors a plain message instead; the server's
# log keeps it all (log_failure).
GEMINI_FAILURE = re.compile(
    r"(?:HTTP (\d{3}) from |Could not reach |Unreadable response from |Unexpected response from )"
)


def plain_error(message: str) -> str:
    """`message` as a hosted site's page shows it: a Gemini failure in plain words, anything else as it is."""
    failure = GEMINI_FAILURE.match(message)
    if not failure:
        return message
    if failure[1] == "429":
        return "Gemini is busy, or this site's Gemini allowance is used up for now. Try again later."
    if failure[1] in {"401", "403"}:
        return "Gemini turned this site's key down. Try again later, or ask the site owner to check it."
    return "Gemini could not finish this step just now. Try again in a moment."


def log_failure(what: str, code: int, logs: list[str]) -> None:
    """Put a failed worker's last output in the server's log (the site's Cloud Run logs), as the page shows one line."""
    print(f"{what} failed (exit code {code}). Its last output:", *(f"  {line}" for line in logs), sep="\n", flush=True)
