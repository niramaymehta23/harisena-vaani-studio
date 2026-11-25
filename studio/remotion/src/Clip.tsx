import { Audio, Video } from "@remotion/media";
import React from "react";
import {
  AbsoluteFill,
  interpolate,
  Sequence,
  staticFile,
  useCurrentFrame,
  useDelayRender,
  useVideoConfig,
} from "remotion";
import { Accents } from "./accents";
import { Backdrop } from "./backdrops";
import { clamp, OUT } from "./drawing";
import { fontStyle, type Look, LOOKS } from "./looks";
import { type SharedLook, useManner } from "./manners";
import { Captions } from "./parts";
import { GraphicView } from "./scenes";
import {
  frameGeometry,
  LookContext,
  MomentContext,
  MotionsContext,
  PicturesContext,
  QuietContext,
  SplitContext,
  useLook,
  type Rect,
} from "./theme";
import type { CaptionPage, ClipProps, Scene } from "./types";

const MOVE_FRAMES = 12; // how long the video takes to move between full screen, its part of a split and hidden
const SOFT_OUT_SECONDS = 0.4; // around a join, his video blurs away this long as the covering graphic comes in
const SOFT_IN_SECONDS = 0.7; // and comes back into focus over this long after it

// How blurred his video is around a join (0 sharp, 1 fully soft): it softens as it leaves for the full-screen graphic
// that covers the join and sharpens again as it returns, so the cut in the recording reads as a gentle change.
const softness = (scenes: Scene[], joins: number[], now: number) => {
  let soft = 0;
  for (const join of joins) {
    const cover = scenes.find(
      (s) =>
        s.type !== "speaker" &&
        s.layout !== "split" &&
        s.from < join &&
        join < s.to,
    );
    if (!cover) continue;
    if (now >= cover.from && now < cover.from + SOFT_OUT_SECONDS) {
      soft = Math.max(soft, (now - cover.from) / SOFT_OUT_SECONDS);
    } else if (now >= cover.to && now < cover.to + SOFT_IN_SECONDS) {
      soft = Math.max(soft, 1 - (now - cover.to) / SOFT_IN_SECONDS);
    }
  }
  return soft;
};

type Place = "full" | "half" | "hidden";

const placeOf = (scene: Scene | undefined, hasVideo: boolean): Place => {
  if (!scene || !hasVideo) return "hidden";
  if (scene.type === "speaker") return "full";
  return scene.layout === "split" ? "half" : "hidden";
};

// Where the video is coming from and going to, and how far along (`t`): how much of the split-scene framing shows, and
// how full-screen the video is (for the caption scrim).
const moving = (
  scenes: Scene[],
  index: number,
  sceneFrame: number,
  hasVideo: boolean,
) => {
  const now = placeOf(scenes[index], hasVideo);
  const before = index > 0 ? placeOf(scenes[index - 1], hasVideo) : now;
  const t = interpolate(sceneFrame, [0, MOVE_FRAMES], [0, 1], {
    ...clamp,
    easing: OUT,
  });
  return {
    before,
    now,
    t,
    framed: (before === "half" ? 1 - t : 0) + (now === "half" ? t : 0),
    fullness: (before === "full" ? 1 - t : 0) + (now === "full" ? t : 0),
  };
};

const mix = (a: Rect, b: Rect, t: number): Rect => ({
  x: a.x + (b.x - a.x) * t,
  y: a.y + (b.y - a.y) * t,
  w: a.w + (b.w - a.w) * t,
  h: a.h + (b.h - a.h) * t,
});

// The speaker's video: one unbroken stream for the whole clip that glides between full screen, its part of a split
// scene and out of frame as the scenes change. In a split scene each look frames it in its own way. It is muted: the
// clip's one audio track carries the sound, so it can't drift.
const SpeakerVideo: React.FC<{
  scenes: Scene[];
  index: number;
  sceneFrame: number;
  joins: number[];
}> = ({ scenes, index, sceneFrame, joins }) => {
  const look = useLook();
  const own = useManner()?.video;
  const { width, height, fps } = useVideoConfig();
  const soft = softness(scenes, joins, useCurrentFrame() / fps);
  const g = frameGeometry(width, height);
  const rects = { full: g.stage, half: g.half, hidden: g.hidden };
  const scene = scenes[index];
  const { before, now, t, framed, fullness } = moving(
    scenes,
    index,
    sceneFrame,
    true,
  );
  if (before === "hidden" && now === "hidden") return null;
  const rect = mix(rects[before], rects[now], t);
  // Where his face sits across the frame: the nearest speaker scene's setting.
  const nearest =
    [...scenes.slice(0, index + 1)]
      .reverse()
      .find((s) => s.type === "speaker") ??
    scenes.find((s) => s.type === "speaker");
  const focus =
    nearest && nearest.type === "speaker" ? (nearest.focus ?? 0.5) : 0.5;
  // A slow push-in while he speaks full screen.
  const seconds = scene.to - scene.from;
  const zoom =
    now === "full"
      ? interpolate(sceneFrame, [0, seconds * fps], [1.0, 1.03], clamp)
      : 1.0;
  const u = g.unit;
  const edges = own && (g.vertical ? own.vertical : own.wide);
  const inset =
    (edges?.side ??
      { paper: 44, engraving: 64, editorial: 0, pixel: 52 }[
        look.name as SharedLook
      ]) *
    u *
    framed;
  const top = edges
    ? edges.top * u * framed
    : g.vertical
      ? inset +
        (look.name === "paper" ||
        look.name === "engraving" ||
        look.name === "pixel"
          ? 150 * u * framed
          : 0)
      : inset;
  const bottom = edges ? edges.bottom * u * framed : inset;
  const box = {
    left: rect.x + inset,
    top: rect.y + top,
    width: rect.w - inset * 2,
    height: rect.h - top - bottom,
  };
  // how the looks drawn here frame it; the others bring their own (see manners/)
  const shared: Record<SharedLook, React.CSSProperties> = {
    paper: {
      border: `${12 * u * framed}px solid #fffaf1`,
      boxShadow: `0 ${18 * u}px ${40 * u}px rgba(42,34,24,${0.3 * framed})`,
      rotate: `${-1.5 * framed}deg`,
    },
    engraving: {
      border: `${3 * u * framed}px solid ${look.ink}`,
      outline: `${1.5 * u * framed}px solid ${look.ink}`,
      outlineOffset: 10 * u * framed,
      filter: `sepia(${0.18 * framed})`,
    },
    editorial: {
      borderRadius: g.vertical
        ? `0 0 ${80 * u * framed}px ${80 * u * framed}px`
        : `0 ${80 * u * framed}px ${80 * u * framed}px 0`,
    },
    // pixel: a thick square ink border with a hard soft-blue shadow, like a window in an old game
    pixel: {
      border: `${10 * u * framed}px solid ${look.ink}`,
      // only while framed, so the full-screen video keeps its own soft shadow
      ...(framed > 0
        ? {
            boxShadow: `${16 * u * framed}px ${16 * u * framed}px 0 ${look.accent2}`,
          }
        : {}),
    },
  };
  const frameStyle = own
    ? (framed > 0 && own.frame?.(u, framed)) || {}
    : shared[look.name as SharedLook];
  // In a Short, the band's top and bottom edges fade into the blurred copy while he is full screen.
  const fade = g.vertical ? fullness : 0;

  return (
    <>
      {g.vertical && fullness > 0 ? (
        <AbsoluteFill style={{ opacity: fullness, overflow: "hidden" }}>
          <Video
            src={staticFile("video.mp4")}
            muted
            objectFit="cover"
            style={{
              width: "100%",
              height: "100%",
              objectPosition: `${focus * 100}% 30%`,
              scale: "1.2",
              filter: "blur(36px) brightness(0.5) saturate(1.15)",
            }}
          />
        </AbsoluteFill>
      ) : null}
      <div
        style={{
          position: "absolute",
          ...box,
          overflow: "hidden",
          backgroundColor: fade > 0 ? "transparent" : "#000",
          borderRadius: 34 * u * fade,
          boxShadow:
            fade > 0
              ? `0 ${24 * u}px ${70 * u}px rgba(0,0,0,${0.5 * fade})`
              : undefined,
          ...frameStyle,
        }}
      >
        <Video
          src={staticFile("video.mp4")}
          muted
          objectFit="cover"
          style={{
            width: "100%",
            height: "100%",
            objectPosition: `${focus * 100}% 30%`,
            scale: `${zoom}`,
            transformOrigin: `${focus * 100}% 30%`,
            filter: soft > 0 ? `blur(${28 * soft * g.unit}px)` : undefined,
            opacity: 1 - 0.35 * soft,
          }}
        />
        {/* darkens the bottom of the full-screen video, so the captions read without a box */}
        <AbsoluteFill
          style={{
            background:
              "linear-gradient(180deg, rgba(0,0,0,0.25) 0%, transparent 16%, transparent 52%, rgba(0,0,0,0.7) 100%)",
            opacity: fullness,
          }}
        />
        {look.name === "paper" && framed > 0
          ? [-1, 1].map((side) => (
              <div
                key={side}
                style={{
                  position: "absolute",
                  top: -6 * u,
                  [side < 0 ? "left" : "right"]: 50 * u,
                  width: 140 * u,
                  height: 42 * u,
                  backgroundColor: "rgba(231,176,74,0.8)",
                  rotate: `${side * 7}deg`,
                  opacity: framed,
                }}
              />
            ))
          : null}
      </div>
      {own?.Over && framed > 0 ? (
        <div
          style={{
            position: "absolute",
            ...box,
            rotate: frameStyle.rotate,
          }}
        >
          <own.Over w={box.width} h={box.height} u={u} framed={framed} />
        </div>
      ) : null}
    </>
  );
};

// The speaker's name over the full-screen video.
const SpeakerLabel: React.FC<{ label: string }> = ({ label }) => {
  const look = useLook();
  const frame = useCurrentFrame();
  const { width, height } = useVideoConfig();
  const g = frameGeometry(width, height);
  const show = interpolate(frame, [8, 20], [0, 1], { ...clamp, easing: OUT });
  return (
    <div
      style={{
        position: "absolute",
        left: 0,
        right: 0,
        top: (g.vertical ? 140 : 110) * g.unit,
        display: "flex",
        justifyContent: "center",
        opacity: show,
        translate: `0px ${(1 - show) * 20 * g.unit}px`,
      }}
    >
      <div
        style={{
          ...fontStyle(look.body),
          fontSize: 32 * g.unit,
          color: "#ffffff",
          textShadow: "0 2px 12px rgba(0,0,0,0.6)",
          display: "flex",
          alignItems: "center",
          gap: 14 * g.unit,
        }}
      >
        <span
          style={{
            width: 34 * g.unit,
            height: 3 * g.unit,
            backgroundColor: look.hotOnVideo,
          }}
        />
        {label}
        <span
          style={{
            width: 34 * g.unit,
            height: 3 * g.unit,
            backgroundColor: look.hotOnVideo,
          }}
        />
      </div>
    </div>
  );
};

const wordsOf = (text: string) =>
  text
    .toLowerCase()
    .replace(/[^\p{L}\p{N}\s'’-]/gu, " ")
    .split(/\s+/)
    .filter(Boolean);

// Whether the graphic on screen already shows the words being said, so the captions would only repeat it.
const repeats = (scene: Scene, captions: CaptionPage[], now: number) => {
  if (scene.type === "speaker") return false;
  const page = captions.find((p) => now >= p.from && now < p.to);
  if (!page) return false;
  const shown = new Set(
    wordsOf(
      [
        "headline" in scene ? scene.headline : "",
        "text" in scene ? scene.text : "",
        "title" in scene ? scene.title : "",
        "sub" in scene ? (scene.sub ?? "") : "",
        ...("rows" in scene
          ? scene.rows.flatMap((r) => [r.left, r.right])
          : []),
        ...("items" in scene ? scene.items.map((item) => item.text) : []),
        ...("lines" in scene ? scene.lines.map((line) => line.text) : []),
        ...("chips" in scene
          ? (scene.chips ?? []).map((chip) => chip.text)
          : []),
        "kicker" in scene ? (scene.kicker ?? "") : "",
        "stamp" in scene ? (scene.stamp ?? "") : "",
      ].join(" "),
    ),
  );
  const said = wordsOf(page.text);
  if (
    said.length > 0 &&
    said.filter((w) => shown.has(w)).length / said.length >= 0.75
  ) {
    return true;
  }
  // The other way round too: when the caption says most of what the graphic's big words show, the same sentence
  // would be on screen twice (a headline "Without a second thought" over the caption "Without a second thought, the
  // boy took off the gold chain…"), so the caption steps aside. Only words that carry meaning are counted, and only
  // the big words: counting a sub-line too let a caption repeat the headline in full ("probably worth thousands of
  // rupees" under "Worth thousands of rupees", whose sub was "An extremely expensive shawl").
  const main = wordsOf(
    [
      "headline" in scene ? scene.headline : "",
      "text" in scene ? scene.text : "",
      scene.type === "picture" ? (scene.title ?? "") : "",
    ].join(" "),
  ).filter(meaningful);
  const heard = new Set(said);
  return (
    main.length > 0 &&
    main.filter((w) => heard.has(w)).length / main.length >= 0.6
  );
};

const SMALL_WORDS = new Set(
  "the and but for not you your are was were has had his her its our their this that with from into than then they them what when who how why all any can will just".split(
    " ",
  ),
);
const meaningful = (word: string) =>
  word.length > 2 && !SMALL_WORDS.has(word);

// Fetches the fonts of a look that loads its own, holding the render until they are in. Says whether they are: nothing is
// drawn before, since graphics are measured in them (see Stage).
const useFonts = (look: Look) => {
  const { delayRender, continueRender } = useDelayRender();
  const [fonts] = React.useState(() =>
    look.load
      ? {
          hold: delayRender(`Fetching the fonts of the ${look.name} look`),
          done: Promise.all(look.load().map((font) => font.waitUntilDone())),
        }
      : undefined,
  );
  const [ready, setReady] = React.useState(!fonts);
  React.useEffect(() => {
    fonts?.done.then(() => setReady(true));
  }, [fonts]);
  React.useEffect(() => {
    if (fonts && ready) continueRender(fonts.hold);
  }, [fonts, ready, continueRender]);
  return ready;
};

const ClipBody: React.FC<ClipProps> = ({
  scenes,
  captions,
  hasAudio,
  hasVideo,
  joins,
}) => {
  const { fps, width, height } = useVideoConfig();
  const ready = useFonts(useLook());
  const own = useManner();
  const vertical = height > width;
  const frame = useCurrentFrame();
  const now = frame / fps;
  let index = scenes.findIndex((scene) => now >= scene.from && now < scene.to);
  if (index < 0) index = scenes.length - 1;
  const active = scenes[index];
  const sceneFrame = frame - Math.round(active.from * fps);
  const place = placeOf(active, hasVideo);
  const moment = {
    beat: index,
    beatFrame: sceneFrame,
    split: moving(scenes, index, sceneFrame, hasVideo).framed,
    splitWas: moving(scenes, index, 0, hasVideo).framed,
  };
  const index_of = (scene: Scene) => scenes.indexOf(scene);
  if (!ready) return null;
  return (
    <AbsoluteFill>
      {own ? (
        <svg width={0} height={0} style={{ position: "absolute" }}>
          <defs>
            <own.Defs />
          </defs>
        </svg>
      ) : null}
      <Backdrop {...moment} />
      {hasVideo ? (
        <SpeakerVideo
          scenes={scenes}
          index={index}
          sceneFrame={sceneFrame}
          joins={joins ?? []}
        />
      ) : null}
      {scenes.map((scene) => {
        const from = Math.round(scene.from * fps);
        const frames = Math.round(scene.to * fps) - from;
        return (
          <Sequence
            key={`${scene.type}-${scene.from}`}
            from={from}
            durationInFrames={frames}
            name={`${scene.type} ${scene.from}s`}
          >
            {scene.type === "speaker" ? (
              scene.label ? (
                <SpeakerLabel label={scene.label} />
              ) : null
            ) : (
              <SplitContext.Provider
                value={hasVideo && scene.layout === "split"}
              >
                {scene.type === "picture" ? null : (
                  <Accents
                    beat={index_of(scene)}
                    frames={frames}
                    split={hasVideo && scene.layout === "split"}
                    art={!!scene.art?.length}
                  />
                )}
                <QuietContext.Provider value={scene.captions === false}>
                  <MomentContext.Provider value={{ ...moment, frame }}>
                    <GraphicView scene={scene} frames={frames} />
                  </MomentContext.Provider>
                </QuietContext.Provider>
              </SplitContext.Provider>
            )}
          </Sequence>
        );
      })}
      {repeats(active, captions, now) ||
      (active.type !== "speaker" && active.captions === false) ? null : (
        <Captions
          pages={captions}
          onVideo={
            place === "full" ||
            (place === "half" && !vertical)
          }
          underVideo={place === "half" && !vertical}
        />
      )}
      {hasAudio ? <Audio src={staticFile("audio.m4a")} /> : null}
    </AbsoluteFill>
  );
};

// One finished video: the look's backdrop, the speaker's video where the storyboard uses it, one graphic at a time,
// captions in one place low in the frame, and one unbroken audio track.
export const Clip: React.FC<ClipProps> = (props) => {
  const look = LOOKS[props.style] ?? LOOKS.paper;
  return (
    <LookContext.Provider value={look}>
      <PicturesContext.Provider value={props.pictures ?? []}>
        <MotionsContext.Provider value={props.motions ?? {}}>
          <ClipBody key={look.name} {...props} />
        </MotionsContext.Provider>
      </PicturesContext.Provider>
    </LookContext.Provider>
  );
};
