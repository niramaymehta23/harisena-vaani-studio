"""The locks pin every package the project asks for, so a rebuild never takes an untested version and never misses a
package that was added without running deploy/lock.sh. Each pin also lists its files' hashes, so pip installs only the
very files that were locked."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIREMENT = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)\s*(.*)")


def requirements(path: Path) -> list[tuple[str, str, str, list[str]]]:
    """(normalised name, version spec, marker, hashes) for each requirement (a line ending in a backslash goes on in
    the next, as the hashes do)."""
    found = []
    for line in path.read_text().replace("\\\n", " ").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        requirement, *options = re.split(r"\s+(?=--)", line)
        spec, _, marker = requirement.partition(";")
        name, rest = REQUIREMENT.fullmatch(spec.strip()).groups()
        hashes = [option.removeprefix("--hash=") for option in options if option.startswith("--hash=")]
        found.append((re.sub(r"[-_.]+", "-", name).lower(), rest.strip(), marker.strip(), hashes))
    return found


class DependencyLockTests(unittest.TestCase):
    def check_lock(self, wanted: str, lock: str) -> dict[str, str]:
        pins = requirements(ROOT / lock)
        for name, spec, _, hashes in pins:
            self.assertRegex(spec, r"^==[^=*,<>]+$", f"{lock}: {name} is not pinned to one version")
            self.assertTrue(hashes, f"{lock}: {name} has no hashes: run deploy/lock.sh")
        missing = {name for name, *_ in requirements(ROOT / wanted)} - {name for name, *_ in pins}
        self.assertFalse(missing, f"{wanted} asks for {sorted(missing)}, missing from {lock}: run deploy/lock.sh")
        return {name: spec for name, spec, marker, _ in pins if not marker or marker == "python_full_version >= '3.12'"}

    def test_image_lock_pins_every_requirement(self):
        self.check_lock("requirements.txt", "requirements.lock")

    def test_checks_use_the_image_versions(self):
        image = self.check_lock("requirements.txt", "requirements.lock")
        checks = self.check_lock("requirements-test.txt", "requirements-test.lock")
        differ = {name: (spec, image[name]) for name, spec in checks.items() if name in image and spec != image[name]}
        self.assertFalse(differ, f"the checks and the image pin different versions: {differ}; run deploy/lock.sh")


class ActionPinTests(unittest.TestCase):
    def test_ci_actions_are_pinned_to_commits(self):
        """A tag such as v4 can be moved to other code; a commit cannot."""
        for workflow in (ROOT / ".github" / "workflows").glob("*.yml"):
            for action in re.findall(r"^\s*-?\s*uses:\s*(\S+)", workflow.read_text(), re.MULTILINE):
                with self.subTest(workflow=workflow.name, action=action):
                    self.assertRegex(action, r"@[0-9a-f]{40}$", "pin it to the commit its release tag names")


if __name__ == "__main__":
    unittest.main()
