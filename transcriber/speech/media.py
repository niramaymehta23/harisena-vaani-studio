"""How FFmpeg and FFprobe may open a recording, which may be anything a visitor uploaded.

A file can be a list that names other files or addresses: an HLS playlist (an upload keeps its name, so it may be
talk.m3u8) or an FFmpeg concat list. Read as one, an upload would make FFmpeg read another file on this computer (and
word audio and moments send the audio back) or fetch an address. So a recording is opened as a local file only, and
only as an audio or video container, and FFmpeg runs without the site's secrets.
"""

from __future__ import annotations

import os

# FFmpeg's names for the containers people record and share talks in (README: M4A, MP3, WAV, OPUS, OGG, FLAC, AAC,
# WEBM, AIFF, WMA, MP4, MOV, MKV) and other plain audio and video containers. "mov" covers MP4, M4A and 3GP;
# "matroska" covers WEBM. Not here: hls, concat, dash and the other formats that name further files or addresses.
CONTAINERS = (
    "wav,w64,mp3,mov,matroska,ogg,flac,aac,loas,aiff,caf,asf,xwma,avi,amr,amrnb,amrwb,mpegts,mpeg,flv,dv,mxf,nut,wtv,"
    "rm,wv,ape,tta,tak,mpc,mpc8,ac3,eac3,dts,dtshd,truehd,mlp,au,voc,dsf,oma,gsm,qcp"
)
# Put before "-i": FFmpeg and FFprobe then open the input as a local file, as one of the containers above.
INPUT_OPTIONS = ["-protocol_whitelist", "file", "-format_whitelist", CONTAINERS]
# Not FFmpeg's business: the site's password and session key, and the API keys.
HIDDEN = ("VAANI_ACCESS_PASSWORD", "VAANI_SECRET_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "HF_TOKEN")


def ffmpeg_env() -> dict[str, str]:
    """The environment to run FFmpeg or FFprobe in: this process's, without the secrets."""
    return {name: value for name, value in os.environ.items() if name not in HIDDEN}
