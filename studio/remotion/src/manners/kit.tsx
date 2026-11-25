import type { IconWeight } from "@phosphor-icons/react";
import React from "react";
import type { BeatProps, Moment } from "../drawing";

// Draws a sticker's or badge's mark in one colour, so a look can print it its own way: twice in two inks, over a wash, or
// modelled in clay. Besides an icon's weights there are its "whole" shape, filled in, and the same "flat". A moving
// picture has colours of its own, so only "flat" and the lines take the colour given.
export type Mark = (
  colour: string,
  weight: IconWeight | "whole" | "flat",
  size?: number,
) => React.ReactNode;

// Where accent shapes go, as shares of the frame, in a Short and in a long clip.
type Slots = { vertical: number[][]; wide: number[][] };

type Edges = { side: number; top: number; bottom: number };

// Everything one look draws in its own way. The shared parts ask for these and keep the layout, the timing and the type.
export type Manner = {
  // the ground behind everything, which changes a little with each scene
  Backdrop: React.FC<BeatProps>;
  // SVG filters and patterns the look's parts name by id, put on the page once
  Defs: React.FC;
  // the strip behind each line of a hook or punch; `wipe` runs 0 to 100 as it comes in
  strip: {
    ink: string;
    hot: string; // emphasised words
    size: number; // how much smaller the type is set, to leave room for the strip
    lineHeight: number;
    tilt: string;
    box: (wipe: number) => React.CSSProperties;
  };
  Sticker: React.FC<{ size: number; colour: string; mark: Mark }>;
  Badge: React.FC<{ size: number; hot: boolean; mark: Mark }>;
  // the filter on a generated picture, which already has its own white edge
  picture: (size: number) => string;
  // the speaker's video beside a graphic: how far inside its part of the frame it sits, and what frames it; `framed`
  // runs 0 to 1 as it arrives there
  video: {
    vertical: Edges;
    wide: Edges;
    frame?: (u: number, framed: number) => React.CSSProperties;
    Over?: React.FC<{ w: number; h: number; u: number; framed: number }>;
  };
  accents: {
    colours: string[];
    Shape: React.FC<{ seed: number; size: number; colour: string }>;
    slots: Slots; // all of them used, on every scene
    size: [number, number]; // the smallest and largest shape
    spin: number; // how freely shapes turn: 1 tumbles, 0 stays upright
    margin?: number; // cuts shapes off at the print's edge, this far inside the frame
  };
  // a picture scene's drawn setting, its speech chips and its stamp
  scenery: {
    land: [string, string]; // far and near
    water: [string, string];
    built: [string, string];
    star: string;
    cloud?: string; // a colour for clouds; white without one
    layer: string; // the filter on each layer, by id (see Defs)
    lines?: { filter: string; weight: number }; // the arch's mouldings, and how much thicker they are
    zoom?: number; // draws it a little larger than the frame, for a filter that would show a layer's outer edge
    Front: React.FC<Moment>; // the backdrop's own motifs again, over the setting, so they still frame the scene
  };
  chip: (u: number, index: number) => React.CSSProperties;
  stamp: (u: number) => React.CSSProperties;
};

// An id of its own for each part that puts an SVG filter on the page.
export const useFilterId = () => `f${React.useId().replace(/\W/g, "")}`;

// Even, rounded outlines around whatever it holds, one outside the other, over a soft shadow. One SVG filter: a chain of
// CSS drop-shadows is drawn again for every shadow before it, so a long one takes minutes a frame.
export const Outlined: React.FC<{
  edges: [colour: string, width: number][]; // from the inside out
  cast: { x?: number; y: number; blur: number; colour: string };
  children: React.ReactNode;
}> = ({ edges, cast, children }) => {
  const id = useFilterId();
  let total = 0;
  const rings = edges.map(([colour, width]) => {
    total += width;
    return { colour, reach: total };
  });
  return (
    <div style={{ lineHeight: 0, filter: `url(#${id})` }}>
      <svg width={0} height={0} style={{ position: "absolute" }}>
        <filter id={id} x="-25%" y="-25%" width="150%" height="150%">
          {rings.map(({ colour, reach }, i) => (
            <React.Fragment key={i}>
              {/* a blur cut off low grows the shape by `reach`, with round corners */}
              <feGaussianBlur in="SourceAlpha" stdDeviation={reach / 1.48} />
              <feComponentTransfer result={`grown${i}`}>
                <feFuncA type="linear" slope={16} intercept={-0.6} />
              </feComponentTransfer>
              <feFlood floodColor={colour} />
              <feComposite
                in2={`grown${i}`}
                operator="in"
                result={`ring${i}`}
              />
            </React.Fragment>
          ))}
          <feGaussianBlur
            in={`grown${rings.length - 1}`}
            stdDeviation={cast.blur}
          />
          <feOffset dx={cast.x ?? 0} dy={cast.y} result="cast" />
          <feFlood floodColor={cast.colour} />
          <feComposite in2="cast" operator="in" result="shadow" />
          <feMerge>
            <feMergeNode in="shadow" />
            {rings
              .map((_, i) => <feMergeNode key={i} in={`ring${i}`} />)
              .reverse()}
            <feMergeNode in="SourceGraphic" />
          </feMerge>
        </filter>
      </svg>
      {children}
    </div>
  );
};

// A filter that turns a duotone icon into its whole silhouette, for colour laid under its lines: its faint inside is made
// solid, and so is whatever its lines shut in on every side, such as the inside of two praying hands.
const Silhouette: React.FC<{ id: string; size: number }> = ({ id, size }) => {
  const near = size * 0.14;
  const far = size * 0.3;
  return (
    <filter
      id={id}
      x="-20%"
      y="-20%"
      width="140%"
      height="140%"
      colorInterpolationFilters="sRGB"
    >
      <feComponentTransfer result="solid">
        <feFuncA type="table" tableValues="0 1 1 1 1 1" />
      </feComponentTransfer>
      {/* growing and shrinking again closes gaps: narrow ones across that are shut in above and below, and the same
          the other way round */}
      <feMorphology operator="dilate" radius={`${near} 1`} />
      <feMorphology operator="erode" radius={`${near} 1`} result="across" />
      <feMorphology in="solid" operator="dilate" radius={`1 ${far}`} />
      <feMorphology operator="erode" radius={`1 ${far}`} result="tall" />
      <feComposite in="across" in2="tall" operator="in" result="upright" />
      <feMorphology in="solid" operator="dilate" radius={`1 ${near}`} />
      <feMorphology operator="erode" radius={`1 ${near}`} result="down" />
      <feMorphology in="solid" operator="dilate" radius={`${far} 1`} />
      <feMorphology operator="erode" radius={`${far} 1`} result="wide" />
      <feComposite in="down" in2="wide" operator="in" result="level" />
      <feMerge>
        <feMergeNode in="upright" />
        <feMergeNode in="level" />
        <feMergeNode in="solid" />
      </feMerge>
    </filter>
  );
};

// The whole silhouette of the duotone icon it holds.
export const Whole: React.FC<{ size: number; children: React.ReactNode }> = ({
  size,
  children,
}) => {
  const id = useFilterId();
  return (
    <div
      style={{
        width: size,
        height: size,
        lineHeight: 0,
        filter: `url(#${id})`,
      }}
    >
      <svg width={0} height={0} style={{ position: "absolute" }}>
        <Silhouette id={id} size={size} />
      </svg>
      {children}
    </div>
  );
};

// A drawing as a CSS background image, for strips that are cloned onto every line.
export const svgUrl = (svg: string) =>
  `url("data:image/svg+xml,${encodeURIComponent(svg)}")`;
