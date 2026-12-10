#!/usr/bin/env python3
"""Entry point of the hosted site's GPU job (Cloud Run job, same image as the website). See web/cloudjobs.py.

Runs the worker command the website passed in VAANI_JOB_COMMAND, printing its output to the job's logs, and keeps a
small progress file (VAANI_JOB_EVENTS) in the run's folder on the shared storage bucket up to date for the website.
It also keeps this run's GPU usage file current, so a run that is killed or times out is still counted. When Cloud
Run cancels the execution (Pause, Stop or Delete on the site), the worker is stopped and its progress kept. Last, it
runs the wake-up the website booked (VAANI_JOB_WAKE, web/wakeups.py), so a site nobody has open takes the result in.
"""

import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from transcriber.files.textutil import EVENT_PREFIX, write_json  # noqa: E402
from web import usage  # noqa: E402
from web.googleapi import TASKS_API, GoogleApi  # noqa: E402
from web.settings import MODELS  # noqa: E402

KEEP_EVENTS = 50  # the progress file holds the latest events; the website reads it every couple of seconds
KEEP_LOGS = 12
WRITE_EVERY_SECONDS = 2.0
USAGE_EVERY_SECONDS = 30.0
FINAL_WRITE_WAITS = (0, 2, 5, 10)  # the website waits for the last write (the result): tried again after these seconds
TRANSCRIBE = Path(__file__).resolve().with_name("transcribe.py")
# The flags the website gives a transcription (web/transcriptions.py, process), and whether each takes a value.
FLAGS = {"--mode": True, "--output-dir": True, "--dictionary": True, "--word-times": False, "--progress-json": False}
MODES = {"mixed", "native"}
WAKE_TASK = re.compile(r"projects/[\w.:-]+/locations/[\w-]+/queues/[\w-]+/tasks/[\w-]+", re.ASCII)


def checked(command, progress: Path) -> list[str]:
    """The command to run: the website's, if it is a transcription as the website starts one (Python running
    scripts/transcribe.py on one recording with one of the models, the website's flags only, writing into the run
    folder that holds the progress file), run on this job's own Python. Anything else raises ValueError, so whoever
    could set the job's environment still could not make it run another program."""
    if not isinstance(command, list) or len(command) < 4 or not all(isinstance(word, str) for word in command):
        raise ValueError("it is not a transcription command")
    python, script, recording, model, *flags = command
    if not Path(python).name.startswith("python") or Path(script).resolve() != TRANSCRIBE:
        raise ValueError(f"it runs {python} {script}, not the transcription script")
    if recording.startswith("-") or model not in MODELS:
        raise ValueError(f"it names no recording or an unknown model ({recording!r}, {model!r})")
    index = 0
    while index < len(flags):
        flag = flags[index]
        if flag not in FLAGS:
            raise ValueError(f"unknown flag {flag!r}")
        if FLAGS[flag]:
            value = flags[index + 1] if index + 1 < len(flags) else None
            if value is None or value.startswith("-"):
                raise ValueError(f"{flag} without its value")
            if (flag == "--mode" and value not in MODES) or (flag == "--output-dir" and Path(value) != progress.parent):
                raise ValueError(f"{flag} {value!r}")
            index += 1
        index += 1
    return [sys.executable, *command[1:]]


def run_now(task: str) -> None:
    """Have Cloud Tasks run a task booked for later at once."""
    GoogleApi()._call("POST", f"{TASKS_API}/{task}:run", {})


def wake_site() -> None:
    """Run the wake-up the website booked for this job. When that fails it still comes at the time it was booked for, so
    nothing here may change how the transcription ended."""
    task = os.environ.get("VAANI_JOB_WAKE", "")
    if not WAKE_TASK.fullmatch(task):
        return
    try:
        run_now(task)
    except (OSError, ValueError, KeyError) as error:
        print(f"Could not wake the website now ({error}); it is woken later.", flush=True)


def main() -> int:
    progress = Path(os.environ["VAANI_JOB_EVENTS"])
    execution = os.environ.get("CLOUD_RUN_EXECUTION", f"local-{int(time.time())}")
    run = progress.parent.name
    step = progress.stem.removeprefix(".job-")
    began = time.time()
    # The execution's name, so the website ignores this file if it is still being written after a newer job started.
    state = {"count": 0, "events": [], "logs": [], "done": False, "execution": execution}
    last_write = last_usage = 0.0

    def save(force=False) -> bool:
        """Write the progress file and the usage record when due. A write the storage turns down (a passing error)
        is logged and written again next time: it must never end the transcription the GPU is being paid for."""
        nonlocal last_write, last_usage
        now = time.time()
        try:
            if force or now - last_write >= WRITE_EVERY_SECONDS:
                write_json(progress, state)
                last_write = now
            if force or now - last_usage >= USAGE_EVERY_SECONDS:
                usage.record(execution, began, now, step=step, run=run)
                last_usage = now
        except OSError as error:
            print(f"Could not save the job's progress ({error}); trying again shortly.", flush=True)
            return False
        return True

    try:
        command = checked(json.loads(os.environ["VAANI_JOB_COMMAND"]), progress)
    except ValueError as error:  # the result says why at once, so the website need not wait for the job to end
        state.update(done=True, code=2, logs=[f"Error: Refused the transcription command: {error}."])
        print(state["logs"][-1], flush=True)
        save(force=True)
        wake_site()
        return 2
    worker = subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, start_new_session=True
    )

    def stop(signum, _frame):
        try:
            os.killpg(worker.pid, signal.SIGTERM)  # the worker saves its finished chunks as it goes
        except OSError:
            pass

    signal.signal(signal.SIGTERM, stop)
    save(force=True)
    for line in worker.stdout:
        print(line, end="", flush=True)
        state["logs"] = [*state["logs"], line.strip()][-KEEP_LOGS:]
        if line.startswith(EVENT_PREFIX):
            try:
                event = json.loads(line[len(EVENT_PREFIX) :])
            except ValueError:
                continue
            state["events"] = [*state["events"], event][-KEEP_EVENTS:]
            state["count"] += 1
            save(force=event.get("stage") != "transcribing")  # write at once except for routine chunk progress
        else:
            save()
    code = worker.wait()
    state.update(done=True, code=code)
    for wait in FINAL_WRITE_WAITS:
        time.sleep(wait)
        if save(force=True):
            break
    wake_site()
    return code


if __name__ == "__main__":
    sys.exit(main())
