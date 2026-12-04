"""The deploy scripts, run on a copy of the deploy folder with stand-ins for gcloud, git and curl that only note what
they were asked: no test reaches Google Cloud. Each stand-in's answers come from the test."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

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
        for name in ("deploy.sh", "config.sh", "guardrails.sh"):
            shutil.copy(ROOT / "deploy" / name, self.root / "deploy" / name)
        shutil.copytree(ROOT / "deploy" / "killswitch", self.root / "deploy" / "killswitch")
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for command in ("gcloud", "git", "curl"):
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
            **env,
        }
        return subprocess.run(
            ["/bin/bash", str(self.root / "deploy" / name)],
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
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


if __name__ == "__main__":
    unittest.main()
