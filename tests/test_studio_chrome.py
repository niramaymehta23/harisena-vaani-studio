"""Remotion leaves a Chrome running after every still and render; the studio closes the ones nothing owns any more."""

import importlib.util
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("studio_tool", ROOT / "studio" / "tools" / "studio.py")
studio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(studio)

CHROME = "/x/studio/remotion/node_modules/.remotion/chrome-for-testing"
APP = f"{CHROME}/mac-arm64/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"
PS = "\n".join(
    [
        f"  101     1 {APP} --user-data-dir=/tmp/puppeteer_dev_chrome_profile-A --headless",  # left behind
        f"  102   101 {APP} --type=renderer --user-data-dir=/tmp/puppeteer_dev_chrome_profile-A",  # its renderer
        f"  103     1 {CHROME}/chrome_crashpad_handler --handshake-fd=5",  # its crash handler
        f"  201   200 {APP} --user-data-dir=/tmp/puppeteer_dev_chrome_profile-B --headless",  # a render still running
        "  301     1 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome --user-data-dir=/Users/me/Chrome",
        "garbage",
    ]
)


class LeftoverChromeTests(unittest.TestCase):
    def test_takes_only_main_browsers_nothing_owns(self):
        self.assertEqual(studio.leftover_chrome(PS, CHROME), [101])

    def test_remotion_closes_leftovers_even_when_it_fails(self):
        with (
            mock.patch.object(studio.Path, "exists", return_value=True),
            mock.patch.object(studio.subprocess, "run") as run,
            mock.patch.object(studio.os, "kill") as kill,
        ):
            run.side_effect = [
                mock.Mock(returncode=1),
                mock.Mock(
                    stdout=PS.replace(CHROME, str(studio.REMOTION / "node_modules/.remotion/chrome-for-testing"))
                ),
            ]
            with self.assertRaises(studio.StudioError):
                studio.remotion(["still"])
        self.assertEqual([call.args[0] for call in kill.call_args_list], [101])


if __name__ == "__main__":
    unittest.main()
