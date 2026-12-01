import React from "react";
import {
  AbsoluteFill,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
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
import { type Manner, type Mark, useFilterId } from "./kit";

// Modelled in clay and lit from the upper left: puffy clouds, a butter sun and round hills, which move on twos, as clay
// is shot a frame at a time.

const look = LOOKS.clay;
const CORAL = "#ef7f63";
const MINT = look.accent2;
const BUTTER = look.accent3;
const LILAC = "#c9b8e8";
const CREAM = "#fff6ec";
const SKY = "#dceef6";

// Clay is posed on every second frame, not smoothly; only a move into or out of a split glides with the video.
const onTwos = (frame: number) => Math.floor(frame / 2) * 2;

// Lights a flat shape as if it were a soft lump: its blurred outline is the relief. The shaded side keeps a warm light
// of its own, so nothing turns grey, and the top left gets a dull shine.
const Clay: React.FC<{
  id: string;
  puff: number; // how far the rounding reaches in from the edge
  shine?: number;
  cast?: number; // the size of its shadow
}> = ({ id, puff, shine = 0.3, cast = puff * 0.7 }) => (
  <filter
    id={id}
    x="-25%"
    y="-25%"
    width="150%"
    height="150%"
    colorInterpolationFilters="sRGB"
  >
    <feGaussianBlur in="SourceAlpha" stdDeviation={puff} result="soft" />
    <feDiffuseLighting
      in="soft"
      surfaceScale={puff * 1.05}
      diffuseConstant={1.18}
      lightingColor="#ffffff"
      result="key"
    >
      <feDistantLight azimuth={233} elevation={58} />
    </feDiffuseLighting>
    <feFlood floodColor="#f3dfe0" result="warm" />
    <feComposite
      in="key"
      in2="warm"
      operator="arithmetic"
      k2={0.46}
      k3={0.62}
      result="lit"
    />
    <feComposite
      in="lit"
      in2="SourceGraphic"
      operator="arithmetic"
      k1={1}
      result="body"
    />
    <feSpecularLighting
      in="soft"
      surfaceScale={puff * 0.8}
      specularConstant={shine}
      specularExponent={16}
      lightingColor="#ffffff"
      result="light"
    >
      <feDistantLight azimuth={233} elevation={48} />
    </feSpecularLighting>
    <feComposite in="light" in2="SourceAlpha" operator="in" result="shine" />
    <feGaussianBlur in="SourceAlpha" stdDeviation={cast} />
    <feOffset dx={cast * 0.5} dy={cast * 0.9} result="under" />
    <feFlood floodColor={look.ink} floodOpacity={0.2} />
    <feComposite in2="under" operator="in" result="cast" />
    <feMerge>
      <feMergeNode in="cast" />
      <feMergeNode in="body" />
      <feMergeNode in="shine" />
    </feMerge>
  </filter>
);

const Studio = React.memo(() => (
  <AbsoluteFill
    style={{
      backgroundColor: look.ground,
      backgroundImage:
        "radial-gradient(ellipse 90% 60% at 42% 34%, #fff9f2 0%, rgba(255,249,242,0) 100%)",
      willChange: "transform",
    }}
  />
));
Studio.displayName = "Studio";

const Cloud = React.memo(({ w, colour }: { w: number; colour: string }) => (
  <svg
    width={w}
    height={w * 0.5}
    viewBox="0 0 200 100"
    style={{ display: "block", overflow: "visible" }}
  >
    <g filter="url(#cl-puff)" fill={colour}>
      <rect x={10} y={52} width={180} height={44} rx={22} />
      <circle cx={62} cy={50} r={34} />
      <circle cx={112} cy={42} r={42} />
      <circle cx={152} cy={60} r={28} />
    </g>
  </svg>
));
Cloud.displayName = "Cloud";

const Sun = React.memo(({ r }: { r: number }) => (
  <svg
    width={r * 2}
    height={r * 2}
    viewBox="-100 -100 200 200"
    style={{ display: "block", overflow: "visible" }}
  >
    <radialGradient id="cl-sun" cx="0.37" cy="0.32" r="0.72">
      <stop offset="0" stopColor="#fff3c4" />
      <stop offset="0.42" stopColor={BUTTER} />
      <stop offset="0.8" stopColor="#efb452" />
      <stop offset="1" stopColor="#df9c45" />
    </radialGradient>
    <circle r={100} fill="url(#cl-sun)" filter="url(#cl-cast)" />
  </svg>
));
Sun.displayName = "Sun";

const Rays = React.memo(({ r }: { r: number }) => (
  <svg
    width={r * 2}
    height={r * 2}
    viewBox="-100 -100 200 200"
    style={{ display: "block", overflow: "visible" }}
  >
    <g fill="#f5b65c" filter="url(#cl-small)">
      {Array.from({ length: 11 }, (_, i) => (
        <rect
          key={i}
          x={-13}
          y={-162}
          width={26}
          height={i % 2 ? 36 : 44}
          rx={13}
          transform={`rotate(${(i * 360) / 11})`}
        />
      ))}
    </g>
  </svg>
));
Rays.displayName = "Rays";

// A round hill's outline across `w`, from a few humps of different heights.
const hill = (w: number, h: number, humps: number[]) => {
  const step = w / humps.length;
  let d = `M ${-step} ${h + 80} L ${-step} ${h * 0.6}`;
  humps.forEach((top, i) => {
    const x = i * step;
    d += ` C ${x - step * 0.2} ${h * 0.6} ${x + step * 0.1} ${h * top} ${x + step * 0.5} ${h * top} S ${x + step * 1.1} ${h * 0.6} ${x + step} ${h * 0.56}`;
  });
  return `${d} L ${w + step} ${h * 0.6} L ${w + step} ${h + 80} Z`;
};

const Hills = React.memo(
  ({
    w,
    h,
    humps,
    colour,
  }: {
    w: number;
    h: number;
    humps: number[];
    colour: string;
  }) => {
    const id = useFilterId();
    return (
      <svg
        width={w}
        height={h}
        viewBox={`0 0 ${w} ${h}`}
        style={{ display: "block", overflow: "visible" }}
      >
        <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={colour} />
          <stop
            offset="1"
            stopColor={`color-mix(in srgb, ${colour} 80%, ${CORAL})`}
          />
        </linearGradient>
        <path
          d={hill(w, h, humps)}
          fill={`url(#${id})`}
          filter="url(#cl-hill)"
        />
      </svg>
    );
  },
);
Hills.displayName = "Hills";

// A clay tree or flower, standing on its base point in a 100 by 160 box.
const Tree = React.memo(({ h, colour }: { h: number; colour: string }) => (
  <svg
    width={h * 0.66}
    height={h}
    viewBox="-53 -160 106 160"
    style={{ display: "block", overflow: "visible" }}
  >
    <rect
      x={-9}
      y={-70}
      width={18}
      height={76}
      rx={9}
      fill="#d39a73"
      filter="url(#cl-tiny)"
    />
    <g fill={colour} filter="url(#cl-small)">
      <circle cx={-20} cy={-82} r={30} />
      <circle cx={22} cy={-84} r={28} />
      <circle cx={0} cy={-118} r={34} />
    </g>
  </svg>
));
Tree.displayName = "Tree";

const Flower = React.memo(({ h, colour }: { h: number; colour: string }) => (
  <svg
    width={h * 0.66}
    height={h}
    viewBox="-53 -160 106 160"
    style={{ display: "block", overflow: "visible" }}
  >
    <g fill="#8fcfa9" filter="url(#cl-tiny)">
      <rect x={-6} y={-96} width={12} height={102} rx={6} />
      <ellipse
        cx={22}
        cy={-34}
        rx={22}
        ry={10}
        transform="rotate(-28 22 -34)"
      />
      <ellipse
        cx={-20}
        cy={-20}
        rx={20}
        ry={9}
        transform="rotate(30 -20 -20)"
      />
    </g>
    <g fill={colour} filter="url(#cl-small)">
      {[0, 1, 2, 3, 4].map((i) => (
        <circle
          key={i}
          r={22}
          cx={Math.sin((i * Math.PI * 2) / 5) * 27}
          cy={-116 - Math.cos((i * Math.PI * 2) / 5) * 27}
        />
      ))}
    </g>
    <circle cy={-116} r={17} fill={BUTTER} filter="url(#cl-tiny)" />
  </svg>
));
Flower.displayName = "Flower";

type Plant = [
  x: number,
  y: number,
  h: number,
  kind: "tree" | "flower",
  colour: string,
];

const PLANTS: Record<"vertical" | "wide", Plant[]> = {
  vertical: [
    [0.11, 0.925, 190, "tree", "#7cc9a9"],
    [0.27, 0.955, 120, "flower", CORAL],
    [0.47, 0.945, 150, "tree", "#a6d98f"],
    [0.64, 0.96, 112, "flower", LILAC],
    [0.82, 0.93, 200, "tree", "#7cc9a9"],
    [0.94, 0.965, 116, "flower", "#f6b3c0"],
  ],
  wide: [
    [0.032, 0.965, 150, "tree", "#7cc9a9"],
    [0.082, 0.985, 92, "flower", CORAL],
    [0.92, 0.985, 92, "flower", LILAC],
    [0.968, 0.965, 150, "tree", "#a6d98f"],
  ],
};

const SUNS = {
  vertical: [
    [0.8, 0.056],
    [0.2, 0.056],
    [0.52, 0.055],
  ],
  wide: [
    [0.955, 0.07],
    [0.045, 0.07],
  ],
};

// The rows of hills along the foot of a Short, from the back: colour, height, how far down each hump's top is, and how far
// and which way the row slides from scene to scene.
const HILLS: [string, number, number[], number][] = [
  [LILAC, 360, [0.1, 0.34, 0.06, 0.3], 1],
  ["#a5dcc7", 270, [0.34, 0.06, 0.3, 0.12], -1.5],
  ["#f7c4a8", 168, [0.1, 0.3, 0.14, 0.34], 2.2],
];

const CLOUDS = {
  vertical: [
    [0.24, 0.05, 250],
    [0.56, 0.092, 150],
  ],
  wide: [
    [0.3, 0.046, 150],
    [0.63, 0.05, 116],
  ],
};

const Model: React.FC<Moment> = ({ frame, ...moment }) => {
  const { beat, beatFrame, split } = moment;
  const { width, height, fps } = useVideoConfig();
  const now = onTwos(frame);
  const unit = Math.min(width, height) / 1080;
  const vertical = height > width;
  const change = useChange(beat, onTwos(beatFrame));
  const [was, is] = turns(vertical ? SUNS.vertical : SUNS.wide, beat);
  const way = usePassage(was[0], is[0], {
    ...moment,
    beatFrame: onTwos(beatFrame),
  });
  const sx = between(was[0], is[0], way.at) * width;
  const sy =
    (between(was[1], is[1], way.at) - (vertical ? 0.0055 * split : 0)) *
      height +
    Math.sin(now / 24) * 4 * unit;
  const r = (vertical ? 56 - 8 * split : 41) * unit; // its rays end above a picture scene's title
  // a squash and stretch that settles after every change of scene
  const bounce =
    beat === 0
      ? 0
      : 1 -
        spring({
          frame: onTwos(beatFrame),
          fps,
          config: { damping: 7, stiffness: 120, mass: 0.6 },
        });
  // beside a graphic in a wide frame, the video stands on the left
  const left = vertical ? 1 : 1 - split;
  const slide =
    ((beat % 3) -
      1 +
      ((Math.max(0, beat - 1) % 3) - (beat % 3)) * (1 - change)) *
    0.05 *
    width;
  const place = (
    x: number,
    y: number,
    w: number,
    h: number,
    extra: React.CSSProperties,
  ): React.CSSProperties => ({
    position: "absolute",
    left: x - w / 2,
    top: y - h / 2,
    width: w,
    height: h,
    ...extra,
  });
  return (
    <AbsoluteFill>
      <div
        style={place(sx, sy, r * 2, r * 2, {
          rotate: `${now * 0.3}deg`,
          scale: `${1 + bounce * 0.25}`,
          opacity: way.shown,
        })}
      >
        <Rays r={r} />
      </div>
      <div
        style={place(sx, sy, r * 2, r * 2, {
          scale: `${1 + bounce * 0.12} ${1 - bounce * 0.12}`,
          opacity: way.shown,
        })}
      >
        <Sun r={r} />
      </div>
      {(vertical ? CLOUDS.vertical : CLOUDS.wide).map(([x, y, w], i) => {
        // clouds keep to the side the sun has left
        const free = ([at]: number[]) =>
          at > 0.6 ? 0 : at < 0.4 ? 0.22 : i ? 0.28 : -0.02;
        const cx =
          (x + between(free(was), free(is), change)) * width +
          Math.sin(now / 60 + i * 2) * 26 * unit;
        return (
          <div
            key={i}
            style={place(
              cx,
              (y - (vertical ? y * 0.34 * split : 0)) * height,
              w * unit,
              w * 0.5 * unit,
              {
                scale: `${1 + bounce * 0.1} ${1 - bounce * 0.14}`,
              },
            )}
          >
            <Cloud w={w * unit} colour={i ? SKY : "#fdfcfa"} />
          </div>
        );
      })}
      {vertical
        ? HILLS.map(([colour, h, humps, speed]) => (
            <div
              key={colour}
              style={{
                position: "absolute",
                left: -0.2 * width,
                bottom: 0,
                willChange: "transform",
                transform: `translateX(${slide * speed}px)`,
              }}
            >
              <Hills
                w={width * 1.4}
                h={h * unit}
                humps={humps}
                colour={colour}
              />
            </div>
          ))
        : [0, 1].map((side) => (
            <div
              key={side}
              style={{
                position: "absolute",
                [side ? "right" : "left"]: 0,
                bottom: 0,
                opacity: side ? 1 : left,
              }}
            >
              <svg
                width={330 * unit}
                height={170 * unit}
                viewBox="0 0 330 170"
                style={{
                  display: "block",
                  overflow: "visible",
                  scale: side ? "-1 1" : undefined,
                  willChange: "transform",
                }}
              >
                <ellipse
                  cx={30}
                  cy={190}
                  rx={210}
                  ry={126}
                  fill={side ? "#a5dcc7" : LILAC}
                  filter="url(#cl-hill)"
                />
                <ellipse
                  cx={120}
                  cy={206}
                  rx={170}
                  ry={78}
                  fill={side ? "#f7c4a8" : "#a5dcc7"}
                  filter="url(#cl-hill)"
                />
              </svg>
            </div>
          ))}
      {(vertical ? PLANTS.vertical : PLANTS.wide).map(
        ([x, y, h, kind, colour], i) => {
          const size = h * unit;
          const sway =
            Math.sin(now / 20 + i * 1.3) * 2 +
            bounce * (i % 2 ? -14 : 14) * (0.6 + rand(i) * 0.6);
          const Plant = kind === "tree" ? Tree : Flower;
          return (
            <div
              key={i}
              style={{
                position: "absolute",
                left: x * width - size * 0.33,
                top: y * height - size,
                transformOrigin: "50% 100%",
                rotate: `${sway}deg`,
                scale: `1 ${1 - bounce * 0.12}`,
                opacity: x < 0.5 ? left : 1,
              }}
            >
              <Plant h={size} colour={colour} />
            </div>
          );
        },
      )}
    </AbsoluteFill>
  );
};

const Backdrop: React.FC<BeatProps> = (props) => {
  const frame = useCurrentFrame();
  return (
    <AbsoluteFill>
      <Studio />
      <Model {...props} frame={frame} />
    </AbsoluteFill>
  );
};

const Defs: React.FC = () => (
  <>
    <Clay id="cl-hill" puff={34} shine={0.1} cast={10} />
    <Clay id="cl-puff" puff={11} shine={0.16} cast={5} />
    <Clay id="cl-small" puff={8} shine={0.3} cast={4} />
    <Clay id="cl-tiny" puff={4} shine={0.3} cast={2.5} />
    <Clay id="cl-land" puff={15} shine={0.12} cast={9} />
    <Clay id="cl-frame" puff={7} shine={0.3} cast={5} />
    <filter id="cl-cast" x="-30%" y="-30%" width="160%" height="160%">
      <feDropShadow
        dx={4}
        dy={7}
        stdDeviation={6}
        floodColor={look.ink}
        floodOpacity={0.2}
      />
    </filter>
  </>
);

// A sticker is two layers of clay: its whole shape, pale, and the icon laid on it in full colour, with every corner
// rubbed round.
const Modelled: React.FC<{ size: number; colour: string; mark: Mark }> = ({
  size,
  colour,
  mark,
}) => {
  const id = useFilterId();
  const paint = colour === look.accent ? CORAL : colour;
  const round = (reach: number, grow: number, result: string) => (
    <>
      <feGaussianBlur stdDeviation={reach} />
      <feComponentTransfer result={result}>
        <feFuncA type="linear" slope={9} intercept={-9 * grow + 0.5} />
      </feComponentTransfer>
    </>
  );
  return (
    <div
      style={{ position: "relative", width: size, height: size, lineHeight: 0 }}
    >
      <svg width={0} height={0} style={{ position: "absolute" }}>
        <filter id={`${id}-base`} x="-25%" y="-25%" width="150%" height="150%">
          {round(size * 0.03, 0.16, "r")}
        </filter>
        <filter id={`${id}-soft`} x="-25%" y="-25%" width="150%" height="150%">
          {round(size * 0.012, 0.42, "r")}
          {/* the blur rounds the corners; the colours inside stay as they were */}
          <feComposite in="SourceGraphic" in2="r" operator="atop" />
        </filter>
        <Clay
          id={`${id}-under`}
          puff={size * 0.03}
          shine={0.25}
          cast={size * 0.022}
        />
        <Clay
          id={`${id}-over`}
          puff={size * 0.026}
          shine={0.35}
          cast={size * 0.008}
        />
      </svg>
      <div
        style={{
          position: "absolute",
          inset: 0,
          filter: `url(#${id}-base) url(#${id}-under)`,
        }}
      >
        {mark(`color-mix(in srgb, ${paint} 26%, ${CREAM})`, "flat")}
      </div>
      <div
        style={{
          position: "absolute",
          inset: 0,
          filter: `url(#${id}-soft) url(#${id}-over)`,
        }}
      >
        {mark(paint, "fill")}
      </div>
    </div>
  );
};

const SHAPES = ["ball", "ring", "star", "pill", "cross"] as const;

const Shape: Manner["accents"]["Shape"] = ({ seed, size, colour }) => {
  const kind = SHAPES[seed % SHAPES.length];
  const r = 50;
  return (
    <svg
      width={size}
      height={size}
      viewBox="-50 -50 100 100"
      style={{ overflow: "visible" }}
    >
      <g filter="url(#cl-small)">
        {kind === "ball" ? (
          <circle r={r * 0.78} fill={colour} />
        ) : kind === "ring" ? (
          <circle
            r={r * 0.6}
            fill="none"
            stroke={colour}
            strokeWidth={r * 0.44}
          />
        ) : kind === "star" ? (
          <path
            d={`${Array.from({ length: 10 }, (_, i) => {
              const a = (i / 10) * Math.PI * 2 - Math.PI / 2;
              const q = (i % 2 ? 0.44 : 0.86) * r;
              return `${i ? "L" : "M"} ${Math.cos(a) * q} ${Math.sin(a) * q}`;
            }).join(" ")} Z`}
            fill={colour}
            stroke={colour}
            strokeWidth={r * 0.28}
            strokeLinejoin="round"
          />
        ) : kind === "pill" ? (
          <rect
            x={-r * 0.78}
            y={-r * 0.32}
            width={r * 1.56}
            height={r * 0.64}
            rx={r * 0.32}
            fill={colour}
          />
        ) : (
          <path
            d={`M ${-r * 0.6} 0 H ${r * 0.6} M 0 ${-r * 0.6} V ${r * 0.6}`}
            stroke={colour}
            strokeWidth={r * 0.46}
            strokeLinecap="round"
          />
        )}
      </g>
    </svg>
  );
};

// A rolled rim of clay pressed round the speaker's video.
const Rim = React.memo(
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
        x={4 * u}
        y={4 * u}
        width={w - 8 * u}
        height={h - 8 * u}
        rx={52 * u}
        fill="none"
        stroke={CREAM}
        strokeWidth={24 * u}
        filter="url(#cl-frame)"
      />
    </svg>
  ),
);
Rim.displayName = "Rim";

const puffy = (u: string, shade: string) =>
  `inset 0 -${u} calc(${u} * 1.3) ${shade}, inset 0 calc(${u} * 0.8) ${u} rgba(255,255,255,0.75)`;

export const clay: Manner = {
  Backdrop,
  Defs,
  strip: {
    ink: look.ink,
    hot: "#b93d25",
    size: 0.86,
    lineHeight: 1.44,
    tilt: "0deg",
    box: (wipe) => ({
      backgroundColor: BUTTER,
      borderRadius: "0.42em",
      boxShadow: `${puffy("0.1em", "rgba(190,118,22,0.42)")}, 0.03em 0.09em 0.16em rgba(74,59,82,0.24)`,
      boxDecorationBreak: "clone",
      WebkitBoxDecorationBreak: "clone",
      padding: "0.1em 0.36em 0.14em", // even at both ends, so the line centres
      opacity: Math.min(1, wipe / 45),
    }),
  },
  Sticker: ({ size, colour, mark }) => (
    <Modelled size={size} colour={colour} mark={mark} />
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
        backgroundColor: hot ? look.accent : "#c7eadd",
        boxShadow: `${puffy(`${size * 0.075}px`, hot ? "rgba(140,40,20,0.4)" : "rgba(52,130,106,0.35)")}, 0 ${size * 0.05}px ${size * 0.09}px rgba(74,59,82,0.22)`,
      }}
    >
      {mark(hot ? "#fffaf4" : look.ink, "bold", size * 0.52)}
    </div>
  ),
  picture: (size) =>
    `drop-shadow(${size * 0.012}px ${size * 0.028}px ${size * 0.035}px rgba(74,59,82,0.28))`,
  video: {
    vertical: { side: 58, top: 190, bottom: 30 },
    wide: { side: 72, top: 92, bottom: 36 },
    frame: (u, framed) => ({ borderRadius: 56 * u * framed }),
    Over: Rim,
  },
  accents: {
    colours: [CORAL, MINT, BUTTER, LILAC],
    Shape,
    slots: {
      vertical: [
        [0.03, 0.31],
        [0.97, 0.36],
        [0.03, 0.62],
        [0.97, 0.66],
      ],
      wide: [
        [0.034, 0.46],
        [0.966, 0.42],
        [0.966, 0.66],
      ],
    },
    size: [56, 72],
    spin: 0.5,
  },
  scenery: {
    land: ["#d8efe4", "#9ad6bd"],
    water: ["#d6ebf5", "#97cbe2"],
    built: ["#fde4d3", "#f5b897"],
    star: "#f2b84f",
    layer: "url(#cl-land)",
    lines: { filter: "url(#cl-small)", weight: 1.9 },
    zoom: 1.07,
    // the sky and the hills again, in front of the setting
    Front: Model,
  },
  chip: (u, i) => ({
    borderRadius: 999,
    color: look.ink,
    backgroundColor: ["#fffaf4", "#e2f4ec", "#fdeccb"][i % 3],
    boxShadow: `${puffy(`${5 * u}px`, "rgba(150,110,90,0.28)")}, 0 ${7 * u}px ${14 * u}px rgba(74,59,82,0.22)`,
  }),
  stamp: () => ({ backgroundColor: "rgba(255,250,244,0.88)" }),
};
