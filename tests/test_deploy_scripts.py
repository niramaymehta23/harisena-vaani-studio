"""The deploy scripts, run on a copy of the deploy folder with stand-ins for gcloud, git, curl and the Python that runs the
tests, which only note what they were asked: no test reaches Google Cloud, and deploy.sh does not run these tests again. Each stand-in's answers come from the test."""

import base64
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
# A stand-in for a command: notes its arguments, one call per line, then answers as the test said for the first
# pattern its arguments match (ANSWERS holds "pattern<TAB>exit code<TAB>output" lines; output goes to stderr when the
# exit code is not 0, as gcloud's errors do).
STAND_IN = r"""#!/bin/bash
echo "$(basename "$0") $*" >> "$CALLS"
while IFS=$'\t' read -r pattern code output; do
  if [[ -n "$pattern" && "$(basename "$0") $*" == *$pattern* ]]; then
    if [[ "$code" == 0 ]]; then printf '%s\n' "$output"; else printf '%s\n' "$output" >&2; fi
    exit "$code"
  fi
done < "$ANSWERS"
exit 0
"""


class DeployScriptBase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "deploy").mkdir()
        for name in ("deploy.sh", "config.sh", "guardrails.sh", "setup.sh"):
            shutil.copy(ROOT / "deploy" / name, self.root / "deploy" / name)
        shutil.copytree(ROOT / "deploy" / "killswitch", self.root / "deploy" / "killswitch")
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for command in ("gcloud", "git", "curl", "test-python", "openssl"):
            (self.bin / command).write_text(STAND_IN, encoding="utf-8")
            (self.bin / command).chmod(0o755)
        self.calls, self.answers = self.root / "calls.txt", self.root / "answers.txt"
        self.calls.write_text("", encoding="utf-8")

    def run_script(self, name: str, answers: list[tuple[str, int, str]], **env) -> subprocess.CompletedProcess:
        self.answers.write_text("".join(f"{p}\t{c}\t{o}\n" for p, c, o in answers), encoding="utf-8")
        environment = {
            "PATH": f"{self.bin}:/usr/bin:/bin",  # the stand-ins, and no real gcloud anywhere
            "HOME": str(self.root),
            "CALLS": str(self.calls),
            "ANSWERS": str(self.answers),
            "PROJECT_ID": "test-project",
            "TEST_PYTHON": str(self.bin / "test-python"),
            **env,
        }
        return subprocess.run(
            ["/bin/bash", str(self.root / "deploy" / name)],
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
            input="\n" * 9,  # setup.sh asks for secrets: Enter keeps the ones stored
        )

    def called(self, prefix: str) -> list[str]:
        return [line for line in self.calls.read_text(encoding="utf-8").splitlines() if line.startswith(prefix)]


class TestDeploy(DeployScriptBase):
    """deploy.sh deploys the website with --set-secrets, which replaces all of its secrets, and public access: a site
    deployed without its password secret is open to anyone with the link."""

    SITE = [
        ("projects describe", 0, "123456"),
        ('limits."nvidia.com/gpu"', 0, ""),
        ("status.url", 0, "https://site.example"),
    ]

    def setUp(self):
        super().setUp()
        guardrails = self.root / "deploy" / "guardrails.sh"
        guardrails.write_text('#!/bin/bash\necho "guardrails" >> "$CALLS"\n', encoding="utf-8")

    def website(self) -> str:
        (deploy,) = self.called("gcloud run deploy")
        return deploy

    def test_the_password_is_wired_in_when_its_secret_exists(self):
        result = self.run_script("deploy.sh", self.SITE)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("VAANI_ACCESS_PASSWORD=gujlish-password:latest", self.website())
        self.assertIn("password", result.stdout)
        self.assertIn("gujlish-password secret", result.stdout)

    def test_a_site_without_a_password_secret_says_it_is_open(self):
        missing = "ERROR: (gcloud.secrets.describe) NOT_FOUND: Secret [projects/1/secrets/gujlish-password] not found."
        result = self.run_script("deploy.sh", [("secrets describe gujlish-password", 1, missing), *self.SITE])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("VAANI_ACCESS_PASSWORD", self.website())
        self.assertIn("open to anyone", result.stderr)

    def test_the_gemini_limit_is_off_unless_set(self):
        """--set-env-vars replaces all of the site's settings, so the limit must come from deploy/config.sh."""
        self.run_script("deploy.sh", self.SITE)
        self.assertIn("VAANI_GEMINI_CALLS_PER_DAY=0", self.website())
        self.calls.write_text("", encoding="utf-8")
        self.run_script("deploy.sh", self.SITE, GEMINI_CALLS_PER_DAY="300")
        self.assertIn("VAANI_GEMINI_CALLS_PER_DAY=300", self.website())

    def test_the_site_gets_the_bucket_the_queue_and_its_own_address(self):
        self.run_script("deploy.sh", self.SITE)
        settings = self.website().split("--set-env-vars ")[1].split(" ")[0].split(",")
        for setting in (
            "VAANI_BUCKET=test-project-gujlish-data",
            "VAANI_WAKE_QUEUE=gujarati-transcriber-wake",
            "VAANI_SITE_URL=https://gujarati-transcriber-123456.asia-southeast1.run.app",
            "VAANI_GPUS=3",
        ):
            self.assertIn(setting, settings)
        (job,) = self.called("gcloud run jobs deploy")
        self.assertNotIn("VAANI_WAKE_QUEUE", job)  # a job is handed the one task it runs, with each run

    def test_the_wake_up_queue_is_made_once_and_kept_up_to_date(self):
        missing = ("tasks queues describe", 1, "ERROR: (gcloud.tasks.queues.describe) NOT_FOUND: Queue does not exist.")
        for answers, action in (([missing, *self.SITE], "create"), (self.SITE, "update")):
            with self.subTest(action=action):
                self.calls.write_text("", encoding="utf-8")
                result = self.run_script("deploy.sh", answers)
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = self.calls.read_text(encoding="utf-8").splitlines()
                (queue,) = [n for n, call in enumerate(calls) if call.startswith(f"gcloud tasks queues {action} ")]
                self.assertIn("gujarati-transcriber-wake", calls[queue])
                self.assertIn("--max-attempts 12", calls[queue])  # a wake-up nobody answers is not asked for ever
                (site,) = [n for n, call in enumerate(calls) if call.startswith("gcloud run deploy")]
                self.assertLess(queue, site)
                grants = self.called("gcloud tasks queues add-iam-policy-binding gujarati-transcriber-wake")
                roles = [grant.split("--role ")[1] for grant in grants]
                self.assertEqual(roles, ["roles/cloudtasks.enqueuer", "roles/cloudtasks.taskRunner"])

    def test_a_queue_that_cannot_be_checked_stops_the_deploy(self):
        error = "ERROR: (gcloud.tasks.queues.describe) PERMISSION_DENIED: no access"
        result = self.run_script("deploy.sh", [("tasks queues describe", 1, error), *self.SITE])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(error, result.stderr)
        self.assertEqual(self.called("gcloud tasks queues create"), [])
        self.assertEqual(self.called("gcloud run deploy"), [])

    def test_nothing_is_deployed_while_a_recording_is_being_transcribed(self):
        """The old website goes on following it beside the new one, and both would start the next one waiting."""
        running = ("executions list", 0, "gpu-2,")  # its name, and no time it ended
        result = self.run_script("deploy.sh", [running, *self.SITE])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("gpu-2", result.stderr)
        self.assertEqual(self.called("gcloud builds"), [])
        self.assertEqual(self.called("gcloud run deploy"), [])
        for answers, settings in (
            ([("executions list", 0, "gpu-1,2026-12-10T00:47:39.384338Z"), *self.SITE], {}),
            ([running, *self.SITE], {"ALLOW_RUNNING": "1"}),
        ):
            with self.subTest(**settings):
                self.calls.write_text("", encoding="utf-8")
                self.assertEqual(self.run_script("deploy.sh", answers, **settings).returncode, 0)
                calls = self.calls.read_text(encoding="utf-8").splitlines()
                asked = [n for n, call in enumerate(calls) if "executions list" in call]
                self.assertEqual(len(asked), 0 if settings else 2)
                if asked:  # before the build, and again after it
                    (build,) = [n for n, call in enumerate(calls) if call.startswith("gcloud builds submit")]
                    self.assertTrue(asked[0] < build < asked[1])

    def test_nothing_is_deployed_when_the_tests_fail(self):
        tests = "test-python -m unittest discover -s tests"
        result = self.run_script("deploy.sh", [(tests, 1, "FAIL: test_something"), *self.SITE])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FAIL: test_something", result.stderr)  # which, so it can be put right
        self.assertEqual(self.called("test-python"), [tests])
        self.assertEqual(self.called("gcloud"), [])  # Google was not asked anything
        missing = self.run_script("deploy.sh", self.SITE, TEST_PYTHON="/no/such/python")
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("/no/such/python", missing.stderr)
        self.assertEqual(self.called("gcloud"), [])

    def test_the_tests_can_be_left_out_on_purpose(self):
        result = self.run_script("deploy.sh", [("test-python", 1, "FAIL"), *self.SITE], SKIP_TESTS="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.called("test-python"), [])
        self.assertEqual(len(self.called("gcloud run deploy")), 1)

    def test_the_tests_run_with_the_projects_own_python_when_it_has_one(self):
        shutil.copy(self.bin / "test-python", self.bin / "python3")
        self.assertEqual(self.run_script("deploy.sh", self.SITE, TEST_PYTHON="").returncode, 0)
        self.assertEqual(len(self.called("python3 -m unittest")), 1)
        (self.root / ".venv" / "bin").mkdir(parents=True)
        shutil.copy(self.bin / "test-python", self.root / ".venv" / "bin" / "python")
        self.assertEqual(self.run_script("deploy.sh", self.SITE, TEST_PYTHON="").returncode, 0)
        self.assertEqual(len(self.called("python -m unittest")), 1)

    def test_every_deploy_keeps_the_storage_closed_to_the_public(self):
        lock = "gcloud storage buckets update gs://test-project-gujlish-data"
        result = self.run_script("deploy.sh", self.SITE)
        self.assertEqual(result.returncode, 0, result.stderr)
        (call,) = self.called(lock)
        self.assertIn(" --public-access-prevention", call)
        self.calls.write_text("", encoding="utf-8")
        refused = self.run_script("deploy.sh", [(lock, 1, "ERROR: PERMISSION_DENIED"), *self.SITE])
        self.assertNotEqual(refused.returncode, 0)  # never a site whose storage may be open
        self.assertEqual(self.called("gcloud builds"), [])

    def test_a_secret_that_cannot_be_checked_stops_the_deploy(self):
        errors = (
            "ERROR: (gcloud.secrets.describe) PERMISSION_DENIED: Permission 'secretmanager.secrets.get' denied.",
            "ERROR: gcloud crashed (ConnectionError): the network is unreachable",
        )
        for secret in ("gujlish-password", "gujlish-gemini-key"):
            for error in errors:
                with self.subTest(secret=secret, error=error):
                    self.calls.write_text("", encoding="utf-8")
                    result = self.run_script("deploy.sh", [(f"secrets describe {secret}", 1, error), *self.SITE])
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(self.called("gcloud builds"), [])
                    self.assertEqual(self.called("gcloud run"), [])
                    self.assertIn(error, result.stderr)


class TestSetup(DeployScriptBase):
    def test_the_storage_is_closed_to_the_public_whether_it_is_new_or_not(self):
        bucket = "gs://test-project-gujlish-data"
        for new in (True, False):
            with self.subTest(new=new):
                self.calls.write_text("", encoding="utf-8")
                answers = [("projects describe", 0, "123456")]
                if new:
                    answers.append((f"storage buckets describe {bucket}", 1, "ERROR: not found: 404"))
                result = self.run_script("setup.sh", answers)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(len(self.called(f"gcloud storage buckets create {bucket}")), int(new))
                (call,) = self.called(f"gcloud storage buckets update {bucket}")
                self.assertIn(" --public-access-prevention", call)
                self.assertNotIn("--no-public-access-prevention", call)


class TestGuardrails(DeployScriptBase):
    KILLER = "serviceAccount:gujlish-killswitch@test-project.iam.gserviceaccount.com"

    def test_the_budget_topic_may_start_the_kill_switch(self):
        """A function on a Pub/Sub topic is started by Eventarc as its trigger's account, which must be allowed to
        invoke it: without that every budget message got a 403 and the switch never ran (Nov 2026)."""
        result = self.run_script("guardrails.sh", [], BILLING_ACCOUNT="000000-000000-000000")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls.read_text(encoding="utf-8").splitlines()
        (deploy,) = [n for n, call in enumerate(calls) if call.startswith("gcloud functions deploy gujlish-killswitch")]
        self.assertIn(f"--trigger-service-account {self.KILLER.removeprefix('serviceAccount:')}", calls[deploy])
        grants = [
            n
            for n, call in enumerate(calls)
            if "add-iam-policy-binding gujlish-killswitch" in call
            and f"--member {self.KILLER}" in call
            and "--role roles/run.invoker" in call
        ]
        self.assertEqual(len(grants), 1, calls)
        self.assertGreater(grants[0], deploy)  # once the function, and so its service, exists
        self.assertIn("KILLSWITCH_ARMED=0", calls[deploy])  # it only logs until armed
        self.assertIn("only logs", result.stdout)
        self.run_script("guardrails.sh", [], BILLING_ACCOUNT="000000-000000-000000", KILLSWITCH_ARMED="1")
        self.assertIn("KILLSWITCH_ARMED=1", self.called("gcloud functions deploy")[-1])


def load_killswitch():
    """deploy/killswitch/main.py, with a stand-in for functions_framework (not installed for the tests)."""
    framework = ModuleType("functions_framework")
    framework.cloud_event = lambda function: function
    with patch.dict(sys.modules, {"functions_framework": framework}):
        spec = importlib.util.spec_from_file_location("killswitch_main", ROOT / "deploy" / "killswitch" / "main.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


class FakeGoogle:
    """Answers the kill switch's requests as Google would, noting each one, failing those named in `failing`."""

    JOB = "https://run.googleapis.com/v2/projects/p/locations/r/jobs/gpu"
    SERVICE = "https://run.googleapis.com/v2/projects/p/locations/r/services/site"

    def __init__(self, failing=()):
        self.requests, self.failing, self.errors = [], failing, []
        execution = "projects/p/locations/r/jobs/gpu/executions/"
        self.answers = {
            ("GET", f"{self.JOB}/executions"): {
                "executions": [{"name": f"{execution}done-1", "completionTime": "2026-12-01T00:00:00Z"}],
                "nextPageToken": "page-2",
            },
            ("GET", f"{self.JOB}/executions?pageToken=page-2"): {"executions": [{"name": f"{execution}running-2"}]},
            ("POST", f"https://run.googleapis.com/v2/{execution}running-2:cancel"): {},
            ("GET", f"{self.SERVICE}:getIamPolicy"): {
                "bindings": [{"role": "roles/run.invoker", "members": ["allUsers"]}],
                "etag": "e1",
            },
            ("POST", f"{self.SERVICE}:setIamPolicy"): {},
        }

    def open(self, request, timeout=None):
        if "metadata.google.internal" in request.full_url:
            return io.BytesIO(b'{"access_token": "token"}')
        key = (request.get_method(), request.full_url)
        self.requests.append(key)
        if key in self.failing:
            self.errors.append(urllib.error.HTTPError(request.full_url, 500, "Internal error", {}, io.BytesIO()))
            raise self.errors[-1]
        return io.BytesIO(json.dumps(self.answers[key]).encode())

    def short(self) -> list[str]:
        return [f"{method} {url.rsplit('/', 1)[-1]}" for method, url in self.requests]


class TestKillSwitch(unittest.TestCase):
    def setUp(self):
        self.killswitch = load_killswitch()
        self.armed = {"KILLSWITCH_ARMED": "1"}

    def spend(self, google, cost=11.0):
        message = base64.b64encode(json.dumps({"costAmount": cost, "budgetAmount": 10.0}).encode())
        event = type("Event", (), {"data": {"message": {"data": message}}})()
        environment = {"PROJECT_ID": "p", "REGION": "r", "SERVICE": "site", "GPU_JOB": "gpu", **self.armed}
        self.addCleanup(lambda: [error.close() for error in google.errors])
        with patch.dict("os.environ", environment), patch("urllib.request.urlopen", google.open):
            with patch("builtins.print"):
                self.killswitch.stop_spending(event)

    def test_running_gpu_jobs_are_cancelled_first_then_the_site_goes_offline(self):
        google = FakeGoogle()
        self.spend(google)
        self.assertEqual(
            google.short(),
            [
                "GET executions",
                "GET executions?pageToken=page-2",  # every page of executions, not just the first
                "POST running-2:cancel",
                "GET site:getIamPolicy",
                "POST site:setIamPolicy",
            ],
        )

    def test_each_step_is_tried_even_when_another_fails(self):
        cases = {
            "the executions cannot be listed": (("GET", f"{FakeGoogle.JOB}/executions"), "POST site:setIamPolicy"),
            "the access cannot be read": (("GET", f"{FakeGoogle.SERVICE}:getIamPolicy"), "POST running-2:cancel"),
        }
        for case, (failing, still_done) in cases.items():
            with self.subTest(case):
                google = FakeGoogle(failing=(failing,))
                with self.assertRaises(RuntimeError) as raised:  # so the function's logs show it failed
                    self.spend(google)
                self.assertIn(still_done, google.short())
                self.assertIn("500", str(raised.exception))

    def test_under_budget_or_unarmed_nothing_is_touched(self):
        google = FakeGoogle()
        self.spend(google, cost=9.99)
        self.assertEqual(google.requests, [])
        self.armed = {"KILLSWITCH_ARMED": "0"}  # the default (deploy/config.sh): it only logs
        self.spend(google)
        self.assertEqual(google.requests, [])


if __name__ == "__main__":
    unittest.main()
