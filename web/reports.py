"""Telling Google's Error Reporting what failed, so that it emails the owner (docs/deploy-cloud-run.md, "Emails when
something breaks"). On Cloud Run a line of the log in its format is a report; anywhere else nothing is said.

It emails about a failure it has not seen before, and takes two reports for the same one when their function name and the
first words of their message are the same. So here the function name says which failure it is."""

import json
import os
import sys
from datetime import datetime, timezone

from flask import request

# https://docs.cloud.google.com/error-reporting/docs/formatting-error-messages
REPORT_TYPE = "type.googleapis.com/google.devtools.clouderrorreporting.v1beta1.ReportedErrorEvent"
LONGEST = 1500  # characters of what went wrong


def report(settings, failure: str, message: str) -> None:
    """Report one failure. `failure` names it: the same name is the same failure, and is emailed once."""
    if not settings.cloud_run:
        return
    entry = {
        "severity": "ERROR",
        "@type": REPORT_TYPE,
        "message": message,
        "serviceContext": {"service": os.environ.get("K_SERVICE", "website")},
        "context": {"reportLocation": {"filePath": "web/reports.py", "lineNumber": 1, "functionName": failure}},
    }
    # In one piece, and on a line of its own: another thread may have printed a text and not yet its line end.
    sys.stdout.write(f"\n{json.dumps(entry)}\n")
    sys.stdout.flush()


def talk_failed(settings, job_id: str, step: str, message: str) -> None:
    """A talk's transcription or one of its steps failed. Each time is a failure of its own."""
    now = datetime.now(timezone.utc)
    where = f" Open it: {settings.site_url}/#talk={job_id}" if settings.site_url else ""
    report(settings, f"{step} {job_id} {now:%Y-%m-%d %H:%M}", f"{step} failed for a talk: {message[:LONGEST]}{where}")


def site_crashed(settings, where: str, error: BaseException) -> None:
    """The website's own code failed. The same crash is one failure a day: the page asks some addresses again every few
    seconds, and past 20 emails in an hour Google sends none, about anything, for the next 6."""
    now = datetime.now(timezone.utc)
    crash = type(error).__name__
    report(settings, f"{where} {crash} {now:%Y-%m-%d}", f"The website crashed at {where}: {crash}: {error}"[:LONGEST])


def request_crashed(app, exception) -> None:
    """A request the website answered with "Internal Server Error": Flask's got_request_exception."""
    site_crashed(app.extensions["asr_settings"], f"{request.method} {request.url_rule}", exception)
