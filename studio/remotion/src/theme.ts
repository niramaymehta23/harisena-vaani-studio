import type { LottieAnimationData } from "@remotion/lottie";
import { createContext, useContext } from "react";
import { useVideoConfig } from "remotion";
import type { Moment } from "./drawing";
import { LOOKS, type Look } from "./looks";

export const LookContext = createContext<Look>(LOOKS.paper);
export const useLook = () => useContext(LookContext);

// Whether the graphic being drawn shares the screen with the speaker's video, and so has less room.
export const SplitContext = createContext(false);
// Whether the graphic being drawn keeps the captions off (`"captions": false`), so it may use their part of the frame.
// Reserving it anyway left a full-screen graphic sitting high, with an empty band below it.
export const QuietContext = createContext(false);
// Where the clip is, for a part inside a scene that has to move with the backdrop behind it.
export const MomentContext = createContext<Moment>({
  beat: 0,
  beatFrame: 0,
  split: 0,
  splitWas: 0,
  frame: 0,
});
// Names of the clip's generated illustrations; a sticker with one of these names draws the picture, not an icon.
export const PicturesContext = createContext<string[]>([]);
// The clip's moving pictures (Lottie files) by name; a sticker with one of these names plays it.
export const MotionsContext = createContext<
  Record<string, LottieAnimationData>
>({});

export type Rect = { x: number; y: number; w: number; h: number };

// Where things go. Sizes scale with the short side, so one design works at 1080x1920 and 1920x1080. The safe areas
// keep text clear of the buttons and titles that Shorts and Reels draw over the bottom and right of the video.
export const frameGeometry = (width: number, height: number) => {
  const vertical = height > width;
  // A long clip's wide frame gets slightly bigger type, so graphics don't look lost in it.
  const unit = (Math.min(width, height) / 1080) * (vertical ? 1 : 1.12);
  const full: Rect = { x: 0, y: 0, w: width, h: height };
  // The speaker's part of a split scene: the top of a Short, the left half of a long clip.
  const half: Rect = vertical
    ? { x: 0, y: 0, w: width, h: 760 }
    : { x: 0, y: 0, w: width / 2, h: height };
  // The speaker full screen. In a Short the wide video would have to be cropped to a third of its width to fill the
  // frame, which is far too close, so it sits in a tall band instead, with a blurred copy of itself around it. The band
  // stops high enough to leave his caption room to sit centred under it (captionSpace).
  const stage: Rect = vertical
    ? { x: 46, y: 200, w: width - 92, h: 1000 }
    : full;
  return {
    vertical,
    unit,
    full,
    half,
    stage,
    // In a Short, the open space under his video while he is on screen alone: from the video's bottom to the top of the
    // platform's title. His caption sits centred in it, clear of the video, never against it.
    captionSpace: vertical
      ? { top: stage.y + stage.h, bottom: height * SHORTS_RAIL.bottom }
      : null,
    // The video's place when no video is on screen: the half, moved out of the frame.
    hidden: vertical
      ? { ...half, y: -half.h - 40 }
      : { ...half, x: -half.w - 40 },
    // Padding around a full-screen graphic. Its bottom stops above the captions. A Short's sides are even and wide
    // enough to keep text clear of the like and comment buttons down its right edge (see SHORTS_RAIL).
    fullPad: vertical
      ? { top: 250, bottom: 600, left: 150, right: 150 }
      : { top: 120, bottom: 240, left: 170, right: 170 },
    // Padding around a graphic in the other part of a split scene, between the video and the captions. A long clip's
    // captions go under the video, so its graphic needs no room kept for them: it centres beside the video.
    splitPad: vertical
      ? { top: 850, bottom: 590, left: 150, right: 150 }
      : { top: 120, bottom: 120, left: width / 2 + 80, right: 120 },
    // The captions always sit in the same place: low in the frame, above the platform's own buttons and title.
    captionBottom: vertical ? 400 : 70,
    captionWidth: vertical ? 820 : 1500,
  };
};

// What a Short's platform draws over the video, as shares of the frame: the title, channel and music across the bottom
// fifth, and the like, comment and share buttons down the right edge from a little above the middle. Nothing that
// matters goes there, and no decoration either.
export const SHORTS_RAIL = { x: 0.86, y: 0.45, bottom: 0.8 };

export const useLayout = () => {
  const { width, height } = useVideoConfig();
  const split = useContext(SplitContext);
  const quiet = useContext(QuietContext);
  const geometry = frameGeometry(width, height);
  const pad = split ? geometry.splitPad : geometry.fullPad;
  return {
    ...geometry,
    split,
    // Graphics in a split scene are drawn a little smaller so they fit their part.
    unit: geometry.unit * (split ? (geometry.vertical ? 0.9 : 0.95) : 1),
    // With no captions, the content centres in the frame's open area: in a Short, the part above the platform's title.
    pad: quiet
      ? { ...pad, bottom: geometry.vertical ? 400 : geometry.fullPad.top }
      : pad,
  };
};

// Longer text gets a smaller size, so it fills the frame without overflowing.
export const sizeFor = (
  text: string,
  big: number,
  medium: number,
  small: number,
) => (text.length <= 26 ? big : text.length <= 56 ? medium : small);
