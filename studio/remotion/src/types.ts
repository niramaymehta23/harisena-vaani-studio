import type { LottieAnimationData } from "@remotion/lottie";

export type Format = "short" | "long";
export type LookName =
  | "paper"
  | "engraving"
  | "editorial"
  | "pixel"
  | "folk"
  | "watercolour"
  | "riso"
  | "sketchbook"
  | "clay";

// full: the graphic fills the screen. split: the speaker's video takes the top half (the left half in a long clip)
// and the graphic sits in the other half.
export type Layout = "full" | "split";

type Timed = { at?: number; icon?: string };

type Base = { from: number; to: number };
// `art` is one to three icon names drawn as big sticker illustrations of the scene's idea.
// `captions: false` hides the captions while the graphic is up, where they would contradict or crowd it.
type Graphic = Base & {
  layout?: Layout;
  icon?: string;
  art?: string[];
  captions?: boolean;
};

export type HookScene = Graphic & {
  type: "hook";
  headline: string;
  kicker?: string;
  emphasis?: string[];
};
export type PunchScene = Graphic & {
  type: "punch";
  text: string;
  sub?: string;
  emphasis?: string[];
};
export type QuoteScene = Graphic & {
  type: "quote";
  text: string;
  emphasis?: string[];
  sub?: string; // who said it
};
export type CompareScene = Graphic & {
  type: "compare";
  title: string;
  rows: (Timed & { left: string; right: string; left_icon?: string })[];
};
export type ListScene = Graphic & {
  type: "list";
  title: string;
  items: (Timed & { text: string })[];
};
export type AgnaScene = Graphic & {
  type: "agna";
  text: string;
  label?: string;
  emphasis?: string[];
};
export type StoryScene = Graphic & {
  type: "story";
  place?: string;
  lines: (Timed & { text: string })[];
};
export type SpeakerScene = Base & {
  type: "speaker";
  label?: string;
  focus?: number;
};
export type EndScene = Graphic & {
  type: "end";
  text: string;
  sub?: string;
  emphasis?: string[];
};

// A full-screen illustrated moment: a setting drawn in layers, a hero object under light, and the moment's words.
export type Setting = "city" | "palace" | "water" | "hills" | "arch" | "sky";
export type PictureScene = Graphic & {
  type: "picture";
  setting: Setting;
  // a generated picture of the whole place, drawn instead of the setting
  backdrop?: string;
  hero?: string;
  kicker?: string;
  title?: string;
  chips?: (Timed & { text: string })[];
  stamp?: string;
  effect?: "rays" | "fall";
};

export type GraphicScene =
  | PictureScene
  | HookScene
  | PunchScene
  | QuoteScene
  | CompareScene
  | ListScene
  | AgnaScene
  | StoryScene
  | EndScene;

export type Scene = GraphicScene | SpeakerScene;

export type CaptionPage = { text: string; from: number; to: number };

export type ClipProps = {
  format: Format;
  fps: number;
  duration: number;
  hasAudio: boolean;
  hasVideo: boolean;
  style: LookName;
  scenes: Scene[];
  captions: CaptionPage[];
  pictures?: string[]; // names of generated pictures: public/pictures/<name>.png, or <name>.jpg for a backdrop
  motions?: Record<string, LottieAnimationData>; // the moving pictures the storyboard lists, by name
  joins?: number[]; // clip times where two pieces of the recording meet, each under a full-screen graphic
};
