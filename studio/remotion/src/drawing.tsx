import React from "react";
import {
  AbsoluteFill,
  Easing,
  interpolate,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

// Small helpers every drawn part shares: easing, repeatable random numbers, film grain, a scene's change of place.

export const OUT = Easing.bezier(0.16, 1, 0.3, 1);
export const clamp = {
  extrapolateLeft: "clamp",
  extrapolateRight: "clamp",
} as const;

// A repeatable random number for a seed, so every render of a frame is identical.
export const rand = (seed: number) => {
  const x = Math.sin(seed * 127.1 + 311.7) * 43758.5453;
  return x - Math.floor(x);
};

// Film grain that changes every other frame, so flat colour never looks dead.
export const Grain: React.FC<{ opacity: number; blend?: string }> = ({
  opacity,
  blend = "multiply",
}) => {
  const frame = useCurrentFrame();
  const { width, height } = useVideoConfig();
  const seed = Math.floor(frame / 2) % 12;
  return (
    <AbsoluteFill
      style={{
        opacity,
        mixBlendMode: blend as React.CSSProperties["mixBlendMode"],
      }}
    >
      <svg width={width} height={height}>
        <filter id={`grain-${seed}`}>
          <feTurbulence
            type="fractalNoise"
            baseFrequency="0.85"
            numOctaves="2"
            seed={seed}
            stitchTiles="stitch"
          />
          <feColorMatrix type="saturate" values="0" />
        </filter>
        <rect width="100%" height="100%" filter={`url(#grain-${seed})`} />
      </svg>
    </AbsoluteFill>
  );
};

// The number of the scene on screen, how far into it we are, and how far the speaker's video has come into its part of
// the frame, now and as the scene began (0 to 1): what a backdrop needs to change with each idea and keep its motifs
// clear of the video.
export type BeatProps = {
  beat: number;
  beatFrame: number;
  split: number;
  splitWas: number;
};
// The same with the clip's own frame, for a part inside a scene that has to move with the backdrop.
export type Moment = BeatProps & { frame: number };

// 0 → 1 over the first frames of a scene, for moving the backdrop's motifs to their new places on each idea.
export const useChange = (beat: number, beatFrame: number) =>
  beat === 0
    ? 1
    : interpolate(beatFrame, [0, 18], [0, 1], { ...clamp, easing: OUT });

// The arrangement of the scene before and of this one, from the few a look's motifs take turns through.
export const turns = <T,>(arrangements: readonly T[], beat: number): [T, T] => [
  arrangements[Math.max(0, beat - 1) % arrangements.length],
  arrangements[beat % arrangements.length],
];

export const between = (from: number, to: number, t: number) =>
  from + (to - from) * t;

// A motif's way across the frame from its place in one scene to its place in the next: how far along it is (`at`), how far
// over on the right (`right`, which whatever depends on its side follows), and how much of it shows (`shown`). It glides,
// unless that would sweep it from side to side behind the words: then it fades (`fade`) where it stood and comes up where
// it will stand. Beside a graphic in a wide frame the video has the left side, and hides what stands there.
export const usePassage = (
  from: number,
  to: number,
  { beat, beatFrame, split, splitWas }: BeatProps,
) => {
  const { width, height } = useVideoConfig();
  const glide = useChange(beat, beatFrame);
  const across = Math.abs(to - from) > 0.8;
  const t = interpolate(beatFrame, [0, 16], [0, 1], clamp);
  const at = across ? Math.round(t) : glide;
  const fade = across ? Math.abs(1 - 2 * t) : 1;
  const right = between(from > 0.5 ? 1 : 0, to > 0.5 ? 1 : 0, at);
  // what the video hid as the scene began doesn't come out only to fade
  const behind = across && !at ? Math.max(split, splitWas) : split;
  return {
    at,
    right,
    fade,
    shown: fade * (height > width ? 1 : 1 - behind * (1 - right)),
  };
};
