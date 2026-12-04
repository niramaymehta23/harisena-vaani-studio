# Studio: from an SRT to social-media clips

The second half of Vaani Studio. It takes a talk that the web app has already transcribed, translated and timed, and
turns it into short clips (YouTube Shorts, Instagram Reels) and long clips (normal YouTube uploads), each with its
title, description and caption.

## How it works

The work is split between an AI agent and a tool, on purpose:

- **The agent does the judgement.** Claude Code, working in this folder, follows a written workflow (`CLAUDE.md`). It
  reads the whole talk, weighs every passage against your channel's clip rules, and proposes clips with a score and a
  reason. You choose which to make. For each one it plans the video beat by beat and writes a storyboard: which scene
  shows when, what text is on screen, which pictures appear.
- **The tool does everything exact.** `tools/studio.py` never trusts the agent's numbers. It enforces the length
  limits, moves every cut onto a real pause in the audio, removes long silences, blends the joins, times each graphic
  to the moment its words are spoken, and checks every storyboard before anything renders: pacing, layouts that change
  too often, graphics that appear before they are said, text in the areas the platforms cover with their buttons, and
  captions that repeat what a graphic already shows.
- **Remotion draws the videos.** `remotion/` is a React project with typed scene types (hook, punch, quote, compare,
  list, story, picture, speaker, end) and nine designed looks. Captions break by phrase at the speaker's own pauses.
- **Pictures are generated, cheaply.** Objects the talk names become illustrations from Gemini's image models, in the
  clip's look: the cheap model first, and the expensive one only after the cheap one has failed, with every picture and
  its model logged. Twelve looping animations are drawn in code by `tools/motions.py` and saved as Lottie files.
- **Renders run wherever suits you.** On your own computer by default, or on another machine or in cloud sandboxes
  (see [Where to render](#where-to-render)). Wherever it renders, the tool checks each finished video's size, length
  and sound before it writes the post text.

```mermaid
flowchart TD
    A[English SRT + summary + audio/video] --> B[new: take in the talk]
    B --> C[Agent reads the talk against the clip rules]
    C --> D[check: limits, pauses, duplicates]
    D --> E{You pick the clips}
    E --> F[prepare: cut, join, measure pauses]
    F --> G[Agent plans and storyboards each clip]
    G --> H[align + storyboard checks]
    H --> I[pictures: Gemini, cheap model first]
    I --> J[preview: a frame of every scene]
    J --> K[render and check, then post text]
    K --> L[deliver to outbox/]
```

## Set it up for your channel

You need Node.js, Python 3 and FFmpeg, and the project's Python environment from the main README. Then:

```bash
cd studio/remotion && npm install
```

Make the studio yours by copying the templates. Your copies stay out of Git:

| Copy | To | What it holds |
| --- | --- | --- |
| `CLAUDE.example.md` | `CLAUDE.md` | The agent's workflow: how it finds, plans, storyboards and checks clips |
| `rules/clip_rules.example.md` | `rules/clip_rules.md` | What makes a good clip for your audience; it grows as you correct the agent |
| `rules/speakers.example.txt` | `rules/speakers.txt` | Your channel's speakers, so `--speaker` only accepts real names (optional) |
| `../examples/channel.md` | `../data/channel.md` | Your channel profile: audience, names, terms, title style |

For the illustrations, keep a Gemini API key in the macOS Keychain, so it is never in a file:

```bash
security add-generic-password -a "$USER" -s harisena-gemini -w
```

It asks for the key. On other systems, set `GEMINI_API_KEY` in the terminal instead. Rendering needs no key.

## For each talk

1. In the web app, fix the words, then run **Translate & summarise**.
2. Download the **English SRT** and the **summary** from the talk's page.
3. Drop them into `inbox/`, with the audio and the video if you have them.
4. Open Claude Code in this folder and say **start**.
5. The agent sends a numbered list of clips. Reply with the numbers to make.
6. Finished, checked clips are copied to `outbox/<label> (<title>)/`, each video beside its `.post.md`, with the talk's
   SRT and YouTube text the first time. Take them from there and empty the folder.

Shorts and Reels are 1080x1920 and 0:30 to 3:00. Long clips are 1920x1080, over 3:00 and up to 10:00. The tool enforces
these limits; they are not left to the agent.

## Where to render

A render is the slow step: Remotion draws every frame in Chrome, one tab at a time. A Short takes minutes; a ten-minute
clip takes much longer. Everything a render reads is in the talk's `talk.json` and the clip's own folder, so it can run
on any machine with the studio's code, Node.js 22 or later, Python 3.10 or later and FFmpeg. It calls no paid service
and needs no key. Choose one of these, and tell your agent which.

**1. On this computer.** Nothing more to set up, and it costs nothing. Clips render one after another, so keep the
computer awake and plugged in for long ones. This is what `render` does unless you say otherwise.

```text
Render clips 3 and 5 of "<talk>" on this computer with tools/studio.py render.
```

**2. On another computer you control.** A desktop at home, a spare machine or a rented cloud server from any provider.
It keeps your own computer free, and a faster machine renders sooner.

```text
Render clips 3 and 5 of "<talk>" on <machine>, which you can reach with ssh <host>.
1. The first time, copy the studio's code there: tools/ and remotion/ without node_modules. Run npm ci in remotion/.
   Copy the code again whenever it changes here, so the render matches the preview.
2. Copy talks/<talk>/talk.json, talks/<talk>/motions/ if it exists, and each chosen clip's folder from
   talks/<talk>/clips/ to the same places there. Nothing else: no source recordings, rules, keys or other talks.
3. Run python3 tools/studio.py render "<talk>" 3 5 there. It checks each video as it does here.
4. Copy each clip's .mp4 and post.md back into its folder here, then look at the frames as usual.
```

**3. In throwaway cloud sandboxes, one per clip, all at once.** Any service that starts a container on demand and lets
you copy files in and out. Every clip renders at the same time, so a batch takes about as long as its longest clip.
You pay for each sandbox while it runs.

```text
Render clips 3 and 5 of "<talk>" on <service>, one sandbox per clip, all at the same time.
1. Build an image once: Node.js 22 on Debian, the system libraries Remotion lists for Linux, fonts-liberation, FFmpeg
   and Python 3, with npm ci already run in remotion/ and Remotion's browser already fetched. Build it again only when
   remotion/package.json or package-lock.json change.
2. For each clip, start a sandbox from that image with a label of your own and an automatic expiry of a few hours.
   Copy in the studio's code (tools/ and remotion/ without node_modules) and the clip's files, as in a render on
   another computer.
3. Run python3 tools/studio.py render "<talk>" <number> in it, and copy the .mp4 and post.md back into the clip's
   folder here.
4. Delete each sandbox as soon as its clip is back, and also when anything fails. Delete only sandboxes with your label.
   Sign in with the service's own command-line login; never put a key in a file.
```

## What lives where

```text
CLAUDE.example.md               the agent's workflow (template)
rules/*.example.*               clip rules and speaker list (templates)
tools/studio.py                 names, limits, cuts, checks, pictures and rendering
tools/motions.py                draws the moving pictures as Lottie files
remotion/                       the videos: scenes (src/scenes.tsx), the nine looks (src/looks.ts, src/manners/),
                                captions and layout (src/parts.tsx, src/theme.ts), moving pictures (src/motions/)
```

Kept on your computer only, and out of Git:

```text
inbox/                          files waiting to be taken in
talks/<title>/                  each talk: its source files, lines, clip list, pictures, storyboards, previews, videos
outbox/                         finished clips waiting to be handed on
archive/                        earlier talks, kept as they were
CLAUDE.md, rules/*              your own workflow, clip rules and speakers
```
