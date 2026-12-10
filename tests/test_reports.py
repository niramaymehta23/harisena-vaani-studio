"""What the hosted site tells Google's Error Reporting, which emails the owner: each talk or step that failed, and each
crash of the site, as a report of its own. A reached GPU limit and a pause are no failure, and off Cloud Run nothing is
said. The GPU is a stand-in, and the reports are read from what the site prints."""

import contextlib
import io
import json
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from tests.helpers import DeferredExecutor, background_check_done
from tests.test_parallel_talks import ParallelBase, until
from web.reports import REPORT_TYPE, site_crashed, talk_failed
from web.runfiles import run_id
from web.upkeep import Upkeep

ON_CLOUD_RUN = SimpleNamespace(cloud_run=True, site_url="https://site.example")


def reports(output: str) -> list[dict]:
    """The reports among the lines of the log. One split over two lines would not be read as one."""
    return [json.loads(line) for line in output.splitlines() if REPORT_TYPE in line]


def name(report: dict) -> str:
    return report["context"]["reportLocation"]["functionName"]


class TestReport(unittest.TestCase):
    def said(self, act) -> list[dict]:
        with contextlib.redirect_stdout(io.StringIO()) as output, patch.dict("os.environ", {"K_SERVICE": "the-site"}):
            act()
        return reports(output.getvalue())

    def test_a_report_is_one_line_in_googles_format(self):
        """https://docs.cloud.google.com/error-reporting/docs/formatting-error-messages: with "@type" and a message it is
        always taken as an error; with no stack trace it needs a report location."""
        (report,) = self.said(lambda: talk_failed(ON_CLOUD_RUN, "a1b2", "Translating", "two\nlines, આજે"))
        self.assertEqual(
            report["@type"], "type.googleapis.com/google.devtools.clouderrorreporting.v1beta1.ReportedErrorEvent"
        )
        self.assertEqual(report["severity"], "ERROR")
        self.assertEqual(report["serviceContext"], {"service": "the-site"})
        self.assertEqual(
            report["message"],
            "Translating failed for a talk: two\nlines, આજે Open it: https://site.example/#talk=a1b2",
        )
        self.assertEqual(set(report["context"]["reportLocation"]), {"filePath", "lineNumber", "functionName"})

    def test_a_report_stands_on_its_own_line_whatever_another_thread_is_printing(self):
        """print() writes its text and then its line end, and a report can come between the two."""

        def act():
            print("word changes saved", end="")
            talk_failed(ON_CLOUD_RUN, "a1b2", "Translating", "no")
            print()

        self.assertEqual(len(self.said(act)), 1)

    def test_a_long_message_still_ends_with_the_talks_address(self):
        (report,) = self.said(lambda: talk_failed(ON_CLOUD_RUN, "a1b2", "Translating", "x" * 100_000))
        self.assertLess(len(report["message"]), 3000)
        self.assertTrue(report["message"].endswith("https://site.example/#talk=a1b2"))

    def test_failures_that_should_each_be_emailed_have_names_of_their_own(self):
        """Without a stack trace Google groups reports by function name and the message's first words, and emails about a
        new group only."""
        with patch("web.reports.datetime") as clock:
            names = []
            for minute, talk, step in (
                ("2026-12-10 09:00", "a1b2", "Translating"),
                ("2026-12-10 09:00", "c3d4", "Translating"),
                ("2026-12-10 09:00", "a1b2", "Transcription"),
                ("2026-12-10 09:05", "a1b2", "Translating"),  # tried again
            ):
                clock.now.return_value = at(minute)
                names += map(name, self.said(lambda: talk_failed(ON_CLOUD_RUN, talk, step, "no")))
        self.assertEqual(len(set(names)), 4, names)

    def test_the_same_crash_is_one_failure_a_day(self):
        """An address the page asks every few seconds would use up the 20 emails Google sends in an hour."""

        def crash(where, error):
            return lambda: site_crashed(ON_CLOUD_RUN, where, error)

        with patch("web.reports.datetime") as clock:
            names = []
            for minute, act in (
                ("2026-12-10 09:00", crash("GET /api/history", KeyError("a"))),
                ("2026-12-10 17:30", crash("GET /api/history", KeyError("b"))),
                ("2026-12-10 09:00", crash("GET /api/history", OSError("a"))),
                ("2026-12-10 09:00", crash("GET /api/usage", KeyError("a"))),
                ("2026-12-11 09:00", crash("GET /api/history", KeyError("a"))),
            ):
                clock.now.return_value = at(minute)
                names += map(name, self.said(act))
        self.assertEqual(names[0], names[1])
        self.assertEqual(len(set(names)), 4, names)

    def test_nothing_is_said_off_cloud_run(self):
        here = SimpleNamespace(cloud_run=False, site_url="")
        self.assertEqual(self.said(lambda: talk_failed(here, "a1b2", "Translating", "no")), [])
        self.assertEqual(self.said(lambda: site_crashed(here, "GET /", KeyError("a"))), [])


def at(minute: str) -> datetime:
    return datetime.strptime(minute, "%Y-%m-%d %H:%M")


class TestWhatIsReported(ParallelBase):
    def setUp(self):
        super().setUp()
        output = contextlib.redirect_stdout(io.StringIO())
        self.output = output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)
        quiet = contextlib.redirect_stderr(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def app(self, executor=None, **overrides):
        return super().app(executor, cloud_run=True, **overrides)

    def said(self) -> list[dict]:
        return reports(self.output.getvalue())

    def test_a_transcription_that_failed(self):
        client = self.app().test_client()
        first, second = (answer.json["id"] for answer in self.add(client, 2))
        self.assertTrue(until(lambda: len(self.gpu.started) == 2))
        self.gpu.finish(0, code=1, logs=["Error: No speech was detected in this recording."])
        self.gpu.finish(1)
        self.assertTrue(until(lambda: self.statuses(client) == ["error", "complete"]))
        self.assertTrue(until(self.said))
        (report,) = self.said()
        self.assertIn("Transcription failed for a talk: No speech was detected", report["message"])
        self.assertIn(f"https://site.example/#talk={first}", report["message"])
        self.assertIn(first, name(report))

    def test_a_job_that_could_not_be_started(self):
        with patch.object(self.gpu, "start", side_effect=OSError("no answer")):
            client = self.app().test_client()
            self.add(client)
            self.assertTrue(until(self.said))
        (report,) = self.said()
        self.assertIn("Could not start the transcription job (no answer)", report["message"])

    def test_a_fault_of_the_site_while_it_followed_a_transcription(self):
        with patch("web.transcriptions.run_remote", side_effect=ZeroDivisionError("a fault")):
            client = self.app().test_client()
            self.add(client)
            self.assertTrue(until(self.said))
        (report,) = self.said()
        self.assertIn("ZeroDivisionError('a fault')", report["message"])

    def test_a_transcript_taken_in_whose_next_step_could_not_be_queued(self):
        client = self.app().test_client()
        site = self.apps[0].extensions["asr_site"]
        with patch.object(site.steps, "queue_stages", side_effect=OSError("no storage")):
            self.add(client)
            self.assertTrue(until(lambda: self.gpu.started))
            self.gpu.finish(0)
            self.assertTrue(until(lambda: self.statuses(client) == ["complete"]))
        (report,) = self.said()
        self.assertIn("no storage", report["message"])

    def test_a_talk_deleted_as_its_transcript_is_taken_in_is_no_failure(self):
        client = self.app().test_client()
        catalogue = self.apps[0].extensions["asr_site"].catalogue
        took_in = catalogue.took_in

        def deleted_meanwhile(job):
            took_in(job)
            self.assertEqual(client.post(f"/api/jobs/{job['id']}/delete").status_code, 200)

        with patch.object(catalogue, "took_in", deleted_meanwhile):
            self.add(client)
            self.assertTrue(until(lambda: self.gpu.started))
            self.gpu.finish(0)
            self.assertTrue(until(lambda: self.statuses(client) == []))
            self.let_go()
        self.assertEqual(self.said(), [])

    def test_a_gpu_job_that_died_while_the_site_slept(self):
        """It is started again by itself, and paid for again, so the owner hears of it each time."""
        ended = "projects/p/locations/r/jobs/gpu/executions/gpu-9"
        self.unfinished(1, execution=ended)
        client = self.app().test_client()
        client.get("/api/history")
        self.assertTrue(until(lambda: self.gpu.started))
        (report,) = self.said()
        self.assertIn("ended without a result, so the site is starting it again", report["message"])
        self.gpu.finish(0)
        self.assertTrue(until(lambda: self.statuses(client) == ["complete"]))
        self.let_go()
        self.assertEqual(len(self.said()), 1)

    def test_a_wake_up_that_could_not_be_booked(self):
        """Talks still go on while a page is open, so nothing else would show that this is broken."""
        self.tasks.fails = True
        client = self.app().test_client()
        self.add(client)
        self.assertTrue(until(lambda: self.gpu.started))
        (report,) = self.said()
        self.assertIn("booking a wake-up", report["message"])
        self.assertIn("Cloud Tasks is down", report["message"])

    def test_a_step_that_failed_with_its_full_reason(self):
        """The page shows a Gemini failure in plain words; the owner's report keeps what Gemini said."""
        failure = "Error: HTTP 403 from Gemini: the key is turned off"
        with patch("web.steps.run_worker", return_value=(1, [failure])):
            client = self.app().test_client()
            (talk,) = self.add(client)
            self.assertTrue(until(lambda: self.gpu.started))
            self.gpu.finish(0)
            self.assertTrue(until(self.said))
        (report,) = self.said()
        self.assertIn("Writing Gujlish failed for a talk: HTTP 403 from Gemini", report["message"])
        self.assertIn(talk.json["id"], name(report))

    def test_a_fault_of_the_site_in_a_step(self):
        with patch("web.steps.run_worker", side_effect=ZeroDivisionError("a fault")):
            client = self.app().test_client()
            self.add(client)
            self.assertTrue(until(lambda: self.gpu.started))
            self.gpu.finish(0)
            self.assertTrue(until(self.said))
        (report,) = self.said()
        self.assertIn("Writing Gujlish failed for a talk", report["message"])
        self.assertIn("ZeroDivisionError('a fault')", report["message"])

    def test_a_reached_limit_and_a_pause_are_not_failures(self):
        for number in (1, 2, 3):
            self.unfinished(number)
        client = self.app(gpu_hours_per_month=0.05).test_client()  # room for two
        client.get("/api/history")
        self.assertTrue(until(lambda: self.statuses(client).count("error") == 1))
        self.assertTrue(until(lambda: len(self.gpu.started) == 2))
        running = run_id(self.gpu.started[0]["run_dir"])
        self.assertTrue(until(lambda: client.post(f"/api/jobs/{running}/pause").status_code == 200))
        self.gpu.finish(1)
        self.assertTrue(until(lambda: sorted(self.statuses(client)) == ["complete", "error", "paused"]))
        self.let_go()  # every thread has said what it had to
        self.assertEqual(self.said(), [])

    def test_a_talk_given_up_after_restarts_is_reported_once(self):
        ended = "projects/p/locations/r/jobs/gpu/executions/gpu-9"
        run_dir = self.unfinished(1, execution=ended, resumes=3)
        for _ in range(3):
            client = self.app(executor=DeferredExecutor()).test_client()
            (entry,) = client.get("/api/history").json
            self.assertEqual(entry["status"], "error")
            self.assertIn("3 server restarts in a row", entry["message"])
        (report,) = self.said()
        self.assertIn("3 server restarts in a row", report["message"])
        self.assertEqual(client.post(f"/api/jobs/{entry['id']}/resume").status_code, 202)
        self.assertNotIn("failed", self.meta(run_dir))

    def test_a_request_the_site_crashed_on(self):
        app = self.app(executor=DeferredExecutor())
        client = app.test_client()
        client.get("/api/history")
        site = app.extensions["asr_site"]
        with patch.object(site.catalogue, "find_job", side_effect=ZeroDivisionError("a fault")):
            self.assertEqual(client.get(f"/api/jobs/{'0' * 32}").status_code, 500)
            self.assertEqual(client.get(f"/api/jobs/{'1' * 32}").status_code, 500)
        first, second = self.said()
        self.assertIn("The website crashed at GET /api/jobs/<job_id>: ZeroDivisionError: a fault", first["message"])
        self.assertEqual(name(first), name(second))  # whichever talk it was about
        self.assertEqual(client.get(f"/api/jobs/{'0' * 32}").status_code, 404)  # an answer, not a crash
        self.assertEqual(len(self.said()), 2)

    def test_a_talk_the_site_crashed_on_as_it_started(self):
        self.unfinished(1)
        app = self.app(executor=DeferredExecutor())
        with patch.object(app.extensions["asr_site"].upkeep, "resume_run", side_effect=ZeroDivisionError("a fault")):
            app.test_client().get("/api/history")
        (report,) = self.said()
        self.assertIn("ZeroDivisionError: a fault", report["message"])

    def test_a_talk_the_background_check_could_not_pick_up_holds_up_no_other(self):
        self.app(executor=DeferredExecutor()).test_client().get("/api/history")  # saves a catalogue without these two
        for number in (1, 2):
            self.unfinished(number)
        resume_run, tried = Upkeep.resume_run, []

        def first_fails(upkeep, run_dir):
            tried.append(run_dir)
            if len(tried) == 1:
                raise OSError("the bucket did not answer")
            resume_run(upkeep, run_dir)

        with patch.object(Upkeep, "resume_run", first_fails):
            app = self.app(executor=DeferredExecutor())
            client = app.test_client()
            client.get("/api/history")
            self.assertTrue(background_check_done(app))
        self.assertEqual(len(tried), 2)
        self.assertIn("queued", self.statuses(client))
        (report,) = self.said()
        self.assertIn("the bucket did not answer", report["message"])


if __name__ == "__main__":
    unittest.main()
