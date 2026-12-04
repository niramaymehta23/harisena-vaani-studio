#!/usr/bin/env python3
"""Render finished clips on Daytona cloud sandboxes instead of this Mac: one sandbox per clip, all at once.

Each clip folder needs the public/ folder that `studio.py prepare` makes. Its storyboard is checked and props.json is
written from it first, as `studio.py render` does, so the cloud renders the storyboard as it is now. The sandboxes boot from a prepared image that already holds Node, Chrome for Testing and the
Remotion packages. It is built the first time and again only when remotion/package.json, package-lock.json or the
recipe below change. This Mac's remotion/src goes up with every clip, so a render always uses the current code. The
render uses the same flags as `studio.py render`, one Chrome tab at a time, and the video is checked the same way.

The Daytona CLI does the work with its saved login (`daytona login`); no key is kept in any file. Each sandbox is
deleted when its clip is done, or straight away if Daytona fails partway through making it, and Daytona deletes any
this tool loses track of after a few hours.

    python3 tools/daytona_render.py "talks/<talk>/clips/03-<name>" "talks/<talk>/clips/05-<name>"
    python3 tools/daytona_render.py <clip folder> --output ~/Desktop/test.mp4
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from studio import (  # noqa: E402
    REMOTION,
    StudioError,
    fmt,
    load_board,
    read_json,
    render_post,
    safe_name,
    verify_video,
    write_props,
)

# 2 cores (4 vCPUs) and 8 GiB: about $0.33 an hour at Daytona's base prices, billed by the second.
SIZE = ["--cpu", "2", "--cpu-max", "2", "--memory", "8192", "--memory-max", "8192", "--disk", "20480"]
REGION = "earth"  # anywhere, at the base price; naming a US region costs up to twice as much
LIFETIME = "3h"  # Daytona deletes a sandbox after this long, even if this tool never got to
WORK = "/work"  # in the sandbox: remotion/ (from the image, plus this Mac's src), clip/ and out.mp4
SENT = ("src", "remotion.config.ts", "tsconfig.json")  # the rest of remotion/ is in the image
RECIPE = """\
FROM node:22-bookworm-slim
# The libraries Chrome needs on Debian; Liberation fonts for the one system font the looks name (Georgia, for the quote
# mark); ffmpeg only for looking into a sandbox by hand.
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates ffmpeg fonts-liberation \\
      libnss3 libdbus-1-3 libatk1.0-0 libgbm1 libasound2 libxrandr2 libxkbcommon0 libxfixes3 libxcomposite1 \\
      libxdamage1 libatk-bridge2.0-0 libpango-1.0-0 libcairo2 libcups2 libdrm2 libxshmfence1 libx11-xcb1 \\
      libatspi2.0-0 libxss1 libgtk-3-0 \\
    && rm -rf /var/lib/apt/lists/*
WORKDIR /work/remotion
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
# remotion.config.ts renders with Chrome for Testing: fetch it once here, not in every sandbox.
RUN node -e "require('@remotion/renderer').ensureBrowser({chromeMode: 'chrome-for-testing'})"
"""


def daytona(args: list[str], **kwargs) -> str:
    """Run the Daytona CLI and return what it printed; its JSON error, put plainly, if it failed."""
    if not shutil.which("daytona"):
        raise StudioError(
            "The Daytona CLI isn't installed. Run: brew install daytonaio/cli/daytona, then daytona login"
        )
    result = subprocess.run(["daytona", *args], capture_output=True, text=True, **kwargs)
    if result.returncode:
        raise StudioError(f"daytona {' '.join(args[:2])} failed: {problem(result)}")
    return result.stdout


def problem(result: subprocess.CompletedProcess) -> str:
    """The useful part of a failed command's output: its own last lines, then Daytona's error message."""
    try:
        said = json.loads(result.stderr.strip().splitlines()[-1])["error"]["message"]
    except (IndexError, ValueError, KeyError, TypeError):
        said = ""
    other = [line for line in (result.stdout or "").splitlines() + (result.stderr or "").splitlines() if line.strip()]
    other = [line for line in other if not line.startswith('{"error"')][-15:]
    return "\n".join(other + [said]).strip() or f"exit code {result.returncode}"


def image_name() -> str:
    """The prepared image for the current packages and recipe; a change to either names a new one."""
    digest = hashlib.sha256(RECIPE.encode())
    for name in ("package.json", "package-lock.json"):
        digest.update((REMOTION / name).read_bytes())
    return f"harisena-remotion-{digest.hexdigest()[:12]}"


def prepared_image() -> str:
    """Build the image unless Daytona already has it."""
    name = image_name()
    found = subprocess.run(["daytona", "image", "get", name], capture_output=True, text=True)
    status = json.loads(found.stdout).get("status") if found.returncode == 0 else None
    if status == "ready":
        return name
    if status is not None:
        raise StudioError(f"The image {name} is {status}. Wait for it, or delete it: daytona image delete {name}")
    print(f"Preparing the render image {name}, once (a few minutes) ...", flush=True)
    with tempfile.TemporaryDirectory() as context:
        (Path(context) / "Dockerfile").write_text(RECIPE, encoding="utf-8")
        for file in ("package.json", "package-lock.json"):
            shutil.copy(REMOTION / file, context)
        daytona(["image", "build", name, "--context", context, "--yes", "--timeout", "30m"])
    return name


def refresh(folder: Path) -> None:
    """Check a clip's storyboard and write its props.json, as `studio.py render` does: a storyboard with errors stops
    here, before any sandbox is made."""
    if not (folder / "storyboard.json").exists():
        return
    talk, number = folder.parent.parent, int(folder.name.split("-", 1)[0])
    target, clip, board, warnings = load_board(talk, number)
    if target.resolve() != folder:
        raise StudioError(f"{folder.name} isn't clip {number} of its talk.")
    for warning in warnings:
        print(f"[{folder.name[:36]}] Warning: {warning}", flush=True)
    write_props(talk, target, clip, board)


def video_path(folder: Path) -> Path:
    """Where `studio.py render` puts the clip's video: its YouTube title, without hashtags."""
    title = read_json(folder / "storyboard.json")["post"]["youtube_title"]
    return folder / f"{safe_name(re.sub(r'#[^ #]+', '', title))}.mp4"


def send(sandbox: str, folder: Path) -> None:
    """Stream the Remotion code and the clip's props and public folder into the sandbox as one tar, over SSH."""

    def keep(item: tarfile.TarInfo) -> tarfile.TarInfo | None:
        return None if Path(item.name).name == ".DS_Store" else item

    with tempfile.TemporaryFile() as errors:
        ssh = subprocess.Popen(
            ["daytona", "sandbox", "ssh", sandbox, f"tar -x -C {WORK}"],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=errors,
        )
        try:
            with tarfile.open(fileobj=ssh.stdin, mode="w|") as tar:
                for item in SENT:
                    tar.add(REMOTION / item, arcname=f"remotion/{item}", filter=keep)
                tar.add(folder / "props.json", arcname="clip/props.json")
                tar.add(folder / "public", arcname="clip/public", filter=keep)
            ssh.stdin.close()
        except BrokenPipeError:
            pass  # the connection closed early: its own error says why
        if ssh.wait():
            errors.seek(0)
            raise StudioError(f"Sending the clip failed: {errors.read().decode(errors='replace').strip()[-400:]}")


FETCH_TRIES = 5  # a long clip's video is 500 MB, and Daytona's SSH has reset partway through one (2 Dec 2026)


def fetch(sandbox: str, remote: str, output: Path) -> None:
    """Copy a file out of the sandbox over SSH, and only keep it if every byte arrived.

    A dropped connection doesn't lose the render: the next try carries on from the last byte that arrived.
    """
    size = int(daytona(["sandbox", "ssh", sandbox, f"stat -c %s {remote}"]).strip())
    partial = output.with_name(output.name + ".part")
    partial.unlink(missing_ok=True)
    got, said = 0, ""
    for attempt in range(FETCH_TRIES):
        if attempt:
            time.sleep(5)
        with open(partial, "ab") as out:
            result = subprocess.run(
                ["daytona", "sandbox", "ssh", sandbox, f"tail -c +{got + 1} {remote}"],
                stdout=out,
                stderr=subprocess.PIPE,
            )
        got, said = partial.stat().st_size, result.stderr.decode()[-300:]
        if got >= size:
            break
    if got != size:
        partial.unlink()
        raise StudioError(f"Fetching the video stopped at {got} of {size} bytes after {FETCH_TRIES} tries: {said}")
    partial.replace(output)


SANDBOX_ID = re.compile(r"\bsbx_[A-Za-z0-9]+(?:-[a-z0-9]+)*")  # as Daytona prints them: sbx_Uxx...-us-east-ash-1


def delete(sandbox: str) -> bool:
    """Ask Daytona to delete one sandbox this tool made, by its id. Whether it took the request."""
    gone = subprocess.run(["daytona", "sandbox", "delete", sandbox, "--yes", "--no-wait"], capture_output=True)
    return gone.returncode == 0


def made_by(tag: str, said: str) -> tuple[list[str], bool]:
    """The sandboxes a failed create left behind: any its output names, and any listed with its own label (the
    `render=` tag no other sandbox carries). Also whether Daytona could be asked for the list at all."""
    found = dict.fromkeys(SANDBOX_ID.findall(said))
    key, value = tag.split("=", 1)
    listed = False
    for attempt in range(2):  # a sandbox made a moment ago can be missing from the list the first time
        if attempt:
            time.sleep(10)
        result = subprocess.run(["daytona", "sandbox", "list", "--all", "-o", "json"], capture_output=True, text=True)
        try:
            items = json.loads(result.stdout)["items"] if result.returncode == 0 else None
        except (ValueError, KeyError, TypeError):
            items = None
        if items is None:
            continue
        listed = True
        for item in items:
            if isinstance(item, dict) and (item.get("labels") or {}).get(key) == value and item.get("id"):
                found[item["id"]] = None
        if found:
            break
    return list(found), listed


def create(image: str) -> str:
    """Make a sandbox for one clip and return its id.

    The CLI can fail after Daytona has made the sandbox: the request straight after has timed out, or answered 401, and
    the sandbox sat "pending" until it was deleted by hand (2 Dec 2026). So a failed create deletes the sandbox it made
    before giving up. It finds it by the id the error names, or by a label only this sandbox carries, never any other.
    """
    tag = f"render={uuid.uuid4().hex}"
    said = ""
    try:
        said = daytona(
            ["sandbox", "create", "--image", image, "--region", REGION, *SIZE, "--yes"]
            + ["--lifecycle-timeout", LIFETIME, "--on-lifecycle-timeout", "delete"]
            + ["--label", "purpose=harisena-render", "--label", tag]
        )
        return json.loads(said)["id"]
    except (StudioError, ValueError, KeyError, TypeError) as error:
        left, listed = made_by(tag, f"{said}\n{error}")
        kept = [sandbox for sandbox in left if not delete(sandbox)]
        notes = [f"Deleted the sandbox it made ({sandbox})." for sandbox in left if sandbox not in kept]
        notes += [
            f"Couldn't delete sandbox {sandbox}; Daytona will within {LIFETIME}, or: daytona sandbox delete {sandbox}"
            for sandbox in kept
        ]
        if not left and not listed:
            notes.append(
                f"Couldn't check for a sandbox it may have made (label {tag}): look with daytona sandbox list."
            )
        first = str(error) if isinstance(error, StudioError) else f"sandbox create gave no id: {error}"
        raise StudioError(" ".join([first, *notes])) from error


def render(folder: Path, output: Path, image: str) -> Path:
    """One clip, start to finish, in a sandbox of its own."""

    def say(text: str) -> None:
        print(f"[{folder.name[:36]}] {text}", flush=True)

    clock = time.monotonic()

    def lap() -> str:
        nonlocal clock
        seconds, clock = time.monotonic() - clock, time.monotonic()
        return f"{seconds:.0f}s" if seconds < 60 else fmt(seconds)

    sandbox = create(image)
    try:
        say(f"Sandbox ready in {lap()}. Sending the clip ...")
        send(sandbox, folder)
        say(f"Sent in {lap()}. Rendering ...")
        result = subprocess.run(
            ["daytona", "sandbox", "exec", sandbox, "--cwd", f"{WORK}/remotion", "--timeout", LIFETIME, "--"]
            + ["npx", "--no-install", "remotion", "render", "src/index.ts", "Clip", f"{WORK}/out.mp4"]
            + [f"--props={WORK}/clip/props.json", f"--public-dir={WORK}/clip/public"]
            + ["--codec=h264", "--audio-codec=aac", "--crf=18", "--log=error"],
            capture_output=True,
            text=True,
        )
        if result.returncode:
            raise StudioError(f"Remotion stopped with an error:\n{problem(result)}")
        say(f"Rendered in {lap()}. Fetching the video ...")
        fetch(sandbox, f"{WORK}/out.mp4", output)
        say(f"Fetched in {lap()}.")
    finally:  # only ever the sandbox made above, by its id
        if not delete(sandbox):
            say(
                f"Couldn't delete sandbox {sandbox}; Daytona will within {LIFETIME}, or: daytona sandbox delete {sandbox}"
            )
    if (folder / "clip.json").exists():
        clip = read_json(folder / "clip.json")
        problems = verify_video(output, clip)
        if problems:
            raise StudioError(f"{output.name} came out wrong: " + "; ".join(problems))
        if output.parent == folder and (folder / "storyboard.json").exists():
            post = read_json(folder / "storyboard.json")["post"]
            (folder / "post.md").write_text(render_post(post, clip), encoding="utf-8")
    say(f"Done: {output} ({output.stat().st_size / 1024**2:.0f} MB)")
    return output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("clips", nargs="+", type=Path, help="Clip folders, each with its storyboard and public/")
    parser.add_argument("--output", type=Path, help="Where to put the video, for a single clip (default: as render)")
    args = parser.parse_args(argv)
    folders = [folder.resolve() for folder in args.clips]
    try:
        for folder in folders:
            refresh(folder)
        missing = [f.name for f in folders if not ((f / "props.json").is_file() and (f / "public").is_dir())]
        if missing:
            raise StudioError(f"No props.json and public/ in: {', '.join(missing)}. Run prepare first.")
        if args.output and len(folders) > 1:
            raise StudioError("--output works with one clip at a time.")
        outputs = [args.output.expanduser().resolve() if args.output else video_path(f) for f in folders]
        image = prepared_image()
    except StudioError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    failed = 0
    with ThreadPoolExecutor(max_workers=len(folders)) as pool:
        jobs = {pool.submit(render, folder, output, image): folder for folder, output in zip(folders, outputs)}
        for job, folder in jobs.items():
            try:
                job.result()
            except (StudioError, OSError, ValueError) as error:
                failed += 1
                print(f"Error in {folder.name}: {error}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
