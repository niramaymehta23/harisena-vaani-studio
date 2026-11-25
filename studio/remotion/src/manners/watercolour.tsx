import React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import {
  between,
  type BeatProps,
  type Moment,
  rand,
  turns,
  useChange,
  usePassage,
} from "../drawing";
import { LOOKS } from "../looks";
import { type Manner, type Mark, Silhouette, svgUrl, useFilterId } from "./kit";

// Watercolour on cold-press paper: a sky wash, a sun bloom and a meadow painted wet, with loose ink drawn over them.
// Every wash has the darker rim and the grain that pigment leaves as it dries. The washes are painted once and then
// only moved, since their filters are slow.

const look = LOOKS.watercolour;
const SKY = "#9fcbec";
const MEADOW = "#b9d3a0";
const PEACH = "#f6c6a0";
const BUTTER = "#f7dc93";
const ROSE = "#eeb4ad";
const VIOLET = "#c3bfe0";
const LEAF = "#7fa56b";

// A loose blob around a centre, as a smooth closed path.
const blob = (seed: number, rx: number, ry: number, rough = 0.16, n = 11) => {
  const points = Array.from({ length: n }, (_, i) => {
    const a = (i / n) * Math.PI * 2;
    const r = 1 - rough + rand(seed + i * 1.7) * rough * 2;
    return [Math.cos(a) * rx * r, Math.sin(a) * ry * r];
  });
  let d = "";
  points.forEach(([x, y], i) => {
    const [nx, ny] = points[(i + 1) % n];
    const mid = `${((x + nx) / 2).toFixed(1)} ${((y + ny) / 2).toFixed(1)}`;
    d += i ? ` Q ${x.toFixed(1)} ${y.toFixed(1)} ${mid}` : `M ${mid}`;
  });
  const [x0, y0] = points[0];
  const [x1, y1] = points[1];
  return `${d} Q ${x0.toFixed(1)} ${y0.toFixed(1)} ${((x0 + x1) / 2).toFixed(1)} ${((y0 + y1) / 2).toFixed(1)} Z`;
};

// How pigment dries: a wandering edge, a thin darker rim along it, and an uneven, grainy density inside.
const Dried: React.FC<{
  id: string;
  wander: number; // how far the edge strays
  scale: number; // the size of its wobbles: larger is finer
  rim: number; // how wide the dark edge is
  pool?: number; // how much the density varies in large pools
  wet?: number; // blurs the edge, as where a wash met wet paper
  opaque?: boolean; // lays bare paper under the wash, so nothing behind it shows through
  seed?: number;
}> = ({
  id,
  wander,
  scale,
  rim,
  pool = 0.5,
  wet = 0,
  opaque = false,
  seed = 2,
}) => (
  <filter
    id={id}
    x="-15%"
    y="-15%"
    width="130%"
    height="130%"
    colorInterpolationFilters="sRGB"
  >
    <feTurbulence
      type="fractalNoise"
      baseFrequency={scale}
      numOctaves={3}
      seed={seed}
      result="noise"
    />
    <feDisplacementMap
      in="SourceGraphic"
      in2="noise"
      scale={wander}
      xChannelSelector="R"
      yChannelSelector="G"
      result="shape"
    />
    {wet ? (
      <feGaussianBlur in="shape" stdDeviation={wet} result="shape" />
    ) : null}
    {/* pools: large soft patches where the wash is thinner */}
    <feTurbulence
      type="fractalNoise"
      baseFrequency={scale * 0.6}
      numOctaves={3}
      seed={seed + 7}
    />
    <feColorMatrix
      values={`0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  ${-2.2 * pool} 0 0 0 ${1 + 0.85 * pool}`}
      result="pools"
    />
    <feComposite in="shape" in2="pools" operator="in" result="pooled" />
    {/* grain: pigment settling in the paper's tooth */}
    <feTurbulence
      type="fractalNoise"
      baseFrequency={0.9}
      numOctaves={2}
      seed={seed + 3}
    />
    <feColorMatrix
      values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  -0.9 0 0 0 1.28"
      result="tooth"
    />
    <feComposite in="pooled" in2="tooth" operator="in" result="wash" />
    {/* the rim: the shape less a blurred copy of itself, in the wash's own colour laid on twice */}
    <feGaussianBlur in="shape" stdDeviation={rim} result="soft" />
    <feComposite
      in="shape"
      in2="soft"
      operator="arithmetic"
      k2={1}
      k3={-0.95}
      result="edge"
    />
    <feBlend in="edge" in2="edge" mode="multiply" result="rim" />
    <feComposite in="rim" in2="shape" operator="in" result="rimmed" />
    {opaque ? (
      <>
        <feFlood floodColor="#fffdf7" />
        <feComposite in2="shape" operator="in" result="paper" />
      </>
    ) : null}
    <feMerge>
      {opaque ? <feMergeNode in="paper" /> : null}
      <feMergeNode in="wash" />
      <feMergeNode in="rimmed" />
    </feMerge>
  </filter>
);

// The sheet: cream with the soft bumps of cold-press paper.
const Sheet = React.memo(() => (
  <AbsoluteFill
    style={{ backgroundColor: look.ground, willChange: "transform" }}
  >
    <svg width="100%" height="100%" style={{ opacity: 0.5 }}>
      <filter id="wc-sheet">
        <feTurbulence
          type="fractalNoise"
          baseFrequency="0.05"
          numOctaves={4}
          seed={11}
          result="bumps"
        />
        <feDiffuseLighting
          in="bumps"
          lightingColor="#fffdf6"
          surfaceScale={1.1}
          diffuseConstant={1}
        >
          <feDistantLight azimuth={225} elevation={62} />
        </feDiffuseLighting>
        <feColorMatrix values="1 0 0 0 0.02  0 1 0 0 0.02  0 0 1 0 0.02  -2.1 0 0 0 2.02" />
      </filter>
      <rect width="100%" height="100%" filter="url(#wc-sheet)" />
    </svg>
  </AbsoluteFill>
));
Sheet.displayName = "Sheet";

// One wash, painted once in its own layer; the caller moves it. The sun is a round bloom that fades into wet paper.
const Wash = React.memo(
  ({
    seed,
    colour,
    w,
    h,
    opacity,
    sun,
  }: {
    seed: number;
    colour: string;
    w: number;
    h: number;
    opacity: number;
    sun: boolean;
  }) => (
    <svg
      width={w}
      height={h}
      viewBox={`${-w / 2} ${-h / 2} ${w} ${h}`}
      style={{ overflow: "visible", display: "block" }}
    >
      {sun ? (
        <>
          <radialGradient id="wc-sun">
            <stop offset="0%" stopColor="#f3c65a" stopOpacity={0.95} />
            <stop offset="34%" stopColor={BUTTER} stopOpacity={0.85} />
            <stop offset="64%" stopColor={PEACH} stopOpacity={0.5} />
            <stop offset="100%" stopColor={PEACH} stopOpacity={0} />
          </radialGradient>
          <ellipse
            rx={w / 2}
            ry={h / 2}
            fill="url(#wc-sun)"
            filter="url(#wc-wet)"
            opacity={opacity}
          />
          <path
            d={blob(seed, w * 0.115, w * 0.112, 0.06)}
            fill="#f5c661"
            filter="url(#wc-shape)"
          />
        </>
      ) : (
        <path
          d={blob(seed, w / 2, h / 2)}
          fill={colour}
          filter="url(#wc-wash)"
          opacity={opacity}
        />
      )}
    </svg>
  ),
);
Wash.displayName = "Wash";

type Bloom = [x: number, y: number, rx: number, ry: number, colour: string];

// Where each bloom of colour sits, as shares of the frame, in a few arrangements it drifts between. The last is the sun.
const SUN = 4;
const BLOOMS: Record<"vertical" | "wide", Bloom[][]> = {
  vertical: [
    [
      [0.2, 0.02, 0.62, 0.105, SKY],
      [0.86, 0.035, 0.42, 0.085, SKY],
      [0.12, 0.98, 0.62, 0.135, MEADOW],
      [0.82, 1.0, 0.6, 0.125, MEADOW],
      [0.17, 0.115, 0.22, 0.124, BUTTER],
    ],
    [
      [0.78, 0.02, 0.62, 0.105, SKY],
      [0.1, 0.035, 0.42, 0.085, SKY],
      [0.24, 1.0, 0.62, 0.135, MEADOW],
      [0.92, 0.985, 0.6, 0.125, MEADOW],
      [0.84, 0.118, 0.22, 0.124, BUTTER],
    ],
    [
      [0.3, 0.015, 0.62, 0.105, SKY],
      [0.96, 0.03, 0.42, 0.085, SKY],
      [0.06, 0.99, 0.62, 0.135, MEADOW],
      [0.7, 1.0, 0.6, 0.125, MEADOW],
      [0.9, 0.112, 0.22, 0.124, BUTTER],
    ],
  ],
  wide: [
    [
      [0.16, 0.0, 0.36, 0.13, SKY],
      [0.76, 0.0, 0.34, 0.11, SKY],
      [0.04, 1.05, 0.24, 0.15, MEADOW],
      [0.95, 1.06, 0.26, 0.16, MEADOW],
      [0.075, 0.12, 0.12, 0.21, BUTTER],
    ],
    [
      [0.8, 0.0, 0.36, 0.13, SKY],
      [0.2, 0.0, 0.34, 0.11, SKY],
      [0.07, 1.06, 0.24, 0.15, MEADOW],
      [0.98, 1.05, 0.26, 0.16, MEADOW],
      [0.925, 0.12, 0.12, 0.21, BUTTER],
    ],
  ],
};

const Washes: React.FC<BeatProps> = (moment) => {
  const { beat, beatFrame } = moment;
  const { width, height } = useVideoConfig();
  const frame = useCurrentFrame();
  const vertical = height > width;
  const change = useChange(beat, beatFrame);
  const [before, after] = turns(vertical ? BLOOMS.vertical : BLOOMS.wide, beat);
  const sun = usePassage(before[SUN][0], after[SUN][0], moment);
  return (
    <AbsoluteFill style={{ mixBlendMode: "multiply" }}>
      {after.map(([x, y, rx, ry, colour], i) => {
        const [bx, by] = before[i];
        const at = i === SUN ? sun.at : change;
        const px = between(bx, x, at) * width;
        const py = between(by, y, at) * height;
        const breathe = 1 + Math.sin(frame / 50 + i * 1.4) * 0.012;
        const w = rx * width * 2;
        const h = ry * height * 2;
        return (
          <div
            key={i}
            style={{
              position: "absolute",
              left: -w / 2,
              top: -h / 2,
              willChange: "transform",
              transform: `translate(${px}px, ${py}px) scale(${breathe})`,
              opacity: i === SUN ? sun.shown : 1,
            }}
          >
            <Wash
              seed={i * 13 + 3}
              colour={colour}
              w={w}
              h={h}
              sun={i === SUN}
              opacity={[0.72, 0.5, 0.7, 0.62, 0.95][i]}
            />
          </div>
        );
      })}
    </AbsoluteFill>
  );
};

// A tuft of grass in a few quick strokes, some with a dab of flower at the tip.
const GREENS = ["#7fa56b", "#5f9070", "#a0bd7a", "#6f9b5e"];

const Tuft: React.FC<{
  x: number;
  y: number;
  size: number;
  seed: number;
  sway: number;
}> = ({ x, y, size, seed, sway }) => (
  <g transform={`translate(${x} ${y})`}>
    {Array.from({ length: 8 }, (_, i) => {
      const lean = (i - 3.5) * 0.13 + (rand(seed + i) - 0.5) * 0.24 + sway;
      const tall = size * (0.5 + rand(seed + i + 9) * 0.6);
      const tx = Math.sin(lean) * tall;
      const ty = -Math.cos(lean) * tall;
      const bx = (i - 3.5) * size * 0.075;
      const pen = i % 4 === 1;
      const thick = size * 0.03;
      const flower = rand(seed + i * 3.1) > 0.74;
      return (
        <g key={i}>
          {pen ? (
            <path
              d={`M ${bx} 0 Q ${bx + tx * 0.2} ${ty * 0.6} ${bx + tx} ${ty}`}
              fill="none"
              stroke={look.ink}
              strokeOpacity={0.6}
              strokeWidth={size * 0.012}
              strokeLinecap="round"
            />
          ) : (
            <path
              d={`M ${bx - thick} 0 Q ${bx + tx * 0.16 - thick} ${ty * 0.6} ${bx + tx} ${ty} Q ${bx + tx * 0.3 + thick} ${ty * 0.55} ${bx + thick} 0 Z`}
              fill={GREENS[Math.floor(rand(seed + i * 5) * 4)]}
              opacity={0.72 + rand(seed + i) * 0.2}
            />
          )}
          {flower ? (
            <g transform={`translate(${bx + tx} ${ty})`} opacity={0.88}>
              {[0, 1, 2, 3, 4].map((k) => (
                <path
                  key={k}
                  d={blob(seed + i + k, size * 0.042, size * 0.034, 0.2, 7)}
                  transform={`rotate(${k * 72 + seed * 9}) translate(${size * 0.045} 0)`}
                  fill={[look.accent, "#e7a94c", "#a996cc"][(seed + i) % 3]}
                />
              ))}
              <circle r={size * 0.02} fill={BUTTER} />
            </g>
          ) : null}
        </g>
      );
    })}
  </g>
);

// A paper kite leaning on the wind, its ribboned tail streaming behind and its thread running off the frame.
const Kite: React.FC<{
  x: number;
  y: number;
  size: number;
  frame: number;
  right: number; // how far it has come to the frame's right side, which its thread then runs off, 0 to 1
}> = ({ x, y, size, frame, right }) => {
  const { width } = useVideoConfig();
  const turn = Math.sin(frame / 34) * 5 + between(58, -58, right);
  const s = size / 2;
  const tail = Array.from({ length: 7 }, (_, i) => {
    const t = (i + 1) / 7;
    return [
      Math.sin(frame / 12 - i * 0.9) * size * 0.1 * t,
      s + t * size * 0.95,
    ];
  });
  return (
    <g transform={`translate(${x} ${y})`}>
      {[
        [x, 1 - right],
        [width - x, right],
      ].map(([reach, shown], i) => {
        const side = i ? 1 : -1;
        return shown > 0 ? (
          <path
            key={side}
            d={`M 0 0 Q ${side * reach * 0.45} ${size * 0.62} ${side * (reach + size)} ${size * 0.34}`}
            fill="none"
            stroke={look.ink}
            strokeOpacity={0.35 * shown}
            strokeWidth={size * 0.012}
          />
        ) : null;
      })}
      <g transform={`rotate(${turn})`}>
        <path
          d={`M 0 ${s} ${tail.map(([tx, ty]) => `L ${tx.toFixed(1)} ${ty.toFixed(1)}`).join(" ")}`}
          fill="none"
          stroke={look.ink}
          strokeOpacity={0.6}
          strokeWidth={size * 0.014}
        />
        {tail.map(([tx, ty], i) =>
          i % 2 ? (
            <path
              key={i}
              d={`M ${tx} ${ty} l ${-size * 0.09} ${-size * 0.045} l 0 ${size * 0.09} Z M ${tx} ${ty} l ${size * 0.09} ${-size * 0.045} l 0 ${size * 0.09} Z`}
              fill={i % 4 === 1 ? look.accent2 : look.accent3}
              opacity={0.9}
            />
          ) : null,
        )}
        <g filter="url(#wc-small)">
          <path
            d={`M 0 ${-s} L ${s * 0.82} 0 L 0 0 Z`}
            fill={look.accent}
            opacity={0.9}
          />
          <path d={`M 0 ${-s} L ${-s * 0.82} 0 L 0 0 Z`} fill={look.accent3} />
          <path d={`M 0 ${s} L ${s * 0.82} 0 L 0 0 Z`} fill={look.accent3} />
          <path
            d={`M 0 ${s} L ${-s * 0.82} 0 L 0 0 Z`}
            fill={look.accent2}
            opacity={0.9}
          />
        </g>
        <path
          d={`M 0 ${-s} L ${s * 0.82} 0 L 0 ${s} L ${-s * 0.82} 0 Z M 0 ${-s} L 0 ${s} M ${-s * 0.82} 0 L ${s * 0.82} 0`}
          fill="none"
          stroke={look.ink}
          strokeOpacity={0.8}
          strokeWidth={size * 0.016}
          strokeLinejoin="round"
        />
      </g>
    </g>
  );
};

// Far birds, each two strokes of a pen.
const Birds: React.FC<{
  x: number;
  y: number;
  size: number;
  frame: number;
}> = ({ x, y, size, frame }) => (
  <g
    fill="none"
    stroke={look.ink}
    strokeOpacity={0.72}
    strokeWidth={size * 0.07}
    strokeLinecap="round"
  >
    {[
      [0, 0, 1],
      [1.5, -0.5, 0.75],
      [2.5, 0.15, 0.6],
    ].map(([dx, dy, k], i) => {
      const lift = Math.sin(frame / 7 + i * 1.6) * 0.16;
      const s = size * k;
      return (
        <path
          key={i}
          d={`M ${-s * 0.5} ${-s * (0.2 + lift)} Q ${-s * 0.18} ${-s * 0.24} 0 0 Q ${s * 0.18} ${-s * 0.24} ${s * 0.5} ${-s * (0.2 + lift)}`}
          transform={`translate(${x + dx * size} ${y + dy * size})`}
        />
      );
    })}
  </g>
);

// Where the kite flies, and the birds across from it, on each scene.
const FLIGHT = {
  vertical: [
    [0.79, 0.07, 0.42],
    [0.2, 0.068, 0.5],
    [0.5, 0.062, 0.16],
  ],
  wide: [
    [0.92, 0.12, 0.26],
    [0.064, 0.105, 0.66],
  ],
};

// Everything drawn with a fine brush: the backdrop's own, and drawn again over a picture scene's setting.
const Drawn: React.FC<Moment> = ({ frame, ...moment }) => {
  const { beat, beatFrame, split } = moment;
  const { width, height } = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  const vertical = height > width;
  const change = useChange(beat, beatFrame);
  const [before, after] = turns(vertical ? FLIGHT.vertical : FLIGHT.wide, beat);
  const { at, right, shown } = usePassage(before[0], after[0], moment);
  const kx = between(before[0], after[0], at) * width;
  // over the video of a Short's split scene there is less sky
  const ky =
    (between(before[1], after[1], at) - (vertical ? 0.022 * split : 0)) *
      height +
    Math.sin(frame / 22) * 8 * unit;
  const tufts = vertical
    ? [0.03, 0.13, 0.24, 0.37, 0.5, 0.63, 0.76, 0.87, 0.97]
    : [0.012, 0.045, 0.08, 0.92, 0.955, 0.988];
  return (
    <svg
      width={width}
      height={height}
      style={{ position: "absolute", inset: 0 }}
    >
      <Birds
        x={
          between(before[2], after[2], change) * width +
          Math.sin(frame / 60) * 26 * unit
        }
        y={(vertical ? 104 : 54) * unit}
        size={(vertical ? 34 : 24) * unit}
        frame={frame}
      />
      <g opacity={shown}>
        <Kite
          x={kx}
          y={ky}
          size={(vertical ? 130 : 96) * unit}
          frame={frame}
          right={right}
        />
      </g>
      {tufts.map((t, i) => (
        <Tuft
          key={t}
          x={t * width}
          y={height + (vertical ? 2 : 8) * unit}
          size={(vertical ? 170 + rand(i) * 100 : 96 + rand(i) * 50) * unit}
          seed={i * 17 + 4}
          sway={Math.sin(frame / 26 + i * 0.8) * 0.06}
        />
      ))}
    </svg>
  );
};

const Backdrop: React.FC<BeatProps> = (props) => (
  <AbsoluteFill>
    <Sheet />
    <Washes {...props} />
    <Drawn {...props} frame={useCurrentFrame()} />
  </AbsoluteFill>
);

const Defs: React.FC = () => (
  <>
    <Dried id="wc-wash" wander={120} scale={0.0045} rim={7} pool={0.6} />
    <Dried
      id="wc-wet"
      wander={70}
      scale={0.006}
      rim={1}
      pool={0.35}
      wet={10}
      seed={5}
    />
    <Dried id="wc-line" wander={20} scale={0.012} rim={3} pool={0.5} seed={6} />
    <Dried id="wc-small" wander={9} scale={0.03} rim={3} pool={0.35} seed={8} />
    <Dried
      id="wc-shape"
      wander={18}
      scale={0.022}
      rim={3}
      pool={0.5}
      seed={4}
    />
    <Dried
      id="wc-land"
      wander={34}
      scale={0.009}
      rim={5}
      pool={0.45}
      opaque
      seed={6}
    />
  </>
);

// A loaded brush drawn across behind one line of words: wet and full where it starts, dry and streaked where it lifts.
// The drawing is stretched over the line, so its streaks run along it.
const swash = svgUrl(
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 100" preserveAspectRatio="none" width="600" height="100">
    <filter id="d" x="-5%" y="-10%" width="110%" height="120%">
      <feTurbulence type="fractalNoise" baseFrequency="0.012 0.05" numOctaves="3" seed="3" result="n"/>
      <feDisplacementMap in="SourceGraphic" in2="n" scale="9" xChannelSelector="R" yChannelSelector="G" result="s"/>
      <feTurbulence type="fractalNoise" baseFrequency="0.006 0.09" numOctaves="3" seed="9"/>
      <feColorMatrix values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  -1.5 0 0 0 1.55" result="p"/>
      <feComposite in="s" in2="p" operator="in" result="w"/>
      <feGaussianBlur in="s" stdDeviation="2.4" result="b"/>
      <feComposite in="s" in2="b" operator="arithmetic" k2="1" k3="-0.95" result="e"/>
      <feBlend in="e" in2="e" mode="multiply" result="r"/>
      <feMerge><feMergeNode in="w"/><feMergeNode in="r"/></feMerge>
    </filter>
    <g filter="url(#d)" fill="#f6d580">
      <path d="M 14 24 C 8 14 30 9 60 10 C 160 5 300 11 430 8 C 490 7 540 9 566 11 C 588 12 592 17 580 20 L 548 22 C 572 23 594 26 596 31 C 590 35 566 35 540 36 C 566 37 590 41 592 46 C 586 50 570 50 548 51 C 576 52 598 56 597 62 C 592 67 566 66 542 66 C 566 67 588 70 588 76 C 584 82 560 85 530 86 C 400 91 250 88 110 92 C 60 94 22 94 14 84 C 4 78 8 70 12 62 C 4 54 6 42 12 36 C 8 32 10 28 14 24 Z"/>
    </g>
  </svg>`.replace(/\n\s*/g, " "),
);

// A sticker is pen over a wash that doesn't quite keep inside the lines.
const Painted: React.FC<{
  size: number;
  colour: string;
  mark: Mark;
}> = ({ size, colour, mark }) => {
  const id = useFilterId();
  return (
    <div
      style={{ position: "relative", width: size, height: size, lineHeight: 0 }}
    >
      <svg width={0} height={0} style={{ position: "absolute" }}>
        <Silhouette id={`${id}-whole`} size={size} />
        <Dried
          id={id}
          wander={size * 0.075}
          scale={3.6 / size}
          rim={Math.max(1.4, size * 0.014)}
          pool={0.62}
          opaque
          seed={4}
        />
      </svg>
      <div
        style={{
          position: "absolute",
          inset: 0,
          filter: `url(#${id}-whole) url(#${id})`,
          translate: `${size * 0.022}px ${size * 0.02}px`,
        }}
      >
        {mark(colour, "duotone")}
      </div>
      <div style={{ position: "absolute", inset: 0 }}>
        {mark(look.ink, size > 110 ? "thin" : "light")}
      </div>
    </div>
  );
};

const SHAPES = ["blob", "splatter", "dabs", "sprig"] as const;

const Shape: Manner["accents"]["Shape"] = ({ seed, size, colour }) => {
  const kind = SHAPES[seed % SHAPES.length];
  const r = size / 2;
  let body: React.ReactNode;
  if (kind === "blob") {
    body = <path d={blob(seed, r * 0.86, r * 0.74, 0.2)} fill={colour} />;
  } else if (kind === "splatter") {
    body = (
      <>
        <path d={blob(seed, r * 0.42, r * 0.38, 0.24, 9)} fill={colour} />
        {Array.from({ length: 9 }, (_, i) => {
          const a = rand(seed + i) * Math.PI * 2;
          const d = r * (0.5 + rand(seed + i + 20) * 0.5);
          return (
            <circle
              key={i}
              cx={Math.cos(a) * d}
              cy={Math.sin(a) * d}
              r={r * (0.04 + rand(seed + i + 40) * 0.11)}
              fill={colour}
            />
          );
        })}
      </>
    );
  } else if (kind === "dabs") {
    body = [-1, 0, 1].map((i) => (
      <path
        key={i}
        d={blob(seed + i, r * 0.62, r * 0.15, 0.22, 9)}
        transform={`translate(${i * r * 0.1} ${i * r * 0.46}) rotate(-14)`}
        fill={colour}
      />
    ));
  } else {
    body = (
      <>
        {Array.from({ length: 7 }, (_, i) => {
          const t = i / 6;
          const y = r * (0.86 - t * 1.6);
          const side = i % 2 ? 1 : -1;
          return (
            <path
              key={i}
              d={blob(seed + i, r * 0.27, r * 0.13, 0.16, 8)}
              transform={`translate(${side * r * 0.24 * (1 - t * 0.5)} ${y}) rotate(${side * -32})`}
              fill={i % 3 ? LEAF : colour}
            />
          );
        })}
      </>
    );
  }
  return (
    <svg
      width={size}
      height={size}
      viewBox={`${-r} ${-r} ${size} ${size}`}
      style={{ overflow: "visible" }}
    >
      <g filter="url(#wc-shape)" opacity={0.9}>
        {body}
      </g>
      {kind === "sprig" ? (
        <path
          d={`M 0 ${r * 0.95} Q ${r * 0.1} 0 ${-r * 0.02} ${-r * 0.78}`}
          fill="none"
          stroke={look.ink}
          strokeOpacity={0.75}
          strokeWidth={Math.max(1.4, size * 0.016)}
          strokeLinecap="round"
        />
      ) : null}
    </svg>
  );
};

// The video's edge as a brush left it: a mask whose edge wanders by `amount`.
const loose = (amount: number) =>
  svgUrl(
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 600" preserveAspectRatio="none"><filter id="l" x="-5%" y="-5%" width="110%" height="110%"><feTurbulence type="fractalNoise" baseFrequency="0.011" numOctaves="4" seed="6"/><feDisplacementMap in="SourceGraphic" scale="${(amount * 2.6).toFixed(1)}" xChannelSelector="R" yChannelSelector="G"/></filter><rect x="${amount}" y="${amount}" width="${1000 - amount * 2}" height="${600 - amount * 2}" rx="${amount}" filter="url(#l)"/></svg>`,
  );

// A line of colour brushed loosely round the video.
const Brushed = React.memo(
  ({
    w,
    h,
    u,
    framed,
  }: {
    w: number;
    h: number;
    u: number;
    framed: number;
  }) => (
    <svg
      width={w}
      height={h}
      style={{
        overflow: "visible",
        display: "block",
        opacity: framed,
        willChange: "transform",
      }}
    >
      <rect
        x={3 * u}
        y={3 * u}
        width={w - 6 * u}
        height={h - 6 * u}
        rx={10 * u}
        fill="none"
        stroke={BUTTER}
        strokeWidth={13 * u}
        filter="url(#wc-line)"
      />
    </svg>
  ),
);
Brushed.displayName = "Brushed";

export const watercolour: Manner = {
  Backdrop,
  Defs,
  strip: {
    ink: look.ink,
    hot: "#a8392a",
    size: 0.88,
    lineHeight: 1.36,
    tilt: "-1deg",
    box: (wipe) => ({
      background: `${swash} 0 50% / ${wipe}% 100% no-repeat`,
      boxDecorationBreak: "clone",
      WebkitBoxDecorationBreak: "clone",
      padding: "0.06em 0.1em 0.12em 0.24em",
    }),
  },
  Sticker: ({ size, colour, mark }) => (
    <Painted size={size} colour={colour} mark={mark} />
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
        <path
          d={blob(size, size * 0.5, size * 0.48, 0.07)}
          fill={hot ? look.accent : SKY}
          opacity={hot ? 0.92 : 0.8}
          filter="url(#wc-shape)"
        />
      </svg>
      <div style={{ position: "relative", lineHeight: 0 }}>
        {mark(
          hot ? look.onAccent : look.ink,
          hot ? "fill" : "regular",
          size * 0.54,
        )}
      </div>
    </div>
  ),
  picture: (size) =>
    `drop-shadow(0 ${size * 0.02}px ${size * 0.035}px rgba(47,58,74,0.22))`,
  video: {
    vertical: { side: 48, top: 196, bottom: 24 },
    wide: { side: 64, top: 92, bottom: 56 },
    frame: (u, framed) => ({
      backgroundColor: "transparent",
      maskImage: loose(11 * framed),
      maskSize: "100% 100%",
    }),
    Over: Brushed,
  },
  accents: {
    colours: [SKY, look.accent3, ROSE, VIOLET],
    Shape,
    slots: {
      vertical: [
        [0.012, 0.3],
        [0.988, 0.37],
        [0.012, 0.62],
        [0.988, 0.65],
      ],
      wide: [
        [0.018, 0.42],
        [0.982, 0.46],
        [0.982, 0.74],
      ],
    },
    size: [84, 116],
    spin: 0.5,
  },
  scenery: {
    land: ["#dfe9cf", "#9dbd86"],
    water: ["#d6e8f4", "#8fbbdc"],
    built: ["#f3e1d6", "#dfa792"],
    star: look.accent3,
    cloud: "#d5e7f4",
    layer: "url(#wc-land)",
    Front: Drawn,
  },
  chip: (u, i) => ({
    borderRadius: `${26 * u}px ${14 * u}px ${30 * u}px ${12 * u}px / ${14 * u}px ${28 * u}px ${12 * u}px ${26 * u}px`,
    color: look.ink,
    backgroundColor: ["#fffdf7", "#f1f7fb", "#fff6e3"][i % 3],
    border: `${2 * u}px solid ${look.ink}`,
    boxShadow: `0 ${6 * u}px ${12 * u}px rgba(47,58,74,0.14)`,
  }),
  stamp: () => ({ backgroundColor: "rgba(255,253,247,0.82)" }),
};
