import React from "react";
import {
  AbsoluteFill,
  interpolate,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { type BeatProps, clamp, type Moment, OUT, rand } from "../drawing";
import { LOOKS } from "../looks";
import { type Manner, type Mark, Silhouette, svgUrl, useFilterId } from "./kit";

// A page of a spiral sketchbook: ruled paper, a red margin, and pencil doodles that draw themselves on each idea. Lines
// shiver a little, as in animation drawn by hand, and colour is laid in with strokes of coloured pencil.

const look = LOOKS.sketchbook;
const RED = look.accent;
const BLUE = look.accent2;
const YELLOW = look.accent3;
const GREEN = "#8fc27f";
const CORAL = "#f3917d";
const SKY = "#a9d0f2";
const PAPER = "#fffdf6";

// Drawn lines are redrawn in one of three ways, a few frames each.
const STEPS = 3;
const rough = (frame: number, soft = false) =>
  `url(#sb-${soft ? "soft" : "rough"}-${Math.floor(frame / 5) % STEPS})`;

// Strokes back and forth filling an ellipse, as one zigzag.
const hatch = (
  cx: number,
  cy: number,
  rx: number,
  ry: number,
  n: number,
  angle = -0.85,
) => {
  const cos = Math.cos(angle);
  const sin = Math.sin(angle);
  return Array.from({ length: n }, (_, i) => {
    const v = -0.9 + (1.8 * i) / (n - 1);
    const u = Math.sqrt(1 - v * v) * (i % 2 ? 1 : -1);
    const x = cx + rx * (u * cos - v * sin);
    const y = cy + ry * (u * sin + v * cos);
    return `${i ? "L" : "M"} ${x.toFixed(1)} ${y.toFixed(1)}`;
  }).join(" ");
};

type Stroke = { d: string; colour?: string; width?: number };

const petals = (cx: number, cy: number, n: number, reach: number) =>
  Array.from({ length: n }, (_, k) => {
    const a = (k / n) * Math.PI * 2 - Math.PI / 2;
    const p = (turn: number) =>
      `${(cx + Math.cos(a + turn) * reach).toFixed(1)} ${(cy + Math.sin(a + turn) * reach).toFixed(1)}`;
    return `M ${cx} ${cy} C ${p(-0.62)} ${p(0.62)} ${cx} ${cy}`;
  }).join(" ");

const curl = (cx: number, cy: number, turns: number, reach: number) =>
  Array.from({ length: turns * 12 + 1 }, (_, i) => {
    const a = (i / 12) * Math.PI * 2;
    const r = (i / (turns * 12)) * reach;
    return `${i ? "L" : "M"} ${(cx + Math.cos(a) * r).toFixed(1)} ${(cy + Math.sin(a) * r).toFixed(1)}`;
  }).join(" ");

const rays = (cx: number, cy: number, from: number, to: number, n: number) =>
  Array.from({ length: n }, (_, k) => {
    const a = (k / n) * Math.PI * 2;
    const long = k % 2 ? to : to * 0.9;
    return `M ${(cx + Math.cos(a) * from).toFixed(1)} ${(cy + Math.sin(a) * from).toFixed(1)} L ${(cx + Math.cos(a) * long).toFixed(1)} ${(cy + Math.sin(a) * long).toFixed(1)}`;
  }).join(" ");

// Doodles in a 100 by 100 square: coloured strokes first, then the pencil over them. Those in SKIES hang at the top of
// the page, and those in GROUND stand along the bottom.
const SKIES: Record<string, Stroke[]> = {
  sun: [
    { d: hatch(50, 50, 21, 21, 11), colour: YELLOW, width: 5 },
    {
      d: "M 52 28 C 66 28 74 39 72 52 C 71 66 60 73 48 72 C 35 71 27 61 29 48 C 30 36 39 27 54 29",
    },
    { d: rays(50, 50, 30, 43, 10) },
  ],
  cloud: [
    { d: hatch(50, 54, 36, 15, 15), colour: SKY, width: 5 },
    {
      d: "M 22 69 C 6 69 7 47 24 47 C 22 28 46 23 53 37 C 63 25 83 33 79 48 C 95 48 95 70 78 70 C 60 71 40 70 20 69",
    },
  ],
  plane: [
    {
      d: "M 2 94 C 12 76 30 96 36 82 C 40 72 27 68 27 78 C 28 88 42 80 48 68",
      colour: BLUE,
      width: 2.6,
    },
    { d: "M 10 48 L 94 12 L 66 84 L 48 58 Z" },
    { d: "M 94 12 L 48 58 L 46 80 L 57 70" },
  ],
  star: [
    { d: hatch(50, 52, 22, 20, 9), colour: YELLOW, width: 5 },
    { d: "M 27 88 L 50 12 L 74 87 L 12 40 L 89 39 L 25 90" },
  ],
  heart: [
    { d: hatch(50, 47, 30, 26, 13), colour: CORAL, width: 5 },
    {
      d: "M 50 84 C 20 62 8 44 17 29 C 27 13 46 21 50 37 C 54 21 75 12 83 29 C 91 45 78 62 49 85",
    },
  ],
  kite: [
    { d: hatch(50, 36, 22, 24, 10), colour: CORAL, width: 5 },
    { d: "M 50 6 L 76 36 L 50 70 L 24 36 Z M 50 6 L 50 70 M 24 36 L 76 36" },
    {
      d: "M 50 70 C 44 78 58 82 50 90 C 46 94 52 97 49 99 M 46 78 L 56 76 M 46 90 L 55 88",
      colour: BLUE,
      width: 2.6,
    },
  ],
};

const GROUND: Record<string, Stroke[]> = {
  house: [
    { d: hatch(50, 37, 30, 14, 11), colour: CORAL, width: 5 },
    { d: hatch(52, 78, 8, 14, 7), colour: BLUE, width: 4 },
    { d: "M 10 52 L 50 16 L 90 52 M 22 44 L 22 94 L 78 94 L 78 44" },
    { d: "M 44 94 L 44 64 L 60 64 L 60 94 M 28 58 L 38 58 L 38 70 L 28 70 Z" },
    { d: "M 66 30 L 66 16 L 75 16 L 75 38" },
  ],
  tree: [
    { d: hatch(52, 40, 34, 28, 15), colour: GREEN, width: 5 },
    {
      d: "M 30 62 C 12 56 16 34 32 34 C 30 14 54 8 60 22 C 76 14 90 30 80 42 C 94 50 84 70 68 64 C 60 74 40 74 29 61",
    },
    {
      d: "M 46 96 C 48 84 46 76 47 68 M 58 96 C 56 84 58 78 56 68 M 52 74 L 62 62",
    },
  ],
  flower: [
    { d: hatch(50, 32, 24, 24, 11), colour: CORAL, width: 5 },
    { d: petals(50, 32, 5, 36) },
    { d: hatch(50, 32, 6, 6, 5), colour: YELLOW, width: 4 },
    {
      d: "M 50 46 C 53 64 48 80 51 97 M 50 82 C 60 68 72 72 76 66 C 72 82 62 88 51 86 M 50 90 C 40 76 30 80 26 74 C 30 90 40 94 50 93",
    },
  ],
  diya: [
    { d: hatch(50, 76, 32, 12, 13), colour: CORAL, width: 5 },
    { d: hatch(53, 38, 9, 18, 8), colour: YELLOW, width: 5 },
    {
      d: "M 10 62 C 18 96 82 96 90 62 C 66 70 34 70 10 62 C 32 54 68 54 90 62",
    },
    { d: "M 52 58 C 36 44 49 34 55 14 C 63 32 70 46 51 59" },
  ],
  lotus: [
    { d: hatch(50, 64, 34, 20, 13), colour: "#f5b5c1", width: 5 },
    { d: "M 50 92 C 28 70 34 40 50 24 C 66 40 72 70 50 92" },
    {
      d: "M 50 92 C 26 88 18 64 22 44 C 32 46 38 52 41 58 M 50 92 C 74 88 82 64 78 44 C 68 46 62 52 59 58",
    },
    {
      d: "M 50 93 C 26 98 8 84 4 66 C 12 64 18 66 22 70 M 50 93 C 74 98 92 84 96 66 C 88 64 82 66 78 70",
    },
  ],
  mountain: [
    { d: hatch(38, 70, 26, 20, 11), colour: SKY, width: 5 },
    { d: "M 2 94 L 34 24 L 54 64 L 68 42 L 98 94 L 1 95" },
    { d: "M 24 46 L 31 54 L 37 46 L 43 52 M 61 53 L 67 59 L 74 52" },
  ],
};

const Doodle: React.FC<{
  strokes: Stroke[];
  x: number;
  y: number;
  size: number;
  at: number; // frames since it began to draw
  turn: number;
}> = ({ strokes, x, y, size, at, turn }) => (
  <g
    transform={`translate(${x} ${y}) rotate(${turn}) scale(${size / 100}) translate(-50 -50)`}
    fill="none"
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    {strokes.map(({ d, colour, width }, i) => {
      const drawn = interpolate(
        at,
        [i * (14 / strokes.length), i * (14 / strokes.length) + 16],
        [0, 1],
        { ...clamp, easing: OUT },
      );
      return drawn > 0 ? (
        <path
          key={i}
          d={d}
          pathLength={1}
          strokeDasharray="1 1.01"
          strokeDashoffset={1 - drawn}
          stroke={colour ?? look.ink}
          strokeOpacity={colour ? 0.85 : 0.9}
          strokeWidth={(width ?? 2.5) * Math.min(1, 130 / size) ** 0.4}
        />
      ) : null;
    })}
  </g>
);

const SPOTS = {
  vertical: {
    sky: [
      [0.15, 0.08, 112],
      [0.5, 0.073, 96],
      [0.85, 0.08, 112],
    ],
    ground: [
      [0.15, 0.912, 178],
      [0.385, 0.922, 150],
      [0.62, 0.914, 174],
      [0.86, 0.922, 150],
    ],
  },
  wide: {
    sky: [
      [0.037, 0.19, 88],
      [0.963, 0.19, 88],
    ],
    ground: [
      [0.034, 0.925, 112],
      [0.085, 0.938, 84],
      [0.915, 0.938, 84],
      [0.966, 0.925, 112],
    ],
  },
};

// The doodles of one scene: a few of each kind, different ones each time.
const Page: React.FC<{
  beat: number;
  at: number;
  frame: number;
  hide: number;
  ground: boolean;
}> = ({ beat, at, frame, hide, ground }) => {
  const { width, height } = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  const vertical = height > width;
  const spots = vertical ? SPOTS.vertical : SPOTS.wide;
  const pick = (kinds: Record<string, Stroke[]>, k: number) => {
    const names = Object.keys(kinds);
    return kinds[names[(beat * 2 + k) % names.length]];
  };
  return (
    <>
      {[
        ...spots.sky.map((spot, k) => ({ spot, strokes: pick(SKIES, k), k })),
        ...(ground ? spots.ground : []).map((spot, k) => ({
          spot,
          strokes: pick(GROUND, k),
          k: k + 7,
        })),
      ].map(({ spot: [x, y, size], strokes, k }) => (
        <g
          key={k}
          // beside a graphic in a wide frame, the video stands on the left
          opacity={!vertical && x < 0.5 ? 1 - hide : 1}
        >
          <Doodle
            strokes={strokes}
            x={x * width}
            y={y * height}
            size={size * unit}
            at={at - (k % 7) * 3}
            turn={
              (rand(beat * 5 + k) - 0.5) * 8 + Math.sin(frame / 22 + k) * 1.2
            }
          />
        </g>
      ))}
    </>
  );
};

const Doodles: React.FC<Moment & { ground?: boolean }> = ({
  beat,
  beatFrame,
  split,
  frame,
  ground = true,
}) => {
  const { width, height } = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  const vertical = height > width;
  const gone = interpolate(beatFrame, [0, 7], [1, 0], clamp);
  const floor = height - (vertical ? 92 : 22) * unit;
  return (
    <svg
      width={width}
      height={height}
      style={{ position: "absolute", inset: 0 }}
    >
      <g filter={rough(frame)}>
        {beat > 0 && gone > 0 ? (
          <g opacity={gone}>
            <Page
              beat={beat - 1}
              at={99}
              frame={frame}
              hide={split}
              ground={ground}
            />
          </g>
        ) : null}
        <Page
          beat={beat}
          at={beat === 0 ? beatFrame + 99 : beatFrame}
          frame={frame}
          hide={split}
          ground={ground}
        />
        {vertical && ground ? (
          <path
            d={`M ${46 * unit} ${floor} C ${width * 0.2} ${floor - 12 * unit} ${width * 0.36} ${floor + 10 * unit} ${width * 0.52} ${floor} S ${width * 0.84} ${floor - 8 * unit} ${width - 40 * unit} ${floor + 2 * unit}`}
            fill="none"
            stroke={look.ink}
            strokeOpacity={0.75}
            strokeWidth={3.4 * unit}
            strokeLinecap="round"
          />
        ) : null}
        {vertical && ground
          ? Array.from({ length: 26 }, (_, i) => {
              const x = (0.06 + rand(i) * 0.9) * width;
              const y = floor + (16 + rand(i + 40) * 44) * unit;
              const s = (12 + rand(i + 80) * 10) * unit;
              return (
                <path
                  key={i}
                  d={`M ${x - s} ${y - s} L ${x - s * 0.4} ${y} L ${x} ${y - s * 1.2} L ${x + s * 0.4} ${y} L ${x + s} ${y - s}`}
                  fill="none"
                  stroke={GREEN}
                  strokeWidth={3.4 * unit}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              );
            })
          : null}
      </g>
    </svg>
  );
};

// The wire spiral along the top of the page.
const Rings = React.memo(({ width, unit }: { width: number; unit: number }) => {
  const rings = Math.round(width / (72 * unit));
  const gap = width / rings;
  return (
    <svg
      width={width}
      height={60 * unit}
      style={{ position: "absolute", top: 0, willChange: "transform" }}
    >
      {Array.from({ length: rings }, (_, i) => {
        const x = gap * (i + 0.5);
        const y = 40 * unit;
        return (
          <g key={i}>
            <ellipse
              cx={x}
              cy={y}
              rx={10 * unit}
              ry={9 * unit}
              fill="#ddd4bd"
            />
            <ellipse
              cx={x}
              cy={y + 2 * unit}
              rx={8.4 * unit}
              ry={6.6 * unit}
              fill="#c9c0aa"
            />
            {[-4, 4].map((dx) => (
              <g key={dx}>
                <path
                  d={`M ${x + dx * unit} ${y + 2 * unit} C ${x + (dx + 1) * unit} ${y - 18 * unit} ${x + (dx - 6) * unit} ${y - 34 * unit} ${x + (dx - 8) * unit} ${-8 * unit}`}
                  fill="none"
                  stroke="#8b94ac"
                  strokeWidth={5 * unit}
                  strokeLinecap="round"
                />
                <path
                  d={`M ${x + (dx - 1) * unit} ${y} C ${x + dx * unit} ${y - 18 * unit} ${x + (dx - 7) * unit} ${y - 34 * unit} ${x + (dx - 9) * unit} ${-8 * unit}`}
                  fill="none"
                  stroke="#d9deea"
                  strokeWidth={1.8 * unit}
                  strokeLinecap="round"
                />
              </g>
            ))}
          </g>
        );
      })}
    </svg>
  );
});
Rings.displayName = "Rings";

// The page: ruled lines, the red margin and a turned-up corner.
const Paper = React.memo(
  ({ width, height }: { width: number; height: number }) => {
    const unit = Math.min(width, height) / 1080;
    const vertical = height > width;
    const step = 64 * unit;
    const top = (vertical ? 232 : 132) * unit;
    const margin = (vertical ? 58 : 124) * unit;
    const fold = 92 * unit;
    return (
      <AbsoluteFill
        style={{ backgroundColor: look.ground, willChange: "transform" }}
      >
        <svg
          width={width}
          height={height}
          style={{ position: "absolute", opacity: 0.4 }}
        >
          <filter id="sb-paper">
            <feTurbulence
              type="fractalNoise"
              baseFrequency="0.55"
              numOctaves={2}
              seed={9}
            />
            <feColorMatrix values="0 0 0 0 0.5  0 0 0 0 0.45  0 0 0 0 0.36  0 0 0 -1.3 0.72" />
          </filter>
          <rect width="100%" height="100%" filter="url(#sb-paper)" />
        </svg>
        <svg width={width} height={height} style={{ position: "absolute" }}>
          <g stroke={BLUE} strokeOpacity={0.2} strokeWidth={2 * unit}>
            {Array.from(
              { length: Math.ceil((height - top) / step) },
              (_, i) => (
                <path key={i} d={`M 0 ${top + i * step} H ${width}`} />
              ),
            )}
          </g>
          <g stroke={RED} strokeOpacity={0.34} strokeWidth={2.4 * unit}>
            <path d={`M ${margin} 0 V ${height}`} />
            <path d={`M ${margin + 8 * unit} 0 V ${height}`} />
          </g>
          {vertical ? (
            <>
              <path
                d={`M ${width} ${height - fold} L ${width - fold} ${height} L ${width} ${height} Z`}
                fill="#efe6cf"
              />
              <path
                d={`M ${width} ${height - fold} L ${width - fold} ${height} Q ${width - fold * 0.92} ${height - fold * 0.78} ${width - fold * 0.82} ${height - fold * 0.82} Q ${width - fold * 0.5} ${height - fold * 0.86} ${width} ${height - fold} Z`}
                fill={PAPER}
                stroke={look.ink}
                strokeOpacity={0.45}
                strokeWidth={2 * unit}
                strokeLinejoin="round"
              />
            </>
          ) : null}
        </svg>
      </AbsoluteFill>
    );
  },
);
Paper.displayName = "Paper";

const Backdrop: React.FC<BeatProps> = (props) => {
  const { width, height } = useVideoConfig();
  const frame = useCurrentFrame();
  return (
    <AbsoluteFill>
      <Paper width={width} height={height} />
      <Doodles {...props} frame={frame} />
      <Rings width={width} unit={Math.min(width, height) / 1080} />
    </AbsoluteFill>
  );
};

// What a picture scene keeps of the page: the spiral and the doodles up in the sky.
const Front: React.FC<Moment> = (moment) => {
  const { width, height } = useVideoConfig();
  return (
    <AbsoluteFill>
      <Doodles {...moment} ground={false} />
      <Rings width={width} unit={Math.min(width, height) / 1080} />
    </AbsoluteFill>
  );
};

const Defs: React.FC = () => (
  <>
    {Array.from({ length: STEPS }, (_, k) => (
      <React.Fragment key={k}>
        <filter id={`sb-rough-${k}`} x="-5%" y="-5%" width="110%" height="110%">
          <feTurbulence
            type="fractalNoise"
            baseFrequency="0.028"
            numOctaves={2}
            seed={k + 2}
          />
          <feDisplacementMap
            in="SourceGraphic"
            scale={6}
            xChannelSelector="R"
            yChannelSelector="G"
          />
        </filter>
        <filter
          id={`sb-soft-${k}`}
          x="-30%"
          y="-30%"
          width="160%"
          height="160%"
        >
          <feTurbulence
            type="fractalNoise"
            baseFrequency="0.04"
            numOctaves={2}
            seed={k + 12}
          />
          <feDisplacementMap
            in="SourceGraphic"
            scale={4}
            xChannelSelector="R"
            yChannelSelector="G"
          />
        </filter>
      </React.Fragment>
    ))}
    {/* scenery coloured in with the side of a pencil, and outlined */}
    <filter id="sb-land" x="-4%" y="-8%" width="108%" height="116%">
      <feTurbulence
        type="fractalNoise"
        baseFrequency="0.02"
        numOctaves={2}
        seed={3}
        result="wobble"
      />
      <feDisplacementMap
        in="SourceGraphic"
        in2="wobble"
        scale={9}
        xChannelSelector="R"
        yChannelSelector="G"
        result="shape"
      />
      <feTurbulence
        type="fractalNoise"
        baseFrequency="0.008 0.22"
        numOctaves={3}
        seed={5}
      />
      <feColorMatrix
        values="0 0 0 0 1  0 0 0 0 0.99  0 0 0 0 0.95  -5 0 0 0 2.5"
        result="streaks"
      />
      <feComposite in="streaks" in2="shape" operator="in" result="pale" />
      <feMorphology in="shape" operator="dilate" radius={2.4} result="grown" />
      <feFlood floodColor={look.ink} />
      <feComposite in2="grown" operator="in" result="line" />
      <feMerge>
        <feMergeNode in="line" />
        <feMergeNode in="shape" />
        <feMergeNode in="pale" />
      </feMerge>
    </filter>
  </>
);

// Two passes of a highlighter over a line of words, the second falling a little short of the first.
const marker = svgUrl(
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 100" preserveAspectRatio="none" width="600" height="100"><path d="M 5 16 L 590 6 L 596 50 L 586 92 L 12 97 L 3 58 Z" fill="#ffec88"/><path d="M 4 52 L 594 44 L 585 90 L 12 96 L 5 72 Z" fill="#ffe15e" opacity="0.75"/><path d="M 5 16 L 24 15 L 30 96 L 12 97 L 3 58 Z" fill="#fbd64f" opacity="0.5"/><path d="M 572 8 L 590 6 L 596 50 L 586 92 L 566 93 Z" fill="#fbd64f" opacity="0.5"/></svg>`,
);

// A sticker is a quick drawing: a pale tint, strokes of coloured pencil over it, and the outline in pen.
const Drawing: React.FC<{ size: number; colour: string; mark: Mark }> = ({
  size,
  colour,
  mark,
}) => {
  const id = useFilterId();
  const frame = useCurrentFrame();
  const paint = colour === RED ? CORAL : colour === BLUE ? SKY : "#ffd95a";
  const lay = (style: React.CSSProperties): React.CSSProperties => ({
    position: "absolute",
    inset: 0,
    ...style,
  });
  const stroke = Math.max(4, size * 0.026);
  return (
    <div
      style={{ position: "relative", width: size, height: size, lineHeight: 0 }}
    >
      <svg width={0} height={0} style={{ position: "absolute" }}>
        <Silhouette id={id} size={size} />
      </svg>
      <div style={lay({ filter: `url(#${id})` })}>{mark(PAPER, "duotone")}</div>
      <div
        style={lay({
          filter: rough(frame, true),
          translate: `${size * 0.012}px ${size * 0.012}px`,
        })}
      >
        <div
          style={{
            mask: `repeating-linear-gradient(-48deg, #000 0 ${stroke}px, rgba(0,0,0,0.28) ${stroke}px ${stroke * 1.5}px)`,
          }}
        >
          <div style={{ filter: `url(#${id})` }}>{mark(paint, "duotone")}</div>
        </div>
      </div>
      <div style={lay({ filter: rough(frame, true) })}>
        {mark(look.ink, size > 110 ? "light" : "regular")}
      </div>
    </div>
  );
};

// A circle gone round twice by hand.
const loop = (r: number, seed: number) =>
  Array.from({ length: 27 }, (_, i) => {
    const a = (i / 12) * Math.PI * 2 - 1.9;
    const wobble = 1 + (rand(seed + i) - 0.5) * 0.06 - i * 0.002;
    return `${i ? "L" : "M"} ${(Math.cos(a) * r * wobble).toFixed(1)} ${(Math.sin(a) * r * wobble).toFixed(1)}`;
  }).join(" ");

const SHAPES: ((r: number) => string)[] = [
  (r) => curl(0, 0, 3, r * 0.9),
  (r) =>
    [-4, -3, -2, -1, 0, 1, 2, 3, 4]
      .map(
        (k, i) =>
          `${i ? "L" : "M"} ${k * r * 0.23} ${(k % 2 ? 1 : -1) * r * 0.26}`,
      )
      .join(" "),
  (r) => rays(0, 0, r * 0.4, r * 0.95, 8),
  (r) => hatch(0, 0, r * 0.85, r * 0.6, 11),
  (r) =>
    `M ${-r * 0.85} ${r * 0.2} C ${-r * 0.5} ${-r * 0.9} ${-r * 0.1} ${-r * 0.2} ${-r * 0.3} ${r * 0.3} S ${r * 0.1} ${-r * 0.7} ${r * 0.25} ${r * 0.1} S ${r * 0.6} ${-r * 0.6} ${r * 0.9} ${r * 0.1}`,
];

const Shape: Manner["accents"]["Shape"] = ({ seed, size, colour }) => {
  const frame = useCurrentFrame();
  const r = size / 2;
  return (
    <svg
      width={size}
      height={size}
      viewBox={`${-r} ${-r} ${size} ${size}`}
      style={{ overflow: "visible" }}
    >
      <path
        d={SHAPES[seed % SHAPES.length](r)}
        fill="none"
        stroke={colour}
        strokeWidth={size * 0.075}
        strokeLinecap="round"
        strokeLinejoin="round"
        filter={rough(frame, true)}
      />
    </svg>
  );
};

// Strips of washi tape holding the speaker's photo to the page.
const Tape: React.FC<{ w: number; h: number; u: number; framed: number }> = ({
  w,
  u,
  framed,
}) => (
  <>
    {[
      { x: 0.1, turn: -7, colour: SKY },
      { x: 0.9, turn: 6, colour: "#ffd9a0" },
    ].map(({ x, turn, colour }) => (
      <div
        key={x}
        style={{
          position: "absolute",
          left: x * w - 74 * u,
          top: -26 * u,
          width: 148 * u,
          height: 48 * u,
          rotate: `${turn}deg`,
          opacity: 0.88 * framed,
          background: `repeating-linear-gradient(115deg, rgba(255,255,255,0.55) 0 ${6 * u}px, transparent ${6 * u}px ${18 * u}px), ${colour}`,
          boxShadow: `0 ${3 * u}px ${6 * u}px rgba(45,53,80,0.18)`,
          // the torn ends
          clipPath:
            "polygon(0 8%, 2.5% 0, 97.5% 0, 100% 10%, 98% 22%, 100% 34%, 98% 48%, 100% 62%, 98% 76%, 100% 90%, 97.5% 100%, 2.5% 100%, 0 90%, 2% 76%, 0 62%, 2% 48%, 0 34%, 2% 20%)",
        }}
      />
    ))}
  </>
);

export const sketchbook: Manner = {
  Backdrop,
  Defs,
  strip: {
    ink: look.ink,
    hot: "#c9402a",
    size: 0.86,
    lineHeight: 1.34,
    tilt: "-1.2deg",
    box: (wipe) => ({
      background: `${marker} 0 50% / ${wipe}% 100% no-repeat`,
      boxDecorationBreak: "clone",
      WebkitBoxDecorationBreak: "clone",
      padding: "0.04em 0.08em 0.1em 0.22em",
    }),
  },
  Sticker: ({ size, colour, mark }) => (
    <Drawing size={size} colour={colour} mark={mark} />
  ),
  Badge: ({ size, hot, mark }) => (
    <div
      style={{
        position: "relative",
        width: size,
        height: size,
        flexShrink: 0,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
      }}
    >
      <svg
        width={size}
        height={size}
        viewBox={`${-size / 2} ${-size / 2} ${size} ${size}`}
        style={{ position: "absolute", inset: 0, overflow: "visible" }}
      >
        <circle r={size * 0.45} fill={hot ? CORAL : PAPER} />
        {hot ? null : (
          <path
            d={hatch(0, 0, size * 0.42, size * 0.42, 12)}
            fill="none"
            stroke={SKY}
            strokeOpacity={0.6}
            strokeWidth={size * 0.045}
            strokeLinejoin="round"
          />
        )}
        <path
          d={loop(size * 0.47, size)}
          fill="none"
          stroke={look.ink}
          strokeWidth={Math.max(1.8, size * 0.03)}
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
      <div style={{ position: "relative", lineHeight: 0 }}>
        {mark(look.ink, "bold", size * 0.52)}
      </div>
    </div>
  ),
  picture: (size) =>
    `drop-shadow(0 ${size * 0.02}px ${size * 0.03}px rgba(45,53,80,0.24))`,
  video: {
    vertical: { side: 62, top: 214, bottom: 26 },
    wide: { side: 78, top: 108, bottom: 42 },
    frame: (u, framed) => ({
      border: `${13 * u * framed}px solid ${PAPER}`,
      boxShadow: `0 ${8 * u}px ${20 * u}px rgba(45,53,80,${0.26 * framed})`,
      rotate: `${-0.9 * framed}deg`,
    }),
    Over: Tape,
  },
  accents: {
    colours: [RED, BLUE, GREEN, "#eab43c"],
    Shape,
    slots: {
      vertical: [
        [0.034, 0.3],
        [0.966, 0.36],
        [0.034, 0.62],
        [0.966, 0.66],
      ],
      wide: [
        [0.032, 0.5],
        [0.968, 0.46],
        [0.968, 0.7],
      ],
    },
    size: [52, 68],
    spin: 0.6,
  },
  scenery: {
    land: ["#dff0c9", "#a5d38c"],
    water: ["#d5eafa", "#93c4ee"],
    built: ["#fdeecb", "#f5c98c"],
    star: "#eab43c",
    cloud: "#e2effa",
    layer: "url(#sb-land)",
    Front,
  },
  chip: (u, i) => ({
    borderRadius: `${26 * u}px ${10 * u}px ${22 * u}px ${12 * u}px / ${12 * u}px ${24 * u}px ${10 * u}px ${26 * u}px`,
    color: look.ink,
    backgroundColor: [PAPER, "#fff4c4", "#e4f1fb"][i % 3],
    border: `${3 * u}px solid ${look.ink}`,
    boxShadow: `${4 * u}px ${5 * u}px 0 rgba(45,53,80,0.16)`,
  }),
  stamp: () => ({ backgroundColor: "rgba(255,253,246,0.86)" }),
};
