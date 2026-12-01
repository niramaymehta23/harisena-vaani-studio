# Harisena studio

This folder turns one talk into finished videos. The web tool has already transcribed and translated it; from here,
Claude Code does the rest on the user's Claude subscription. Never use a paid API for this work, with one exception
the user chose: the clips' illustrations are generated with Gemini (see Pictures below), a few pence each.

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

## 2. Find the clips

Read all of these: `rules/clip_rules.md`, `../data/channel.md`, the talk's summary if it has one, and every line of the
talk's `lines.txt`. Read the whole talk before proposing anything, because the best passages often need the context
around them to judge where they really start and end.

Write `candidates.json` in the talk's folder:

```json
{"clips": [{
  "start_line": 12, "end_line": 31, "format": "short", "type": "analogy", "score": 9,
  "title": "Who cures the illness of the soul?",
  "hook": "What in the first seconds makes a teenager stay",
  "why": "How it meets the rules, naming them",
  "concerns": "Anything to check, such as names that look wrong. Empty if none"
}]}
```

- Line numbers come from `lines.txt`. Each line is a whole sentence. Check a clip's length from its line times first.
- A clip can leave lines out from inside it with `"skip": [[first, last], ...]`, such as a crude joke in the middle of a
  good passage. Each piece is cut on a real pause and the pieces are joined; the length is what remains. Use it to keep
  a passage's best parts, but only where the joined speech still flows. `prepare` prints where the joins fall: cover
  each one with a full-screen graphic, so the jump in his video doesn't show.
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
storyboarded side by side, one helper each. Every time, for every clip: the user asked for this after clips that jumped
between layouts every two seconds, because each scene had been chosen on its own.

1. What is the one idea? What should the viewer remember?
2. Break it into beats, with their caption times, and name what kind of moment each is: the hook, a story beat,
   something he describes that can be pictured, an analogy, a list, a punchline, a point he repeats or leans on, a
   restatement, a moment his delivery or a pause carries, and each join.
3. Decide the flow from that map: when he is on screen alone, when it is split, when a graphic fills the frame, and
   where the punchy text lands. Group neighbouring beats under one layout, and change layout only when the kind of
   moment changes. Then choose the scenes inside each layout.

Write the clip's plan as `plan.md` in its folder: one line per beat, with its times, its kind, its layout and what is on
screen. Then write the storyboard from it.

**Layout flow.** Judge every plan as a person watching the video would: someone following what he is saying, who
should feel each change of picture as the talk moving on, never as the edit fidgeting. The rules below are what that
viewer has noticed so far, not the whole of it: where a plan keeps every rule but would still feel restless,
confusing or flat to watch, change it. Play the plan through in your head, beat by beat, with his words.

- **Split is the resting layout.** It gives both: his presence and the graphic. Most of a clip lives there, with the
  graphic below changing from beat to beat while his video stays where it is. Consecutive split scenes read as one calm
  hold, not as cuts.
- **The speaker full screen** is for a real stretch where his delivery carries it and nothing needs reading, not a
  one- or two-second cut between graphics.
- **A full graphic** is for the hook, a join cover, a story set or picture he describes, and a punch that needs the
  whole frame.
- **Hold each layout at least 4s in a Short and 5s in a long clip**, about six layout changes a minute, and never cut
  away and straight back in under that. The opening hook, a graphic covering a join and the end card are exempt. The
  check warns about every hold that breaks this.
- **Run into a punchline, don't cut before it.** A punchline brings its text up, so don't drop to him full screen for a
  second or two just before it and then cut away again. Stay in split and change the graphic to the punchline, or let
  the speaker stretch run long enough and then cut to it.
- **Count by his speech, not the clock.** He speaks slowly and pauses long: a shot six seconds long can be five seconds
  of pause, with his next words only starting as it ends. Plan each scene against when he actually talks
  (`words.json`, and the pauses `storyboard` measures from the clip's own sound). His pause belongs on his face, so
  don't hold a full graphic still through it: put the graphic in split, or show him. A layout he barely speaks in is a
  short cut, however long it is. The check counts the pacing limits by the time he talks and warns about both.

Write `storyboard.json` in the clip's folder. Scene times are in seconds from the start of the clip, and scenes run back
to back from 0 to exactly the clip's `duration`.

```json
{"style": "paper",
 "pictures": {"first-aid-kit": "a red first-aid kit box with a white cross"},
 "scenes": [
  {"type": "hook", "from": 0, "to": 3.6, "kicker": "Why satsang?", "headline": "Who cures the illness of the soul?", "emphasis": ["soul"], "art": ["first-aid-kit"]},
  {"type": "speaker", "from": 3.6, "to": 8.2, "label": "Guruhari Prabodh Swamiji", "focus": 0.5},
  {"type": "compare", "layout": "split", "from": 8.2, "to": 19, "title": "Every illness has its healer", "rows": [
    {"left": "Body", "right": "Doctor", "left_icon": "person-simple", "icon": "stethoscope", "at": 8.5},
    {"left": "Mind", "right": "Psychiatrist", "left_icon": "brain", "icon": "chats-circle", "at": 11.1},
    {"left": "Soul", "right": "A true saint", "left_icon": "heart", "icon": "hands-praying", "at": 15.2}]},
  {"type": "punch", "layout": "split", "from": 19, "to": 21.5, "text": "Ego. Jealousy. Worry."},
  {"type": "speaker", "from": 21.5, "to": 27},
  {"type": "end", "from": 27, "to": 31.4, "text": "Find your doctor", "sub": "Follow for more"}
],
"post": {
  "youtube_title": "Who cures the illness of the soul? #Shorts",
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
| `list` | Several points or commands | `title`, 2-5 `items` of `text` |
| `agna` | One direct command, stamped on screen | `text`, optional `label`, `emphasis` |
| `story` | The beats of a story, told as a timeline | optional `place`, 1-5 `lines` of `text` |
| `picture` | An illustrated moment of a story: a setting, a hero object under light, the moment's words | `setting`, optional `hero`, `kicker`, `title`, 1-6 `chips` of `text`, `stamp`, `effect` |
| `speaker` | Guruhari Prabodh Swamiji talking, from the video | optional `label`, `focus` (0 left to 1 right) |
| `end` | The closing line | `text`, optional `sub`, `emphasis` |

Rows, items and lines can take `at`: the clip time when they appear. Set it from `captions.json`, so each appears as it
is spoken. Caption times follow the real pauses in his speech (`prepare` measures them from the audio, and writes when
each word is said to `words.json`). **A graphic appears when he says its words, never before**: the team saw graphics
come up ahead of the speech as the video being out of sync. After writing a storyboard, always run `align` (below),
which moves each graphic and each row to its words; the storyboard check warns about any graphic still more than a
second early. The English is translated from Gujarati, so word order within a sentence can't be matched more closely
than that.

**Style.** Every storyboard names one `style`, the clip's art direction. Choose it yourself, never ask the user: read
the clip (its story, its message, the things he speaks about) and pick the look from the nine below that suits it best.
The user changes it afterwards if they don't like it. Vary it across a talk's clips, matching each clip's mood:

| Style | Mood |
| --- | --- |
| `paper` | Warm and handmade: torn paper sheets and cut-paper petals. Friendly, for stories and analogies |
| `engraving` | Classic print: ivory, fine guilloché lines, a drawn ornamental frame, a serif. Weighty, for scripture and quotes |
| `editorial` | Flat and bold: warm cream with Swiss blocks of orange, mustard and soft blue, deep green type. Clear, for lists and explanations |
| `pixel` | Light pixel art: cream ground with a dot grid, stepped white clouds, green pixel hills, square sunny-yellow text blocks and hard soft-blue shadows. Playful, for fables, puzzles and vivid images |
| `folk` | Indian folk painting (Pichwai, Madhubani): cream ground, fine outlines, lotus and cow motifs, soft pastel pink, green and gold. Devotional, for Krishna, Bhagwan and palace stories, and scripture |
| `watercolour` | Storybook watercolour: soft washes and loose ink lines, like a children's picture book. Gentle, for story clips |
| `riso` | Risograph print: grainy two-ink prints (such as pink and teal on cream) with a slight misregister. Fresh for teenagers, for punchy agnas and modern-life examples |
| `sketchbook` | Notebook doodles: pencil and marker on lined cream paper, like class notes. For analogies, lists and step-by-step reasoning |
| `clay` | Soft clay: pastel 3D pictures that look like clay models. Playful, for light humour and everyday objects |

The first four are drawn inside the shared parts in `remotion/src/`. Each of the other five is a file of its own in
`remotion/src/manners/`, and a further look is made the same way: its file, its entry in `manners/index.ts`, its name in
`types.ts`, its fonts and colours (its moving pictures' too) in `looks.ts`, and `STYLES`, `PICTURE_STYLES` and
`LOOK_GROUNDS` in `tools/studio.py`. `tests/test_studio_looks.py` and `tests/test_studio_motions.py` check they agree.
Every look already there must render exactly as before.

**Same story, same look.** Clips that tell the same story or show the same things (a Short and a long clip of the
same Akbar and Birbal story, two clips with the same mango and gold chain) share one style and the same pictures, so
the shawl or the mango looks the same wherever it appears. Pictures are kept per style in the talk's `pictures/`, so
give them the same names and the same words, and they are reused. Clips about different things should look different:
vary the style, and further new looks are welcome, kept light. Don't reuse a look just because it was used before.

All looks are light. The user found dark looks, and a neon one most of all, wrong for a spiritual talk: keep to greens,
pastels, creams, beige, oranges and soft blues. The user likes the engraving look best so far (rich paper texture, fine
line work, engraved pictures), so lean on it.

**Layouts.** There are three pictures, and a good clip moves between all of them: the `speaker` scene shows him full
screen with the captions over the video; any graphic scene with `"layout": "split"` puts his video in the top part of
the frame (the left half of a long clip) and the graphic below it; any other graphic fills the frame. Split is the one
the user likes best and the clip's resting layout: use it whenever his face carries the moment and a graphic still adds
something, such as a compare built up while he explains it.

**Pictures: don't wait to be asked.** Whenever a line names something easy to picture (a clock, money, a chart going
up, a mango, a gold chain, a well of water, a TV, a phone, a crown, the sun), put it on screen as `art`: one to three
names drawn as big sticker illustrations that pop in and float, filling the space a full-screen graphic leaves. Use it
on most full-screen hooks, punches, quotes, agnas and end cards; pick the objects the words actually name, the main one
first. (Split scenes have the video as their picture, so `art` is skipped there.)

Pictures are generated, not icons. Describe each one once in the storyboard's top-level `pictures`, by a kebab-case
name, and use that name in `art`, a picture scene's `hero`, or a compare row's `icon`/`left_icon`:

```json
"pictures": {"mango": "a ripe Alphonso mango, golden yellow with a soft red blush, with a short stem and one green leaf"}
```

Describe the object exactly (a mango is not an orange), alone, with no text. Each look draws them in its own manner
(cut paper, flat editorial, engraved print), as die-cut stickers. Don't use them for ideas with no object:
a sparkle, a question mark or a tick says nothing, so leave such a scene without art instead. Then run
`pictures <talk> <numbers>`: it makes any picture not made yet for that look (kept in the talk's `pictures/<style>/`, so
clips share them), and writes `pictures.jpg` in the clip's folder. The Gemini key comes from `GEMINI_API_KEY` or the
macOS Keychain item `harisena-gemini`; never put it in a file. Small compare-row badges may still use Phosphor icons,
but keep one kind per table.

**The cheap model makes them.** A picture from Gemini's cheap model costs about 2.5p and one from the Pro model about
10p, so Pro is only for what the cheap one can't draw. Look at `pictures.jpg` closely. If a picture is wrong, reword its
description to ask for what is missing, and make it again:

```bash
python3 tools/studio.py pictures <talk> <number> --redo mango --why "the leaf is missing"
```

If the cheap model has tried the final words and the picture is still wrong, use `--pro mango --why "..."` instead; it
refuses before that. A picture that is plainly too hard from the start, with many exact parts that must all be right,
can say so in the storyboard:

```json
"pictures": {"mango": {"description": "a ripe Alphonso mango ...", "complex": "why the cheap model can't draw it"}}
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

Each look draws them in its own colours and manner, beside its still pictures. Use one when he names that very thing and
its movement is the point, once or twice a clip. Anything else is a generated picture, never a motion that is only
close. A name is a picture or a motion, not both.

A talk can have Lottie files of its own too, such as one drawn in Glaxnimate: put it in `<talk>/motions/<name>.json` and
use its name like the rest. It keeps its own colours, except paint named after one of the roles in `tools/motions.py`
(`gold`, `line`), which takes the look's. It must be drawn shapes only: a file over 1 MB, or with text, images or
expressions, is refused. The rules for pictures hold for it: exactly the thing, no people, light colours; and it should
loop without a jump.

`tools/motions.py` draws the twelve. To change one or add another, edit it there, run it (`--check` says which files
differ), and look at it in all nine looks, big and as a small badge.

**Picture scenes.** For the moment a story is set (a king's court, a well of water, a mango offered under an arch, a
summer sky, a city at night), stage it as a `picture`. `setting` is one of `city`, `palace`, `water`, `hills`, `arch`
or `sky`, drawn in layers of one colour for depth; `hero` is the object at its centre (a picture or a motion); `chips`
are short phrases from the speech that float around it like speech bubbles, appearing at their `at`; `stamp` slams a
short exclamation across it; `effect` adds turning light `rays` or falling sparkles (`fall`). Use them for a few key
story beats per clip, not every scene. They may stay up to 12s.

**Keep him on screen.** The real video of Guruhari Prabodh Swamiji is the heart of every clip: keep it on screen (full
screen or split) for well over half of each clip, around 60-75%. Pictures, stickers and graphics support his words;
they never replace him for long stretches. Every full-screen graphic also gets a few small collage shapes around it,
and hook and punch lines in most looks sit on strips (cut paper, a brush of paint, marker); both happen automatically.

**Using inspiration.** References the user shares are a toolbox, not a checklist: keep what already works, and pick
the few ideas that suit this clip. Notes on liked references so far: Vox-style cut-out collage with highlight-strip
headlines; layered paper-cut depth (shades of one colour, each layer shadowed); scrapbook stickers with tape and
halftone; and an earlier "diamond" story video where every beat was its own illustrated set (skyline at night, floating
speech chips, a stamped word, a spotlight on the object, falling sparkles).

**No channel name on screen.** The videos carry no "Harisena" text: no label, no sign-off. Don't put it in any scene.
A kicker or label that is only a name ("Bhagwan Swaminarayan", "Akbar and Birbal") adds nothing either: the team
found it unnecessary. A kicker sets up the line ("Arjuna asked Lord Krishna"), or is left out.

**Icons.** Small icons only mark the rows of a compare, the items of a list and the lines of a story (`icon`, and a
compare row's `left_icon`), and only when every row or item has one. Names are kebab-case
[Phosphor](https://phosphoricons.com) icons such as `hands-praying` or `book-open-text`, or one of the storyboard's
pictures or motions; the check rejects unknown names. A scene itself takes no `icon`: a lone badge beside a headline
reads as a stray mark, so show the object as `art` instead, or nothing. Never an icon that depicts a person's face.

**Captions** show the subtitle's words plainly, with no word-by-word highlight: the SRT only times whole chunks, so a
lit word would drift off the speech. For the same reason a page breaks at his pauses by phrase: a silence of 3s or
more ends the page where it falls, so nothing is up long before it is said, but a shorter pause ends it only at the
phrase's own punctuation near it ("There has to be a target:" | ""I want to please him.""), or the phrase runs on
over it (for up to 10s: one clause said slowly stays one page). Such a break never leaves a page on a small word ("the |") or one gone in under a second.
A word or two that ends no phrase runs on over a long silence too, for up to 10s: "Sitting", 3s, then "right out in
the open, he taught her." is one page, as the user asked.

**Pacing.** Keep the hook under 4.5s, a full graphic under 8s, a split under 15s and the speaker alone under 15s,
counting the time he talks (his pauses of a second or more don't count, except in the hook); the check warns past these. Change the picture whenever the idea changes, but within a layout where you can (see Layout
flow above): a new graphic in the same split is a change of idea, a new layout is a change of kind of moment. Captions are added by the video itself, in one
place low in the frame, so leave that area to them.

**His emphasis is a big moment.** When he repeats a point (`prepare` lists the phrases he says more than once, with
their times, and keeps them in `clip.json` as `emphasis`), or leans hard on a word, mark it on screen: a `punch` or
`agna` on the repeat, big, so the viewer feels the weight he gives it. Don't let a point he says three times pass with
nothing on screen.

**Mix graphics with the speaker.** Show him talking wherever a graphic would only repeat itself: when the idea is being
restated, when his delivery or a pause carries the moment, or when the last graphic has done its work. Use graphics
where they add something, such as the first statement of an idea, the structure of an analogy or the beats of a story.
Don't leave the same graphic up longer than the idea lasts. Open on a graphic hook. With no video, every scene is a
graphic.

**Stay true to the talk.** Everything on screen must come from what is said in the clip. Never add a teaching, a claim
or a fact he didn't state.

**Say it whole on screen.** On-screen text is not a transcript: word it so it reads as a complete thought on its own.
Swap "it", "this", "that" and "those" for what they mean, tighten, or join two lines into one: he says "God knows its
worth; we don't", the screen says "God knows the worth of a soul. We don't." Keep his meaning and his strongest words;
the liberty is in the wording, never in the teaching. Write it in your own concise words, the way an editor would: numerals
for numbers ("2½ months", not "two and a half months"), no filler ("Right? So", "you see"), no narration inside a
quote card (the card's big mark already says someone is speaking). Never edit the SRT for it: captions stay his
translated words. `align` only finds a graphic
whose words he actually says, so time a reworded one by hand to the moment he says that idea, never before it. Keep names and terms as `../data/channel.md` spells them, including in captions you describe.
Follow its upasana section: never present the guru parampara differently from it. Keep "Swamiji" and "Guruhari" as
said: never expand them into a full name on screen or in a title, because the audience knows who is meant. This needs
no flag.

**No generated people.** The only images of people are from the talk's own video. Never generate or describe images of
Guruhari Prabodh Swamiji, Guruhari Hariprasad Swamiji, God, or anyone else, not even hands; the check rejects picture
descriptions that name a person.

Run `align <talk> <numbers>`, then `storyboard <talk> <numbers>` until it passes with no early graphics and every
join covered (align can move a graphic off a join; then add or move one to cover it, and align again). For the `post` section: keep the title true to the clip, and for
shorts add `#Shorts` to the title. Explain any term a newcomer wouldn't know in the description.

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
  or the captions; no lopsided empty area.
- **Sizing and hierarchy.** One clear main element; text big enough to read on a phone; words wrapping evenly (no
  single orphan word, no column three lines deep beside one line, no clause's first word left at a line's end:
  "on Swamiji's life, we | need to march ahead!"); pictures in proportion to the text. A non-breaking space in the
  storyboard keeps two words on one line where the setting still splits a phrase ("He arranged her | whole welcome").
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
- **Truth and fit.** Each picture shows exactly what is said (a mango, not an orange); no meaningless decoration.
- **The speaker.** His face is in frame (fix with `focus`), framed with breathing room, and on screen for 60-75%.

Look at each frame as a first-time viewer on a phone would: what jumps out as off? A viewer notices a left-aligned
block in a centred frame, a doodle sitting on the tape, a word alone on a line, text that appears before it is said.
Those are the faults the user points out, and none of them should reach the user. Bring a designer's critique to it
(the design-critique skill's checklist), not only the list above.

The captions step aside (`shown_captions` in the tools) while a graphic shows the same words: when the graphic shows
most of the caption, when the caption says the graphic's big words on one page or over several, or when a chip that
is up says it. Numbers match their words. What is left of a caption shows only if it lasts a second, so nothing
flashes. A graphic with no captions under it is laid out without room for them. `"captions": false` hides them for
as long as the graphic is up: use it where the caption would contradict the graphic or crowd it. Fix the storyboard,
or the code when it is the design, and preview again until every frame passes. A long clip's full render is costly, so
fix things here.

## 6. Render and report

Run `render <talk> <numbers>`. It checks each finished video's size, length and sound, then writes `post.md` with the
title, description and caption. Then pull every frame from a second either side of each scene change of the finished
video and look at them as strips: a frame that differs from both its neighbours is a glitch, and motion between scenes
should be smooth. Tell the user where each video is. Be plain about what you couldn't check: you can see
frames but can't hear audio or watch motion, so they should watch each video before posting.

## If the user corrects a choice

If they say a kind of clip is wrong for Harisena, or a kind you missed is good, add that to `rules/clip_rules.md` so
every later talk benefits, and tell them you did.

## Things to know

- `archive/` holds the finished work of earlier talks, kept as it was; its `README.md` lists it. Nothing here reads it
  and nothing in it is ever deleted. To work on a talk again, move its folder back into `talks/`. Put a talk there only
  when the user asks.
- `prepare` cuts any silence over 5s out of a clip (he drinks water, waits for the hall), keeping half a second each
  side; the cut is a join like any other, so cover it with a graphic. The sound comes from the video's own soundtrack
  when there is a video: a separate audio download can be offset from the picture.
- At each join the two pieces keep a short breath of his real pause and their sound blends over 0.2s, so it sounds
  like a pause in his speech, not a jump. His video blurs away into the graphic that covers the join and comes back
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
- Renders use Chrome for Testing, set in `remotion/remotion.config.ts`. The default headless shell hangs on
  macOS 27 at "Waiting for root component to load".
