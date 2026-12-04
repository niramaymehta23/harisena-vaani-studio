> Copy this file to `studio/CLAUDE.md` and adapt it to your channel: Claude Code follows that copy in this folder.
> Your channel's own details live in `rules/clip_rules.md` and `../data/channel.md`; fill in each `<...>` below.

# Studio

This folder turns one talk into finished videos. The web tool has already transcribed and translated it; from here,
Claude Code does the rest on the user's Claude subscription. Never use a paid API for this work, with one exception:
the clips' illustrations are generated with Gemini (see Pictures below), a few pence each.

From each talk come three things: **the whole talk** (the user uploads it with the English SRT), **short clips** for
YouTube Shorts and Instagram Reels, and **long clips** for normal YouTube uploads.

`tools/studio.py` does everything exact: names, limits, cuts, checks and rendering. You do the judgement: which clips,
and what story each video tells. Never hand-write times, cut media with your own ffmpeg commands, or skip its checks.

Run it from this folder as `../.venv/bin/python tools/studio.py <command>`: the project's own Python has numpy and
Pillow, which `pictures` needs (the system `python3` may not). `status` shows every talk and how far it has got.

When the user says "start", or drops files and asks you to go, work through these steps. Only step 3 stops for them.

## 1. Take in the talk

`inbox/` holds the English `.srt`, and usually the summary `.md`, the audio and the video. Run `new`. It moves them to
`talks/<YouTube title>/source/`, named after the YouTube title in the summary. With no summary, write a title from the
SRT and pass it with `--title`. Show the user any warning it prints.

`new` also needs where the talk came from, so anyone can trace every clip back to it:

- `--link`: the original talk's YouTube link, which the user gives with the files.
- `--speaker`: who gives the talk, in the official form `../data/channel.md` gives. If `rules/speakers.txt` exists (one
  name a line), the name must be one of those.
- `--label`: the short name the team knows the talk by. `<your channel's naming pattern for talks>`. Example:
  "Guest - 2019 Lecture", or "<speaker's short name> - <event>, <date>".

Match the link to the files before using it: its YouTube title and length
(`https://www.youtube.com/oembed?url=<link>&format=json` gives the title) must agree with the recording and the
summary's source line. If they don't, ask the user rather than guess. If the channel has more than one speaker, never
credit one by habit: credit whoever `talk.json` names, in every post.
`about <talk> --link ... --speaker ... --label ...` corrects them later.

## 2. Find the clips

Read all of these: `rules/clip_rules.md`, `../data/channel.md`, the talk's summary if it has one, and every line of the
talk's `lines.txt`. Read the whole talk before proposing anything, because the best passages often need the context
around them to judge where they really start and end.

Write `candidates.json` in the talk's folder:

```json
{"clips": [{
  "start_line": 12, "end_line": 31, "format": "short", "type": "analogy", "score": 9,
  "title": "What do you charge every night?",
  "hook": "What in the first seconds makes <your audience> stay",
  "why": "How it meets the rules, naming them",
  "concerns": "Anything to check, such as names that look wrong. Empty if none"
}]}
```

- `type` is one of the clip types in `rules/clip_rules.md`, spelled exactly as it gives them.
- Line numbers come from `lines.txt`. Each line is a whole sentence. Check a clip's length from its line times first.
- A clip can leave lines out from inside it with `"skip": [[first, last], ...]`, such as a crude joke in the middle of a
  good passage. Each piece is cut on a real pause and the pieces are joined; the length is what remains. Use it to keep
  a passage's best parts, but only where the joined speech still flows. `prepare` prints where the joins fall: cover
  each one with a full-screen graphic, so the jump in the speaker's video doesn't show.
- **short** is 0:30 to 3:00. **long** is over 3:00, up to 10:00. These limits are hard.
- Be honest with scores. Propose what truly fits the rules: some talks have 15 clips and some have 3.
- The same passage can be proposed in both formats if it works in both. Within one format, overlapping clips are
  merged and the higher score is kept, so propose only the better cut and score it accordingly.
- Recordings sometimes contain a section twice. If `lines.txt` repeats itself, propose from one copy only and tell the
  user where the repeat is.

Run `check`. It rejects anything over the limits, merges duplicates, moves each cut onto a real pause, numbers the clips
and writes `clips.md`. If good clips came back rejected, fix them and run it again.

## 3. Let the user choose. Stop here.

Send the list from `clips.md`: number, times, length, type, score and one line on why. Ask which to make. Rendering takes
minutes per clip, so never make videos they didn't pick. When they answer, carry on without further questions.

Only choose clips yourself when the user has said, for that session, that you may; `rules/clip_rules.md` then says how
many to make.

## 4. Storyboard each chosen clip

Run `prepare <talk> <numbers>`. Planning is the most important step of the whole studio: the look of every clip
follows from it. Plan in two layers, and write nothing for a scene until both are done.

**First, plan the chosen clips together.** Write `plan.md` in the talk's folder: each chosen clip's look, and the
pictures and motions it needs, by name and description. Clips that tell the same story or show the same things share
a look and the very same pictures: a Short and a long clip of one passage use the same images, named and worded
alike, so they are made once. Clips about different things get different looks. Make the pictures for clips that share
a look in one `pictures` run, so no picture is made twice.

**Then plan each clip.** For each clip read its `clip.json` and `captions.json`, and **plan the whole video before
writing a single scene**. Once the talk's plan has fixed the looks and the picture names, the clips can be planned and
storyboarded side by side, one helper each. Do this every time, for every clip: when each scene is chosen on its own,
the clip jumps between layouts every two seconds.

1. What is the one idea? What should the viewer remember?
2. Break it into beats, with their caption times, and name what kind of moment each is: the hook, a story beat,
   something the speaker describes that can be pictured, an analogy, a list, a punchline, a point they repeat or lean
   on, a restatement, a moment their delivery or a pause carries, and each join.
3. Decide the flow from that map: when the speaker is on screen alone, when it is split, when a graphic fills the
   frame, and where the punchy text lands. Group neighbouring beats under one layout, and change layout only when the
   kind of moment changes. Then choose the scenes inside each layout.

Write the clip's plan as `plan.md` in its folder: one line per beat, with its times, its kind, its layout and what is on
screen. Then write the storyboard from it.

**Layout flow.** Judge every plan as a person watching the video would: someone following what the speaker is saying,
who should feel each change of picture as the talk moving on, never as the edit fidgeting. The rules below are what
viewers have noticed so far, not the whole of it: where a plan keeps every rule but would still feel restless,
confusing or flat to watch, change it. Play the plan through in your head, beat by beat, with the speaker's words.

- **Split is the resting layout.** It gives both: the speaker's presence and the graphic. Most of a clip lives there,
  with the graphic below changing from beat to beat while the video stays where it is. Consecutive split scenes read
  as one calm hold, not as cuts.
- **The speaker full screen** is for a real stretch where their delivery carries it and nothing needs reading, not a
  one- or two-second cut between graphics.
- **A full graphic** is for the hook, a join cover, a story set or picture the speaker describes, and a punch that
  needs the whole frame.
- **Hold each layout at least 4s in a Short and 5s in a long clip**, about six layout changes a minute, and never cut
  away and straight back in under that. The opening hook, a graphic covering a join and the end card are exempt. The
  check warns about every hold that breaks this.
- **Run into a punchline, don't cut before it.** A punchline brings its text up, so don't drop to the speaker full
  screen for a second or two just before it and then cut away again. Stay in split and change the graphic to the
  punchline, or let the speaker's stretch run long enough and then cut to it.
- **Count by the speaker's speech, not the clock.** If the speaker talks slowly and pauses long, a shot six seconds long
  can be five seconds of pause, with the next words only starting as it ends. Plan each scene against when they
  actually talk (`words.json`, and the pauses `storyboard` measures from the clip's own sound). A pause belongs on the
  speaker's face, so don't hold a full graphic still through it: put the graphic in split, or show them. A layout they
  barely speak in is a short cut, however long it is. The check counts the pacing limits by the time they talk and
  warns about both.

Write `storyboard.json` in the clip's folder. Scene times are in seconds from the start of the clip, and scenes run back
to back from 0 to exactly the clip's `duration`.

```json
{"style": "paper",
 "pictures": {"phone-charger": "a white phone charger plug with its cable loosely coiled beside it"},
 "scenes": [
  {"type": "hook", "from": 0, "to": 3.6, "kicker": "Why slow down?", "headline": "What do you charge every night?", "emphasis": ["charge"], "art": ["phone-charger"]},
  {"type": "speaker", "from": 3.6, "to": 8.2, "focus": 0.5},
  {"type": "compare", "layout": "split", "from": 8.2, "to": 19, "title": "Everything needs its charger", "rows": [
    {"left": "Phone", "right": "Charger", "left_icon": "device-mobile", "icon": "plug", "at": 8.5},
    {"left": "Body", "right": "Sleep", "left_icon": "person-simple", "icon": "bed", "at": 11.1},
    {"left": "Mind", "right": "Quiet time", "left_icon": "brain", "icon": "leaf", "at": 15.2}]},
  {"type": "punch", "layout": "split", "from": 19, "to": 21.5, "text": "Scroll. Rush. Worry."},
  {"type": "speaker", "from": 21.5, "to": 27},
  {"type": "end", "from": 27, "to": 31.4, "text": "Charge what matters", "sub": "Follow for more"}
],
"post": {
  "youtube_title": "What do you charge every night? #Shorts",
  "youtube_description": "...",
  "instagram_caption": "..."
}}
```

| Scene | Use it for | Fields |
| --- | --- | --- |
| `hook` | The opening question or claim. Always the first scene | `headline`, optional `kicker`, `emphasis` |
| `punch` | A beat of two or three words, as big as the frame: fast pacing between longer scenes | `text` (up to 32 characters), optional `sub`, `emphasis` |
| `quote` | One line worth reading | `text`, optional `emphasis`, `sub` (who said it, when it is someone in the story: "she asked") |
| `compare` | An analogy, side by side. The last row is highlighted, so end on the point | `title`, 2-5 `rows` of `left`, `right` |
| `list` | Several points or instructions | `title`, 2-5 `items` of `text` |
| `agna` | One direct instruction, stamped on screen | `text`, optional `label`, `emphasis` |
| `story` | The beats of a story, told as a timeline | optional `place`, 1-5 `lines` of `text` |
| `picture` | An illustrated moment of a story: a setting, a hero object under light, the moment's words | `setting`, optional `hero`, `backdrop`, `kicker`, `title`, 1-6 `chips` of `text`, `stamp`, `effect` |
| `speaker` | The talk's speaker talking, from the video | optional `label`, `focus` (0 left to 1 right) |
| `end` | The closing line | `text`, optional `sub`, `emphasis` |

Rows, items, lines and chips can take `at`: the clip time when they appear. Set it from `captions.json`, so each
appears as it is spoken. Caption times follow the real pauses in the speech (`prepare` measures them from the audio,
and writes when each word is said to `words.json`). **A graphic appears when its words are said, never before**:
viewers read a graphic that comes up ahead of the speech as the video being out of sync. After writing a storyboard,
always run `align` (below), which moves each graphic and each row to its words; the storyboard check warns about any
graphic still more than a second early. When the English is a translation, word order within a sentence can't be
matched more closely than that.

**Style.** Every storyboard names one `style`, the clip's art direction. Choose it yourself, never ask the user: read
the clip (its story, its message, the things the speaker talks about) and pick the look from the nine below that suits
it best. The user changes it afterwards if they don't like it. Vary it across a talk's clips, matching each clip's mood:

| Style | Mood |
| --- | --- |
| `paper` | Warm and handmade: torn paper sheets and cut-paper petals. Friendly, for stories and analogies |
| `engraving` | Classic print: ivory, fine guilloché lines, a drawn ornamental frame, a serif. Weighty, for scripture and quotes |
| `editorial` | Flat and bold: warm cream with Swiss blocks of orange, mustard and soft blue, deep green type. Clear, for lists and explanations |
| `pixel` | Light pixel art: cream ground with a dot grid, stepped white clouds, green pixel hills, square sunny-yellow text blocks and hard soft-blue shadows. Playful, for fables, puzzles and vivid images |
| `folk` | Indian folk painting (Pichwai, Madhubani): cream ground, fine outlines, lotus and cow motifs, soft pastel pink, green and gold. Devotional, for palace stories, legends and scripture |
| `watercolour` | Storybook watercolour: soft washes and loose ink lines, like a children's picture book. Gentle, for story clips |
| `riso` | Risograph print: grainy two-ink prints (such as pink and teal on cream) with a slight misregister. Fresh and young, for punchy instructions and modern-life examples |
| `sketchbook` | Notebook doodles: pencil and marker on lined cream paper, like class notes. For analogies, lists and step-by-step reasoning |
| `clay` | Soft clay: pastel 3D pictures that look like clay models. Playful, for light humour and everyday objects |

The first four are drawn inside the shared parts in `remotion/src/`. Each of the other five is a file of its own in
`remotion/src/manners/`, and a further look is made the same way: its file, its entry in `manners/index.ts`, its name in
`types.ts`, its fonts and colours (its moving pictures' too) in `looks.ts`, and `STYLES`, `PICTURE_STYLES` and
`LOOK_GROUNDS` in `tools/studio.py`. `tests/test_studio_looks.py` and `tests/test_studio_motions.py` check they agree.
Every look already there must render exactly as before.

**Same story, same look.** Clips that tell the same story or show the same things (a Short and a long clip of the same
folk tale, two clips about the same lamp and key) share one style and the same pictures, so the lamp looks the same
wherever it appears. Pictures are kept per style in the talk's `pictures/`, so give them the same names and the same
words, and they are reused. Clips about different things should look different: vary the style, and further new looks
are welcome. Don't reuse a look just because it was used before.

**Your channel's palette.** All nine looks are light. `<The colours and moods that suit your channel, any look it likes
best, and any it has turned down.>` Example: keep to greens, pastels, creams, beige, oranges and soft blues; dark and
neon looks felt wrong for a reflective talk; the engraving look (rich paper texture, fine line work, engraved pictures)
is the favourite, so lean on it.

**Layouts.** There are three pictures, and a good clip moves between all of them: the `speaker` scene shows the speaker
full screen with the captions over the video; any graphic scene with `"layout": "split"` puts the video in the top part
of the frame (the left half of a long clip) and the graphic below it; any other graphic fills the frame. Split is the
clip's resting layout: use it whenever the speaker's face carries the moment and a graphic still adds something, such
as a compare built up while they explain it.

**Pictures: don't wait to be asked.** Whenever a line names something easy to picture (a clock, money, a chart going
up, a fruit, a necklace, a well of water, a TV, a phone, a crown, the sun), put it on screen as `art`: one to three
names drawn as big sticker illustrations that pop in and float, filling the space a full-screen graphic leaves. Use it
on most full-screen hooks, punches, quotes, agnas and end cards; pick the objects the words actually name, the main one
first. (Split scenes have the video as their picture, so `art` is skipped there.)

Pictures are generated, not icons. Describe each one once in the storyboard's top-level `pictures`, by a kebab-case
name, and use that name in `art`, a picture scene's `hero` or `backdrop`, or a compare row's `icon`/`left_icon`:

```json
"pictures": {"lantern": "an old brass oil lantern with a glass chimney and a wire handle, unlit"}
```

Describe the object exactly (a lime is not a lemon), alone, with no text. Each look draws them in its own manner
(cut paper, flat editorial, engraved print), as die-cut stickers. Don't use them for ideas with no object:
a sparkle, a question mark or a tick says nothing, so leave such a scene without art instead. Then run
`pictures <talk> <numbers>`: it makes any picture not made yet for that look (kept in the talk's `pictures/<style>/`, so
clips share them), and writes `pictures.jpg` in the clip's folder. The Gemini key comes from `GEMINI_API_KEY` or the
macOS Keychain item that `KEYCHAIN_ITEM` in `tools/studio.py` names; never put it in a file. Small compare-row badges
may still use Phosphor icons, but keep one kind per table.

**The cheap model makes them.** A picture from Gemini's cheap model costs about 2.5p and one from the Pro model about
10p, so Pro is only for what the cheap one can't draw. Look at `pictures.jpg` closely. If a picture is wrong, reword its
description to ask for what is missing, and make it again:

```bash
../.venv/bin/python tools/studio.py pictures <talk> <number> --redo lantern --why "the handle is missing"
```

If the cheap model has tried the final words and the picture is still wrong, use `--pro lantern --why "..."` instead;
it refuses before that. A picture that is plainly too hard from the start, with many exact parts that must all be
right, can say so in the storyboard:

```json
"pictures": {"lantern": {"description": "an old brass oil lantern ...", "complex": "why the cheap model can't draw it"}}
```

Keep that rare: the check warns about each one. The talk's `pictures-log.md` records every picture, the model that made
it and why it was made again. Tell the user what Pro was used for.

**Moving pictures.** Some lines are about something happening: time running out, a flame that keeps burning, a boat
taking you across. Twelve drawings move, and cost nothing:

| | |
| --- | --- |
| `bell` swings | `hourglass` runs out and turns over |
| `boat` rocks on the water | `lotus` opens and closes |
| `book` turns a page | `mala`'s beads pass |
| `clock`'s hands go round | `sapling` sways |
| `diya`'s flame flickers | `scales` tip |
| `flag` flies | `wheel` turns |

List the ones a storyboard uses, then use a name wherever a picture's name goes: `art`, a picture scene's `hero`, the
icons of a compare, a list or a story. (Some are the names of plain icons too: without the list, `bell` is the icon.)

```json
"motions": ["hourglass", "diya"]
```

Each look draws them in its own colours and manner, beside its still pictures. Use one when the speaker names that very
thing and its movement is the point, once or twice a clip. Anything else is a generated picture, never a motion that is
only close. A name is a picture or a motion, not both.

A talk can have Lottie files of its own too, such as one drawn in Glaxnimate: put it in `<talk>/motions/<name>.json` and
use its name like the rest. It keeps its own colours, except paint named after one of the roles in `tools/motions.py`
(`gold`, `line`), which takes the look's. It must be drawn shapes only: a file over 1 MB, or with text, images or
expressions, is refused. The rules for pictures hold for it: exactly the thing, no people, light colours; and it should
loop without a jump.

`tools/motions.py` draws the twelve. To change one or add another, edit it there, run it (`--check` says which files
differ), and look at it in all nine looks, big and as a small badge.

**Picture scenes.** For the moment a story is set (a king's court, a well of water, a gift offered under an arch, a
summer sky, a city at night), stage it as a `picture`. `setting` is one of `city`, `palace`, `water`, `hills`, `arch`
or `sky`, drawn in layers of one colour for depth; `hero` is the object at its centre (a picture or a motion); `chips`
are short phrases from the speech that float around it like speech bubbles, appearing at their `at`; `stamp` slams a
short exclamation across it; `effect` adds turning light `rays` or falling sparkles (`fall`). Use them for a few key
story beats per clip, not every scene. They may stay up to 12s.

**Backdrops.** The drawn settings are flat silhouettes, and beside a good generated picture they look crude and empty.
So give a picture scene a generated `backdrop`: one of the storyboard's `pictures`, describing the whole place as the
story has it ("the inside of an old royal court: a long hall of carved stone arches…"), with its middle kept plain and
open for the hero and the title. `pictures` makes it in the look's manner at the clip's own shape (9:16 or 16:9), once
per look and shape, so a Short and a long clip of one story share its name and words; engraving prints it as a plate
inside its frame. Places only, as for every picture: no people, animals or gods. Spend on them responsibly: one backdrop
per place the story is set in, reused by every scene set there, not one per scene; at about 2.5p each, a talk usually
needs two to six. A picture scene with no backdrop still draws its `setting`.

**Keep the speaker on screen.** The real video of the speaker is the heart of every clip: keep it on screen (full
screen or split) for well over half of each clip, around 60-75%. Pictures, stickers and graphics support the speaker's
words; they never replace the speaker for long stretches. Every full-screen graphic also gets a few small collage shapes
around it, and hook and punch lines in most looks sit on strips (cut paper, a brush of paint, marker); both happen
automatically.

**Using inspiration.** References the user shares are a toolbox, not a checklist: keep what already works, and pick
the few ideas that suit this clip. `<Note the references your channel has liked, so later clips can draw on them.>`
Example: Vox-style cut-out collage with highlight-strip headlines; layered paper-cut depth (shades of one colour, each
layer shadowed); scrapbook stickers with tape and halftone; a story video where every beat is its own illustrated set
(a skyline at night, floating speech chips, a stamped word, a spotlight on the object, falling sparkles).

**Names on screen.** `<Whether your channel's name appears in the videos.>` Example: the videos carry no channel name:
no label, no sign-off. A kicker or label that is only a name (a person, or the two characters of a story) adds nothing
either. A kicker sets up the line ("The student asked her teacher"), or is left out.

**Icons.** Small icons only mark the rows of a compare, the items of a list and the lines of a story (`icon`, and a
compare row's `left_icon`), and only when every row or item has one. Names are kebab-case
[Phosphor](https://phosphoricons.com) icons such as `lightbulb` or `book-open-text`, or one of the storyboard's
pictures or motions; the check rejects unknown names. A scene itself takes no `icon`: a lone badge beside a headline
reads as a stray mark, so show the object as `art` instead, or nothing. Never an icon that depicts a person's face.

**Captions** show the subtitle's words plainly, with no word-by-word highlight: the SRT only times whole chunks, so a
lit word would drift off the speech. For the same reason a page breaks at the speaker's pauses by phrase: a silence of
3s or more ends the page where it falls, so nothing is up long before it is said, but a shorter pause ends it only at
the phrase's own punctuation near it ("Every morning gives you a choice:" | "rest or rush."), or the phrase runs on over
it (for up to 10s: one clause said slowly stays one page). Such a break never leaves a page on a small word ("the |") or
one gone in under a second. A word or two that ends no phrase runs on over a long silence too, for up to 10s: "Every
evening", 3s, then "she walked to the old well alone." is one page.

**Pacing.** Keep the hook under 4.5s, a full graphic under 8s, a split under 15s and the speaker alone under 15s,
counting the time the speaker talks (pauses of a second or more don't count, except in the hook); the check warns past
these. Change the picture whenever the idea changes, but within a layout where you can (see Layout flow above): a new
graphic in the same split is a change of idea, a new layout is a change of kind of moment. Captions are added by the
video itself, in one place low in the frame, so leave that area to them.

**The speaker's emphasis is a big moment.** When the speaker repeats a point (`prepare` lists the phrases said more
than once, with their times, and keeps them in `clip.json` as `emphasis`), or leans hard on a word, mark it on screen:
a `punch` or `agna` on the repeat, big, so the viewer feels the weight it is given. Don't let a point said three times
pass with nothing on screen.

**Mix graphics with the speaker.** Show the speaker talking wherever a graphic would only repeat itself: when the idea
is being restated, when their delivery or a pause carries the moment, or when the last graphic has done its work. Use
graphics where they add something, such as the first statement of an idea, the structure of an analogy or the beats of
a story. Don't leave the same graphic up longer than the idea lasts. Open on a graphic hook. With no video, every scene
is a graphic.

**Stay true to the talk.** Everything on screen must come from what is said in the clip. Never add a teaching, a claim
or a fact the speaker didn't state.

**Say it whole on screen.** On-screen text is not a transcript: word it so it reads as a complete thought on its own.
Swap "it", "this", "that" and "those" for what they mean, tighten, or join two lines into one: the speaker says "You
charge it every night; why not this?", the screen says "You charge your phone every night. Why not your mind?" Keep the
speaker's meaning and strongest words; the liberty is in the wording, never in the teaching. Write it in your own
concise words, the way an editor would: numerals for numbers ("2½ months", not "two and a half months"), no filler
("Right? So", "you see"), no narration inside a quote card (the card's big mark already says someone is speaking).
Never edit the SRT for it: captions stay the speaker's translated words. `align` only finds a graphic whose words are
actually said, so time a reworded one by hand to the moment that idea is said, never before it.

**Names and beliefs.** Keep names and terms as `../data/channel.md` spells them, including in captions you describe.
Follow its Beliefs and facts section: never present them differently from it. Keep honorifics and short forms of names
exactly as said: never expand them into a full name on screen or in a title (its Names section says which), because
the audience knows who is meant. This needs no flag.

**No generated people.** The only images of people are from the talk's own video. Never generate or describe images of
the speaker, of anyone the talk mentions, of a deity or of anyone else, not even hands; the check rejects picture
descriptions that name a person (`PEOPLE_WORDS` in `tools/studio.py`; add your speakers' names and titles there).

Run `align <talk> <numbers>`, then `storyboard <talk> <numbers>` until it passes with no early graphics and every join
covered (align can move a graphic off a join; then add or move one to cover it, and align again). For the `post`
section: keep the title true to the clip, and for shorts add `#Shorts` to the title. Explain any term a newcomer
wouldn't know in the description.

## 5. Look before rendering

Run `pictures` first if the storyboard has any, and look at each `pictures.jpg`: is every picture exactly the object
named, clean, and in the clip's style? Then run `preview <talk> <number>` and open every frame in the clip's `preview/`
folder.

Review each frame the way a professional designer would, without being asked, every time. The user's feedback on one
frame is an example of a standard, not a one-off fix: when one thing is wrong, look for the same kind of fault in every
scene type, every clip and both formats, and fix its cause in `remotion/src/` so it can't come back. Go through all of
this for every frame:

- **Alignment and uniformity.** Things of the same kind line up and look the same: rows of a table share columns, so
  arrows, icons and words sit on the same lines; repeated items are the same size, weight, font and spacing; a row or
  item missing an icon still keeps its place. Nothing looks off-centre by accident.
- **Spacing.** Even gaps between items and even margins around the content; nothing crammed against an edge, the video
  or the captions; no lopsided empty area. In a Short, while the speaker is on screen alone, the caption sits centred in
  the open space between the video and the platform's title (`captionSpace` in `remotion/src/theme.ts`), never against
  the video, whatever its number of lines.
- **Sizing and hierarchy.** One clear main element; text big enough to read on a phone; words wrapping evenly (no
  single orphan word, no column three lines deep beside one line, no clause's first word left at a line's end:
  "and after the long day, we | finally rest"); pictures in proportion to the text. A non-breaking space in the
  storyboard keeps two words on one line where the setting still splits a phrase ("He carried the | old lantern").
- **Visibility.** Every word stands clearly off what is behind it; no backdrop shape, ring or glow shares the text's
  colour; captions readable over the video and over pictures.
- **Composition.** A lone text block is centred, across and in the open area it has, unless something stands
  beside it; nothing floats high with an empty band under it; the end card's rings centre on its line.
- **Emphasis.** The emphasised words are visibly bigger and bolder than the rest, and a phrase stays on one line.
- **Safe zones.** A Short's bottom fifth (title, channel, music) and its right edge (like, comment, share) are covered
  by the platform. Nothing that matters lives there, and no decoration either. `SHORTS_RAIL` in `remotion/src/theme.ts`
  marks it: the Short's even side padding, the caption width, chips and collage shapes all keep clear of it, so a new
  look's shapes and pieces must too.
- **Clutter.** Not too many things at once; collage shapes stay in the margins and never touch text, tape or pictures,
  and never share the emphasis colour.
- **Truth and fit.** Each picture shows exactly what is said (a lime, not a lemon); no meaningless decoration.
- **The speaker.** Their face is in frame (fix with `focus`), framed with breathing room, and on screen for 60-75%.

Look at each frame as a first-time viewer on a phone would: what jumps out as off? A viewer notices a left-aligned
block in a centred frame, a doodle sitting on the tape, a word alone on a line, text that appears before it is said.
Those are the faults users point out, and none of them should reach the user. Bring a designer's critique to it
(the design-critique skill's checklist, if you have it), not only the list above.

The captions step aside (`shown_captions` in the tools) while a graphic shows the same words: when the graphic shows
most of the caption, when the caption says the graphic's big words on one page or over several, or when a chip that
is up says it. A clause of a caption that repeats a phrase of the graphic word for word (two words that carry
meaning, like "quiet time", or a whole clause of it, like "put the phone down,") or its emphasised words steps aside on
its own, and the rest of the page shows: with a card that says "Put the phone down. Sit with yourself.", "and sit with
yourself." goes under it, and "You will hear what you missed;" still shows. Numbers match their words. What is left of
a caption shows only if it lasts a second, so nothing flashes. A graphic with no captions under it is laid out without
room for them. `"captions": false` hides them for as long as the graphic is up: use it where the caption would
contradict the graphic or crowd it. Fix the storyboard, or the code when it is the design, and preview again until
every frame passes. A long clip's full render is costly, so fix things here.

## 6. Render and report

Run `render <talk> <numbers>`. It checks each finished video's size, length and sound, then writes `post.md` with the
title, description and caption. If the user renders somewhere other than this computer, follow "Where to render" in
`README.md`. Then pull every frame from a second either side of each scene change of the finished
video and look at them as strips: a frame that differs from both its neighbours is a glitch, and motion between scenes
should be smooth.

Once a clip passes that look, run `deliver <talk> <numbers>`: it copies the video and its post into
`outbox/<label> (<title>)/`, named alike (`01 - <title>.mp4` beside `01 - <title>.post.md`), and, the first time for a
talk, `Original video.txt` (its speaker and link), the whole talk's SRT and its full-video YouTube text (from the
summary, or from `source/full video youtube (hand-written).md` if the user wrote one). The user moves the outbox's
contents to `<where your team collects finished videos>` and empties it by hand, so anything in it is waiting to go:
never deliver a clip that hasn't passed its frame check, and never delete from the outbox. A clip re-rendered after a
fix is delivered again.

Tell the user where each video is and that it is in the outbox. Be plain about what you couldn't check: you can see
frames but can't hear audio or watch motion, so they should watch each video before posting.

## If the user corrects a choice

If they say a kind of clip is wrong for the channel, or a kind you missed is good, add that to `rules/clip_rules.md` so
every later talk benefits, and tell them you did. A correction to the look or the edit is a standard too: fix its cause
for every clip, as step 5 says, and add it to this file if it is a rule to follow from now on.

## Things to know

- `archive/` holds the finished work of earlier talks, kept as it was; its `README.md` lists it. Nothing here reads it
  and nothing in it is deleted unless the user asks. To work on a talk again, move its folder back into `talks/`. Put a
  talk there only when the user asks.
- `prepare` cuts any silence over 5s out of a clip (the speaker drinks water, waits for the hall), keeping half a second
  each side; the cut is a join like any other, so cover it with a graphic. The sound comes from the video's own
  soundtrack when there is a video: a separate audio download can be offset from the picture.
- At each join the two pieces keep a short breath of the real pause and their sound blends over 0.2s, so it sounds
  like a pause in the speech, not a jump. The video blurs away into the graphic that covers the join and comes back
  into focus after it. Give the covering graphic enough time (2s or more) for that to read as calm.
- If the translation has a mistake the user corrects (a fact reversed, a number that contradicts itself), fix the
  text in the talk's `source/` SRT and rebuild `lines.txt` before `prepare`, so the captions carry the correction.
- Cuts land on real pauses, but they are found from audio levels, so a cut could still clip a word. `clips.md` says so
  when a cut didn't land on a clear pause.
- The SRT only has timing for chunks of speech, so caption and sentence times inside a chunk are estimates. Captions can
  run slightly ahead of or behind the speech.
- The English is machine translated from machine transcribed speech. Names can be wrong, so flag anything that looks off
  under `concerns`.
- Renders run one Chrome tab at a time (`remotion/remotion.config.ts`). With several, Chrome sometimes returned a
  half-painted frame, seen as a one-frame glitch between scenes. Don't raise the concurrency.
- Renders use Chrome for Testing, set in `remotion/remotion.config.ts`. The default headless shell hangs on recent
  macOS at "Waiting for root component to load".
