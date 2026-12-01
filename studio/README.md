# Studio

Turns a translated talk into finished videos for YouTube and Instagram, using Claude Code on your Claude subscription.
It runs on your own computer. The only thing that costs anything is the clips' illustrations, which Gemini draws for a
few pence each.

## Set up once

You need Node.js, Python 3 and ffmpeg. Then, in this folder:

```bash
cd remotion && npm install
```

Copy `rules/clip_rules.example.md` to `rules/clip_rules.md` and write your channel's rules. The first render downloads a
browser for Remotion, which takes a few minutes.

For the illustrations, keep a Gemini API key in the macOS Keychain, so that it is never in a file:

```bash
security add-generic-password -a "$USER" -s harisena-gemini -w
```

It asks for the key. On other systems, set `GEMINI_API_KEY` in the terminal instead.

## For each talk

1. In the web tool, fix the words, then run **Translate & write summary**.
2. Download the **English SRT** from the English tab and the **summary MD** from the Summary & YouTube tab.
3. Drop them into `inbox/`, along with the audio and the video if you have it.
4. Open Claude Code in this `studio` folder and say **start**.
5. Claude reads the whole talk and sends you a list of clips. Tell it which numbers to make.
6. Watch the finished videos, then post them. Each clip's folder has its video and a `post.md` with the title,
   description and caption.

The whole talk is yours to upload as it is, with the English SRT. The summary has its title and description.

## What ends up where

```text
inbox/                          drop files here
rules/clip_rules.md             what makes a good clip; keeps improving
talks/<YouTube title>/
  source/                       your files, renamed after the title
  lines.txt                     the talk, sentence by sentence, with times
  clips.md                      the list of clips to choose from
  pictures/                     the illustrations, by look, shared by the clips
  pictures-log.md               every illustration made, and which model made it
  motions/                      Lottie files of the talk's own, if it has any
  clips/<number>-<clip title>/
    <title>.mp4                 the finished video
    post.md                     title, description and caption
    storyboard.json             the plan for the video
    preview/                    a frame of each scene
archive/                        earlier talks and their clips, kept as they were
remotion/                       how the videos look: nine looks (src/looks.ts, src/manners/), and the moving pictures
                                (src/motion.tsx, src/motions/)
tools/studio.py                 names, limits, cuts, checks and rendering
tools/motions.py                draws the moving pictures, as Lottie files
```

Shorts and Reels are 1080x1920 and 0:30 to 3:00. Long clips are 1920x1080 and over 3:00, up to 10:00. The limits are
checked by the tool as well as being given to Claude.

Your talks, the archive, media and clip rules stay out of Git. `CLAUDE.md` holds the instructions Claude follows.
