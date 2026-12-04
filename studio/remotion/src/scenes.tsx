import React from "react";
import {
  AbsoluteFill,
  interpolate,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { clamp, OUT } from "./drawing";
import { fontStyle, headline } from "./looks";
import { Picture as PictureMoment } from "./picture";
import {
  Badge,
  Pop,
  revealFrames,
  Rise,
  setBlocks,
  Stage,
  SubLine,
  Tag,
  usePop,
  useStageRoom,
  Words,
} from "./parts";
import {
  MotionsContext,
  PicturesContext,
  sizeFor,
  useLayout,
  useLook,
} from "./theme";
import type {
  AgnaScene,
  CompareScene,
  EndScene,
  GraphicScene,
  HookScene,
  ListScene,
  PunchScene,
  QuoteScene,
  StoryScene,
} from "./types";

type Props<S> = { scene: S; frames: number };

// A thin rule between rows, drawn across as its row appears.
const Hairline: React.FC<{ at: number }> = ({ at }) => {
  const look = useLook();
  const frame = useCurrentFrame();
  const { unit } = useLayout();
  return (
    <div
      style={{
        height: Math.max(1, 2 * unit),
        width: "100%",
        backgroundColor: look.soft,
        opacity: 0.3,
        transformOrigin: "left",
        scale: `${interpolate(frame, [at, at + 14], [0, 1], { ...clamp, easing: OUT })} 1`,
      }}
    />
  );
};

const Heading: React.FC<{ text: string; size: number }> = ({ text, size }) => {
  const look = useLook();
  return (
    <div
      style={{
        ...fontStyle(look.display),
        fontSize: size * headline(look.display),
        lineHeight: 1.05,
        textWrap: "balance",
        color: look.ink,
        textShadow: look.glow?.(look.accent),
      }}
    >
      {text}
    </div>
  );
};

const Hook: React.FC<Props<HookScene>> = ({ scene, frames }) => {
  const { unit, vertical } = useLayout();
  // centred, unless a picture stands beside it in a wide frame
  const centred = vertical || !scene.art?.length;
  return (
    <Stage
      frames={frames}
      align={centred ? "center" : "flex-start"}
      art={{ names: scene.art, size: 340, gap: 44 }}
    >
      {scene.kicker ? (
        <Rise at={0} style={{ marginBottom: 30 * unit }}>
          <Tag text={scene.kicker} size={30 * unit} />
        </Rise>
      ) : null}
      <Words
        text={scene.headline}
        emphasis={scene.emphasis}
        perWord={3}
        start={5}
        size={sizeFor(scene.headline, 136, 112, 92) * unit}
        align={centred ? "center" : "left"}
        strip
      />
    </Stage>
  );
};

// One idea in a few words, as big as the frame allows: the quick beats between longer scenes.
const Punch: React.FC<Props<PunchScene>> = ({ scene, frames }) => {
  const { unit, split, vertical } = useLayout();
  // Beside the video in a wide frame the column is narrow: full size stacked one word a line up to the frame's edge.
  const narrow = split && !vertical;
  // A longer line under stickers runs three lines deep at full size and pushes its sub-line down into the captions.
  const crowded = scene.text.length > 16 && !!scene.art?.length && !split;
  return (
    <Stage
      frames={frames}
      align="center"
      art={{ names: scene.art, size: 420, gap: 46 }}
    >
      <Words
        text={scene.text}
        emphasis={scene.emphasis}
        perWord={5}
        start={3}
        size={(narrow ? 124 : 170) * (crowded ? 0.8 : 1) * unit}
        align="center"
        lineHeight={0.98}
        strip
      />
      {scene.sub ? (
        <SubLine text={scene.sub} size={58 * unit} at={12} gap={36 * unit} />
      ) : null}
    </Stage>
  );
};

const Quote: React.FC<Props<QuoteScene>> = ({ scene, frames }) => {
  const look = useLook();
  const { unit, split, vertical } = useLayout();
  // A quote is set in the middle, its mark too. Only a picture standing beside it, in a wide frame, sends it left.
  const centred = vertical || split || !scene.art?.length;
  // Beside the video in a wide frame the column is narrower than a Short's: smaller type, as punches and stories have.
  const narrow = split && !vertical ? 0.85 : 1;
  const words = scene.text.split(/\s+/).length;
  const perWord = Math.max(2, Math.min(5, (frames * 0.4) / words));
  const mark = usePop(0, 120);
  return (
    <Stage
      frames={frames}
      align={centred ? "center" : "flex-start"}
      art={{ names: scene.art, size: 380, gap: 30 }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 28 * unit,
          marginBottom: 26 * unit,
        }}
      >
        <div
          style={{
            fontFamily: "Georgia, serif",
            fontWeight: 700,
            fontSize: 220 * unit,
            lineHeight: 1,
            height: 110 * unit,
            color: look.accent,
            textShadow: look.glow?.(look.accent),
            scale: `${mark}`,
            transformOrigin: centred ? "center" : "left center",
          }}
        >
          “
        </div>
      </div>
      <Words
        text={scene.text}
        emphasis={scene.emphasis}
        perWord={perWord}
        start={4}
        // a very short line, such as a punchline question, is set bigger still
        size={
          (scene.text.length <= 16 ? 136 : sizeFor(scene.text, 112, 96, 80)) *
          unit *
          narrow
        }
        lineHeight={1.1}
        align={centred ? "center" : "left"}
      />
      {scene.sub ? (
        // who said it, when the quote is someone in the story
        <SubLine
          text={scene.sub}
          size={50 * unit}
          at={12}
          gap={22 * unit}
          align={centred ? "center" : "left"}
        />
      ) : null}
    </Stage>
  );
};

// An analogy as a clean table: what is on the left leads to what is on the right, row by row, and the last row — the
// point — is set in the accent colour.
// Words that may wrap only between words, never inside one (a browser breaks "Two-wheeler" after its hyphen).
const unbroken = (text: string) =>
  text.split(" ").map((word, index) => (
    <React.Fragment key={index}>
      {index ? " " : ""}
      <span style={{ whiteSpace: "nowrap" }}>{word}</span>
    </React.Fragment>
  ));

const Compare: React.FC<Props<CompareScene>> = ({ scene, frames }) => {
  const look = useLook();
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const { unit, split, full, pad, vertical } = useLayout();
  const pictures = React.useContext(PicturesContext);
  const motions = React.useContext(MotionsContext);
  const reveals = revealFrames(scene.rows, scene.from, frames, fps);
  const widest = Math.max(
    ...scene.rows.flatMap((row) => [row.left.length, row.right.length]),
  );
  // Fewer rows get bigger type; only long phrases make it smaller.
  const rows = scene.rows.length;
  // Generated and moving pictures need room to be recognised; plain icon badges can be smaller.
  const marks = scene.rows.flatMap((row) => [row.left_icon, row.icon]);
  const drawn = marks.some(
    (name) => name && (pictures.includes(name) || name in motions),
  );
  const iconShare = drawn ? 1.6 : 1.3;
  const iconColumns =
    (scene.rows.some((row) => row.left_icon) ? 1 : 0) +
    (scene.rows.some((row) => row.icon) ? 1 : 0);
  // The type also has to fit the width there is: both sides keep room for about nine characters a line beside their
  // icons and the arrow, so words don't stack one per line in a narrow split.
  // The two word columns share the width by how long their longest entries are (within 30-60% for the left), so
  // short words on one side give the other side room. Columns the table doesn't use are left out, so their gaps
  // don't squeeze the words.
  const longest = (side: "left" | "right") =>
    Math.max(...scene.rows.map((row) => row[side].length));
  // A single word never breaks across lines (a hyphenated "Two-wheeler" split at its hyphen reads as two words), so
  // each side's column also has to hold its longest word: about 0.62 of the type size a letter, with each word kept
  // whole by `unbroken` below.
  const longestWord = (side: "left" | "right") =>
    Math.max(
      ...scene.rows.flatMap((row) =>
        row[side].split(/\s+/).map((word) => word.length),
      ),
    );
  const needLeft = longestWord("left") * 0.62;
  const needRight = longestWord("right") * 0.62;
  // The words together need room for both longest words side by side. Sizing each side against a fixed share instead
  // shrank the type of a table with short phrases but one longish word on the narrow side ("Normally" beside
  // "A handkerchief") well below what the width allowed.
  const wordRoom = Math.max(9.5, needLeft + needRight);
  // The share by phrase length, widened where needed so each column still holds its longest word.
  const wrappedShare = Math.min(
    1 - needRight / wordRoom,
    Math.max(
      needLeft / wordRoom,
      Math.min(
        0.6,
        Math.max(0.3, longest("left") / (longest("left") + longest("right"))),
      ),
    ),
  );
  const room = full.w - pad.left - pad.right - 4 * 22 * unit;
  const fits = room / (iconColumns * iconShare + 1.1 + wordRoom);
  // A wide frame has the width to size the columns by whole phrases: each side on one line, or on two balanced lines
  // where it must, instead of "When / the shawl / is misused" stacked in a column a third of the space. Each side
  // takes the fewest lines that keep the type readable, the short side first, at a little over half the type size a
  // letter with room for balanced wrapping (each column still holds its longest word). A phrase layout a little smaller
  // still reads well beside the video, and beats the bigger fallback, which stacked "We'd / use" and "Akbar / got /
  // upset" a word a line in a narrow column of a long clip's split.
  const sideNeed = (side: "left" | "right", lines: number) =>
    Math.max(
      longest(side) * (lines === 1 ? 0.58 : (0.58 / lines) * 1.2),
      side === "left" ? needLeft : needRight,
    );
  const phraseFit = (leftLines: number, rightLines: number) => {
    const left = sideNeed("left", leftLines);
    const right = sideNeed("right", rightLines);
    return {
      font: room / (iconColumns * iconShare + 1.1 + left + right),
      share: left / (left + right),
      leftLines,
    };
  };
  const shortLeft = longest("left") <= longest("right");
  const phrased = vertical
    ? undefined
    : [
        phraseFit(1, 1),
        shortLeft ? phraseFit(1, 2) : phraseFit(2, 1),
        shortLeft ? phraseFit(2, 1) : phraseFit(1, 2),
        phraseFit(2, 2),
      ].find((fit) => fit.font >= 36 * unit);
  const font = Math.min(
    (rows <= 2 ? 66 : rows === 3 ? 58 : 50) * (widest > 22 ? 0.88 : 1) * unit,
    phrased ? phrased.font : fits,
  );
  const share = phrased ? phrased.share : wrappedShare;
  // A short side meant for one line takes its words' own width and never wraps: the estimate of a letter's width runs
  // a little short for some faces, and "Birbal used" still broke in two in a column sized by it.
  const oneLineLeft = phrased?.leftLines === 1;
  const icon = font * iconShare;
  const hot = look.accent;
  // One grid for the whole table (icon, words, arrow, icon, words), so every column lines up down the rows. A side
  // with an icon on any row keeps the icon column on every row.
  const leftIcons = scene.rows.some((row) => row.left_icon);
  const rightIcons = scene.rows.some((row) => row.icon);
  const columns = [
    leftIcons ? `${icon}px` : null,
    oneLineLeft ? "max-content" : `minmax(0, ${share.toFixed(3)}fr)`,
    `${font * 1.1}px`,
    rightIcons ? `${icon}px` : null,
    oneLineLeft ? "minmax(0, 1fr)" : `minmax(0, ${(1 - share).toFixed(3)}fr)`,
  ]
    .filter(Boolean)
    .join(" ");
  // The body face for both sides: even, narrow enough to wrap well, and the same on every row.
  const words: React.CSSProperties = {
    ...fontStyle(look.body),
    fontSize: font,
    lineHeight: 1.1,
    textWrap: "balance",
  };
  return (
    <Stage frames={frames}>
      <Rise at={0} style={{ marginBottom: (split ? 20 : 34) * unit }}>
        <Heading
          text={scene.title}
          size={sizeFor(scene.title, 84, 70, 58) * (split ? 0.86 : 1) * unit}
        />
      </Rise>
      <div
        style={{
          width: "100%",
          display: "grid",
          gridTemplateColumns: columns,
          columnGap: 22 * unit,
          alignItems: "center",
        }}
      >
        {scene.rows.map((row, index) => {
          const last = index === scene.rows.length - 1;
          const at = reveals[index];
          const arrow = interpolate(frame, [at + 4, at + 12], [0, 1], {
            ...clamp,
            easing: OUT,
          });
          const cell: React.CSSProperties = {
            paddingTop: (split ? 16 : 22) * unit,
            paddingBottom: (split ? 16 : 22) * unit,
          };
          return (
            <React.Fragment key={`${row.left}-${index}`}>
              <div style={{ gridColumn: "1 / -1" }}>
                <Hairline at={at} />
              </div>
              {leftIcons ? (
                <Rise
                  at={at}
                  distance={30}
                  style={{ ...cell, display: "flex" }}
                >
                  {row.left_icon ? (
                    <Badge name={row.left_icon} size={icon} />
                  ) : null}
                </Rise>
              ) : null}
              <Rise
                at={at}
                distance={30}
                style={{
                  ...cell,
                  ...words,
                  color: look.soft,
                  whiteSpace: oneLineLeft ? "nowrap" : undefined,
                }}
              >
                {unbroken(row.left)}
              </Rise>
              <svg
                width={font * 1.1}
                height={font * 0.6}
                viewBox="0 0 66 36"
                style={{ overflow: "visible" }}
              >
                <path
                  d="M 2 18 L 58 18 M 44 5 L 60 18 L 44 31"
                  fill="none"
                  stroke={last ? hot : look.soft}
                  strokeWidth={5}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  pathLength={1}
                  strokeDasharray={1}
                  strokeDashoffset={1 - arrow}
                />
              </svg>
              {rightIcons ? (
                <Pop
                  at={at + 8}
                  from={0.7}
                  style={{ ...cell, display: "flex" }}
                >
                  {row.icon ? (
                    <Badge name={row.icon} size={icon} hot={last} />
                  ) : null}
                </Pop>
              ) : null}
              <Pop
                at={at + 8}
                from={last ? 0.85 : 0.92}
                style={{
                  ...cell,
                  ...words,
                  transformOrigin: "left center",
                  color: last ? hot : look.ink,
                  textShadow: look.glow?.(last ? look.accent : look.accent2),
                }}
              >
                {unbroken(row.right)}
              </Pop>
            </React.Fragment>
          );
        })}
        <div style={{ gridColumn: "1 / -1" }}>
          <Hairline at={reveals[reveals.length - 1]} />
        </div>
      </div>
    </Stage>
  );
};

const List: React.FC<Props<ListScene>> = ({ scene, frames }) => {
  const look = useLook();
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const { unit } = useLayout();
  const reveals = revealFrames(scene.items, scene.from, frames, fps);
  const latest = reveals.filter((r) => r <= frame).length - 1;
  // One kind of marker for the whole list: icons only when every item has one, numbers otherwise.
  const icons = scene.items.every((item) => item.icon);
  // Fewer items get bigger type, so a short list fills its space instead of sitting small in it.
  const count = scene.items.length;
  const text = (count <= 2 ? 70 : count === 3 ? 62 : 54) * unit;
  const marker = text * 1.6;
  return (
    <Stage frames={frames}>
      <Rise at={0} style={{ marginBottom: 34 * unit }}>
        <Heading
          text={scene.title}
          size={sizeFor(scene.title, 84, 70, 58) * unit}
        />
      </Rise>
      <div style={{ width: "100%" }}>
        {scene.items.map((item, index) => (
          <div key={`${item.text}-${index}`}>
            <Hairline at={reveals[index]} />
            <Rise
              at={reveals[index]}
              distance={30}
              style={{
                display: "flex",
                alignItems: "center",
                gap: 30 * unit,
                padding: `${22 * unit}px 0`,
              }}
            >
              {icons && item.icon ? (
                <Badge name={item.icon} size={marker} hot={index === latest} />
              ) : (
                <div
                  style={{
                    ...fontStyle(look.display),
                    width: marker,
                    flexShrink: 0,
                    fontSize: text * 1.15 * headline(look.display),
                    color: index === latest ? look.accent : look.soft,
                    textShadow: look.glow?.(look.accent),
                  }}
                >
                  {String(index + 1).padStart(2, "0")}
                </div>
              )}
              <div
                style={{
                  ...fontStyle(look.body),
                  fontSize: text,
                  lineHeight: 1.12,
                  textWrap: "balance",
                  color: index === latest ? look.ink : look.soft,
                }}
              >
                {item.text}
              </div>
            </Rise>
          </div>
        ))}
        <Hairline at={reveals[reveals.length - 1]} />
      </div>
    </Stage>
  );
};

const Agna: React.FC<Props<AgnaScene>> = ({ scene, frames }) => {
  const look = useLook();
  const frame = useCurrentFrame();
  const { unit, split, vertical } = useLayout();
  const stamp = interpolate(frame, [0, 8], [1.6, 1], { ...clamp, easing: OUT });
  const colour = look.accent;
  // Centred, as a quote is: a lone left-aligned stamp and line sat off-centre with an empty band down the right.
  // Only a picture standing beside it, in a wide frame, sends it left.
  const centred = vertical || split || !scene.art?.length;
  return (
    <Stage
      frames={frames}
      align={centred ? "center" : "flex-start"}
      art={{ names: scene.art, size: 380, gap: 30 }}
    >
      <div
        style={{
          display: "flex",
          justifyContent: centred ? "center" : "flex-start",
          alignItems: "center",
          gap: 26 * unit,
          marginBottom: 40 * unit,
        }}
      >
        <div
          style={{
            ...fontStyle(look.label),
            fontSize: 34 * unit,
            color: colour,
            border: `${4 * unit}px solid ${colour}`,
            borderRadius: 8 * unit,
            padding: `${12 * unit}px ${24 * unit}px`,
            rotate: "-3deg",
            scale: `${stamp}`,
            opacity: interpolate(frame, [0, 4], [0, 1], clamp),
            textShadow: look.glow?.(colour),
          }}
        >
          {(scene.label ?? "Agna").toUpperCase()}
        </div>
      </div>
      <Words
        text={scene.text}
        emphasis={scene.emphasis}
        perWord={3}
        start={10}
        size={sizeFor(scene.text, 120, 100, 82) * unit}
        align={centred ? "center" : "left"}
      />
    </Stage>
  );
};

const Story: React.FC<Props<StoryScene>> = ({ scene, frames }) => {
  const look = useLook();
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const { unit, split, vertical } = useLayout();
  const reveals = revealFrames(scene.lines, scene.from, frames, fps);
  // Beside the video in a wide frame each line wraps in a narrow column; full-size type ran three lines a beat and
  // pushed the timeline up against the frame's edge.
  const narrow = split && !vertical ? 0.78 : 1;
  // A Short's column is tall and narrow: bigger type fills it, where the wide frame's size looked lost.
  const tall = vertical ? 1.2 : 1;
  const node = 92 * unit * narrow;
  const textSize =
    (scene.lines.length > 3 ? 58 : 70) *
    unit *
    narrow *
    tall *
    headline(look.display);
  // Each beat's lines are set by measure, all beats at one size (see setBlocks), so none leaves a word alone.
  const face = { ...look.display, upper: false, tracking: "-0.02em" };
  const set = setBlocks(
    scene.lines.map((line) => line.text),
    face,
    textSize,
    useStageRoom(scene.art) - node - 34 * unit,
  );
  const size = textSize * set.scale;
  // each marker sits level with the first line of its beat, and the rail runs from marker to marker
  const lineBox = size * 1.08;
  const shown = reveals.filter((r) => r <= frame).length;
  // One kind of marker down the timeline: icons only when every line has one, dots otherwise.
  const icons = scene.lines.every((line) => line.icon);
  return (
    // the timeline is one block, set in the middle unless a picture stands beside it in a wide frame
    <Stage
      frames={frames}
      align={vertical || split || !scene.art?.length ? "center" : "flex-start"}
      art={{ names: scene.art, size: 360, gap: 40 }}
    >
      {scene.place ? (
        <Rise at={0} style={{ marginBottom: 40 * unit }}>
          <Tag text={scene.place} size={30 * unit} />
        </Rise>
      ) : null}
      <div style={{ position: "relative", paddingLeft: node + 34 * unit }}>
        {scene.lines.map((line, index) => {
          const current = index === shown - 1;
          return (
            <Rise
              key={`${line.text}-${index}`}
              at={reveals[index]}
              style={{
                position: "relative",
                minHeight: lineBox,
                display: "flex",
                alignItems: "flex-start",
                marginBottom: 36 * unit,
              }}
            >
              {index < scene.lines.length - 1 ? (
                <div
                  style={{
                    position: "absolute",
                    left: -node - 34 * unit + node / 2 - 2 * unit,
                    top: lineBox / 2,
                    height: `calc(100% + ${36 * unit}px)`,
                    width: 4 * unit,
                    backgroundColor: look.soft,
                    opacity: 0.6,
                    transformOrigin: "top",
                    scale: `1 ${interpolate(frame, [reveals[index], reveals[index + 1]], [0, 1], clamp)}`,
                  }}
                />
              ) : null}
              <div
                style={{
                  position: "absolute",
                  left: -node - 34 * unit,
                  top: (lineBox - node) / 2,
                }}
              >
                {icons && line.icon ? (
                  <Badge name={line.icon} size={node} hot={current} />
                ) : (
                  <div
                    style={{
                      width: node,
                      height: node,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                    }}
                  >
                    <div
                      style={{
                        width: node * 0.32,
                        height: node * 0.32,
                        borderRadius: "50%",
                        backgroundColor: current ? look.accent : look.soft,
                      }}
                    />
                  </div>
                )}
              </div>
              <div
                style={{
                  ...fontStyle(look.display),
                  textTransform: "none",
                  letterSpacing: "-0.02em",
                  fontSize: size,
                  lineHeight: 1.08,
                  whiteSpace: "nowrap", // the lines are already broken
                  color: current ? look.ink : look.soft,
                  textShadow: current ? look.glow?.(look.accent) : undefined,
                }}
              >
                {set.lines[index].map((part, k) => (
                  <React.Fragment key={k}>
                    {k > 0 ? <br /> : null}
                    {part}
                  </React.Fragment>
                ))}
              </div>
            </Rise>
          );
        })}
      </div>
    </Stage>
  );
};

// The closing card: the line to remember, with rings rippling out behind it.
const End: React.FC<Props<EndScene>> = ({ scene, frames }) => {
  const look = useLook();
  const frame = useCurrentFrame();
  const { unit, full, pad, vertical } = useLayout();
  const ring = look.accent;
  // pictures stand beside the line in a wide frame, in the third the Stage keeps free for them
  const beside = !vertical && (scene.art?.length ?? 0) > 0;
  return (
    <>
      <AbsoluteFill
        style={{
          alignItems: "center",
          justifyContent: "center",
          // the rings centre on the line: they fill the same open area the Stage centres it in
          top: pad.top,
          bottom: pad.bottom,
          left: pad.left,
          right: pad.right + (beside ? full.w * 0.34 : 0),
          height: "auto",
          width: "auto",
        }}
      >
        {[0, 1, 2].map((i) => {
          const t = ((frame + i * 16) % 48) / 48;
          return (
            <div
              key={i}
              style={{
                position: "absolute",
                width: full.w * (0.3 + t * 0.9),
                height: full.w * (0.3 + t * 0.9),
                borderRadius: "50%",
                border: `${3 * unit}px solid ${ring}`,
                opacity: (1 - t) * 0.45,
                boxShadow: look.glow ? `0 0 24px ${ring}` : undefined,
              }}
            />
          );
        })}
      </AbsoluteFill>
      <Stage
        frames={frames + 6}
        align="center"
        art={{ names: scene.art, size: 400, gap: 40 }}
      >
        <Words
          text={scene.text}
          emphasis={scene.emphasis}
          perWord={3}
          start={4}
          // the line to remember is set as big as a punch's, not smaller than the beats before it
          size={sizeFor(scene.text, 140, 120, 100) * unit}
          align="center"
        />
        {scene.sub ? (
          <SubLine text={scene.sub} size={54 * unit} at={14} gap={26 * unit} />
        ) : null}
      </Stage>
    </>
  );
};

export const GraphicView: React.FC<{ scene: GraphicScene; frames: number }> = ({
  scene,
  frames,
}) => {
  switch (scene.type) {
    case "picture":
      return <PictureMoment scene={scene} frames={frames} />;
    case "hook":
      return <Hook scene={scene} frames={frames} />;
    case "punch":
      return <Punch scene={scene} frames={frames} />;
    case "quote":
      return <Quote scene={scene} frames={frames} />;
    case "compare":
      return <Compare scene={scene} frames={frames} />;
    case "list":
      return <List scene={scene} frames={frames} />;
    case "agna":
      return <Agna scene={scene} frames={frames} />;
    case "story":
      return <Story scene={scene} frames={frames} />;
    case "end":
      return <End scene={scene} frames={frames} />;
  }
};
