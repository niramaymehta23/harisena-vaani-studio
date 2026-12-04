import * as Phosphor from "@phosphor-icons/react";
import React from "react";
import {
  AbsoluteFill,
  Img,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { clamp, OUT } from "./drawing";
import { type Font, fontStyle, headline } from "./looks";
import { useManner } from "./manners";
import { Whole, type Mark } from "./manners/kit";
import { movingMark, MovingSticker, useMotion } from "./motion";
import { PicturesContext, useLayout, useLook } from "./theme";
import type { CaptionPage } from "./types";

// A springy 0 → 1 (with a little overshoot) starting at frame `at`.
export const usePop = (at: number, stiffness = 170) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return spring({
    frame: frame - at,
    fps,
    config: { damping: 13, stiffness, mass: 0.6 },
  });
};

// Draws a graphic smaller when it is too tall for its room, so a long line never reaches the captions or his video.
const Fit: React.FC<{
  room: number;
  align: "center" | "flex-start";
  children: React.ReactNode;
}> = ({ room, align, children }) => {
  const box = React.useRef<HTMLDivElement>(null);
  const [scale, setScale] = React.useState(1);
  React.useLayoutEffect(() => {
    // its own height, which words that are still landing don't change
    setScale(Math.min(1, room / (box.current?.offsetHeight ?? room)));
  }, [room, children]);
  return (
    <div
      ref={box}
      style={{
        width: "100%",
        flexShrink: 0,
        display: "flex",
        flexDirection: "column",
        alignItems: align,
        scale: scale < 1 ? `${scale}` : undefined,
        // Shrunk from its centre: from the left edge, a left-aligned block that had to shrink sat off-centre, with an
        // empty band down the right of its area.
        transformOrigin: "center",
      }}
    >
      {children}
    </div>
  );
};

// A graphic's frame: padded into its safe area and centred in it, sliding up into place and out again quickly. Its
// `art`, when it has any and fills the frame, is drawn as big stickers: above the words in a Short, beside them in a
// wide frame, in a third kept free for it. There is no small icon instead: a lone badge beside a headline read as a
// stray mark.
// How wide a graphic's text may run: the Stage's open area, less any pictures standing beside it.
const RoomContext = React.createContext<number | null>(null);

// The same width, for a scene that sets its text before its Stage is drawn: a Stage with these pictures.
export const useStageRoom = (art?: string[]) => {
  const { pad, vertical, split, full } = useLayout();
  const beside = !split && !vertical && (art?.length ?? 0) > 0;
  return full.w - pad.left - pad.right - (beside ? full.w * 0.34 : 0);
};

export const Stage: React.FC<{
  frames: number;
  align?: "center" | "flex-start";
  art?: { names?: string[]; size: number; gap: number };
  children: React.ReactNode;
}> = ({ frames, align = "flex-start", art, children }) => {
  const own = useManner();
  const frame = useCurrentFrame();
  const { pad, unit, vertical, split, full } = useLayout();
  const enter = interpolate(frame, [0, 10], [1, 0], { ...clamp, easing: OUT });
  const leave = interpolate(frame, [frames - 6, frames], [0, 1], clamp);
  const names = split ? [] : (art?.names ?? []);
  const beside = names.length > 0 && !vertical;
  // The cluster never grows past the room it has, so no sticker is cut off by the frame's edge.
  const [spanX, spanY] = artSpan(names.length, !vertical);
  const size = (art?.size ?? 0) * unit;
  const room = useStageRoom(art?.names);
  const body = (
    <RoomContext.Provider value={room}>
      {names.length && vertical ? (
        <div style={{ width: "100%", marginBottom: (art?.gap ?? 0) * unit }}>
          <Art
            names={names}
            size={Math.min(size, (full.w - pad.left - pad.right) / spanX)}
          />
        </div>
      ) : null}
      {children}
    </RoomContext.Provider>
  );
  return (
    <AbsoluteFill
      style={{
        paddingTop: pad.top,
        paddingBottom: pad.bottom,
        paddingLeft: pad.left,
        paddingRight: pad.right + (beside ? full.w * 0.34 : 0),
        justifyContent: "center",
        alignItems: align,
        opacity: 1 - Math.max(enter * 0.9, leave),
        translate: `0px ${(enter * 70 - leave * 40) * unit}px`,
      }}
    >
      {beside ? (
        <div
          style={{
            position: "absolute",
            top: 0,
            bottom: 0,
            right: pad.right * 0.6,
            width: full.w * 0.34,
            display: "flex",
            alignItems: "center",
          }}
        >
          <Art
            names={names}
            size={Math.min(
              size * 1.15,
              (full.w * 0.34) / spanX,
              (full.h * 0.7) / spanY,
            )}
          />
        </div>
      ) : null}
      {own ? (
        <Fit room={full.h - pad.top - pad.bottom} align={align}>
          {body}
        </Fit>
      ) : (
        body
      )}
    </AbsoluteFill>
  );
};

// Rises into place at frame `at` of the scene.
export const Rise: React.FC<{
  at: number;
  distance?: number;
  style?: React.CSSProperties;
  children: React.ReactNode;
}> = ({ at, distance = 50, style, children }) => {
  const frame = useCurrentFrame();
  const { unit } = useLayout();
  return (
    <div
      style={{
        ...style,
        opacity: interpolate(frame, [at, at + 7], [0, 1], clamp),
        translate: `0px ${interpolate(frame, [at, at + 14], [distance * unit, 0], { ...clamp, easing: OUT })}px`,
      }}
    >
      {children}
    </div>
  );
};

// Springs into place from small at frame `at`, for icons and badges.
export const Pop: React.FC<{
  at: number;
  from?: number;
  turn?: number;
  style?: React.CSSProperties;
  children: React.ReactNode;
}> = ({ at, from = 0.5, turn = 0, style, children }) => {
  const p = usePop(at);
  return (
    <div
      style={{
        ...style,
        opacity: Math.min(1, Math.max(0, p * 3)),
        scale: `${from + (1 - from) * p}`,
        rotate: `${turn * (1 - p)}deg`,
      }}
    >
      {children}
    </div>
  );
};

const clean = (word: string) =>
  word.replace(/[^\p{L}\p{N}'’-]/gu, "").toLowerCase();

// Which words of `text` belong to an emphasised phrase, matching whole phrases in order.
// Words of on-screen text. A non-breaking space keeps words together as one ("1\u00a0yojan\u00a0="), so a line never
// starts with a stray symbol.
const WORD_GAP = /[^\S\u00a0]+/;

export const emphasisMask = (text: string, emphasis: string[] = []) => {
  const words = text.split(WORD_GAP).map(clean);
  const mask = words.map(() => false);
  for (const phrase of emphasis) {
    const parts = phrase.split(/\s+/).map(clean).filter(Boolean);
    for (let i = 0; i + parts.length <= words.length; i++) {
      if (parts.every((part, j) => words[i + j] === part)) {
        parts.forEach((_, j) => (mask[i + j] = true));
      }
    }
  }
  return mask;
};

const SENTENCE_END = /[.?!][”"’')]*$/;
const MAX_LINES = 5; // big text is sized to wrap to at most this many lines
const LEANING = new Set(["a", "an", "the"]);
// small words that lead into what follows, weaker at a line's end than a noun ("She went to / thank him")
const LEADING = new Set(
  "to of for with in on at from by into and but or as his her their our your my its".split(
    " ",
  ),
);

let ruler: CanvasRenderingContext2D | null = null;
// How wide a word is drawn in a face at a size, measured in the browser with the look's own fonts (they are loaded
// before anything is drawn).
export const widthOf = (word: string, font: Font, px: number) => {
  ruler ??= document.createElement("canvas").getContext("2d");
  if (!ruler) return word.length * px * (font.wide ?? 0.6);
  const family = font.family.includes(",") ? font.family : `"${font.family}"`;
  ruler.font = `${font.style ?? "normal"} ${font.weight} ${px}px ${family}`;
  const tracking = font.tracking?.endsWith("em")
    ? parseFloat(font.tracking) * px
    : 0;
  ruler.letterSpacing = `${tracking}px`;
  return ruler.measureText(font.upper ? word.toUpperCase() : word).width;
};

// Where big text breaks into lines, as the index of each line's first word, and what that setting costs. As few lines
// as fit across `room`, then as even as they can be, and set the way an editor would: no word alone on a line, each
// sentence on a line of its own, an emphasised phrase kept whole and an article kept with its noun wherever the room
// allows. The browser's own balancing can't promise any of that: it leaves a sentence's last word alone when it is set
// big in the accent face.
const LINE_COST = 0.35; // each line past the first
const breakLines = (
  words: string[],
  widths: number[], // each word with the gap after it
  gaps: number[],
  hot: boolean[],
  room: number,
) => {
  const n = words.length;
  const span = (from: number, to: number) => {
    let w = 0;
    for (let k = from; k < to; k++) w += widths[k];
    return w - gaps[to - 1];
  };
  const fewest = (() => {
    let lines = 1;
    let w = 0;
    for (let k = 0; k < n; k++) {
      if (w > 0 && w + widths[k] - gaps[k] > room) {
        lines++;
        w = 0;
      }
      w += widths[k];
    }
    return lines;
  })();
  const sentences =
    words.filter((w, k) => k < n - 1 && SENTENCE_END.test(w)).length + 1;
  const penalty = (from: number, to: number) => {
    let p = 0;
    if (to - from === 1 && n > 1) p += 1; // a word alone
    if (to < n) {
      const last = words[to - 1];
      if (LEANING.has(clean(last))) p += 0.6;
      else if (LEADING.has(clean(last)) && to - from > 1) p += 0.3;
      if (hot[to - 1] && hot[to]) p += 1; // an emphasised phrase split: as bad as a word alone
      if (sentences > 1 && !SENTENCE_END.test(last)) p += 0.08;
      // a new sentence's or clause's first word left at the end of a line ("this week. Could", "the garden, we")
      if (to - from > 1 && SENTENCE_END.test(words[to - 2])) p += 0.6;
      else if (to - from > 1 && /,[”"’')]*$/.test(words[to - 2])) p += 0.6;
    }
    for (let k = from; k < to - 1; k++) {
      if (SENTENCE_END.test(words[k]))
        p += 0.6; // a sentence ending mid-line
      else if (/,[”"’')]*$/.test(words[k])) p += 0.15; // a clause ending mid-line
    }
    return p;
  };
  let best: { cost: number; starts: number[] } | null = null;
  for (let lines = fewest; lines <= Math.min(n, fewest + 1); lines++) {
    const target = span(0, n) / lines;
    // cost[i][l]: the best way to set words i.. on l lines
    const memo = new Map<string, { cost: number; starts: number[] }>();
    const solve = (
      from: number,
      left: number,
    ): { cost: number; starts: number[] } => {
      const key = `${from}-${left}`;
      const known = memo.get(key);
      if (known) return known;
      let result = { cost: Infinity, starts: [] as number[] };
      if (left === 1) {
        const w = span(from, n);
        if (w <= room || n - from === 1) {
          result = {
            cost: ((w - target) / room) ** 2 + penalty(from, n),
            starts: [from],
          };
        }
      } else {
        for (let to = from + 1; to <= n - left + 1; to++) {
          const w = span(from, to);
          if (w > room && to - from > 1) break;
          const rest = solve(to, left - 1);
          const cost =
            ((w - target) / room) ** 2 + penalty(from, to) + rest.cost;
          if (cost < result.cost)
            result = { cost, starts: [from, ...rest.starts] };
        }
      }
      memo.set(key, result);
      return result;
    };
    const found = solve(0, lines);
    const cost = found.cost + (lines - 1) * LINE_COST;
    if (!best || cost < best.cost) best = { cost, starts: found.starts };
  }
  return best && Number.isFinite(best.cost)
    ? best
    : { cost: Infinity, starts: [0] };
};

// A little smaller type, when that sets the text better: two even lines rather than four narrow ones, a sentence to a
// line, no word alone. Each step down costs something, so the type only shrinks when the setting gains more: a quarter
// smaller only to save a word from standing alone.
const SHRINK = [1, 0.95, 0.9, 0.85, 0.8, 0.75];
const SHRINK_COST = 2.5; // per unit of scale given up: 15% smaller costs about one extra line

// How wide the text of a graphic may run: its Stage's open area, less any pictures beside it.
const useRoom = () => {
  const { full, pad } = useLayout();
  return React.useContext(RoomContext) ?? full.w - pad.left - pad.right;
};

// Several blocks of plain text in one face, such as a timeline's beats, set the way Words sets one: each block's
// lines, and the one scale they all share, so items of a kind stay the same size.
export const setBlocks = (
  texts: string[],
  font: Font,
  px: number,
  room: number,
  scales = SHRINK, // [1] keeps the size, as captions must
) => {
  const space = widthOf(" ", font, px);
  const blocks = texts.map((text) => {
    const words = text.split(WORD_GAP);
    return {
      words,
      widths: words.map((word) => widthOf(word, font, px) + space),
    };
  });
  return scales
    .map((scale) => {
      const found = blocks.map(({ words, widths }) =>
        breakLines(
          words,
          widths.map((w) => w * scale),
          words.map(() => space * scale),
          words.map(() => false),
          room * 0.97,
        ),
      );
      return {
        scale,
        lines: found.map(({ starts }, b) =>
          starts.map((from, line) =>
            blocks[b].words.slice(from, starts[line + 1]).join(" "),
          ),
        ),
        cost:
          found.reduce((sum, { cost }) => sum + cost, 0) +
          (1 - scale) * SHRINK_COST,
      };
    })
    .reduce((best, next) => (next.cost < best.cost ? next : best));
};

// A short line under big text in the accent face, such as who said it. Set by measure, as Words sets its lines.
export const SubLine: React.FC<{
  text: string;
  size: number;
  at: number;
  gap: number;
  align?: "left" | "center";
}> = ({ text, size, at, gap, align = "center" }) => {
  const look = useLook();
  const room = useRoom();
  const px = size * (look.flair.scale ?? 1);
  const lines = setBlocks([text], look.flair, px, room, [1]).lines[0];
  return (
    <Rise at={at} style={{ marginTop: gap }}>
      <div
        style={{
          ...fontStyle(look.flair),
          fontSize: px,
          lineHeight: 1.1,
          color: look.accent,
          textAlign: align,
          whiteSpace: "nowrap",
          textShadow: look.glow?.(look.accent),
        }}
      >
        {lines.map((line, k) => (
          <React.Fragment key={k}>
            {k > 0 ? <br /> : null}
            {line}
          </React.Fragment>
        ))}
      </div>
    </Rise>
  );
};

// Kinetic type: words land one at a time with a little scale and lift; emphasised words switch to the look's accent
// face and colour.
export const Words: React.FC<{
  text: string;
  emphasis?: string[];
  perWord: number;
  start?: number;
  size: number;
  colour?: string;
  align?: "left" | "center";
  lineHeight?: number;
  strip?: boolean; // set each line on the look's highlight strip
}> = ({
  text,
  emphasis,
  perWord,
  start = 0,
  size,
  colour,
  align = "left",
  lineHeight = 1.04,
  strip = false,
}) => {
  const frame = useCurrentFrame();
  const look = useLook();
  const own = useManner()?.strip;
  const room = useRoom();
  const mask = emphasisMask(text, emphasis);
  const parts = text.split(WORD_GAP);
  const wide = look.display.wide ?? 0.7;
  // Shrink if the longest word wouldn't fit across the room the graphic has, or if the text would run past five
  // lines: past six the browser stops balancing them, and a narrow column then strands single words.
  const longest = Math.max(...parts.map((word) => word.length));
  const across = parts.reduce((sum, word) => sum + word.length + 0.4, 0) * wide;
  const fitted = Math.min(
    size * headline(look.display),
    (room * 0.95) / (longest * wide),
    (room * MAX_LINES) / across,
  );
  const hotScale = (look.flair.scale ?? 1) * (look.flair.hot ?? 1);
  const strips =
    strip &&
    (own !== undefined ||
      look.name === "paper" ||
      look.name === "editorial" ||
      look.name === "pixel");
  // pixel sets its lines on sunny yellow blocks, like the text boxes of an old game
  const stripFill =
    look.name === "paper" || look.name === "pixel" ? look.accent3 : look.ink;
  const stripInk =
    own?.ink ??
    (look.name === "paper" || look.name === "pixel" ? look.ink : look.ground);
  const hotColour = strips && own ? own.hot : look.accent;
  const wipe = interpolate(frame, [start, start + 10], [0, 100], {
    ...clamp,
    easing: OUT,
  });
  // the gap after a word sits between words only, so a line's box ends with its last letter and centres true
  const wordAt = (word: string, index: number, last: boolean) => {
    const at = start + index * perWord;
    const hot = mask[index];
    const land = interpolate(frame, [at, at + 8], [0, 1], {
      ...clamp,
      easing: OUT,
    });
    return (
      <span
        key={`${word}-${index}`}
        style={{
          display: "inline-block",
          marginRight: last ? 0 : "0.22em",
          opacity: interpolate(frame, [at, at + 4], [0, 1], clamp),
          scale: `${1.3 - 0.3 * land}`,
          translate: `0px ${(1 - land) * 0.3 * fitted}px`,
          ...(hot
            ? {
                ...fontStyle(look.flair),
                color: hotColour,
                fontSize: `${hotScale}em`,
                lineHeight: 0.9,
                // a face with a single weight is made heavier with a stroke of its own colour round each letter
                ...(look.flair.heavy
                  ? {
                      WebkitTextStroke: `${look.flair.heavy} ${hotColour}`,
                      paintOrder: "stroke fill",
                    }
                  : {}),
                textShadow: look.glow?.(look.accent2),
              }
            : {}),
        }}
      >
        {word}
      </span>
    );
  };
  // Lines are chosen here, from each word's measured width, and set with explicit breaks (see breakLines).
  const px = strips ? fitted * (own?.size ?? 0.86) : fitted;
  const inset = strips ? 0.32 * px : 0; // a strip's own padding at each end of every line
  const sizes = parts.map((_, k) => (mask[k] ? px * hotScale : px));
  const gaps = sizes.map((s) => 0.22 * s);
  const widths = parts.map(
    (word, k) =>
      widthOf(word, mask[k] ? look.flair : look.display, sizes[k]) + gaps[k],
  );
  const { scale, starts } = SHRINK.map((scale) => {
    const found = breakLines(
      parts,
      widths.map((w) => w * scale),
      gaps.map((g) => g * scale),
      mask,
      (room - inset * scale) * 0.97,
    );
    return { scale, ...found, cost: found.cost + (1 - scale) * SHRINK_COST };
  }).reduce((best, next) => (next.cost < best.cost ? next : best));
  const placed = starts.map((from, line) => {
    const end = starts[line + 1] ?? parts.length;
    return (
      <React.Fragment key={`line-${from}`}>
        {line > 0 ? <br /> : null}
        {parts
          .slice(from, end)
          .map((word, k) => wordAt(word, from + k, from + k === end - 1))}
      </React.Fragment>
    );
  });
  return (
    <div
      style={{
        ...fontStyle(look.display),
        fontSize: px * scale,
        lineHeight: strips ? (own?.lineHeight ?? 1.32) : lineHeight,
        color: strips ? stripInk : (colour ?? look.ink),
        textAlign: align,
        whiteSpace: "nowrap", // the lines are already broken
        textShadow: strips ? undefined : look.glow?.(look.accent),
        // pixel art stays square to the grid
        rotate:
          strips && look.name !== "pixel"
            ? (own?.tilt ?? "-1.5deg")
            : undefined,
      }}
    >
      {strips ? (
        // One strip per line: the background is cloned onto every line the words wrap to, and wipes in.
        <span
          style={
            own?.box(wipe) ?? {
              backgroundImage: `linear-gradient(${stripFill}, ${stripFill})`,
              backgroundRepeat: "no-repeat",
              backgroundSize: `${wipe}% 100%`,
              boxDecorationBreak: "clone",
              WebkitBoxDecorationBreak: "clone",
              padding: "0.02em 0.27em 0.06em", // even at both ends, so the line centres
              filter:
                look.name === "paper"
                  ? "drop-shadow(0 6px 6px rgba(42,34,24,0.25))"
                  : look.name === "pixel"
                    ? `drop-shadow(8px 8px 0 ${look.accent2})`
                    : "drop-shadow(6px 6px 0 rgba(0,0,0,0.25))",
            }
          }
        >
          {placed}
        </span>
      ) : (
        placed
      )}
    </div>
  );
};

const pascal = (name: string) =>
  name
    .split("-")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join("");

// A Phosphor icon by its kebab-case name, such as "hands-praying". tools/studio.py checks the names.
export const Icon: React.FC<{
  name: string;
  size: number;
  colour: string;
  weight?: Phosphor.IconWeight;
}> = ({ name, size, colour, weight }) => {
  const look = useLook();
  const Component = (Phosphor as unknown as Record<string, Phosphor.Icon>)[
    pascal(name)
  ];
  if (!Component) {
    throw new Error(`There is no icon called "${name}".`);
  }
  return <Component size={size} color={colour} weight={weight ?? look.icon} />;
};

// Draws an icon for a look that prints its stickers and badges in its own way (see manners/kit.tsx).
const mark = (name: string, full: number): Mark =>
  function draw(colour, weight, size = full) {
    if (weight === "whole" || weight === "flat") {
      return (
        <Whole size={size}>
          <Icon name={name} size={size} colour={colour} weight="duotone" />
        </Whole>
      );
    }
    return <Icon name={name} size={size} colour={colour} weight={weight} />;
  };

// A generated illustration (already a die-cut sticker with its own white edge), with a soft shadow in the look's manner.
const Illustration: React.FC<{ name: string; size: number }> = ({
  name,
  size,
}) => {
  const look = useLook();
  const own = useManner();
  const shadow = own
    ? own.picture(size)
    : look.name === "editorial"
      ? `drop-shadow(${size * 0.03}px ${size * 0.04}px 0 rgba(0,0,0,0.2))`
      : look.name === "pixel"
        ? `drop-shadow(${size * 0.035}px ${size * 0.035}px 0 rgba(44,58,85,0.22))`
        : `drop-shadow(0 ${size * 0.03}px ${size * 0.05}px rgba(0,0,0,0.3))`;
  return (
    <Img
      src={staticFile(`pictures/${name}.png`)}
      style={{
        width: size * 1.15,
        height: size * 1.15,
        margin: -size * 0.075,
        objectFit: "contain",
        filter: shadow,
        display: "block",
      }}
    />
  );
};

// One icon drawn as an illustration in the look's manner: a die-cut sticker with a thick edge and a shadow on paper and
// editorial, and an inked print with a hard shadow on engraving.
export const Sticker: React.FC<{
  name: string;
  size: number;
  colour: string;
}> = ({ name, size, colour }) => {
  const look = useLook();
  const own = useManner();
  const pictures = React.useContext(PicturesContext);
  const moving = useMotion(name);
  if (pictures.includes(name)) {
    return <Illustration name={name} size={size} />;
  }
  if (own) {
    return (
      <own.Sticker
        size={size}
        colour={colour}
        mark={moving ? movingMark(moving, look.motion, size) : mark(name, size)}
      />
    );
  }
  if (moving) {
    return <MovingSticker data={moving} size={size} colour={colour} />;
  }
  const edge = Math.max(3, size * 0.035);
  const outline = (c: string) =>
    [
      [edge, 0],
      [-edge, 0],
      [0, edge],
      [0, -edge],
      [edge * 0.7, edge * 0.7],
      [-edge * 0.7, edge * 0.7],
      [edge * 0.7, -edge * 0.7],
      [-edge * 0.7, -edge * 0.7],
    ]
      .map(([x, y]) => `drop-shadow(${x}px ${y}px 0 ${c})`)
      .join(" ");
  const styles: Record<string, [Phosphor.IconWeight, string, string]> = {
    paper: [
      "fill",
      colour,
      `${outline("#fffaf1")} drop-shadow(0 ${size * 0.04}px ${size * 0.05}px rgba(42,34,24,0.35))`,
    ],
    editorial: [
      "fill",
      colour,
      `${outline(look.ink)} drop-shadow(${size * 0.04}px ${size * 0.05}px 0 rgba(0,0,0,0.3))`,
    ],
    engraving: [
      "duotone",
      look.ink,
      `${outline(look.ground)} drop-shadow(${size * 0.035}px ${size * 0.035}px 0 ${colour})`,
    ],
    pixel: [
      "fill",
      colour,
      `${outline("#fffaf0")} drop-shadow(${size * 0.05}px ${size * 0.05}px 0 rgba(44,58,85,0.25))`,
    ],
  };
  const [weight, ink, filter] = styles[look.name];
  return (
    <div style={{ filter, lineHeight: 0 }}>
      <Icon name={name} size={size} colour={ink} weight={weight} />
    </div>
  );
};

type Spot = { x: number; y: number; scale: number; turn: number };

// A Short's cluster spreads sideways across the frame; a wide frame's stands taller, to fill the narrow, tall third
// it has beside the text.
const artSpots = (count: number, wide = false): Spot[] =>
  (wide
    ? [
        {
          x: count > 1 ? -0.12 : 0,
          y: count > 1 ? 0.2 : 0,
          scale: 1,
          turn: -7,
        },
        { x: 0.42, y: -0.55, scale: 0.6, turn: 11 },
        { x: -0.52, y: -0.5, scale: 0.5, turn: -13 },
      ]
    : [
        { x: count > 1 ? -0.36 : 0, y: 0.04, scale: 1, turn: -7 },
        { x: 0.74, y: -0.36, scale: 0.6, turn: 11 },
        { x: 0.7, y: 0.5, scale: 0.5, turn: -13 },
      ]
  ).slice(0, Math.max(1, Math.min(3, count)));

const artBounds = (spots: Spot[]) => ({
  left: Math.min(...spots.map((s) => s.x - s.scale / 2)),
  right: Math.max(...spots.map((s) => s.x + s.scale / 2)),
  top: Math.min(...spots.map((s) => s.y - s.scale / 2)),
  bottom: Math.max(...spots.map((s) => s.y + s.scale / 2)),
});

const artCentre = (spots: Spot[]) => {
  const b = artBounds(spots);
  return [-(b.left + b.right) / 2, -(b.top + b.bottom) / 2];
};

// How wide and tall a cluster of `count` stickers is, in sticker sizes, with a margin for floating and tilting.
export const artSpan = (count: number, wide = false) => {
  const b = artBounds(artSpots(count, wide));
  return [(b.right - b.left) * 1.15, (b.bottom - b.top) * 1.2];
};

// One to three stickers in a loose, tilted cluster that pops in and then floats, filling the space a scene leaves.
export const Art: React.FC<{
  names: string[];
  start?: number;
  size: number;
}> = ({ names, start = 4, size }) => {
  const look = useLook();
  const frame = useCurrentFrame();
  const colours = [look.accent, look.accent3, look.accent2];
  // Spaced so that floating and tilting, the stickers never touch each other, and shifted so the cluster as a whole
  // is centred in its place (see artSpan for how much room it needs).
  const { vertical } = useLayout();
  const spots = artSpots(names.length, !vertical);
  const [shiftX, shiftY] = artCentre(spots);
  return (
    <div
      style={{
        position: "relative",
        width: "100%",
        height: size * artSpan(names.length, !vertical)[1],
        display: "flex",
        justifyContent: "center",
        alignItems: "center",
      }}
    >
      {names.slice(0, 3).map((name, i) => {
        const spot = spots[i];
        const float = Math.sin(frame / 22 + i * 1.7) * size * 0.025;
        const sway = Math.sin(frame / 30 + i) * 2.5;
        return (
          <div
            key={`${name}-${i}`}
            style={{
              position: "absolute",
              left: `calc(50% + ${(spot.x + shiftX) * size}px - ${(size * spot.scale) / 2}px)`,
              top: `calc(50% + ${(spot.y + shiftY) * size + float}px - ${(size * spot.scale) / 2}px)`,
              rotate: `${sway}deg`,
              zIndex: 3 - i,
            }}
          >
            <Pop at={start + i * 5} from={0.2} turn={spot.turn * 3}>
              <div style={{ rotate: `${spot.turn}deg` }}>
                <Sticker
                  name={name}
                  size={size * spot.scale}
                  colour={colours[i % 3]}
                />
              </div>
            </Pop>
          </div>
        );
      })}
    </div>
  );
};

// An icon on a round badge, drawn in the look's manner. `hot` marks the one that matters most.
export const Badge: React.FC<{
  name: string;
  size: number;
  hot?: boolean;
}> = ({ name, size, hot }) => {
  const look = useLook();
  const own = useManner();
  const pictures = React.useContext(PicturesContext);
  const moving = useMotion(name);
  if (moving || pictures.includes(name)) {
    return (
      <div style={{ width: size, height: size, flexShrink: 0 }}>
        <Sticker name={name} size={size} colour={look.accent} />
      </div>
    );
  }
  if (own) {
    return <own.Badge size={size} hot={!!hot} mark={mark(name, size)} />;
  }
  const styles: Record<string, [React.CSSProperties, string]> = {
    paper: [
      {
        backgroundColor: hot ? look.accent : "#fffaf1",
        boxShadow: `0 ${size * 0.06}px ${size * 0.16}px rgba(42,34,24,0.22)`,
      },
      hot ? look.onAccent : look.accent,
    ],
    engraving: [
      {
        backgroundColor: hot ? look.accent : "transparent",
        border: `${Math.max(2, size * 0.025)}px solid ${hot ? look.accent : look.ink}`,
        outline: `${Math.max(1, size * 0.012)}px solid ${hot ? look.accent : look.ink}`,
        outlineOffset: size * 0.05,
      },
      hot ? look.onAccent : look.ink,
    ],
    editorial: [
      { backgroundColor: hot ? look.accent : look.accent3 },
      look.onAccent,
    ],
    // a square pixel tile with a hard shadow
    pixel: [
      {
        backgroundColor: hot ? look.accent : "#fffaf0",
        border: `${Math.max(2, size * 0.05)}px solid ${look.ink}`,
        boxShadow: `${size * 0.07}px ${size * 0.07}px 0 ${look.accent2}`,
      },
      hot ? look.onAccent : look.ink,
    ],
  };
  const [style, ink] = styles[look.name];
  return (
    <div
      style={{
        width: size,
        height: size,
        flexShrink: 0,
        borderRadius: look.name === "pixel" ? 0 : "50%",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        ...style,
      }}
    >
      <Icon name={name} size={size * 0.54} colour={ink} />
    </div>
  );
};

// A small label: a kicker over a headline, a place over a story.
export const Tag: React.FC<{ text: string; size: number }> = ({
  text,
  size,
}) => {
  const look = useLook();
  const rule = (
    <span
      style={{
        display: "inline-block",
        width: size * 1.6,
        height: Math.max(2, size * 0.08),
        backgroundColor: look.accent,
        boxShadow: look.glow?.(look.accent2),
      }}
    />
  );
  return (
    <span
      style={{
        ...fontStyle(look.label),
        display: "inline-flex",
        alignItems: "center",
        gap: size * 0.5,
        fontSize: size,
        lineHeight: 1,
        color: look.accent,
        textShadow: look.glow?.(look.accent2),
      }}
    >
      {rule}
      {text}
    </span>
  );
};

// When each item of a list appears: at the time given in the storyboard, or spread evenly over the first 60%.
export const revealFrames = (
  items: { at?: number }[],
  sceneFrom: number,
  frames: number,
  fps: number,
) =>
  items.map((item, index) =>
    item.at !== undefined
      ? Math.max(4, Math.round((item.at - sceneFrom) * fps))
      : Math.round(8 + (index / Math.max(1, items.length)) * frames * 0.6),
  );

// A caption line's height, in its font size.
export const CAPTION_LEADING = 1.22;

// The English captions: always in the same place low in the frame, centred, with no box. Clean bold type with a soft
// shadow. No word-by-word highlight: the timing inside a subtitle chunk is only estimated, so a lit word drifts off the
// speech. In a Short, while he is on screen alone, a page sits centred in the open space under his video instead, and
// glides between the two places as his video does.
export const Captions: React.FC<{
  pages: CaptionPage[];
  onVideo: boolean;
  underVideo?: boolean; // a wide split scene: keep the captions under the video half, clear of the graphic
  underCard?: number; // how far his video is on screen alone, 0 to 1 as it glides (`fullness`)
}> = ({ pages, onVideo, underVideo = false, underCard = 0 }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const look = useLook();
  const own = useManner();
  const layout = useLayout();
  const now = frame / fps;
  const page = pages.find((p) => now >= p.from && now < p.to);
  if (!page) return null;
  const pageFrame = Math.round((now - page.from) * fps);
  // a Short's two-line page fits inside the narrower width that keeps clear of the platform's buttons
  const size = (layout.vertical ? 52 : 46) * layout.unit;
  // In a wide split they keep inside the look's own frame around the video, clear of its edges.
  const edges = underVideo ? own?.video.wide : undefined;
  const width = underVideo
    ? layout.half.w - (edges ? (edges.side + 56) * 2 : 120) * layout.unit
    : layout.captionWidth;
  // broken by measure, as big text is: no word alone, no line ending on "the" or "to"
  const lines = setBlocks([page.text], look.caption, size, width, [1]).lines[0];
  const light = onVideo || look.dark;
  const ink = onVideo ? "#ffffff" : look.ink;
  const shadow = light
    ? `0 ${size * 0.05}px ${size * 0.28}px rgba(0,0,0,0.55), 0 0 ${size * 0.06}px rgba(0,0,0,0.5)`
    : "none";
  const paddingBottom = Math.max(
    layout.captionBottom,
    edges ? (edges.bottom + 46) * layout.unit : 0,
  );
  // how far up from its usual place the page moves to sit centred in the space under his video
  const space = layout.captionSpace;
  const height = lines.length * size * CAPTION_LEADING;
  const bottom = layout.full.h - paddingBottom;
  const centredBottom = space
    ? (space.top + space.bottom + height) / 2
    : bottom;
  const lift = (bottom - centredBottom) * underCard;
  return (
    <AbsoluteFill
      style={{
        justifyContent: "flex-end",
        alignItems: "center",
        paddingBottom,
        paddingRight: underVideo ? layout.full.w / 2 : 0,
      }}
    >
      <div
        style={{
          ...fontStyle(look.caption),
          maxWidth: width,
          fontSize: size,
          lineHeight: CAPTION_LEADING,
          textAlign: "center",
          whiteSpace: "nowrap",
          color: ink,
          textShadow: shadow,
          opacity: interpolate(pageFrame, [0, 4], [0, 1], clamp),
          translate: `0px ${interpolate(pageFrame, [0, 6], [14, 0], { ...clamp, easing: OUT }) * layout.unit - lift}px`,
        }}
      >
        {lines.map((line, k) => (
          <React.Fragment key={k}>
            {k > 0 ? <br /> : null}
            {line}
          </React.Fragment>
        ))}
      </div>
    </AbsoluteFill>
  );
};
