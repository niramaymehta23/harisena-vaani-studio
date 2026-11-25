import React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import {
  between,
  type BeatProps,
  type Moment,
  turns,
  useChange,
  usePassage,
} from "../drawing";
import { LOOKS } from "../looks";
import { type Manner, type Mark, Silhouette, useFilterId } from "./kit";

// A risograph print: two inks, pink and teal, laid down one after the other on cream paper. Each is a screen of dots
// that is darker where the dots are larger, the two never line up quite the same way twice, and an unprinted margin
// with registration marks runs round the sheet.

const look = LOOKS.riso;
const PINK = look.accent;
const TEAL = look.accent2;
const BLUSH = look.accent3;
const ROSE = "#f07c9a";
const AQUA = "#8fd0c8";
const SUNNY = "#ffe08a";
const MARGIN = 28;

// The dots of a halftone screen as one path: a grid turned by `angle`, each dot as large as the tone where it stands.
const screen = (
  w: number,
  h: number,
  pitch: number,
  angle: number,
  tone: (x: number, y: number) => number,
) => {
  const cos = Math.cos(angle);
  const sin = Math.sin(angle);
  const n = Math.ceil(Math.hypot(w, h) / 2 / pitch) + 1;
  let d = "";
  for (let i = -n; i <= n; i++) {
    for (let j = -n; j <= n; j++) {
      const x = w / 2 + (i * cos - j * sin) * pitch;
      const y = h / 2 + (i * sin + j * cos) * pitch;
      if (x < -pitch || y < -pitch || x > w + pitch || y > h + pitch) continue;
      const t = tone(x / w, y / h);
      if (t <= 0.02) continue;
      const r = (Math.sqrt(Math.min(1, t)) * 0.66 * pitch).toFixed(1);
      d += `M${(x - Number(r)).toFixed(1)} ${y.toFixed(1)}a${r} ${r} 0 1 0 ${(Number(r) * 2).toFixed(1)} 0a${r} ${r} 0 1 0 ${(-Number(r) * 2).toFixed(1)} 0`;
    }
  }
  return d;
};

const Paper = React.memo(() => (
  <AbsoluteFill style={{ backgroundColor: "#faf4e6", willChange: "transform" }}>
    <svg width="100%" height="100%" style={{ opacity: 0.3 }}>
      <filter id="rs-paper">
        <feTurbulence
          type="fractalNoise"
          baseFrequency="0.7"
          numOctaves={2}
          seed={4}
        />
        <feColorMatrix values="0 0 0 0 0.42  0 0 0 0 0.36  0 0 0 0 0.28  0 0 0 -1.5 0.86" />
      </filter>
      <rect width="100%" height="100%" filter="url(#rs-paper)" />
    </svg>
  </AbsoluteFill>
));
Paper.displayName = "Paper";

// The sun: a disc that is solid at its crown and thins to fine dots below. Its ring of short rays turns on its own.
const Sun = React.memo(({ r }: { r: number }) => {
  const dots = screen(r * 2, r * 2, r * 0.092, 0.32, (_, y) => 1.16 - y * 1.12);
  return (
    <svg
      width={r * 2}
      height={r * 2}
      viewBox={`${-r} ${-r} ${r * 2} ${r * 2}`}
      style={{ display: "block", overflow: "visible" }}
    >
      <clipPath id="rs-sun">
        <circle r={r} />
      </clipPath>
      <circle r={r} fill="#f9ccce" />
      <g clipPath="url(#rs-sun)">
        <path d={dots} transform={`translate(${-r} ${-r})`} fill={ROSE} />
      </g>
    </svg>
  );
});
Sun.displayName = "Sun";

const Rays: React.FC<{ r: number; turn: number }> = ({ r, turn }) => (
  <g transform={`rotate(${turn})`} fill={ROSE}>
    {Array.from({ length: 28 }, (_, i) => (
      <rect
        key={i}
        x={-r * 0.022}
        y={-r * (i % 2 ? 1.28 : 1.36)}
        width={r * 0.044}
        height={r * (i % 2 ? 0.14 : 0.22)}
        transform={`rotate(${(i * 360) / 28})`}
      />
    ))}
  </g>
);

// How far across each peak stands, how far down its top is, and half its width, as shares of the range.
type Peak = [x: number, top: number, half: number];

const PEAKS: Record<"far" | "near" | "left" | "right", Peak[]> = {
  far: [
    [0.1, 0.34, 0.2],
    [0.42, 0.06, 0.26],
    [0.72, 0.3, 0.2],
    [0.95, 0.16, 0.2],
  ],
  near: [
    [0.24, 0.2, 0.22],
    [0.58, 0.36, 0.2],
    [0.84, 0.08, 0.24],
    [0.03, 0.42, 0.18],
  ],
  left: [
    [0.68, 0.5, 0.26],
    [0.36, 0.12, 0.4],
  ],
  right: [
    [0.34, 0.54, 0.26],
    [0.64, 0.16, 0.4],
  ],
};

// A range of mountains: each peak lit on its left, with dots thickening down its right side and its top in full colour.
const Range = React.memo(
  ({
    w,
    h,
    peaks,
    tint,
    ink,
    pitch,
    angle,
    id,
  }: {
    w: number;
    h: number;
    peaks: Peak[];
    tint: string;
    ink: string;
    pitch: number;
    angle: number;
    id: string;
  }) => (
    <svg
      width={w}
      height={h}
      viewBox={`0 0 ${w} ${h}`}
      style={{ display: "block", overflow: "visible" }}
    >
      {peaks.map(([px, top, half], i) => {
        const x = px * w;
        const y = top * h;
        const s = half * w;
        const base = h + 4;
        const fall = base - y;
        // the ridge down the middle, from the peak to the foot, in shares of the half width and of the height
        const ridge = [
          [0.07, 0.34],
          [-0.03, 0.56],
          [0.06, 0.78],
          [0, 1],
        ]
          .map(([a, b]) => `L ${x + a * s} ${y + b * fall}`)
          .join(" ");
        const cap = [
          [0.26, 0.26],
          [0.14, 0.22],
          [0.06, 0.33],
          [-0.05, 0.21],
          [-0.14, 0.3],
          [-0.24, 0.24],
        ]
          .map(([a, b]) => `L ${x + a * s} ${y + b * fall}`)
          .join(" ");
        return (
          <g key={i}>
            <path
              d={`M ${x} ${y} L ${x + s} ${base} L ${x - s} ${base} Z`}
              fill={tint}
            />
            <clipPath id={`${id}-${i}`}>
              <path d={`M ${x} ${y} ${ridge} L ${x + s} ${base} Z`} />
            </clipPath>
            <g clipPath={`url(#${id}-${i})`}>
              <path
                d={screen(
                  s * 1.2,
                  fall,
                  pitch,
                  angle,
                  (tx, ty) => 0.14 + tx * 0.4 + ty * 0.26,
                )}
                transform={`translate(${x - s * 0.12} ${y})`}
                fill={ink}
              />
            </g>
            <path d={`M ${x} ${y} ${cap} Z`} fill={ink} />
          </g>
        );
      })}
    </svg>
  ),
);
Range.displayName = "Range";

// A bank of cloud as a printer would cut it: a few flat bars with round ends.
const Cloud: React.FC<{ x: number; y: number; w: number; colour: string }> = ({
  x,
  y,
  w,
  colour,
}) => {
  const bar = w * 0.075;
  return (
    <g fill={colour}>
      {[
        [0.16, 0, 0.5],
        [0, 1.5, 0.86],
        [0.3, 3, 0.62],
      ].map(([bx, row, bw]) => (
        <rect
          key={row}
          x={x + bx * w}
          y={y + row * bar}
          width={bw * w}
          height={bar}
          rx={bar / 2}
        />
      ))}
    </g>
  );
};

// How far each ink's plate is out of register on a scene, in pixels: never the same way twice running.
const REGISTER = [
  [6, -4],
  [-6, 5],
  [7, 5],
  [-5, -6],
  [4, 7],
];

// Where the sun stands on each scene, as shares of the frame.
const SUNS = {
  vertical: [
    [0.78, 0.045],
    [0.21, 0.042],
    [0.32, 0.03],
  ],
  wide: [
    [0.945, 0.034],
    [0.055, 0.034],
  ],
};

// How far off each ink's plate stands, in pixels: it starts well out on each new scene and settles to a small error.
const useRegister = (beat: number, change: number, unit: number) => {
  const [x, y] = REGISTER[beat % REGISTER.length];
  const loose = (1 + 4 * (1 - change)) * unit;
  return [x * loose, y * loose];
};

// The sun and the clouds, which a picture scene prints again over its own sky.
const Sky: React.FC<Moment> = ({ frame, ...moment }) => {
  const { beat, beatFrame } = moment;
  const { width, height } = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  const vertical = height > width;
  const change = useChange(beat, beatFrame);
  const [ox, oy] = useRegister(beat, change, unit);
  const [was, now] = turns(vertical ? SUNS.vertical : SUNS.wide, beat);
  const { at, right, fade, shown } = usePassage(was[0], now[0], moment);
  const x = between(was[0], now[0], at) * width;
  const y = between(was[1], now[1], at) * height;
  const r = (vertical ? 112 : 68) * unit; // its rays end above a picture scene's title
  const drift = Math.sin(frame / 70) * 8 * unit;
  return (
    <AbsoluteFill style={{ clipPath: `inset(${MARGIN * unit}px)` }}>
      <div
        style={{
          position: "absolute",
          left: -r,
          top: -r,
          willChange: "transform",
          transform: `translate(${x + ox}px, ${y + oy}px)`,
          opacity: shown,
        }}
      >
        <Sun r={r} />
      </div>
      <svg
        width={width}
        height={height}
        style={{ position: "absolute", mixBlendMode: "multiply" }}
      >
        <g transform={`translate(${x + ox} ${y + oy})`} opacity={shown}>
          <Rays r={r} turn={frame * 0.12} />
        </g>
        <g opacity={fade}>
          <Cloud
            x={x + between(0.5, -1.9, right) * r + drift * 2}
            y={y + r * 0.28}
            w={r * 1.5}
            colour={AQUA}
          />
          <Cloud
            x={between(0.66, 0.08, right) * width - drift * 2}
            y={(vertical ? 70 : 42) * unit}
            w={(vertical ? 220 : 170) * unit}
            colour={BLUSH}
          />
        </g>
      </svg>
    </AbsoluteFill>
  );
};

const Print: React.FC<Moment> = ({ beat, beatFrame, split, frame }) => {
  const { width, height } = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  const vertical = height > width;
  const change = useChange(beat, beatFrame);
  const [ox, oy] = useRegister(beat, change, unit);
  const plate = `translate(${ox}px, ${oy}px)`;
  const m = MARGIN * unit;
  const far = (beat % 2 ? -0.05 : 0.04) * width;
  const farWas =
    ((Math.max(0, beat - 1) % 2 ? -0.05 : 0.04) * width - far) * (1 - change);
  const drift = Math.sin(frame / 70) * 8 * unit;
  // beside a graphic in a wide frame, the video stands on the left
  const left = vertical ? 1 : 1 - split;
  const rangeH = (vertical ? 330 : 214) * unit;
  return (
    <AbsoluteFill style={{ clipPath: `inset(${m}px)` }}>
      {vertical ? (
        <>
          <div
            style={{
              position: "absolute",
              left: -0.15 * width,
              bottom: m,
              willChange: "transform",
              transform: `translateX(${far + farWas + drift}px) ${plate}`,
            }}
          >
            <Range
              id="rs-far"
              w={width * 1.3}
              h={rangeH}
              tint="#fbd3d8"
              ink={ROSE}
              pitch={11 * unit}
              angle={0.32}
              peaks={PEAKS.far}
            />
          </div>
          <div
            style={{
              position: "absolute",
              left: -0.15 * width,
              bottom: m,
              willChange: "transform",
              transform: `translateX(${-(far + farWas) * 1.5 - drift}px)`,
            }}
          >
            <Range
              id="rs-near"
              w={width * 1.3}
              h={rangeH * 0.66}
              tint="#cdebe4"
              ink={TEAL}
              pitch={11 * unit}
              angle={1.2}
              peaks={PEAKS.near}
            />
          </div>
        </>
      ) : (
        [0, 1].map((side) => (
          <div
            key={side}
            style={{
              position: "absolute",
              [side ? "right" : "left"]: -8 * unit,
              bottom: m,
              willChange: "transform",
              transform: `translateX(${drift * (side ? -1 : 1)}px) ${plate}`,
              opacity: side ? 1 : left,
            }}
          >
            <Range
              id={`rs-side${side}`}
              w={300 * unit}
              h={rangeH}
              tint={side ? "#fbd3d8" : "#cdebe4"}
              ink={side ? ROSE : TEAL}
              pitch={10 * unit}
              angle={side ? 0.32 : 1.2}
              peaks={side ? PEAKS.right : PEAKS.left}
            />
          </div>
        ))
      )}
    </AbsoluteFill>
  );
};

// The sheet's own marks, in its unprinted margin: registration crosses in the corners and a strip of ink swatches.
const Marks: React.FC = () => {
  const { width, height } = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  const c = (MARGIN * unit) / 2;
  return (
    <svg width={width} height={height} style={{ position: "absolute" }}>
      {[
        [c, c],
        [width - c, c],
        [c, height - c],
        [width - c, height - c],
      ].map(([x, y]) => (
        <g
          key={`${x}-${y}`}
          transform={`translate(${x} ${y})`}
          fill="none"
          stroke={look.ink}
          strokeWidth={1.6 * unit}
        >
          <circle r={6 * unit} />
          <path
            d={`M ${-10 * unit} 0 H ${10 * unit} M 0 ${-10 * unit} V ${10 * unit}`}
          />
        </g>
      ))}
      {[PINK, TEAL, BLUSH, look.ink].map((ink, i) => (
        <rect
          key={ink}
          x={width / 2 + (i - 2) * 17 * unit + 2 * unit}
          y={height - c - 5 * unit}
          width={10 * unit}
          height={10 * unit}
          fill={ink}
        />
      ))}
    </svg>
  );
};

// Paper showing through a screen of dots that thickens to the foot of a picture scene.
const Foot = React.memo(
  ({ w, h, pitch }: { w: number; h: number; pitch: number }) => (
    <svg
      width={w}
      height={h}
      style={{
        position: "absolute",
        left: 0,
        bottom: 0,
        willChange: "transform",
      }}
    >
      <path
        d={screen(w, h, pitch, 0.32, (_, y) => y * y * 1.1)}
        fill={look.ground}
      />
    </svg>
  ),
);
Foot.displayName = "Foot";

// Drawn over a picture scene's setting, so it too sits inside the sheet's margin.
const Front: React.FC<Moment> = (moment) => {
  const { width, height } = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  return (
    <AbsoluteFill>
      <Foot
        w={width}
        h={(height > width ? 300 : 120) * unit}
        pitch={15 * unit}
      />
      <Sky {...moment} />
      <AbsoluteFill
        style={{ border: `${MARGIN * unit}px solid ${look.ground}` }}
      />
      <Marks />
    </AbsoluteFill>
  );
};

const Backdrop: React.FC<BeatProps> = (props) => {
  const frame = useCurrentFrame();
  return (
    <AbsoluteFill>
      <Paper />
      <Sky {...props} frame={frame} />
      <Print {...props} frame={frame} />
      <Marks />
    </AbsoluteFill>
  );
};

const Defs: React.FC = () => (
  <>
    {/* turns a soft screen of dots into hard ones, larger where it was stronger */}
    <filter id="rs-cut" colorInterpolationFilters="sRGB">
      <feComponentTransfer>
        <feFuncA type="linear" slope={12} intercept={-3.6} />
      </feComponentTransfer>
    </filter>
    {/* a layer of scenery, with the other ink showing past its edge */}
    <filter id="rs-layer" x="-5%" y="-10%" width="110%" height="120%">
      <feOffset in="SourceAlpha" dx={7} dy={-8} result="moved" />
      <feFlood floodColor={TEAL} />
      <feComposite in2="moved" operator="in" result="other" />
      <feMerge>
        <feMergeNode in="other" />
        <feMergeNode in="SourceGraphic" />
      </feMerge>
    </filter>
  </>
);

const dots = (pitch: number) =>
  `radial-gradient(circle, #000 0%, transparent 72%) 0 0 / ${pitch}px ${pitch}px`;

// A sticker is printed in three passes that don't quite line up: a flat colour, a screen of dots in the other ink
// shading one side, and the lines.
const Printed: React.FC<{ size: number; colour: string; mark: Mark }> = ({
  size,
  colour,
  mark,
}) => {
  const id = useFilterId();
  const other = colour === TEAL ? PINK : TEAL;
  const pass = (x: number, y: number): React.CSSProperties => ({
    position: "absolute",
    inset: 0,
    translate: `${x * size}px ${y * size}px`,
  });
  return (
    <div
      style={{ position: "relative", width: size, height: size, lineHeight: 0 }}
    >
      <svg width={0} height={0} style={{ position: "absolute" }}>
        <Silhouette id={id} size={size} />
      </svg>
      <div style={{ ...pass(0.022, 0.018), filter: `url(#${id})` }}>
        {mark(
          colour === PINK ? ROSE : colour === TEAL ? AQUA : colour,
          "duotone",
        )}
      </div>
      <div
        style={{
          ...pass(0.008, 0.012),
          filter: "url(#rs-cut)",
          mixBlendMode: "multiply",
        }}
      >
        <div
          style={{
            mask: `${dots(Math.max(5, size * 0.026))}, linear-gradient(128deg, transparent 24%, rgba(0,0,0,0.85) 92%)`,
            maskComposite: "intersect",
          }}
        >
          <div style={{ filter: `url(#${id})` }}>{mark(other, "duotone")}</div>
        </div>
      </div>
      <div style={pass(-0.01, -0.008)}>
        {mark(look.ink, size > 110 ? "light" : "regular")}
      </div>
    </div>
  );
};

const SHAPES = ["dots", "half", "stripes", "arcs"] as const;

const Shape: Manner["accents"]["Shape"] = ({ seed, size, colour }) => {
  const kind = SHAPES[seed % SHAPES.length];
  const r = size / 2;
  const other = colour === TEAL || colour === AQUA ? PINK : TEAL;
  let body: React.ReactNode;
  if (kind === "dots") {
    body = (
      <path
        d={screen(size, size, size / 8, 0.5, (x, y) =>
          Math.hypot(x - 0.5, y - 0.5) < 0.48 ? 0.2 + x * 0.6 : 0,
        )}
        transform={`translate(${-r} ${-r})`}
        fill={colour}
      />
    );
  } else if (kind === "half") {
    body = (
      <>
        <path
          d={`M ${-r * 0.9} ${r * 0.3} A ${r * 0.9} ${r * 0.9} 0 0 1 ${r * 0.9} ${r * 0.3} Z`}
          fill={colour}
        />
        <g fill={other} opacity={0.9}>
          {[0, 1, 2].map((i) => (
            <rect
              key={i}
              x={-r * 0.8 + r * 0.08}
              y={r * (0.42 + i * 0.22)}
              width={r * 1.6}
              height={r * 0.1}
            />
          ))}
        </g>
      </>
    );
  } else if (kind === "stripes") {
    body = (
      <>
        <clipPath id={`rs-s${seed}`}>
          <path
            d={`M ${-r * 0.9} ${r * 0.8} L ${r * 0.9} ${r * 0.8} L 0 ${-r * 0.85} Z`}
          />
        </clipPath>
        <g clipPath={`url(#rs-s${seed})`}>
          {Array.from({ length: 9 }, (_, i) => (
            <rect
              key={i}
              x={-r}
              y={-r + i * r * 0.24}
              width={r * 2}
              height={r * 0.13}
              fill={colour}
            />
          ))}
        </g>
      </>
    );
  } else {
    body = [0.9, 0.64, 0.38].map((k, i) => (
      <path
        key={k}
        d={`M ${-r * k} ${r * 0.45} A ${r * k} ${r * k} 0 0 1 ${r * k} ${r * 0.45}`}
        fill="none"
        stroke={i === 1 ? other : colour}
        strokeWidth={r * 0.15}
      />
    ));
  }
  return (
    <svg
      width={size}
      height={size}
      viewBox={`${-r} ${-r} ${size} ${size}`}
      style={{ overflow: "visible" }}
    >
      {body}
    </svg>
  );
};

export const riso: Manner = {
  Backdrop,
  Defs,
  strip: {
    ink: "#fffaf0",
    hot: SUNNY,
    size: 0.84,
    lineHeight: 1.38,
    tilt: "-1.5deg",
    box: (wipe) => ({
      backgroundImage: `linear-gradient(${PINK}, ${PINK})`,
      backgroundRepeat: "no-repeat",
      backgroundSize: `${wipe}% 100%`,
      boxDecorationBreak: "clone",
      WebkitBoxDecorationBreak: "clone",
      padding: "0.08em 0.1em 0.12em 0.24em",
      filter: `drop-shadow(0.07em 0.08em 0 ${AQUA})`,
    }),
  },
  Sticker: ({ size, colour, mark }) => (
    <Printed size={size} colour={colour} mark={mark} />
  ),
  Badge: ({ size, hot, mark }) => (
    <div
      style={{
        width: size,
        height: size,
        flexShrink: 0,
        borderRadius: "50%",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        backgroundColor: hot ? PINK : "#fbd3d8",
        boxShadow: `${size * 0.055}px ${size * 0.06}px 0 ${hot ? AQUA : "#a9dcd5"}`,
      }}
    >
      {mark(hot ? "#fffaf0" : look.ink, hot ? "fill" : "bold", size * 0.54)}
    </div>
  ),
  picture: (size) =>
    `drop-shadow(${size * 0.028}px ${size * 0.03}px 0 ${BLUSH})`,
  video: {
    vertical: { side: 62, top: 172, bottom: 34 },
    wide: { side: 74, top: 96, bottom: 64 },
    frame: (u, framed) => ({
      border: `${4 * u * framed}px solid ${look.ink}`,
      boxShadow: `${15 * u * framed}px ${15 * u * framed}px 0 ${ROSE}`,
    }),
  },
  accents: {
    colours: [ROSE, TEAL, AQUA, BLUSH],
    Shape,
    slots: {
      vertical: [
        [0.019, 0.3],
        [0.981, 0.36],
        [0.019, 0.6],
        [0.981, 0.64],
      ],
      wide: [
        [0.025, 0.46],
        [0.975, 0.4],
        [0.975, 0.64],
      ],
    },
    size: [84, 100],
    spin: 0.4,
    margin: MARGIN,
  },
  scenery: {
    land: ["#fce3e4", "#f4b3bf"],
    water: ["#daf0eb", "#9fd8d0"],
    built: ["#fce6e2", "#f6b9c2"],
    star: ROSE,
    cloud: "#d8efea",
    layer: "url(#rs-layer)",
    Front,
  },
  chip: (u, i) => ({
    borderRadius: 6 * u,
    color: look.ink,
    backgroundColor: "#fffaf0",
    border: `${3 * u}px solid ${look.ink}`,
    boxShadow: `${7 * u}px ${7 * u}px 0 ${[BLUSH, AQUA][i % 2]}`,
  }),
  stamp: () => ({ backgroundColor: "rgba(255,250,240,0.88)" }),
};
