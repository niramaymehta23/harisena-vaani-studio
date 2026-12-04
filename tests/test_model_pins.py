"""Models from Hugging Face load from pinned commits, whatever their repositories do next: Flex's wrapper is Python
code that runs here, and a model's weights decide what every transcript says. The image's build fetches the same
commits (Dockerfile, deploy/fetch_models.py), so the hosted site, which runs offline, finds them."""

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock, patch

from transcriber.speech import align, backends

ROOT = Path(__file__).resolve().parents[1]
COMMIT = re.compile(r"[0-9a-f]{40}")


class FakeModels:
    """Stands in for huggingface_hub, transformers and torch (none installed for the tests), noting which commit of
    which repository each load asks for."""

    def __init__(self, test):
        temp = tempfile.TemporaryDirectory()
        test.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        wrapper = "class IndicTranscribe:\n    @classmethod\n    def from_pretrained(cls, path, device):\n        return cls()\n"
        (self.folder / "indic_transcribe.py").write_text(wrapper, encoding="utf-8")
        (self.folder / "vocab.json").write_text('{"<pad>": 0, "|": 1}', encoding="utf-8")
        self.loads = []
        hub = ModuleType("huggingface_hub")
        hub.snapshot_download = self.snapshot_download
        hub.hf_hub_download = self.hf_hub_download
        transformers = ModuleType("transformers")
        transformers.Wav2Vec2ForCTC = MagicMock()
        transformers.Wav2Vec2ForCTC.from_pretrained.side_effect = self.from_pretrained
        modules = patch.dict(sys.modules, {"huggingface_hub": hub, "transformers": transformers, "torch": MagicMock()})
        modules.start()
        test.addCleanup(modules.stop)

    def snapshot_download(self, repo, revision=None, **_):
        self.loads.append((repo, revision))
        return str(self.folder)

    def hf_hub_download(self, repo, name, revision=None, **_):
        self.loads.append((repo, revision))
        return str(self.folder / name)

    def from_pretrained(self, repo, revision=None, **_):
        self.loads.append((repo, revision))
        return MagicMock()


class TestPinnedModels(unittest.TestCase):
    def setUp(self):
        self.models = FakeModels(self)

    def test_flex_runs_the_reviewed_wrapper_unless_told_otherwise(self):
        environment = {key: value for key, value in os.environ.items() if key != "VAANI_FLEX_REVISION"}
        with patch.dict(os.environ, environment, clear=True):
            backends.FlexBackend("cpu")
        self.assertRegex(backends.FLEX_REVISION, COMMIT)
        self.assertEqual(self.models.loads, [(backends.FLEX_REPO, backends.FLEX_REVISION)])
        with patch.dict(os.environ, {"VAANI_FLEX_REVISION": "a" * 40}):
            backends.FlexBackend("cpu")
        self.assertEqual(self.models.loads[-1], (backends.FLEX_REPO, "a" * 40))

    def test_the_gujlish_model_and_the_word_timer_load_a_pinned_commit(self):
        backends.GujlishBackend("cpu")
        align.Aligner()
        self.assertRegex(backends.GUJLISH_REVISION, COMMIT)
        self.assertEqual(self.models.loads, [(backends.GUJLISH_REPO, backends.GUJLISH_REVISION)] * 4)

    def test_the_image_fetches_the_same_commits(self):
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        fetch = (ROOT / "deploy" / "fetch_models.py").read_text(encoding="utf-8")
        self.assertEqual(re.search(r"^ARG FLEX_REVISION=(\w+)$", dockerfile, re.M)[1], backends.FLEX_REVISION)
        for name in ("FLEX_REVISION", "GUJLISH_REVISION"):
            with self.subTest(name):
                self.assertEqual(re.search(rf'^{name} = "(\w+)"', fetch, re.M)[1], getattr(backends, name))
