Copy this file to `clip_rules.md` in this folder, then replace each `<...>` with your channel's own rules.

# Clip rules

The studio reads this whole file before it proposes clips, so write it the way you would brief a person cutting clips
for you. The length limits are enforced by `tools/studio.py`, so you don't need to repeat them. These rules improve
over time: when you correct a choice, add the lesson here, with the month, so every later talk benefits.

## Audience

`<Who watches, how much they already know, and what they come for.>`

Example: students aged 16–22 who watch on their phones, comfortable in English, curious about the subject but new to
it.

Assume the audience does not know the terms, the people or the history unless this section says they do.

## What the talks are

`<What kind of talks these are, who gives them, and what they all have in common.>`

Example: weekly lectures on study habits and wellbeing by one teacher, with questions from the room at the end.

Every passage of these talks is already on topic, so being on topic is not enough. The question is whether it would
stop this audience from scrolling and stay with them.

## Clip types

Use these exact names as the clip's `type`. Describe each so that someone else could spot one in a transcript: what
it is, what it has to contain, how it should open and end. Give a model example where one helps.

- **analogy**: an everyday comparison that explains an idea. `<A model example from your talks.>` Example: a phone
  needs charging every night, and so does a mind; ten quiet minutes is its charger.
- **story**: a story or anecdote with a clear beginning and a point.
- **advice**: a direct instruction the audience can act on. `<The kinds your channel wants.>` Example: put the phone
  away an hour before sleep; ask for help early; keep one promise a day.
- **description**: a vivid description or explanation that holds attention even without a story.
- **`<your-own-type>`**: a kind of passage your channel prizes above the rest, such as stories about a person your
  audience loves. Say how highly to score it. Example: very highly recommended; score these high when they stand on
  their own.

Add, rename or remove types to suit your talks. Use kebab-case names.

## Every clip must

- Be right for the audience above.
- Be catchy: the opening seconds make someone want to stay.
- Make sense on its own, without the rest of the talk. Avoid openings that depend on earlier context ("as I said",
  "because of that").
- Start where a thought begins and end when it lands, not mid-idea.

## Avoid

- Long stretches of chanting or singing, call-and-response, greetings, announcements or thanks.
- Passages that assume deep knowledge of the subject or its history, unless the speaker explains them.
- Anything that needs the audience in the room to make sense.
- Passages where the translation looks garbled or names look wrong. Mention this under `concerns` if the clip is still
  worth considering.
- `<Anything your channel has turned down, with the month.>` Example: crude or bodily humour, even when the room
  laughed; blunt images of death, such as a body being taken away. (Rejected Nov 2026.)

If a strong passage has one of these in the middle, keep the passage and cut the bad part out with `skip`. Example: a
story of a student's three failed exams and the habit that changed the fourth worked well, but a crude joke in the
middle of it did not, so the joke was skipped.

## Scoring

- **9-10**: `<your prized type>` when it stands on its own, or an analogy or story with a real hook that
  `<your audience>` would send to a friend.
- **7-8**: clear, direct advice or a strong description with a good opening.
- **5-6**: good content, but a slow opening, or it needs some outside context.
- **Below 5**: leave it out.

Do not reward length. A tight 50 seconds beats a loose 2:30.

## Formats

- **short**: for YouTube Shorts and Instagram Reels.
- **long**: a longer passage for a normal YouTube upload, when it needs the extra time and holds up for all of it.
- **A short talk made whole.** `<Say whether your channel wants this.>` Example: a talk of about five or six minutes is
  also made whole as a long clip, leaving out only greetings and closing words that need the room, even though the
  plain talk goes up too. Its Shorts are cut from inside it, so they share its look and pictures.

## How many clips from a longer talk

The channel owner picks the clips, and their choice always wins over these numbers. The numbers apply only when they
have explicitly said, for that one session, that you may choose the clips yourself.

`<Your numbers.>` Example: a talk longer than about ten minutes gives **2 to 3 long clips** (never 4) and **3 to 5
Shorts**, aiming for 4. Make 3 Shorts only when there genuinely aren't 4 good ones, and never fewer than 3. Make the
third long clip only when it scores as well as the first two.

Scores still decide which passages qualify; these numbers are the range to land in, not a reason to pad with weak clips.

## Planning many clips

- **Looks and pictures scale with the number of clips.** A Short cut from a long clip's passage shares that clip's look
  and exact pictures, made once. Clips about the same story share a look too. But when a talk gives many clips, don't
  hold them all to one or two looks: clips about different things get different looks, and it's fine to use a few more
  looks and pictures because the volume is high.
- **Sips and short pauses.** `prepare` already cuts silences over 5s (a drink of water, waiting for the hall). A shorter
  sip or pause stays in the clip, so don't sit on the speaker full screen through it. Keep them in split or put a
  graphic over it, and judge the hold by when they actually speak.
- **Fill full-graphic scenes with pictures.** A full-graphic scene with one lone picture (a boat, a blackboard, a
  briefcase), text around it and a few shapes at the border looks empty. Give it two or three pictures of the things
  the words name, the main one first and biggest, so the frame feels full. Pictures come from the cheap Gemini model at
  a few pence each, so make a few more where a scene needs them. They must still show exactly what the speaker names:
  no filler objects, sparkles, people or gods.
- **Asides to the room inside a good passage.** When the speaker talks to the hall for a moment ("Who here has been to
  the coast? Anyone?") in the middle of a passage worth keeping, keep it and show the speaker full screen with the
  captions, no graphic, rather than cutting it or illustrating it.
- **No empty frames, no crude backgrounds.** A full graphic that is a lone block of words on blank ground, or a drawn
  silhouette under a fine generated picture, looks unfinished. Frame each full graphic in the look's own motifs (the
  watercolour look's sky, kite, grass and flowers are the model), and give picture scenes a generated backdrop of the
  place (`CLAUDE.md`, Backdrops): one per place, reused, made with the cheap model.
- `<Add your own lessons here as they come up, with the month.>`
