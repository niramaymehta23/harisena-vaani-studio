"""Download the models named in VAANI_MODELS, the Gujlish model (always: it times words), and the Gujlish
transliteration model, into the image's Hugging Face cache (run during docker build)."""

import os
from pathlib import Path

from huggingface_hub import snapshot_download

# Kept in step with transcriber/speech/backends.py (tests/test_model_pins.py checks); duplicated so code edits don't
# invalidate the cached model layer. The site loads these exact commits, offline.
FLEX_REVISION = "ecba9bac9013c0340fe814b336897ee51ed80be9"
GUJLISH_REVISION = "e09a3c21362acbae78468e051c22a57b8bd7547f"
REPOS = {
    "flex": ("bodhan-ai/indic-transcribe-flex", ["nemo/*"], os.environ.get("VAANI_FLEX_REVISION") or FLEX_REVISION),
    "gujlish": ("WhissleAI/speech-tagger_gujlish_wav2vec2_meta", [], GUJLISH_REVISION),
}
# Kept in step with transcriber/speech/gujlish.py: IndicXlit in both directions (Gujarati → Gujlish, and Gujlish → Gujarati for the
# word editor's suggestions).
XLIT = ("Singla0009/all-indic-transliteration", "23279e441f195f6a45296fcee84ac89b541254ff")
XLIT_FOLDERS = ["indicxlit_indic_en_ct2_fp32/*", "indicxlit_ct2_fp32/*"]

secret = Path("/run/secrets/hf_token")
token = secret.read_text().strip() if secret.exists() else None
# The Gujlish model is always included: besides being a transcription choice, it times words for the English captions
# and the word editor's play button (transcriber/speech/align.py), even on a site that offers only Flex.
offered = [m.strip() for m in os.environ["VAANI_MODELS"].split(",") if m.strip()]
for model in dict.fromkeys([*offered, "gujlish"]):
    repo, ignore, revision = REPOS[model]
    if model == "flex" and not token:
        raise SystemExit("Flex is gated: build with --secret id=hf_token,src=<file holding your Hugging Face token>")
    print(f"Fetching {repo}", flush=True)
    snapshot_download(repo, revision=revision, ignore_patterns=ignore or None, token=token)
print(f"Fetching {XLIT[0]}", flush=True)
snapshot_download(XLIT[0], revision=XLIT[1], allow_patterns=XLIT_FOLDERS)
