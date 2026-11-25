import { Lottie, type LottieAnimationData } from "@remotion/lottie";
import React from "react";
import { useVideoConfig } from "remotion";
import type { IconWeight } from "@phosphor-icons/react";
import type { SharedLook } from "./manners";
import { type Mark, Outlined, useFilterId } from "./manners/kit";
import { MotionsContext, useLook } from "./theme";

// Moving pictures: Lottie files drawn by tools/motions.py, or a talk's own. The drawn ones name their paint by role, and
// each look gives the roles its own colours and draws the outlines its own way. Paint with any other name keeps the
// colour it has in the file.

const ROLES = [
  "line",
  "red",
  "gold",
  "green",
  "pink",
  "brown",
  "blue",
  "pale",
  "dark",
  "shade",
  "light",
  "glow",
] as const;
// The side away from the light, the side towards it, and the light round a flame.
type SeeThrough = "shade" | "light" | "glow";

// A look's colour for each role. Paint whose colour is "" isn't drawn.
export type Palette = Record<
  Exclude<(typeof ROLES)[number], "line" | SeeThrough>,
  string
> &
  Partial<Record<SeeThrough, string>>;

// What a layer draws: the painted shapes without their outlines; the same, cut apart where the outlines would be; the
// outlines alone, where nothing in front hides them; the shaded side alone; or the painted shapes in one flat colour.
export type Part = "fills" | "pieces" | "lines" | "shade" | "flat";

const NAMED = new Set<string>(ROLES);
const SEE_THROUGH = new Set<string>(["shade", "light", "glow"]);
const PAINT = new Set(["fl", "st", "gf", "gs"]); // Lottie's fills and strokes, plain and with gradients
const BASE = 8; // an outline's width in the files

const rgb = (hex: string) =>
  [1, 3, 5].map((n) => parseInt(hex.slice(n, n + 2), 16) / 255);

type Item = {
  ty?: string;
  nm?: string;
  it?: Item[];
  grow?: number;
  w?: { k: number };
  [key: string]: unknown;
};

// A copy of a drawing's shapes with the paint of one part. In the lines and the shade, everything that isn't drawn is
// white, which hides what lies behind it and is then taken out by the filter in Moving.
const paint = (
  shapes: Item[],
  part: Part | "cuts",
  palette: Palette,
  line: number,
): Item[] =>
  shapes.flatMap((item) => {
    if (item.it) return [{ ...item, it: paint(item.it, part, palette, line) }];
    if (!PAINT.has(item.ty ?? "")) return [item];
    const role = item.nm ?? "";
    const plain = (hex: string) => ({
      ty: item.ty === "fl" || item.ty === "gf" ? "fl" : "st",
      c: { a: 0, k: [...rgb(hex), 1] },
    });
    if (!NAMED.has(role)) {
      return part === "fills" || part === "pieces" || part === "flat"
        ? [item]
        : [{ ...item, ...plain("#ffffff") }];
    }
    let colour = role === "line" ? "" : palette[role as keyof Palette];
    if (part === "lines" || part === "cuts") {
      if (SEE_THROUGH.has(role)) return [];
      const black = role === "line" || (role === "dark" && part === "lines");
      colour = black ? "#000000" : "#ffffff";
    } else if (part === "shade") {
      if (role === "line" || role === "light" || role === "glow") return [];
      colour = role === "shade" ? "#000000" : "#ffffff";
    } else if (colour === "" || (role === "glow" && part === "flat")) {
      return [];
    }
    return [
      {
        ...item,
        ...(colour ? plain(colour) : {}),
        ...(part === "shade" && role === "shade"
          ? { o: { a: 0, k: 100 } }
          : {}),
        ...(item.w && item.grow && (part === "lines" || part === "cuts")
          ? { w: { ...item.w, k: item.w.k + item.grow * BASE * (line - 1) } }
          : {}),
      },
    ];
  });

// A white square that covers everything.
const everything = (opacity: number): Item => ({
  ty: "gr",
  it: [
    {
      ty: "rc",
      p: { a: 0, k: [128, 128] },
      s: { a: 0, k: [9999, 9999] },
      r: { a: 0, k: 0 },
    },
    { ty: "fl", c: { a: 0, k: [1, 1, 1, 1] }, o: { a: 0, k: opacity } },
    {
      ty: "tr",
      a: { a: 0, k: [0, 0] },
      p: { a: 0, k: [0, 0] },
      r: { a: 0, k: 0 },
      s: { a: 0, k: [100, 100] },
      o: { a: 0, k: 100 },
    },
  ],
});

type Layer = {
  shapes?: Item[];
  layers?: Layer[];
  ks?: Record<string, unknown>;
  sc?: string; // a plain layer's colour
  ef?: unknown; // effects
  ind?: number;
  hasMask?: boolean;
  masksProperties?: unknown;
  td?: number;
  tt?: number;
};

const outlined = (shapes: Item[]): boolean =>
  shapes.some(({ ty = "", nm, it = [] }) =>
    PAINT.has(ty) ? nm === "line" : outlined(it),
  );

const painted = (
  data: LottieAnimationData,
  part: Part,
  palette: Palette,
  line: number,
): LottieAnimationData => {
  // the player writes into what it's given, so each layer needs a copy of its own
  const copy = structuredClone(data) as LottieAnimationData &
    Layer & { assets?: Layer[] };
  const layers = (list: Layer[] = []): Layer[] =>
    list.flatMap((layer) => {
      if (layer.layers) layer.layers = layers(layer.layers);
      if (part !== "fills" && part !== "pieces") delete layer.ef; // it would paint over the white
      if (layer.sc && (part === "lines" || part === "shade")) {
        layer.sc = "#ffffff";
      }
      if (!layer.shapes) return [layer];
      const drawn = {
        ...layer,
        shapes: paint(layer.shapes, part, palette, line),
      };
      const matte = layer.td || layer.tt; // it has a use for that of its own
      if (part !== "pieces" || matte || !outlined(layer.shapes)) return [drawn];
      // the outlines in black, on white, take out the part of the layer after them that they cover. They move with the
      // layer, but nothing else that is done to it may be done twice: what hangs on it, and its fading, masks and effects
      const cuts = structuredClone(layer);
      cuts.shapes = [
        ...paint(cuts.shapes ?? [], "cuts", palette, line),
        everything(100),
      ];
      cuts.ks = { ...cuts.ks, o: { a: 0, k: 100 } };
      delete cuts.ind;
      delete cuts.hasMask;
      delete cuts.masksProperties;
      delete cuts.ef;
      // the player cuts no more than the layer's own box, which is nothing for a straight line: the square widens it
      drawn.shapes.push(everything(0));
      return [
        { ...cuts, td: 1 },
        { ...drawn, tt: 3 },
      ];
    });
  copy.layers = layers(copy.layers);
  if (copy.assets) copy.assets = layers(copy.assets);
  return copy;
};

export const useMotion = (name: string): LottieAnimationData | undefined =>
  React.useContext(MotionsContext)[name];

export const Moving: React.FC<{
  data: LottieAnimationData;
  size: number;
  part: Part;
  palette: Palette;
  colour?: string; // of the lines, the shade or the flat shape
  line?: number; // how much thicker the lines are
}> = ({ data, size, part, palette, colour, line = 1 }) => {
  const { fps } = useVideoConfig();
  const id = useFilterId();
  const painting = part === "fills" || part === "pieces";
  const shown = React.useMemo(
    () => painted(data, part, palette, line),
    [data, part, palette, line],
  );
  return (
    <div
      style={{
        width: size,
        height: size,
        lineHeight: 0,
        filter: painting ? undefined : `url(#${id})`,
      }}
    >
      {painting ? null : (
        <svg width={0} height={0} style={{ position: "absolute" }}>
          <filter id={id} colorInterpolationFilters="sRGB">
            {part === "flat" ? null : (
              // what is dark stays; what is white goes
              <feColorMatrix
                values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  -1 0 0 1 0"
                result="dark"
              />
            )}
            <feFlood floodColor={colour} />
            <feComposite
              in2={part === "flat" ? "SourceAlpha" : "dark"}
              operator="in"
            />
          </filter>
        </svg>
      )}
      <Lottie
        animationData={shown}
        loop
        playbackRate={(data.fr as number) / fps}
        style={{ width: size, height: size }}
      />
    </div>
  );
};

// How thick a moving picture's outlines are drawn where an icon would have this weight.
const THICKNESS: Record<IconWeight, number> = {
  thin: 0.5,
  light: 0.7,
  duotone: 0.7,
  fill: 0.7,
  regular: 0.95,
  bold: 1.3,
};

// Draws a moving picture for a look that prints its stickers in its own way (see manners/kit.tsx).
export const movingMark = (
  data: LottieAnimationData,
  palette: Palette,
  full: number,
): Mark =>
  function draw(colour, weight, size = full) {
    const part =
      weight === "flat"
        ? "flat"
        : weight === "whole"
          ? "fills"
          : weight === "fill"
            ? "pieces"
            : "lines";
    return (
      <Moving
        data={data}
        size={size}
        part={part}
        palette={palette}
        colour={colour}
        line={weight === "flat" || weight === "whole" ? 1 : THICKNESS[weight]}
      />
    );
  };

// A moving picture in the manner of the looks the shared parts draw: cut out with a thick edge and a shadow, or, on
// engraving, a hand-coloured print with its shaded sides hatched.
export const MovingSticker: React.FC<{
  data: LottieAnimationData;
  size: number;
  colour: string;
}> = ({ data, size, colour }) => {
  const look = useLook();
  const edge = Math.max(3, size * 0.035);
  const layer = (part: Part, line?: number) => (
    <Moving
      data={data}
      size={size}
      part={part}
      palette={look.motion}
      colour={look.ink}
      line={line}
    />
  );
  const styles: Record<
    SharedLook,
    [edge: string, x: number, y: number, blur: number, shadow: string]
  > = {
    paper: ["#fffaf1", 0, 0.04, 0.025, "rgba(42,34,24,0.35)"],
    editorial: ["#fffaf0", 0.04, 0.05, 0, look.ink],
    engraving: [look.ground, 0.035, 0.035, 0, colour],
    pixel: ["#fffaf0", 0.05, 0.05, 0, "rgba(44,58,85,0.25)"],
  };
  const [around, x, y, blur, shadow] = styles[look.name as SharedLook];
  const over: React.CSSProperties = { position: "absolute", inset: 0 };
  return (
    <Outlined
      edges={[[around, edge]]}
      cast={{ x: x * size, y: y * size, blur: blur * size, colour: shadow }}
    >
      <div style={{ position: "relative", width: size, height: size }}>
        {layer(look.name === "paper" ? "pieces" : "fills", 0.6)}
        {look.name === "engraving" ? (
          <div
            style={{
              ...over,
              mask: `repeating-linear-gradient(-45deg, #000 0 ${size * 0.008}px, transparent ${size * 0.008}px ${size * 0.02}px)`,
            }}
          >
            {layer("shade")}
          </div>
        ) : null}
        {look.name === "paper" ? null : (
          <div style={over}>
            {layer("lines", look.name === "engraving" ? 0.7 : 0.9)}
          </div>
        )}
      </div>
    </Outlined>
  );
};
