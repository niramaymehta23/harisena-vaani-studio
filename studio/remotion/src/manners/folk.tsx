import React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import {
  between,
  type BeatProps,
  Grain,
  type Moment,
  turns,
  useChange,
} from "../drawing";
import { LOOKS } from "../looks";
import { type Manner, Outlined } from "./kit";

// Indian folk painting, after Pichwai and Madhubani cloths. Everything is drawn flat with a fine ink outline: a
// patterned border, a toran of mango leaves and marigolds across the top, and a lotus pond along the bottom.

const look = LOOKS.folk;
const PINK = "#e6a6b3";
const PALE = "#f6d5d8";
const DEEP = "#d27f95";
const LEAF = "#9cc19a";
const LEAF_DARK = "#6fa17a";
const MARIGOLD = "#e9a94a";
const WATER = "#d5e8e1";
const RIPPLE = "#82b3a8";

const petal = (w: number, h: number) =>
  `M 0 0 C ${-w} ${-h * 0.25} ${-w * 0.9} ${-h * 0.78} 0 ${-h} C ${w * 0.9} ${-h * 0.78} ${w} ${-h * 0.25} 0 0 Z`;

// One painted petal: a pale base deepening to the tip, with fine veins.
const Petal: React.FC<{
  angle: number;
  h: number;
  w: number;
  fill: string;
  line: number;
}> = ({ angle, h, w, fill, line }) => (
  <g transform={`rotate(${angle})`}>
    <path d={petal(w, h)} fill={fill} stroke={look.ink} strokeWidth={line} />
    <path
      d={`M 0 ${-h * 0.42} L 0 ${-h * 0.86} M ${-w * 0.2} ${-h * 0.46} Q ${-w * 0.3} ${-h * 0.66} ${-w * 0.1} ${-h * 0.82} M ${w * 0.2} ${-h * 0.46} Q ${w * 0.3} ${-h * 0.66} ${w * 0.1} ${-h * 0.82}`}
      fill="none"
      stroke={look.accent}
      strokeOpacity={0.45}
      strokeWidth={line * 0.6}
      strokeLinecap="round"
    />
  </g>
);

// A lotus seen from the side, standing on its base point. `open` runs from a bud to a full flower.
const Lotus: React.FC<{ size: number; open?: number }> = ({
  size,
  open = 1,
}) => {
  const line = Math.max(1.4, size * 0.016);
  const rows: [number, number, number, string][] = [
    [-26, 1, 0.24, "url(#fk-petal-pale)"],
    [26, 1, 0.24, "url(#fk-petal-pale)"],
    [-52, 0.96, 0.25, "url(#fk-petal)"],
    [52, 0.96, 0.25, "url(#fk-petal)"],
    [-78, 0.86, 0.23, "url(#fk-petal-deep)"],
    [78, 0.86, 0.23, "url(#fk-petal-deep)"],
    [0, 1.02, 0.28, "url(#fk-petal-pale)"],
    [-38, 0.7, 0.24, "url(#fk-petal)"],
    [38, 0.7, 0.24, "url(#fk-petal)"],
    [0, 0.68, 0.27, "url(#fk-petal)"],
  ];
  return (
    <g>
      {[-100, 100].map((angle) => (
        <path
          key={angle}
          d={petal(size * 0.12, size * 0.42)}
          transform={`rotate(${angle * open})`}
          fill={LEAF_DARK}
          stroke={look.ink}
          strokeWidth={line}
        />
      ))}
      {rows.map(([angle, h, w, fill], i) => (
        <Petal
          key={i}
          angle={angle * open}
          h={h * size * 0.62}
          w={w * size * 0.8}
          fill={fill}
          line={line}
        />
      ))}
    </g>
  );
};

const Bud: React.FC<{ size: number; stem: number; lean: number }> = ({
  size,
  stem,
  lean,
}) => {
  const line = Math.max(1.4, size * 0.03);
  return (
    <g>
      <path
        d={`M 0 ${stem} Q ${lean} ${stem * 0.5} 0 0`}
        fill="none"
        stroke={look.ink}
        strokeWidth={line * 4.2}
        strokeLinecap="round"
      />
      <path
        d={`M 0 ${stem} Q ${lean} ${stem * 0.5} 0 0`}
        fill="none"
        stroke={LEAF_DARK}
        strokeWidth={line * 2.4}
        strokeLinecap="round"
      />
      {[-16, 16, 0].map((angle, i) => (
        <Petal
          key={angle}
          angle={angle}
          h={size * (i === 2 ? 0.92 : 1)}
          w={size * 0.34}
          fill={i === 2 ? "url(#fk-petal)" : "url(#fk-petal-deep)"}
          line={line}
        />
      ))}
      {[-34, 34].map((angle) => (
        <path
          key={angle}
          d={petal(size * 0.13, size * 0.44)}
          transform={`rotate(${angle})`}
          fill={LEAF_DARK}
          stroke={look.ink}
          strokeWidth={line}
        />
      ))}
    </g>
  );
};

// A lotus leaf lying on the water, with a scalloped rim and veins from its heart.
const Pad: React.FC<{ rx: number; turn?: number }> = ({ rx, turn = 0 }) => {
  const ry = rx * 0.4;
  const n = 26;
  let d = "";
  for (let i = 0; i <= n; i++) {
    const a = -Math.PI / 2 + 0.26 + (i / n) * (Math.PI * 2 - 0.52);
    const r = 1 + 0.035 * Math.cos(i * Math.PI);
    d += `${i ? " L" : "M"} ${(Math.cos(a) * rx * r).toFixed(1)} ${(Math.sin(a) * ry * r).toFixed(1)}`;
  }
  const veins = Array.from({ length: 9 }, (_, i) => {
    const a = -Math.PI / 2 + 0.55 + (i / 8) * (Math.PI * 2 - 1.1);
    return `M 0 ${-ry * 0.1} Q ${Math.cos(a) * rx * 0.4} ${Math.sin(a) * ry * 0.4 - ry * 0.16} ${Math.cos(a) * rx * 0.84} ${Math.sin(a) * ry * 0.84}`;
  }).join(" ");
  const line = Math.max(1.4, rx * 0.022);
  return (
    <g transform={`rotate(${turn})`}>
      <path
        d={`${d} L 0 ${-ry * 0.1} Z`}
        fill={LEAF}
        stroke={look.ink}
        strokeWidth={line}
        strokeLinejoin="round"
      />
      <path
        d={veins}
        fill="none"
        stroke={LEAF_DARK}
        strokeWidth={line * 1.1}
        strokeLinecap="round"
      />
    </g>
  );
};

// A marigold from above: two scalloped rings and a dark heart.
const Marigold: React.FC<{ r: number; fill?: string }> = ({
  r,
  fill = MARIGOLD,
}) => {
  const scallops = (radius: number, n: number) => {
    let d = "";
    for (let i = 0; i < n; i++) {
      const a = (i / n) * Math.PI * 2;
      const b = ((i + 1) / n) * Math.PI * 2;
      const m = (a + b) / 2;
      const p = (angle: number, q: number) =>
        `${(Math.cos(angle) * q).toFixed(2)} ${(Math.sin(angle) * q).toFixed(2)}`;
      d += `${i ? "" : `M ${p(a, radius * 0.86)}`} Q ${p(m, radius * 1.18)} ${p(b, radius * 0.86)}`;
    }
    return `${d} Z`;
  };
  const line = Math.max(1, r * 0.08);
  return (
    <g>
      <path
        d={scallops(r, 11)}
        fill={fill}
        stroke={look.ink}
        strokeWidth={line}
      />
      <path
        d={scallops(r * 0.6, 9)}
        fill="#f3c777"
        stroke={look.ink}
        strokeOpacity={0.55}
        strokeWidth={line * 0.7}
      />
      <circle r={r * 0.2} fill={look.accent} />
    </g>
  );
};

const mangoLeaf = (w: number, h: number) =>
  `M 0 0 C ${-w} ${h * 0.22} ${-w} ${h * 0.7} 0 ${h} C ${w} ${h * 0.7} ${w} ${h * 0.22} 0 0 Z`;

// The toran: a thread hung in swags across the top, with mango leaves along it and marigold strings where it is tied.
const Toran: React.FC<{ frame: number }> = ({ frame }) => {
  const { width, height } = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  const vertical = height > width;
  const left = 66 * unit;
  const span = width - left * 2;
  const swags = vertical ? 4 : 8;
  const step = span / swags;
  // in a wide frame it hangs short, above a picture scene's title
  const y = (vertical ? 62 : 57) * unit;
  const sag = (vertical ? 42 : 8) * unit;
  const leafH = (vertical ? 76 : 28) * unit;
  const perSwag = 5;
  const at = (i: number, t: number): [number, number] => [
    left + step * (i + t),
    y + sag * 4 * t * (1 - t),
  ];
  return (
    <g>
      {Array.from({ length: swags }, (_, i) => (
        <path
          key={`s${i}`}
          d={`M ${left + step * i} ${y} Q ${left + step * (i + 0.5)} ${y + sag * 2} ${left + step * (i + 1)} ${y}`}
          fill="none"
          stroke={look.ink}
          strokeWidth={3 * unit}
        />
      ))}
      {Array.from({ length: swags * perSwag }, (_, k) => {
        const i = Math.floor(k / perSwag);
        const j = k % perSwag;
        const [x, ly] = at(i, (j + 1) / (perSwag + 1));
        const sway = Math.sin(frame / 24 + k * 0.6) * 4;
        const h = leafH * (0.86 + 0.14 * Math.sin((j + 1) * 1.05));
        return (
          <g key={k} transform={`translate(${x} ${ly}) rotate(${sway})`}>
            <path
              d={mangoLeaf(h * 0.24, h)}
              fill={j % 2 ? LEAF : LEAF_DARK}
              stroke={look.ink}
              strokeWidth={2 * unit}
            />
            <path
              d={`M 0 ${h * 0.1} L 0 ${h * 0.86}`}
              stroke={look.ink}
              strokeOpacity={0.5}
              strokeWidth={1.4 * unit}
            />
          </g>
        );
      })}
      {Array.from({ length: swags + 1 }, (_, i) => {
        const sway = Math.sin(frame / 30 + i * 1.1) * 3;
        const r = (vertical ? 17 : 11) * unit;
        // the strings at the two ends would hang over the border, so only those between carry flowers below the knot
        const drops = i === 0 || i === swags ? 1 : vertical ? 4 : 2;
        return (
          <g
            key={`m${i}`}
            transform={`translate(${left + step * i} ${y}) rotate(${sway})`}
          >
            {Array.from({ length: drops }, (_, d) => (
              <g key={d} transform={`translate(0 ${d * r * 1.75})`}>
                <Marigold
                  r={r * (1 - d * 0.1)}
                  fill={d % 2 ? PINK : MARIGOLD}
                />
              </g>
            ))}
            {drops > 1 && vertical ? (
              <path
                d={mangoLeaf(r * 0.5, r * 1.8)}
                transform={`translate(0 ${drops * r * 1.62})`}
                fill={LEAF_DARK}
                stroke={look.ink}
                strokeWidth={1.8 * unit}
              />
            ) : null}
          </g>
        );
      })}
    </g>
  );
};

// The border: a pink band of cream four-petalled flowers between ink and gold lines, edged with small green leaves.
const Border = React.memo(
  ({
    width,
    height,
    unit,
  }: {
    width: number;
    height: number;
    unit: number;
  }) => {
    const near = 18 * unit;
    const far = 54 * unit;
    const mid = (near + far) / 2;
    const flower = (x: number, y: number, key: string) => (
      <g key={key} transform={`translate(${x} ${y})`}>
        {[45, 135, 225, 315].map((a) => (
          <ellipse
            key={a}
            rx={4 * unit}
            ry={7.4 * unit}
            cy={-7.6 * unit}
            transform={`rotate(${a})`}
            fill="#fff8ea"
            stroke={look.ink}
            strokeWidth={1.2 * unit}
          />
        ))}
        <circle r={3 * unit} fill={look.accent3} />
      </g>
    );
    const gem = (x: number, y: number, key: string) => (
      <rect
        key={key}
        x={-4 * unit}
        y={-4 * unit}
        width={8 * unit}
        height={8 * unit}
        transform={`translate(${x} ${y}) rotate(45)`}
        fill={look.accent}
      />
    );
    const marks: React.ReactNode[] = [];
    const across = Math.round((width - mid * 2) / (64 * unit));
    const down = Math.round((height - mid * 2) / (64 * unit));
    const sx = (width - mid * 2) / across;
    const sy = (height - mid * 2) / down;
    for (let i = 0; i <= across; i++) {
      const x = mid + sx * i;
      marks.push(flower(x, mid, `t${i}`), flower(x, height - mid, `b${i}`));
      if (i < across) {
        marks.push(
          gem(x + sx / 2, mid, `gt${i}`),
          gem(x + sx / 2, height - mid, `gb${i}`),
        );
      }
    }
    for (let i = 0; i <= down; i++) {
      const y = mid + sy * i;
      if (i > 0 && i < down) {
        marks.push(flower(mid, y, `l${i}`), flower(width - mid, y, `r${i}`));
      }
      if (i < down) {
        marks.push(
          gem(mid, y + sy / 2, `gl${i}`),
          gem(width - mid, y + sy / 2, `gr${i}`),
        );
      }
    }
    // small leaves pointing in from the band
    const edge = far + 3 * unit;
    let leaves = "";
    const leaf = 16 * unit;
    const nx = Math.round((width - edge * 2) / leaf);
    const ny = Math.round((height - edge * 2) / leaf);
    const lx = (width - edge * 2) / nx;
    const ly = (height - edge * 2) / ny;
    const tip = 11 * unit;
    for (let i = 0; i < nx; i++) {
      const x = edge + lx * i;
      leaves += `M ${x} ${edge} Q ${x + lx / 2} ${edge + tip * 2} ${x + lx} ${edge} Z `;
      leaves += `M ${x} ${height - edge} Q ${x + lx / 2} ${height - edge - tip * 2} ${x + lx} ${height - edge} Z `;
    }
    for (let i = 0; i < ny; i++) {
      const y = edge + ly * i;
      leaves += `M ${edge} ${y} Q ${edge + tip * 2} ${y + ly / 2} ${edge} ${y + ly} Z `;
      leaves += `M ${width - edge} ${y} Q ${width - edge - tip * 2} ${y + ly / 2} ${width - edge} ${y + ly} Z `;
    }
    const frame = (inset: number, colour: string, line: number) => (
      <rect
        x={inset}
        y={inset}
        width={width - inset * 2}
        height={height - inset * 2}
        fill="none"
        stroke={colour}
        strokeWidth={line}
      />
    );
    return (
      <AbsoluteFill style={{ willChange: "transform" }}>
        <svg width={width} height={height}>
          {/* plain cloth outside the border, whatever is painted under it */}
          <path
            d={`M 0 0 H ${width} V ${height} H 0 Z M ${near} ${near} V ${height - near} H ${width - near} V ${near} Z`}
            fill={look.ground}
            fillRule="evenodd"
          />
          <path
            d={leaves}
            fill={LEAF}
            stroke={look.ink}
            strokeWidth={1.2 * unit}
            strokeLinejoin="round"
          />
          <path
            d={`M ${near} ${near} H ${width - near} V ${height - near} H ${near} Z M ${far} ${far} V ${height - far} H ${width - far} V ${far} Z`}
            fill={PINK}
            fillRule="evenodd"
          />
          {frame(near, look.ink, 2.4 * unit)}
          {frame(near - 6 * unit, look.accent3, 3 * unit)}
          {frame(far, look.ink, 2.4 * unit)}
          {frame(far + 3 * unit, look.accent3, 3 * unit)}
          {marks}
        </svg>
      </AbsoluteFill>
    );
  },
);
Border.displayName = "Border";

// Where the pond's flowers stand, as [x, y, size] for a few arrangements; on each scene they drift to the next.
const POND: Record<"vertical" | "wide", number[][][]> = {
  vertical: [
    [
      [0.17, 0.925, 190],
      [0.8, 0.945, 220],
      [0.47, 0.955, 140],
    ],
    [
      [0.24, 0.94, 190],
      [0.86, 0.93, 220],
      [0.55, 0.958, 140],
    ],
    [
      [0.14, 0.938, 190],
      [0.74, 0.95, 220],
      [0.4, 0.952, 140],
    ],
  ],
  // a wide frame has no room for water under its captions: only a flower in each corner
  wide: [
    [
      [0.056, 0.966, 130],
      [0.944, 0.966, 140],
    ],
    [
      [0.053, 0.968, 138],
      [0.946, 0.968, 130],
    ],
  ],
};

const Pond: React.FC<Moment> = ({ beat, beatFrame, split, frame }) => {
  const { width, height } = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  const vertical = height > width;
  const change = useChange(beat, beatFrame);
  const [before, after] = turns(vertical ? POND.vertical : POND.wide, beat);
  const top = height - 268 * unit;
  const left = 60 * unit;
  const right = width - left;
  const bottom = height - 58 * unit;
  const wave = (y: number, amp: number, length: number, shift: number) => {
    let d = "";
    for (let x = left - length * 2; x < right + length * 2; x += length) {
      const px = x + (shift % (length * 2));
      d += `${d ? "" : `M ${px.toFixed(1)} ${y}`} q ${length / 2} ${-amp} ${length} 0 q ${length / 2} ${amp} ${length} 0`;
      x += length;
    }
    return d;
  };
  return (
    <g clipPath="url(#fk-inside)">
      {vertical ? (
        <>
          <path
            d={`${wave(top, 18 * unit, 90 * unit, frame * 0.35)} V ${bottom} H ${left - 400} Z`}
            fill={WATER}
          />
          <path
            d={wave(top, 18 * unit, 90 * unit, frame * 0.35)}
            fill="none"
            stroke={look.ink}
            strokeWidth={2.2 * unit}
          />
          {Array.from({ length: 6 }, (_, i) => (
            <path
              key={i}
              d={wave(
                top + (24 + i * 34) * unit,
                (12 - i * 0.6) * unit,
                62 * unit,
                frame * (i % 2 ? -0.3 : 0.3) + i * 31,
              )}
              fill="none"
              stroke={RIPPLE}
              strokeOpacity={0.75}
              strokeWidth={2 * unit}
            />
          ))}
        </>
      ) : null}
      {after.map(([x, y, s], i) => {
        const [bx, by] = before[i];
        const px = between(bx, x, change) * width;
        const py = between(by, y, change) * height;
        const bob = Math.sin(frame / 28 + i * 1.9) * 4 * unit;
        const size = s * unit;
        const open = 0.86 + 0.14 * change + Math.sin(frame / 40 + i) * 0.015;
        // beside a graphic in a wide frame, the video stands where the left flower grows
        const away = !vertical && x < 0.5 ? 1 - split : 1;
        return (
          <g
            key={i}
            transform={`translate(${px} ${py + bob + (1 - away) * size})`}
            opacity={away}
          >
            <g transform={`translate(${-size * 0.62} ${size * 0.1})`}>
              <Pad rx={size * 0.46} turn={-4} />
            </g>
            <g transform={`translate(${size * 0.6} ${size * 0.13})`}>
              <Pad rx={size * 0.38} turn={5} />
            </g>
            {i < 2 ? (
              <g
                transform={`translate(${size * (i ? -0.62 : 0.66)} ${-size * (vertical ? 0.28 : 0.1)}) rotate(${Math.sin(frame / 34 + i * 2) * 3})`}
              >
                <Bud
                  size={size * 0.3}
                  stem={size * (vertical ? 0.42 : 0.24)}
                  lean={size * (i ? -0.08 : 0.08)}
                />
              </g>
            ) : null}
            <Lotus size={size} open={open} />
          </g>
        );
      })}
    </g>
  );
};

// A faint block-printed sprig, repeated over the cloth.
const Cloth = React.memo(({ unit }: { unit: number }) => {
  const step = 150 * unit;
  return (
    <AbsoluteFill style={{ willChange: "transform" }}>
      <AbsoluteFill
        style={{
          opacity: 0.06,
          backgroundImage: `repeating-linear-gradient(0deg, ${look.ink} 0 1px, transparent 1px 4px), repeating-linear-gradient(90deg, ${look.ink} 0 1px, transparent 1px 4px)`,
        }}
      />
      <svg width="100%" height="100%" style={{ opacity: 0.15 }}>
        <defs>
          <pattern
            id="fk-sprig"
            width={step}
            height={step}
            patternUnits="userSpaceOnUse"
          >
            {[
              [step * 0.25, step * 0.25],
              [step * 0.75, step * 0.75],
            ].map(([x, y]) => (
              <g key={x} transform={`translate(${x} ${y})`}>
                {[0, 90, 180, 270].map((a) => (
                  <path
                    key={a}
                    d={petal(5.5 * unit, 13 * unit)}
                    transform={`rotate(${a})`}
                    fill={look.accent}
                  />
                ))}
                {[45, 135, 225, 315].map((a) => (
                  <path
                    key={a}
                    d={petal(2.6 * unit, 10 * unit)}
                    transform={`rotate(${a})`}
                    fill={look.accent2}
                  />
                ))}
              </g>
            ))}
          </pattern>
        </defs>
        <rect width="100%" height="100%" fill="url(#fk-sprig)" />
      </svg>
    </AbsoluteFill>
  );
});
Cloth.displayName = "Cloth";

// The border, the toran and the pond: the backdrop's own, and drawn again over a picture scene's setting to frame it.
const Surround: React.FC<Moment> = (moment) => {
  const { width, height } = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  return (
    <AbsoluteFill>
      <svg width={width} height={height} style={{ position: "absolute" }}>
        <defs>
          <clipPath id="fk-inside">
            <rect
              x={57 * unit}
              y={57 * unit}
              width={width - 114 * unit}
              height={height - 114 * unit}
            />
          </clipPath>
        </defs>
        <Pond {...moment} />
        <Toran frame={moment.frame} />
      </svg>
      <Border width={width} height={height} unit={unit} />
    </AbsoluteFill>
  );
};

const Backdrop: React.FC<BeatProps> = (props) => {
  const frame = useCurrentFrame();
  const { width, height } = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  return (
    <AbsoluteFill style={{ backgroundColor: look.ground, overflow: "hidden" }}>
      <Cloth unit={unit} />
      <Surround {...props} frame={frame} />
      <Grain opacity={0.08} />
    </AbsoluteFill>
  );
};

const gradient = (id: string, base: string, tip: string) => (
  <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stopColor={tip} />
    <stop offset="0.75" stopColor={base} />
  </linearGradient>
);

const Defs: React.FC = () => (
  <>
    {gradient("fk-petal", PALE, PINK)}
    {gradient("fk-petal-pale", "#fff3ec", "#efbcc5")}
    {gradient("fk-petal-deep", PINK, DEEP)}
    {/* a fine ink line around each layer of a picture scene's setting */}
    <filter id="fk-line" x="-5%" y="-5%" width="110%" height="110%">
      <feMorphology
        in="SourceAlpha"
        operator="dilate"
        radius="2"
        result="grown"
      />
      <feFlood floodColor={look.ink} floodOpacity="0.8" />
      <feComposite in2="grown" operator="in" result="line" />
      <feMerge>
        <feMergeNode in="line" />
        <feMergeNode in="SourceGraphic" />
      </feMerge>
    </filter>
  </>
);

// A scalloped arch like a jharokha window around the video: its upper corners are painted wall, with a lotus in each.
const Jharokha: Manner["video"]["Over"] = ({ w, h, u, framed }) => {
  const spring = Math.min(h * 0.42, w * 0.3);
  const top = 12 * u;
  const lobes = 9;
  const point = (k: number): [number, number] => {
    const a = Math.PI - (k / lobes) * Math.PI;
    return [
      w / 2 + Math.cos(a) * (w / 2),
      spring - Math.sin(a) * (spring - top),
    ];
  };
  let arch = `M 0 ${h} L 0 ${spring}`;
  for (let k = 0; k < lobes; k++) {
    const [x1, y1] = point(k);
    const [x2, y2] = point(k + 1);
    const mx = (x1 + x2) / 2;
    const my = (y1 + y2) / 2;
    // each lobe bulges away from the middle of the opening
    const dx = mx - w / 2;
    const dy = my - spring * 1.5;
    const len = Math.hypot(dx, dy) || 1;
    const bulge = Math.hypot(x2 - x1, y2 - y1) * 0.34;
    const cx = Math.min(w, Math.max(0, mx + (dx / len) * bulge));
    arch += ` Q ${cx.toFixed(1)} ${(my + (dy / len) * bulge).toFixed(1)} ${x2.toFixed(1)} ${y2.toFixed(1)}`;
  }
  arch += ` L ${w} ${h} Z`;
  const bloom = Math.min(92 * u, spring * 0.36);
  const lip = 9 * u;
  return (
    <svg
      width={w}
      height={h}
      style={{
        position: "absolute",
        inset: 0,
        overflow: "visible",
        opacity: framed,
      }}
    >
      <path
        d={`M ${-lip} ${-lip} H ${w + lip} V ${h + lip} H ${-lip} Z ${arch}`}
        fill={PALE}
        fillRule="evenodd"
        stroke={look.ink}
        strokeWidth={2 * u}
      />
      <rect
        x={-lip - 6 * u}
        y={-lip - 6 * u}
        width={w + lip * 2 + 12 * u}
        height={h + lip * 2 + 12 * u}
        fill="none"
        stroke={look.accent3}
        strokeWidth={3 * u}
      />
      <path d={arch} fill="none" stroke={look.accent} strokeWidth={10 * u} />
      <path d={arch} fill="none" stroke={look.accent3} strokeWidth={2.4 * u} />
      {[-1, 1].map((side) => (
        <g
          key={side}
          transform={`translate(${w / 2 + side * (w / 2 - bloom * 0.6)} ${bloom * 0.86}) rotate(${side * -42})`}
        >
          <Lotus size={bloom} />
        </g>
      ))}
    </svg>
  );
};

// A cow's face as Pichwai cloths paint it: white, with gold horns, gentle eyes and rows of painted dots.
const Cow: React.FC<{ r: number }> = ({ r }) => {
  const line = Math.max(1.2, r * 0.05);
  const p = (x: number, y: number) => `${x * r} ${y * r}`;
  const sides = [-1, 1];
  const outline = {
    stroke: look.ink,
    strokeWidth: line,
    strokeLinejoin: "round" as const,
  };
  return (
    <g>
      {sides.map((s) => (
        <g key={s}>
          <path
            d={`M ${p(0.1 * s, -0.5)} C ${p(0.34 * s, -0.56)} ${p(0.5 * s, -0.74)} ${p(0.34 * s, -1)} C ${p(0.66 * s, -0.86)} ${p(0.64 * s, -0.5)} ${p(0.34 * s, -0.36)} Z`}
            fill={look.accent3}
            {...outline}
          />
          <path
            d={`M ${p(0.4 * s, -0.36)} C ${p(0.66 * s, -0.5)} ${p(0.98 * s, -0.28)} ${p(0.98 * s, 0.02)} C ${p(0.76 * s, 0.06)} ${p(0.54 * s, -0.02)} ${p(0.42 * s, -0.16)} Z`}
            fill={PINK}
            {...outline}
          />
        </g>
      ))}
      <path
        d={`M ${p(-0.42, -0.4)} C ${p(-0.6, -0.16)} ${p(-0.52, 0.2)} ${p(-0.42, 0.44)} C ${p(-0.4, 0.74)} ${p(-0.2, 0.9)} ${p(0, 0.9)} C ${p(0.2, 0.9)} ${p(0.4, 0.74)} ${p(0.42, 0.44)} C ${p(0.52, 0.2)} ${p(0.6, -0.16)} ${p(0.42, -0.4)} Q ${p(0, -0.66)} ${p(-0.42, -0.4)} Z`}
        fill="#fffaf0"
        {...outline}
      />
      <ellipse
        cx={0}
        cy={0.58 * r}
        rx={0.37 * r}
        ry={0.28 * r}
        fill={PALE}
        stroke={look.ink}
        strokeOpacity={0.45}
        strokeWidth={line * 0.8}
      />
      <path
        d={`M ${p(-0.12, 0.72)} Q ${p(0, 0.8)} ${p(0.12, 0.72)}`}
        fill="none"
        stroke={look.ink}
        strokeWidth={line * 0.8}
        strokeLinecap="round"
      />
      {sides.map((s) => (
        <g key={s}>
          <ellipse
            cx={0.15 * s * r}
            cy={0.53 * r}
            rx={0.05 * r}
            ry={0.035 * r}
            fill={look.accent}
          />
          <ellipse
            cx={0.26 * s * r}
            cy={0.02 * r}
            rx={0.12 * r}
            ry={0.14 * r}
            fill={look.ink}
          />
          <circle
            cx={(0.26 * s + 0.04) * r}
            cy={-0.03 * r}
            r={0.042 * r}
            fill="#ffffff"
          />
          <path
            d={`M ${p(0.12 * s, -0.1)} Q ${p(0.27 * s, -0.24)} ${p(0.43 * s, -0.06)}`}
            fill="none"
            stroke={look.ink}
            strokeWidth={line}
            strokeLinecap="round"
          />
        </g>
      ))}
      {[-0.24, -0.12, 0, 0.12, 0.24].map((x) => (
        <circle
          key={x}
          cx={x * r}
          cy={(-0.36 - 0.07 * Math.cos(x * 6)) * r}
          r={0.04 * r}
          fill={look.accent}
        />
      ))}
      <path
        d={`M ${p(0, -0.3)} Q ${p(0.1, -0.16)} ${p(0, 0)} Q ${p(-0.1, -0.16)} ${p(0, -0.3)} Z`}
        fill={look.accent}
      />
    </g>
  );
};

const Shape: Manner["accents"]["Shape"] = ({ seed, size, colour }) => {
  // a scene's shapes have seeds a fixed odd step apart, so its four medallions are all different
  const kind = seed % 4;
  const line = Math.max(1.4, size * 0.026);
  const r = size * 0.36;
  return (
    <svg
      width={size}
      height={size}
      viewBox={`${-size / 2} ${-size / 2} ${size} ${size}`}
      style={{ overflow: "visible" }}
    >
      <circle
        r={size * 0.47}
        fill={look.ground}
        stroke={look.ink}
        strokeWidth={line}
      />
      <circle
        r={size * 0.43}
        fill="none"
        stroke={look.accent3}
        strokeWidth={line * 1.4}
      />
      {kind === 0 ? (
        <Marigold r={r} fill={colour} />
      ) : kind === 1 ? (
        <g transform={`translate(0 ${size * 0.2})`}>
          <Lotus size={size * 0.72} />
        </g>
      ) : kind === 2 ? (
        <g transform={`translate(0 ${size * 0.02})`}>
          <Cow r={size * 0.36} />
        </g>
      ) : (
        Array.from({ length: 8 }, (_, i) => (
          <path
            key={i}
            d={petal(r * 0.34, r)}
            transform={`rotate(${i * 45})`}
            fill={i % 2 ? colour : PALE}
            stroke={look.ink}
            strokeWidth={line}
          />
        ))
      )}
    </svg>
  );
};

export const folk: Manner = {
  Backdrop,
  Defs,
  strip: {
    ink: look.onAccent,
    hot: "#ffd98a",
    size: 0.84,
    lineHeight: 1.42,
    tilt: "0deg",
    box: (wipe) => {
      const line = (colour: string, at: string, thick: string) =>
        `linear-gradient(${colour}, ${colour}) 0 ${at} / ${wipe}% ${thick} no-repeat`;
      return {
        background: [
          line(look.accent3, "7%", "0.035em"),
          line(look.accent3, "93%", "0.035em"),
          `linear-gradient(${look.accent}, ${look.accent}) 0 0 / ${wipe}% 100% no-repeat`,
        ].join(", "),
        boxDecorationBreak: "clone",
        WebkitBoxDecorationBreak: "clone",
        padding: "0.1em 0.34em 0.14em", // even at both ends, so the line centres
        filter: `drop-shadow(0 5px 5px rgba(66,41,47,0.2))`,
      };
    },
  },
  Sticker: ({ size, colour, mark }) => (
    <Outlined
      edges={[
        [look.ink, Math.max(1.6, size * 0.012)],
        ["#fffaf0", size * 0.03],
      ]}
      cast={{
        y: size * 0.03,
        blur: size * 0.02,
        colour: "rgba(66,41,47,0.32)",
      }}
    >
      {mark(colour, "fill")}
    </Outlined>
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
        backgroundColor: hot ? look.accent : "#fffaf0",
        border: `${Math.max(2, size * 0.028)}px solid ${look.ink}`,
        boxShadow: `inset 0 0 0 ${size * 0.03}px ${hot ? look.accent : "#fffaf0"}, inset 0 0 0 ${size * 0.055}px ${look.accent3}`,
      }}
    >
      {mark(hot ? look.onAccent : look.accent, "fill", size * 0.52)}
    </div>
  ),
  picture: (size) =>
    `drop-shadow(0 ${size * 0.03}px ${size * 0.045}px rgba(66,41,47,0.28))`,
  video: {
    vertical: { side: 92, top: 222, bottom: 40 },
    wide: { side: 84, top: 112, bottom: 70 },
    Over: Jharokha,
  },
  accents: {
    colours: [look.accent, MARIGOLD, DEEP, MARIGOLD],
    Shape,
    slots: {
      vertical: [
        [0.0333, 0.36],
        [0.9667, 0.36],
        [0.0333, 0.64],
        [0.9667, 0.64],
      ],
      wide: [
        [0.01875, 0.33],
        [0.98125, 0.33],
        [0.01875, 0.67],
        [0.98125, 0.67],
      ],
    },
    size: [64, 64],
    spin: 0,
  },
  scenery: {
    land: ["#e6edd2", "#a5c697"],
    water: ["#d9ebe4", "#97c6bd"],
    built: ["#fae6dd", "#e9b9bb"],
    star: look.accent3,
    layer: "url(#fk-line)",
    Front: Surround,
  },
  chip: (u) => ({
    borderRadius: 18 * u,
    color: look.ink,
    backgroundColor: "#fffaf0",
    border: `${2.5 * u}px solid ${look.ink}`,
    boxShadow: `inset 0 0 0 ${3 * u}px #fffaf0, inset 0 0 0 ${5.5 * u}px ${look.accent3}, 0 ${7 * u}px ${14 * u}px rgba(66,41,47,0.2)`,
  }),
  stamp: (u) => ({
    backgroundColor: "rgba(255,250,240,0.86)",
    outline: `${3 * u}px solid ${look.accent3}`,
    outlineOffset: 5 * u,
  }),
};
