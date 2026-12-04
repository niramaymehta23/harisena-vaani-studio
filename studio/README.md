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
- **Renders run in the cloud, in parallel.** `tools/daytona_render.py` renders each clip in its own Daytona sandbox, all
  at once, deletes each sandbox when its clip is done, and the tool checks each finished video's size, length and sound.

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
    J --> K[render on Daytona, then post text]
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

It asks for the key. On other systems, set `GEMINI_API_KEY` in the terminal instead. For cloud renders, install the
Daytona CLI and run `daytona login`; no key is stored in the project.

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

## What lives where

```text
CLAUDE.example.md               the agent's workflow (template)
rules/*.example.*               clip rules and speaker list (templates)
tools/studio.py                 names, limits, cuts, checks, pictures and rendering
tools/daytona_render.py         one cloud sandbox per clip, all at once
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
