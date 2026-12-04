import React from "react";
import {
  AbsoluteFill,
  interpolate,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { type BeatProps, clamp, Grain, OUT, rand, useChange } from "./drawing";
import { MANNERS } from "./manners";
import { frameGeometry, useLook } from "./theme";

// A torn edge: a jagged line across the frame at height y, for paper sheets.
const tornPath = (
  seed: number,
  width: number,
  y: number,
  depth: number,
  below: boolean,
  far: number,
) => {
  const steps = 26;
  let d = `M -20 ${below ? far : -20} L -20 ${y}`;
  for (let i = 0; i <= steps; i++) {
    const x = (i / steps) * (width + 40) - 20;
    const jag =
      (rand(seed + i * 3.1) - 0.5) * depth +
      Math.sin(i * 0.7 + seed) * depth * 0.4;
    d += ` L ${x.toFixed(1)} ${(y + jag).toFixed(1)}`;
  }
  return `${d} L ${width + 20} ${below ? far : -20} Z`;
};

// A paper petal: two curves meeting at the tips.
const petal = (length: number, girth: number) =>
  `M 0 ${-length / 2} Q ${girth} 0 0 ${length / 2} Q ${-girth} 0 0 ${-length / 2} Z`;

// Paper: a torn teal sheet across the top, a torn strip under the captions, and cut-paper petals drifting at the edges.
const Paper: React.FC<BeatProps> = ({ beat, beatFrame }) => {
  const look = useLook();
  const frame = useCurrentFrame();
  const { width, height } = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  const change = useChange(beat, beatFrame);
  const vertical = height > width;
  const topEdge = (vertical ? 210 : 120) * unit;
  const bottomEdge = height - (vertical ? 250 : 40) * unit;
  // Petals sit in the side margins and settle somewhere new on every scene. Each stays on its own side, so it never
  // drifts across the text or pictures in the middle.
  const sides = vertical
    ? [
        [
          [0.025, 0.2],
          [0.03, 0.5],
          [0.025, 0.66],
        ],
        [
          [0.975, 0.26],
          [0.97, 0.56],
          [0.975, 0.7],
        ],
      ]
    : [
        [
          [0.02, 0.3],
          [0.025, 0.7],
        ],
        [
          [0.98, 0.25],
          [0.975, 0.72],
        ],
      ];
  const count = vertical ? 4 : 4;
  const colours = [look.accent, look.accent2, look.accent3];
  return (
    <AbsoluteFill style={{ backgroundColor: look.ground, overflow: "hidden" }}>
      <Grain opacity={0.2} />
      <svg width={width} height={height} style={{ position: "absolute" }}>
        <defs>
          <filter id="lift" x="-20%" y="-20%" width="140%" height="140%">
            <feDropShadow
              dx="0"
              dy={6 * unit}
              stdDeviation={8 * unit}
              floodColor="#2a2218"
              floodOpacity="0.25"
            />
          </filter>
        </defs>
        <path
          d={tornPath(3, width, topEdge + 18 * unit, 16 * unit, false, 0)}
          fill={look.accent3}
          filter="url(#lift)"
        />
        <path
          d={tornPath(9, width, topEdge, 22 * unit, false, 0)}
          fill={look.accent2}
          filter="url(#lift)"
        />
        <path
          d={tornPath(5, width, bottomEdge, 20 * unit, true, height + 20)}
          fill={look.accent}
          filter="url(#lift)"
        />
        {Array.from({ length: count }, (_, i) => {
          const side = sides[i % 2];
          const k = Math.floor(i / 2);
          const from = side[(k + beat - 1 + side.length * 4) % side.length];
          const to = side[(k + beat) % side.length];
          const x = (from[0] + (to[0] - from[0]) * change) * width;
          const y = (from[1] + (to[1] - from[1]) * change) * height;
          const size = (80 + rand(i) * 40) * unit;
          const turn =
            rand(i + 20) * 360 + change * 60 + Math.sin(frame / 45 + i) * 6;
          return (
            <g
              key={i}
              transform={`translate(${x} ${y}) rotate(${turn})`}
              filter="url(#lift)"
            >
              <path d={petal(size, size * 0.42)} fill={colours[i % 3]} />
              <path
                d={`M 0 ${-size * 0.4} L 0 ${size * 0.4}`}
                stroke={look.ground}
                strokeOpacity={0.45}
                strokeWidth={3 * unit}
              />
            </g>
          );
        })}
      </svg>
    </AbsoluteFill>
  );
};

// Engraving: guilloché bands — many fine, interlaced waves — at the top and bottom, and a ruled frame with corner
// ornaments that draws itself in.
const Guilloche: React.FC<{ y: number; band: number; phase: number }> = ({
  y,
  band,
  phase,
}) => {
  const look = useLook();
  const { width, height } = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  const lines = 18;
  const steps = 60;
  return (
    <g>
      {Array.from({ length: lines }, (_, i) => {
        let d = "";
        for (let s = 0; s <= steps; s++) {
          const x = (s / steps) * width;
          const t = (s / steps) * Math.PI * 6;
          const wave =
            Math.sin(t + phase + i * 0.35) * band * 0.32 +
            Math.sin(t * 0.5 - phase * 0.7 + i * 0.2) * band * 0.16;
          d += `${s ? " L" : "M"} ${x.toFixed(1)} ${(y + wave).toFixed(1)}`;
        }
        return (
          <path
            key={i}
            d={d}
            fill="none"
            stroke={look.ink}
            strokeOpacity={0.32}
            strokeWidth={1.3 * unit}
          />
        );
      })}
    </g>
  );
};

// A guilloché rosette, as engraved on a banknote: rings of fine waves, each ring a few strands woven at offset phases.
// It sits faintly behind a card, centred on the graphic's open area, so a card is not a lone block of type on blank
// paper. Its middle fades out under the words.
const Rosette: React.FC<{ cx: number; cy: number; r: number; turn: number; shown: number }> = ({
  cx,
  cy,
  r,
  turn,
  shown,
}) => {
  const look = useLook();
  const { width, height } = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  // fine waves woven from many strands read as engraved lace; a few coarse waves read as zigzags
  const rings = [
    { at: 0.46, amp: 0.05, waves: 40 },
    { at: 0.66, amp: 0.055, waves: 56 },
    { at: 0.86, amp: 0.04, waves: 80 },
  ];
  const strands = 5;
  const steps = 1440;
  const paths = rings.flatMap((ring, k) =>
    Array.from({ length: strands }, (_, s) => {
      const phase = (s / strands) * Math.PI * 2; // the strands spread over a whole wave, so they weave
      let d = "";
      for (let i = 0; i <= steps; i++) {
        const t = (i / steps) * Math.PI * 2;
        const rr = r * (ring.at + ring.amp * Math.sin(ring.waves * t + phase + k));
        d += `${i ? " L" : "M"} ${(Math.cos(t) * rr).toFixed(1)} ${(Math.sin(t) * rr).toFixed(1)}`;
      }
      return <path key={`${k}-${s}`} d={`${d} Z`} />;
    }),
  );
  const mask = `rs${React.useId().replace(/\W/g, "")}`;
  return (
    <svg width={width} height={height} style={{ position: "absolute", inset: 0 }}>
      <defs>
        <radialGradient id={mask} cx={cx} cy={cy} r={r * 1.05} gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#fff" stopOpacity={0.15} />
          <stop offset="0.5" stopColor="#fff" stopOpacity={0.45} />
          <stop offset="0.85" stopColor="#fff" stopOpacity={1} />
        </radialGradient>
        <mask id={`${mask}m`}>
          <rect width={width} height={height} fill={`url(#${mask})`} />
        </mask>
      </defs>
      <g mask={`url(#${mask}m)`} opacity={shown}>
        <g
          transform={`translate(${cx} ${cy}) rotate(${turn})`}
          fill="none"
          stroke={look.ink}
          strokeOpacity={0.26}
          strokeWidth={0.9 * unit}
        >
          {paths}
          <circle r={r * 1.02} strokeOpacity={0.3} strokeWidth={1.6 * unit} />
          <circle r={r * 1.06} strokeOpacity={0.18} />
        </g>
      </g>
    </svg>
  );
};

const Engraving: React.FC<BeatProps> = ({ beat, beatFrame, split }) => {
  const look = useLook();
  const frame = useCurrentFrame();
  const { width, height } = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  const vertical = height > width;
  const draw = interpolate(frame, [0, 40], [0, 1], { ...clamp, easing: OUT });
  const change = useChange(beat, beatFrame);
  const inset = 34 * unit;
  const corner = 70 * unit;
  const corners: [number, number, number][] = [
    [inset, inset, 0],
    [width - inset, inset, 90],
    [width - inset, height - inset, 180],
    [inset, height - inset, 270],
  ];
  // the rosette's middle: the open area of a full graphic, or the graphic's part of a split one
  const { fullPad, splitPad } = frameGeometry(width, height);
  const centre = (pad: typeof fullPad) => [
    (pad.left + width - pad.right) / 2,
    (pad.top + height - pad.bottom) / 2,
  ];
  const [fx, fy] = centre(fullPad);
  const [sx, sy] = centre(splitPad);
  const fullR = (vertical ? 470 : 400) * unit;
  const splitR = (vertical ? 420 : 380) * unit;
  return (
    <AbsoluteFill style={{ backgroundColor: look.ground }}>
      <Grain opacity={0.24} />
      <Rosette
        cx={fx + (sx - fx) * split}
        cy={fy + (sy - fy) * split}
        r={fullR + (splitR - fullR) * split}
        turn={frame * 0.04 + beat * 12 * change}
        shown={draw}
      />
      {/* a halftone shadow gathering in the corners */}
      <AbsoluteFill
        style={{
          backgroundImage: `radial-gradient(${look.ink}50 ${2 * unit}px, transparent ${2.4 * unit}px)`,
          backgroundSize: `${12 * unit}px ${12 * unit}px`,
          maskImage:
            "radial-gradient(ellipse at 50% 45%, transparent 55%, black 100%)",
          opacity: 0.6,
        }}
      />
      <svg width={width} height={height} style={{ position: "absolute" }}>
        <Guilloche
          y={(vertical ? 74 : 54) * unit}
          band={70 * unit}
          phase={frame / 40 + beat * 0.9 * change}
        />
        <Guilloche
          y={height - (vertical ? 190 : 70) * unit}
          band={150 * unit}
          phase={-frame / 50 - beat * 0.9 * change}
        />
        <rect
          x={inset}
          y={inset}
          width={width - inset * 2}
          height={height - inset * 2}
          fill="none"
          stroke={look.ink}
          strokeWidth={3 * unit}
          pathLength={1}
          strokeDasharray={1}
          strokeDashoffset={1 - draw}
        />
        <rect
          x={inset + 12 * unit}
          y={inset + 12 * unit}
          width={width - inset * 2 - 24 * unit}
          height={height - inset * 2 - 24 * unit}
          fill="none"
          stroke={look.ink}
          strokeWidth={1.2 * unit}
          pathLength={1}
          strokeDasharray={1}
          strokeDashoffset={1 - draw}
        />
        {corners.map(([x, y, turn]) => (
          <g
            key={turn}
            transform={`translate(${x} ${y}) rotate(${turn})`}
            opacity={draw}
          >
            <path
              d={`M 0 ${corner} Q 0 0 ${corner} 0 M ${corner * 0.35} ${corner * 0.35} m -${8 * unit} 0 a ${8 * unit} ${8 * unit} 0 1 0 ${16 * unit} 0 a ${8 * unit} ${8 * unit} 0 1 0 -${16 * unit} 0`}
              fill="none"
              stroke={look.ink}
              strokeWidth={2.4 * unit}
            />
            <rect
              x={-7 * unit}
              y={-7 * unit}
              width={14 * unit}
              height={14 * unit}
              fill={look.accent}
              transform="rotate(45)"
            />
          </g>
        ))}
      </svg>
    </AbsoluteFill>
  );
};

// Editorial: a few flat blocks of colour on a Swiss grid, rearranged for each scene, always clear of the text.
const EDITORIAL_LAYOUTS = [
  // [x, y, w, h, radius] as shares of the frame, for a slab and a disc
  [
    [-0.1, -0.05, 0.42, 0.16, 0],
    [0.78, 0.86, 0.34, 0.34, 1],
  ],
  [
    [0.7, -0.05, 0.42, 0.16, 0],
    [-0.12, 0.84, 0.34, 0.34, 1],
  ],
  [
    [-0.1, 0.88, 0.5, 0.14, 0],
    [0.8, -0.08, 0.32, 0.32, 1],
  ],
  [
    [0.62, 0.9, 0.5, 0.14, 0],
    [-0.14, -0.06, 0.34, 0.34, 1],
  ],
];

// A wide frame's text and captions reach nearer its edges, so its shapes sit further into the corners: slabs above the
// graphic or below the captions, and discs mostly off the frame.
const EDITORIAL_WIDE = [
  [
    [-0.1, -0.06, 0.38, 0.15, 0],
    [0.856, 0.95, 0.3, 0.3, 1],
  ],
  [
    [0.72, -0.06, 0.38, 0.15, 0],
    [-0.024, 0.95, 0.3, 0.3, 1],
  ],
  [
    [-0.1, 0.955, 0.42, 0.1, 0],
    [0.856, -0.19, 0.3, 0.3, 1],
  ],
  [
    [0.62, 0.955, 0.42, 0.1, 0],
    [-0.024, -0.19, 0.3, 0.3, 1],
  ],
];

const Editorial: React.FC<BeatProps> = ({ beat, beatFrame }) => {
  const look = useLook();
  const { width, height } = useVideoConfig();
  const change = useChange(beat, beatFrame);
  const layouts = height > width ? EDITORIAL_LAYOUTS : EDITORIAL_WIDE;
  const before = layouts[Math.max(0, beat - 1) % layouts.length];
  const after = layouts[beat % layouts.length];
  const colours = [look.accent, look.accent3, look.accent2];
  const side = Math.min(width, height);
  return (
    <AbsoluteFill style={{ backgroundColor: look.ground, overflow: "hidden" }}>
      {after.map((shape, i) => {
        const [x, y, w, h, round] = before[i].map(
          (v, k) => v + (shape[k] - v) * change,
        );
        const disc = round > 0.5;
        return (
          <div
            key={i}
            style={{
              position: "absolute",
              left: x * width,
              top: y * height,
              width: disc ? w * side : w * width,
              height: disc ? w * side : h * height,
              borderRadius: disc ? "50%" : 0,
              backgroundColor: colours[i],
            }}
          />
        );
      })}
      <Grain opacity={0.45} blend="overlay" />
      <Grain opacity={0.12} />
    </AbsoluteFill>
  );
};

// Pixel: light pixel art. A cream ground with a faint grid of dots, stepped clouds drifting in the top margin and
// rolling green pixel hills along the bottom edge, below the captions. The clouds settle somewhere new on every scene.
const PIXEL_CLOUDS = [
  // [x, y] of each cloud's left end, as shares of the frame, for a few arrangements
  [
    [0.04, 0.035],
    [0.6, 0.075],
  ],
  [
    [0.46, 0.03],
    [0.08, 0.085],
  ],
  [
    [0.66, 0.04],
    [0.22, 0.07],
  ],
];

// One stepped cloud, drawn from rows of blocks: [first block, blocks] per row, top to bottom.
const CLOUD_ROWS = [
  [3, 3],
  [1, 7],
  [0, 10],
  [1, 9],
];

const Pixel: React.FC<BeatProps> = ({ beat, beatFrame }) => {
  const look = useLook();
  const frame = useCurrentFrame();
  const { width, height } = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  const vertical = height > width;
  const change = useChange(beat, beatFrame);
  const px = Math.round(12 * unit); // one pixel of the art
  const snap = (v: number) => Math.round(v / px) * px;
  const before = PIXEL_CLOUDS[Math.max(0, beat - 1) % PIXEL_CLOUDS.length];
  const after = PIXEL_CLOUDS[beat % PIXEL_CLOUDS.length];
  // Hills: two stepped layers along the bottom edge, the far one paler; columns one block wide.
  const hill = (seed: number, top: number, rise: number) => {
    const blocks: React.ReactNode[] = [];
    const columns = Math.ceil(width / px) + 1;
    for (let c = 0; c < columns; c++) {
      const t = c / columns;
      const h =
        rise *
        (0.5 +
          0.32 * Math.sin(t * Math.PI * 2.2 + seed) +
          0.18 * Math.sin(t * Math.PI * 5.3 + seed * 2));
      const y = snap(top - h);
      blocks.push(
        <rect key={c} x={c * px} y={y} width={px} height={height - y} />,
      );
    }
    return blocks;
  };
  const base = height - (vertical ? 110 : 40) * unit;
  return (
    <AbsoluteFill style={{ backgroundColor: look.ground, overflow: "hidden" }}>
      {/* a faint grid of dots, one every four pixels */}
      <AbsoluteFill
        style={{
          backgroundImage: `radial-gradient(${look.ink}22 ${1.6 * unit}px, transparent ${2 * unit}px)`,
          backgroundSize: `${px * 4}px ${px * 4}px`,
          backgroundPosition: `${px * 2}px ${px * 2}px`,
        }}
      />
      <svg
        width={width}
        height={height}
        style={{ position: "absolute" }}
        shapeRendering="crispEdges"
      >
        <g fill="#cfe9c0">{hill(1.3, base - 30 * unit, 70 * unit)}</g>
        <g fill="#9fd08a">{hill(4.1, base + 20 * unit, 50 * unit)}</g>
        {after.map((to, i) => {
          const from = before[i];
          const drift = Math.sin(frame / 70 + i * 2) * 10 * unit;
          const x = snap(
            (from[0] + (to[0] - from[0]) * change) * width + drift,
          );
          const y = snap((from[1] + (to[1] - from[1]) * change) * height);
          const scale = i === 0 ? 1 : 0.8;
          const b = px * scale * (vertical ? 1.6 : 1.3);
          return (
            <g key={i}>
              {CLOUD_ROWS.map(([start, count], row) => (
                <React.Fragment key={row}>
                  {/* a hard shadow one block down and right, in soft blue */}
                  <rect
                    x={x + start * b + b * 0.5}
                    y={y + row * b + b * 0.5}
                    width={count * b}
                    height={b}
                    fill={look.accent2}
                    opacity={0.45}
                  />
                  <rect
                    x={x + start * b}
                    y={y + row * b}
                    width={count * b}
                    height={b}
                    fill="#ffffff"
                  />
                </React.Fragment>
              ))}
            </g>
          );
        })}
      </svg>
      <Grain opacity={0.08} />
    </AbsoluteFill>
  );
};

// The backdrop for the clip's look. `beat` is the number of the scene on screen and `beatFrame` how far into it we are.
export const Backdrop: React.FC<BeatProps> = (props) => {
  const look = useLook();
  switch (look.name) {
    case "paper":
      return <Paper {...props} />;
    case "engraving":
      return <Engraving {...props} />;
    case "editorial":
      return <Editorial {...props} />;
    case "pixel":
      return <Pixel {...props} />;
    default: {
      const Manner = MANNERS[look.name].Backdrop;
      return <Manner {...props} />;
    }
  }
};
