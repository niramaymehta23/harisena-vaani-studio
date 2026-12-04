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
import { clamp, OUT, rand } from "./drawing";
import { fontStyle, headline, type Look } from "./looks";
import { useManner } from "./manners";
import type { Manner } from "./manners/kit";
import { revealFrames, Sticker, widthOf } from "./parts";
import {
  MomentContext,
  QuietContext,
  SHORTS_RAIL,
  useLayout,
  useLook,
} from "./theme";
import type { PictureScene, Setting } from "./types";

// A picture scene is an illustrated moment from the story, the way a motion designer would stage it: a setting drawn
// in layers of one colour (lighter far away, darker up close, each layer casting a shadow), a hero object in the
// middle under light, and around it the words of the moment — a title, speech chips, a stamp. Everything is drawn here
// in code, unless the storyboard gives the scene a generated backdrop: a picture of the whole place in the look's own
// manner, which the drawn settings can't match beside the generated pictures.

const mixHex = (a: string, b: string, t: number) => {
  const p = (h: string) =>
    [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const [x, y] = [p(a), p(b)];
  return `#${x
    .map((v, i) =>
      Math.round(v + (y[i] - v) * t)
        .toString(16)
        .padStart(2, "0"),
    )
    .join("")}`;
};

// [far, near] colours for land and buildings, and for water, in each look.
// Every look keeps to light near colours: a dark near colour (engraving's dark brown, paper's deep teal) filled the
// lower part of every picture scene with a heavy block, against the light looks.
const LAND: Record<string, [string, string]> = {
  paper: ["#c6ded1", "#6fa89a"],
  engraving: ["#e0d6bf", "#a8936c"],
  editorial: ["#cfe0cf", "#4f8a74"],
  pixel: ["#e2f1d5", "#a6d493"],
};
const WATER: Record<string, [string, string]> = {
  paper: ["#b4e0dc", "#62aaa5"],
  engraving: ["#d8d9cc", "#8a9c9a"],
  editorial: ["#c4dfe9", "#4f8fa8"],
  pixel: ["#dcf0f9", "#9ccbe8"],
};

const shade = (
  look: Look,
  own: Manner["scenery"] | undefined,
  depth: number,
  kind: "land" | "water" | "built" = "land",
) => {
  const [far, near] =
    own?.[kind] ?? (kind === "water" ? WATER : LAND)[look.name];
  return mixHex(far, near, depth);
};

// A row of buildings: flat roofs and the odd tower, with lit windows.
const Skyline: React.FC<{
  seed: number;
  base: number;
  tall: number;
  colour: string;
  windows: string | null;
  below?: number; // how far past the foot of the frame it runs, for a filter that would show its lower edge
}> = ({ seed, base, tall, colour, windows, below = 0 }) => {
  const frame = useCurrentFrame();
  const { width, height } = useVideoConfig();
  const blocks: React.ReactNode[] = [];
  let x = -20;
  let i = 0;
  while (x < width + 20) {
    const w = (70 + rand(seed + i) * 110) * (width / 1080);
    const h = tall * (0.45 + rand(seed + i + 50) * 0.55);
    blocks.push(
      <rect
        key={`b${i}`}
        x={x}
        y={base - h}
        width={w + 2}
        height={height - base + h + below}
        fill={colour}
      />,
    );
    if (rand(seed + i + 9) > 0.7) {
      blocks.push(
        <rect
          key={`t${i}`}
          x={x + w * 0.35}
          y={base - h - tall * 0.18}
          width={w * 0.3}
          height={tall * 0.2}
          fill={colour}
        />,
      );
    }
    if (windows) {
      for (let wx = x + 12; wx < x + w - 14; wx += 26) {
        for (let wy = base - h + 16; wy < base - 10; wy += 30) {
          const key = seed + wx * 0.13 + wy * 0.07;
          if (rand(key) > 0.58) {
            const flicker = rand(key + Math.floor(frame / 40)) > 0.08 ? 1 : 0.3;
            blocks.push(
              <rect
                key={`w${wx}-${wy}`}
                x={wx}
                y={wy}
                width={10}
                height={14}
                rx={2}
                fill={windows}
                opacity={0.85 * flicker}
              />,
            );
          }
        }
      }
    }
    x += w;
    i += 1;
  }
  return <g>{blocks}</g>;
};

// A palace front: a wall, arched gateways and onion domes on towers.
const Palace: React.FC<{
  base: number;
  tall: number;
  colour: string;
  light: string;
}> = ({ base, tall, colour, light }) => {
  const { width, height } = useVideoConfig();
  const u = Math.min(width, height) / 1080;
  const towers = width > height ? [0.3, 0.5, 0.7] : [0.12, 0.5, 0.88];
  return (
    <g>
      <rect
        x={-10}
        y={base - 260 * u}
        width={width + 20}
        height={800 * u}
        fill={colour}
      />
      {towers.map((t, i) => {
        const cx = t * width;
        const tw = (i === 1 ? 220 : 150) * u;
        const top = base - (i === 1 ? 470 : 380) * tall * u;
        return (
          <g key={t}>
            <rect
              x={cx - tw / 2}
              y={top}
              width={tw}
              height={base - top + 10}
              fill={colour}
            />
            <path
              d={`M ${cx - tw * 0.55} ${top} Q ${cx - tw * 0.55} ${top - tw * 0.7} ${cx} ${top - tw * 1.05} Q ${cx + tw * 0.55} ${top - tw * 0.7} ${cx + tw * 0.55} ${top} Z`}
              fill={colour}
            />
            <rect
              x={cx - 3 * u}
              y={top - tw * 1.3}
              width={6 * u}
              height={tw * 0.3}
              fill={colour}
            />
            <path
              d={`M ${cx - tw * 0.22} ${base} L ${cx - tw * 0.22} ${base - tw * 0.55} Q ${cx} ${base - tw * 0.9} ${cx + tw * 0.22} ${base - tw * 0.55} L ${cx + tw * 0.22} ${base} Z`}
              fill={light}
              opacity={0.75}
            />
          </g>
        );
      })}
      {Array.from({ length: 9 }, (_, i) => {
        const cx = ((i + 0.5) / 9) * width;
        return (
          <path
            key={i}
            d={`M ${cx - 16 * u} ${base - 150 * u} L ${cx - 16 * u} ${base - 200 * u} Q ${cx} ${base - 226 * u} ${cx + 16 * u} ${base - 200 * u} L ${cx + 16 * u} ${base - 150 * u} Z`}
            fill={light}
            opacity={0.45}
          />
        );
      })}
    </g>
  );
};

// Rolling hills, or waves when `water` is set: one smooth band across the frame.
const band = (
  seed: number,
  width: number,
  height: number,
  y: number,
  amp: number,
  shift: number,
  bumps: number,
) => {
  let d = `M -40 ${height + 20} L -40 ${y}`;
  const steps = bumps * 2;
  for (let i = 0; i <= steps; i++) {
    const x = (i / steps) * (width + 80) - 40 + shift;
    const up = i % 2 === 0 ? -amp * (0.5 + rand(seed + i) * 0.5) : amp * 0.15;
    const px = x - (width + 80) / steps / 2;
    d += ` Q ${px.toFixed(1)} ${(y + up).toFixed(1)} ${x.toFixed(1)} ${y.toFixed(1)}`;
  }
  return `${d} L ${width + 40} ${height + 20} Z`;
};

const Scenery: React.FC<{ setting: Setting }> = ({ setting }) => {
  const look = useLook();
  const own = useManner()?.scenery;
  const frame = useCurrentFrame();
  const { width, height } = useVideoConfig();
  const u = Math.min(width, height) / 1080;
  const vertical = height > width;
  const block = Math.round(12 * u); // the size of one pixel of scenery in the pixel look
  // The ground line sits at the same share of the height in both frames. In a wide frame it used to sit at 86%, which
  // put the palace front and the nearest hills inside the caption wash, so they showed as a faded ghost band.
  const floor = height * 0.74;
  // Shadows and glows are SVG filters, not CSS drop-shadow: Chrome rasterises CSS filters on SVG groups unreliably
  // while rendering, so whole layers vanished for single frames.
  const shadow = own?.layer ?? "url(#pc-shadow)";
  const layers = (
    n: number,
    draw: (k: number, depth: number) => React.ReactNode,
  ) =>
    Array.from({ length: n }, (_, k) => (
      <g key={k} filter={shadow}>
        {draw(k, k / Math.max(1, n - 1))}
      </g>
    ));
  let art: React.ReactNode = null;
  if (setting === "city") {
    art = layers(3, (k, depth) => (
      <Skyline
        seed={k * 40 + 3}
        base={floor + k * 70 * u}
        tall={(330 - k * 80) * u}
        colour={shade(look, own, 0.25 + depth * 0.75, "built")}
        windows={k === 0 ? null : look.accent3}
        below={own ? 60 * u : 0}
      />
    ));
  } else if (setting === "palace") {
    art = (
      <>
        {layers(2, (k, depth) => (
          <Skyline
            seed={k * 11 + 70}
            base={floor - 40 * u + k * 30 * u}
            tall={(260 - k * 60) * u}
            colour={shade(look, own, depth * 0.4, "built")}
            windows={null}
            below={own ? 60 * u : 0}
          />
        ))}
        <g filter={shadow}>
          <Palace
            base={floor + 120 * u}
            // the looks drawn in manners keep the middle dome below a wide frame's title
            tall={own && !vertical ? 0.72 : 1}
            colour={shade(look, own, 0.85, "built")}
            light={look.accent3}
          />
        </g>
      </>
    );
  } else if (setting === "water" || setting === "hills") {
    const water = setting === "water";
    const n = 4;
    art = (
      <>
        {setting === "hills"
          ? [0, 1].map((k) => (
              <path
                key={`c${k}`}
                d={clouds(
                  width,
                  // a wide frame's title sits higher, so its cloud bank stays thinner and clear of the words
                  (vertical ? 90 + k * 60 : 26 + k * 34) * u,
                  (vertical ? 70 - k * 14 : 46 - k * 8) * u,
                  k * 30 + ((frame * (k + 1) * 0.3) % 160),
                )}
                fill={mixHex(
                  own?.cloud ?? "#ffffff",
                  look.ground,
                  0.15 + k * 0.25,
                )}
                opacity={look.dark ? 0.18 + k * 0.08 : 0.95}
                filter={shadow}
              />
            ))
          : null}
        {layers(n, (k, depth) => (
          <path
            d={band(
              k * 13 + (water ? 5 : 1),
              width,
              height,
              floor - 140 * u + k * 95 * u,
              (water ? 34 : 120 - k * 18) * u,
              Math.sin(frame / (water ? 14 : 70) + k) * (water ? 28 : 12) * u,
              water ? 7 + k : 3 + k,
            )}
            fill={shade(look, own, 0.1 + depth * 0.9, water ? "water" : "land")}
          />
        ))}
      </>
    );
  } else if (setting === "arch") {
    const cx = width / 2;
    const top = height * (vertical ? 0.3 : own ? 0.285 : 0.16);
    const w = width * (vertical ? 0.62 : 0.34);
    const archPath = (inset: number) =>
      `M ${cx - w / 2 + inset} ${floor} L ${cx - w / 2 + inset} ${top + w / 2} A ${w / 2 - inset} ${w / 2 - inset} 0 0 1 ${cx + w / 2 - inset} ${top + w / 2} L ${cx + w / 2 - inset} ${floor}`;
    const glow = look.accent3;
    art = (
      <>
        <rect
          // past the frame's edges for a look that outlines it
          x={own ? -60 : 0}
          y={floor}
          width={own ? width + 120 : width}
          height={height - floor + (own ? 60 : 0)}
          // a mid shade: the near colour filled a quarter of the frame with one heavy block under the arch
          fill={shade(look, own, 0.55)}
          filter={own?.layer}
        />
        {[0, 1, 2].map((k) => (
          <path
            key={k}
            d={archPath(k * 26 * u)}
            fill="none"
            stroke={k === 0 ? glow : shade(look, own, 0.3 + k * 0.25)}
            strokeWidth={(k === 0 ? 6 : 14) * (own?.lines?.weight ?? 1) * u}
            opacity={own?.lines ? 1 : k === 0 ? 0.9 : 0.7}
            filter={
              own?.lines?.filter ?? (k === 0 ? "url(#pc-glow-arch)" : undefined)
            }
          />
        ))}
        {[-1, 1].map((side) => {
          const x = cx + side * (w / 2 + 90 * u);
          const flick = 1 + Math.sin(frame / 3 + side) * 0.08;
          return (
            <g key={side} transform={`translate(${x} ${floor - 10 * u})`}>
              <ellipse
                cx={0}
                cy={0}
                rx={46 * u}
                ry={14 * u}
                fill={look.accent}
                filter={own?.lines?.filter}
              />
              <path
                d={`M 0 ${-70 * u * flick} Q ${18 * u} ${-30 * u} 0 ${-10 * u} Q ${-18 * u} ${-30 * u} 0 ${-70 * u * flick} Z`}
                fill={look.accent3}
                filter="url(#pc-glow-flame)"
              />
            </g>
          );
        })}
      </>
    );
  } else if (setting === "sky") {
    art = (
      <>
        {Array.from({ length: 60 }, (_, i) => (
          <circle
            key={i}
            cx={rand(i + 3) * width}
            cy={rand(i + 90) * floor * 0.9}
            r={(1.5 + rand(i + 7) * 3) * u}
            fill={own?.star ?? (look.dark ? "#ffffff" : look.ink)}
            opacity={0.25 + 0.6 * Math.abs(Math.sin(frame / 14 + i))}
          />
        ))}
        {layers(2, (k, depth) => (
          <path
            d={band(
              k * 7 + 40,
              width,
              height,
              floor + k * 90 * u,
              (90 - k * 20) * u,
              0,
              2 + k,
            )}
            fill={shade(look, own, 0.5 + depth * 0.5)}
          />
        ))}
      </>
    );
  }
  return (
    <svg
      width={width}
      height={height}
      style={{ position: "absolute", inset: 0, scale: own?.zoom }}
    >
      <defs>
        <filter id="pc-shadow" x="-10%" y="-20%" width="120%" height="140%">
          {/* pixel: a crisp one-block edge, since a soft shadow pixelates into grey ghost bands */}
          <feDropShadow
            dx={0}
            dy={look.name === "pixel" ? -block : -8 * u}
            stdDeviation={look.name === "pixel" ? 0 : 6 * u}
            floodColor={look.name === "pixel" ? look.ink : "#000000"}
            floodOpacity={look.name === "pixel" ? 0.14 : 0.28}
          />
        </filter>
        <filter id="pc-glow-arch" x="-20%" y="-20%" width="140%" height="140%">
          <feDropShadow
            dx={0}
            dy={0}
            stdDeviation={7 * u}
            floodColor={look.accent3}
          />
        </filter>
        <filter
          id="pc-glow-flame"
          x="-200%"
          y="-100%"
          width="500%"
          height="300%"
        >
          <feDropShadow
            dx={0}
            dy={0}
            stdDeviation={9 * u}
            floodColor={look.accent3}
          />
        </filter>
        {/* pixel: the scenery is sampled once per block and each sample grown to fill its block, so the layered
            land reads as pixel art */}
        <filter
          id="pc-pixel"
          x={0}
          y={0}
          width={width}
          height={height}
          filterUnits="userSpaceOnUse"
          primitiveUnits="userSpaceOnUse"
        >
          <feFlood
            x={block / 2}
            y={block / 2}
            width={1}
            height={1}
            floodColor="#000"
          />
          <feComposite width={block} height={block} />
          <feTile result="grid" />
          <feComposite in="SourceGraphic" in2="grid" operator="in" />
          <feMorphology operator="dilate" radius={block / 2} />
        </filter>
      </defs>
      {look.name === "pixel" ? <g filter="url(#pc-pixel)">{art}</g> : art}
    </svg>
  );
};

// A scalloped cloud bank along the top of the frame, bulging downward.
const clouds = (width: number, y: number, r: number, shift: number) => {
  let d = `M -200 -10 L -200 ${y}`;
  for (let x = -200 + shift; x < width + 200; x += r * 1.6) {
    d += ` A ${r} ${r} 0 0 0 ${x + r * 1.6} ${y}`;
  }
  return `${d} L ${width + 200} -10 Z`;
};

export const Picture: React.FC<{ scene: PictureScene; frames: number }> = ({
  scene,
  frames,
}) => {
  const look = useLook();
  const own = useManner();
  const Front = own?.scenery.Front;
  const moment = React.useContext(MomentContext);
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const { unit, vertical, pad, captionBottom } = useLayout();
  const quiet = React.useContext(QuietContext);
  const enter = interpolate(frame, [0, 12], [0, 1], { ...clamp, easing: OUT });
  const leave = interpolate(frame, [frames - 6, frames], [1, 0], clamp);
  const heroPop = spring({
    frame: frame - 6,
    fps,
    config: { damping: 11, stiffness: 120, mass: 0.8 },
  });
  const heroSize = (vertical ? 380 : 330) * unit;
  const heroY = height * (vertical ? 0.47 : 0.5);
  const bob = Math.sin(frame / 20) * 10 * unit;
  const light = look.accent3;
  const chipTimes = revealFrames(scene.chips ?? [], scene.from, frames, fps);
  const chipSpots = vertical
    ? [
        [0.3, 0.34],
        [0.7, 0.31],
        [0.28, 0.6],
        [0.72, 0.62],
        [0.36, 0.69],
        [0.64, 0.71],
      ]
    : [
        [0.2, 0.3],
        [0.8, 0.28],
        [0.17, 0.62],
        [0.83, 0.64],
        [0.33, 0.78],
        [0.67, 0.8],
      ];
  // The looks drawn in manners keep a wide frame's upper two chips below its title, which they touched.
  const lower = (i: number) => (own && !vertical && i % 6 < 2 ? 0.05 : 0);
  // A chip stays inside the frame however long its words, and in a Short clear of the platform's buttons down the right
  // edge: its middle moves in from its spot as far as it needs to.
  const chipX = (text: string, sx: number, sy: number) => {
    const half = (widthOf(text, look.body, 34 * unit) + 60 * unit) / 2;
    const right =
      vertical && sy > SHORTS_RAIL.y - 0.08 ? SHORTS_RAIL.x - 0.01 : 0.96;
    return Math.max(
      0.04 * width + half,
      Math.min(sx * width, right * width - half),
    );
  };
  const stampAt = 16;
  const stampIn = interpolate(frame, [stampAt, stampAt + 7], [2.2, 1], {
    ...clamp,
    easing: OUT,
  });
  // Engraving prints the backdrop as a plate inside its ruled frame, as in an old book; the other looks fill the frame.
  const plate = look.name === "engraving" ? 46 * unit : 0;
  return (
    <AbsoluteFill style={{ opacity: leave }}>
      {scene.backdrop ? (
        <div
          style={{
            position: "absolute",
            inset: plate,
            overflow: "hidden",
            opacity: enter,
            boxShadow: plate ? `inset 0 0 0 ${2 * unit}px ${look.ink}` : undefined,
          }}
        >
          {/* a slow push in, so the still picture breathes */}
          <Img
            src={staticFile(`pictures/${scene.backdrop}.jpg`)}
            style={{
              width: "100%",
              height: "100%",
              objectFit: "cover",
              scale: `${interpolate(frame, [0, frames], [1, 1.06], clamp)}`,
            }}
          />
          {/* the title reads over a soft wash of the ground colour */}
          {scene.title || scene.kicker ? (
            <div
              style={{
                position: "absolute",
                left: 0,
                right: 0,
                top: 0,
                height: height * (vertical ? 0.3 : 0.36),
                background: `linear-gradient(${look.ground}e6 0%, ${look.ground}b3 55%, transparent)`,
              }}
            />
          ) : null}
        </div>
      ) : null}
      <AbsoluteFill
        style={{
          translate: `0px ${(1 - enter) * 60 * unit}px`,
          opacity: enter,
        }}
      >
        {scene.backdrop ? null : <Scenery setting={scene.setting} />}
        {/* a soft wash of the ground colour where the captions sit, so their dark type reads cleanly over busy
            scenery such as lit windows; none when no caption shows, where it only faded the scenery */}
        {quiet ? null : (
          <div
            style={{
              position: "absolute",
              left: 0,
              right: 0,
              bottom: captionBottom - 80 * unit,
              // a wide frame's captions take less height; a shorter wash leaves the scenery's lower details clean
              height: (vertical ? 340 : 290) * unit,
              background: `linear-gradient(transparent, ${look.ground}d9 32%, ${look.ground}d9 68%, transparent)`,
            }}
          />
        )}
      </AbsoluteFill>
      {Front ? (
        // it comes in with the setting, over whatever was on screen before
        <AbsoluteFill style={{ opacity: enter }}>
          <Front {...moment} />
        </AbsoluteFill>
      ) : null}
      {/* light on the hero: a turning fan of rays, or a soft halo */}
      {scene.hero ? (
        <div
          style={{
            position: "absolute",
            left: width / 2 - heroSize * 1.4,
            top: heroY - heroSize * 1.4,
            width: heroSize * 2.8,
            height: heroSize * 2.8,
            borderRadius: "50%",
            background:
              scene.effect === "rays"
                ? `repeating-conic-gradient(from ${frame * 0.5}deg, ${light}38 0deg 7deg, transparent 7deg 20deg)`
                : `radial-gradient(circle, ${light}55 0%, ${light}18 38%, transparent 66%)`,
            maskImage:
              "radial-gradient(circle, black 0%, black 30%, transparent 70%)",
            opacity: heroPop,
          }}
        />
      ) : null}
      {scene.effect === "fall"
        ? Array.from({ length: 26 }, (_, i) => {
            const speed = 2 + rand(i + 5) * 3;
            const y =
              ((frame * speed * unit + rand(i) * height) % (height + 100)) - 50;
            const x =
              rand(i + 30) * width + Math.sin(frame / 25 + i) * 20 * unit;
            const size = (14 + rand(i + 2) * 22) * unit;
            return (
              <div
                key={i}
                style={{
                  position: "absolute",
                  left: x,
                  top: y,
                  width: size,
                  height: size,
                  rotate: `${frame * (rand(i) - 0.5) * 6}deg`,
                  background: [look.accent3, light, "#ffffff"][i % 3],
                  clipPath:
                    "polygon(50% 0, 62% 38%, 100% 50%, 62% 62%, 50% 100%, 38% 62%, 0 50%, 38% 38%)",
                  opacity: 0.85,
                }}
              />
            );
          })
        : null}
      {scene.hero ? (
        <div
          style={{
            position: "absolute",
            left: width / 2 - heroSize / 2,
            top: heroY - heroSize / 2 + bob,
            scale: `${heroPop}`,
            rotate: `${(1 - heroPop) * -25 + Math.sin(frame / 30) * 2}deg`,
          }}
        >
          <Sticker name={scene.hero} size={heroSize} colour={look.accent} />
        </div>
      ) : null}
      {/* the words of the moment: a kicker and title up top, speech chips around the hero, a stamp across it */}
      <div
        style={{
          position: "absolute",
          // the sketchbook's scalloped sky runs across a wide frame's top, so the title comes down clear of it
          top:
            pad.top -
            20 * unit +
            (look.name === "sketchbook" && !vertical ? 30 * unit : 0),
          left: pad.left,
          right: pad.right,
          textAlign: "center",
          opacity: enter,
          translate: `0px ${(1 - enter) * -30 * unit}px`,
        }}
      >
        {scene.kicker ? (
          <div
            style={{
              ...fontStyle(look.label),
              fontSize: 28 * unit,
              color: look.dark ? look.accent3 : look.accent,
              marginBottom: 14 * unit,
            }}
          >
            {scene.kicker}
          </div>
        ) : null}
        {scene.title ? (
          <div
            style={{
              ...fontStyle(look.display),
              fontSize:
                (scene.title.length > 26 ? 70 : 92) *
                unit *
                headline(look.display),
              lineHeight: 1.05,
              textWrap: "balance",
              color: look.ink,
              textShadow:
                look.glow?.(look.accent) ??
                (look.dark ? "0 4px 18px rgba(0,0,0,0.5)" : undefined),
            }}
          >
            {scene.title}
          </div>
        ) : null}
      </div>
      {(scene.chips ?? []).map((chip, i) => {
        const [sx, sy] = chipSpots[i % chipSpots.length];
        const pop = spring({
          frame: frame - chipTimes[i],
          fps,
          config: { damping: 10, stiffness: 180, mass: 0.5 },
        });
        return (
          <div
            key={`${chip.text}-${i}`}
            style={{
              position: "absolute",
              left: chipX(chip.text, sx, sy),
              top:
                (sy + lower(i)) * height + Math.sin(frame / 16 + i) * 8 * unit,
              translate: "-50% -50%",
              scale: `${pop}`,
              rotate: `${(rand(i + 4) - 0.5) * 12}deg`,
              ...fontStyle(look.body),
              fontSize: 34 * unit,
              whiteSpace: "nowrap",
              padding: `${12 * unit}px ${24 * unit}px`,
              borderRadius: look.name === "engraving" ? 4 * unit : 999,
              color: look.name === "engraving" ? look.ink : "#23201b",
              backgroundColor:
                look.name === "engraving" ? look.ground : "#fffaf1",
              border:
                look.name === "engraving"
                  ? `${3 * unit}px solid ${look.ink}`
                  : undefined,
              boxShadow: `0 ${8 * unit}px ${18 * unit}px rgba(0,0,0,0.25)`,
              // pixel: a square speech box, square to the grid, with a hard shadow
              ...(look.name === "pixel"
                ? {
                    rotate: "0deg",
                    borderRadius: 0,
                    color: look.ink,
                    backgroundColor: "#fffaf0",
                    border: `${5 * unit}px solid ${look.ink}`,
                    boxShadow: `${9 * unit}px ${9 * unit}px 0 ${look.accent2}`,
                  }
                : {}),
              ...own?.chip(unit, i),
            }}
          >
            {chip.text}
          </div>
        );
      })}
      {scene.stamp ? (
        <div
          style={{
            position: "absolute",
            left: width / 2,
            top: heroY + heroSize * 0.42,
            translate: "-50% -50%",
            rotate: "-9deg",
            scale: `${stampIn}`,
            opacity: interpolate(frame, [stampAt, stampAt + 3], [0, 1], clamp),
            ...fontStyle(look.display),
            textTransform: "uppercase",
            fontSize: 96 * unit * headline(look.display),
            lineHeight: 1,
            color: look.accent,
            border: `${8 * unit}px solid ${look.accent}`,
            borderRadius: 14 * unit,
            padding: `${8 * unit}px ${30 * unit}px`,
            backgroundColor: look.dark
              ? "rgba(0,0,0,0.25)"
              : "rgba(255,250,241,0.6)",
            textShadow: look.glow?.(look.accent),
            boxShadow: look.glow ? `0 0 30px ${look.accent}88` : undefined,
            whiteSpace: "nowrap",
            ...own?.stamp?.(unit),
          }}
        >
          {scene.stamp}
        </div>
      ) : null}
    </AbsoluteFill>
  );
};
