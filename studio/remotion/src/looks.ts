import type { IconWeight } from "@phosphor-icons/react";
import {
  fontFamily as andika,
  loadFont as loadAndika,
} from "@remotion/google-fonts/Andika";
import { loadFont as loadBricolage } from "@remotion/google-fonts/BricolageGrotesque";
import {
  fontFamily as caveat,
  loadFont as loadCaveat,
} from "@remotion/google-fonts/Caveat";
import {
  fontFamily as caveatBrush,
  loadFont as loadCaveatBrush,
} from "@remotion/google-fonts/CaveatBrush";
import {
  fontFamily as dela,
  loadFont as loadDela,
} from "@remotion/google-fonts/DelaGothicOne";
import {
  fontFamily as dmSans,
  loadFont as loadDmSans,
} from "@remotion/google-fonts/DMSans";
import {
  fontFamily as dmSerif,
  loadFont as loadDmSerif,
} from "@remotion/google-fonts/DMSerifDisplay";
import {
  fontFamily as fredoka,
  loadFont as loadFredoka,
} from "@remotion/google-fonts/Fredoka";
import { loadFont as loadInstrument } from "@remotion/google-fonts/InstrumentSerif";
import {
  fontFamily as laila,
  loadFont as loadLaila,
} from "@remotion/google-fonts/Laila";
import { loadFont as loadManrope } from "@remotion/google-fonts/Manrope";
import {
  fontFamily as nunito,
  loadFont as loadNunito,
} from "@remotion/google-fonts/Nunito";
import { loadFont as loadPlayfair } from "@remotion/google-fonts/PlayfairDisplay";
import { loadFont as loadPixelify } from "@remotion/google-fonts/PixelifySans";
import { loadFont as loadJakarta } from "@remotion/google-fonts/PlusJakartaSans";
import {
  fontFamily as rozha,
  loadFont as loadRozha,
} from "@remotion/google-fonts/RozhaOne";
import {
  fontFamily as shantell,
  loadFont as loadShantell,
} from "@remotion/google-fonts/ShantellSans";
import { loadFont as loadSilkscreen } from "@remotion/google-fonts/Silkscreen";
import { loadFont as loadSpaceGrotesk } from "@remotion/google-fonts/SpaceGrotesk";
import {
  fontFamily as youngSerif,
  loadFont as loadYoungSerif,
} from "@remotion/google-fonts/YoungSerif";
import type { Palette } from "./motion";
import type { LookName } from "./types";

const latin = { subsets: ["latin" as const] };
const jakarta = loadJakarta("normal", {
  weights: ["700", "800"],
  ...latin,
});
const instrument = loadInstrument("italic", { weights: ["400"], ...latin });
const playfair = loadPlayfair("normal", { weights: ["800"], ...latin });
loadPlayfair("italic", { weights: ["700"], ...latin });
const manrope = loadManrope("normal", { weights: ["700", "800"], ...latin });
const bricolage = loadBricolage("normal", { weights: ["800"], ...latin });
const pixelify = loadPixelify("normal", { weights: ["700"], ...latin });
const silkscreen = loadSilkscreen("normal", { weights: ["400"], ...latin });
const grotesk = loadSpaceGrotesk("normal", { weights: ["700"], ...latin });

export type Font = {
  family: string;
  weight: number;
  style?: "italic";
  upper?: boolean;
  tracking?: string;
  wide?: number; // average width of a character in ems, so headlines can be kept inside the frame
  scale?: number; // how much bigger an emphasised word is drawn, so a lighter accent face matches the headline
  hot?: number; // how much bigger again inside big text, so the emphasised words stand out from the rest
  heavy?: string; // a stroke round each letter of an emphasised word, for a face with only one light weight
  lining?: boolean; // even, full-height numerals from a face whose own numerals rise and fall ("1,000" read "1,ooo")
};

type Loading = { waitUntilDone: () => Promise<unknown> };

// One art direction. Each takes the mood of a reference (palette, texture, energy) and draws motifs of its own, in
// backdrops.tsx or, from folk on, in its own file in manners/. Type is restrained: one clean face for headlines, one
// contrasting accent, one face for captions.
export type Look = {
  name: LookName;
  dark: boolean;
  ground: string; // the backdrop's base colour
  ink: string; // main text on the backdrop
  soft: string; // secondary text and hairlines
  accent: string; // emphasis, the spoken word, the last row of a compare
  accent2: string;
  accent3: string;
  onAccent: string; // text drawn on an accent fill
  hotOnVideo: string; // the accent drawn over the speaker's video
  display: Font; // headlines
  flair: Font; // emphasised words
  body: Font; // rows, items, small text
  label: Font; // tags, the brand
  caption: Font;
  icon: IconWeight;
  motion: Palette; // the colours of a moving picture's parts
  glow?: (colour: string) => string; // an optional text-shadow; no current look uses one
  load?: () => Loading[]; // fetches the look's fonts; the first four looks load theirs with this file
};

export const LOOKS: Record<LookName, Look> = {
  // Cut paper, warm and handmade: torn sheets and paper petals on a warm paper ground.
  paper: {
    name: "paper",
    dark: false,
    ground: "#ece3d1",
    ink: "#23201b",
    soft: "#776d60",
    accent: "#d4502a",
    accent2: "#2c7a77",
    accent3: "#e7b04a",
    onAccent: "#fff8ee",
    hotOnVideo: "#ffc75a",
    display: {
      family: jakarta.fontFamily,
      weight: 800,
      tracking: "-0.035em",
      wide: 0.6,
    },
    flair: {
      family: instrument.fontFamily,
      weight: 400,
      style: "italic",
      tracking: "-0.01em",
      scale: 1.2,
    },
    body: { family: jakarta.fontFamily, weight: 700, tracking: "-0.015em" },
    label: {
      family: jakarta.fontFamily,
      weight: 800,
      upper: true,
      tracking: "0.18em",
    },
    caption: { family: jakarta.fontFamily, weight: 800, tracking: "-0.01em" },
    icon: "fill",
    motion: {
      red: "#d4502a",
      gold: "#e7b04a",
      green: "#6d9b78",
      pink: "#e39a86",
      brown: "#a9754a",
      blue: "#6fa7a5",
      pale: "#fffaf1",
      dark: "#23201b",
    },
  },
  // An engraved print: ivory paper, fine guilloché lines and a drawn ornamental frame, a high-contrast serif.
  engraving: {
    name: "engraving",
    dark: false,
    ground: "#efe7d6",
    ink: "#1c1a17",
    soft: "#6d6352",
    accent: "#a3271f",
    accent2: "#1c1a17",
    accent3: "#b8893a",
    onAccent: "#f8f2e4",
    hotOnVideo: "#f1c46b",
    display: {
      family: playfair.fontFamily,
      weight: 800,
      tracking: "-0.02em",
      wide: 0.56,
    },
    flair: {
      family: playfair.fontFamily,
      weight: 700,
      style: "italic",
      scale: 1.02,
    },
    body: { family: manrope.fontFamily, weight: 700, tracking: "-0.01em" },
    label: {
      family: manrope.fontFamily,
      weight: 800,
      upper: true,
      tracking: "0.26em",
    },
    caption: { family: manrope.fontFamily, weight: 800 },
    icon: "regular",
    motion: {
      red: "#b5553f",
      gold: "#c9a35a",
      green: "#8f9a6c",
      pink: "#cf9c8c",
      brown: "#9c7a52",
      blue: "#8a9c9a",
      pale: "#f8f2e4",
      dark: "",
    },
  },
  // Flat, grainy editorial, in light colours: warm cream with Swiss-style blocks of orange, mustard and soft blue, deep
  // green type, a chunky grotesque and a fine italic.
  editorial: {
    name: "editorial",
    dark: false,
    ground: "#f4ecdc",
    ink: "#173f35",
    soft: "#6d877c",
    accent: "#e2603a",
    accent2: "#86b8d4",
    accent3: "#f0bf4c",
    onAccent: "#173f35",
    hotOnVideo: "#f5cf4a",
    display: {
      family: bricolage.fontFamily,
      weight: 800,
      tracking: "-0.035em",
      wide: 0.58,
    },
    flair: {
      family: instrument.fontFamily,
      weight: 400,
      style: "italic",
      scale: 1.18,
    },
    body: { family: jakarta.fontFamily, weight: 700, tracking: "-0.015em" },
    label: {
      family: jakarta.fontFamily,
      weight: 800,
      upper: true,
      tracking: "0.18em",
    },
    caption: { family: jakarta.fontFamily, weight: 800, tracking: "-0.01em" },
    icon: "duotone",
    motion: {
      red: "#e2603a",
      gold: "#f0bf4c",
      green: "#4f8a74",
      pink: "#f0a58d",
      brown: "#c0794a",
      blue: "#86b8d4",
      pale: "#fffaf0",
      dark: "",
    },
  },
  // Light pixel art, like an old storybook game in daylight: a cream ground with a faint grid, stepped clouds and
  // green pixel hills, soft blue and sunny yellow blocks with hard square shadows, a pixel face for headlines and a
  // clean grotesk for reading.
  pixel: {
    name: "pixel",
    dark: false,
    ground: "#f5f0df",
    ink: "#2c3a55",
    soft: "#76809a",
    accent: "#e5733a",
    accent2: "#7fbde3",
    accent3: "#f5c74f",
    onAccent: "#fffaf0",
    hotOnVideo: "#ffd166",
    display: {
      family: pixelify.fontFamily,
      weight: 700,
      tracking: "-0.01em",
      wide: 0.6,
    },
    flair: {
      family: pixelify.fontFamily,
      weight: 700,
      scale: 1.06,
    },
    body: { family: grotesk.fontFamily, weight: 700, tracking: "-0.015em" },
    label: {
      family: silkscreen.fontFamily,
      weight: 400,
      upper: true,
      tracking: "0.08em",
    },
    caption: { family: jakarta.fontFamily, weight: 800, tracking: "-0.01em" },
    icon: "fill",
    motion: {
      red: "#e5733a",
      gold: "#f5c74f",
      green: "#8cc07a",
      pink: "#f2a7b5",
      brown: "#b97a4b",
      blue: "#7fbde3",
      pale: "#fffaf0",
      dark: "#2c3a55",
    },
  },
  // Indian folk painting, after Pichwai and Madhubani cloths: a cream ground in a patterned border, a swaying toran of
  // mango leaves and marigolds, a lotus pond, fine ink outlines, and lotus pink, leaf green and gold.
  folk: {
    name: "folk",
    dark: false,
    ground: "#f8efdc",
    ink: "#42292f",
    soft: "#7d635e",
    accent: "#b23a5c",
    accent2: "#5f8f6b",
    accent3: "#dcae4f",
    onAccent: "#fff6e6",
    hotOnVideo: "#f3cf7a",
    display: {
      family: rozha,
      weight: 400,
      tracking: "-0.005em",
      wide: 0.58,
    },
    flair: { family: rozha, weight: 400, scale: 1.04 },
    body: { family: laila, weight: 700, tracking: "-0.005em" },
    label: { family: laila, weight: 700, upper: true, tracking: "0.16em" },
    caption: { family: laila, weight: 700 },
    icon: "fill",
    motion: {
      red: "#b23a5c",
      gold: "#dcae4f",
      green: "#5f8f6b",
      pink: "#e6a6b3",
      brown: "#a8714d",
      blue: "#82b3a8",
      pale: "#fff6e6",
      dark: "#42292f",
      glow: "",
    },
    load: () => [
      loadRozha("normal", { weights: ["400"], ...latin }),
      loadLaila("normal", { weights: ["700"], ...latin }),
    ],
  },
  // Storybook watercolour: soft washes that bleed and dry with a darker edge, loose ink grass, birds and a kite, and a
  // warm bookish serif with handwritten asides.
  watercolour: {
    name: "watercolour",
    dark: false,
    ground: "#faf6ec",
    ink: "#2f3a4a",
    soft: "#66727f",
    accent: "#c4513f",
    accent2: "#6f9fc8",
    accent3: "#efc56d",
    onAccent: "#fffaf0",
    hotOnVideo: "#f7d489",
    display: {
      family: youngSerif,
      weight: 400,
      tracking: "-0.015em",
      wide: 0.58,
      lining: true,
    },
    flair: { family: caveat, weight: 700, scale: 1.3 },
    body: { family: andika, weight: 700, tracking: "-0.01em" },
    label: { family: andika, weight: 700, upper: true, tracking: "0.16em" },
    caption: { family: andika, weight: 700, tracking: "-0.005em" },
    icon: "fill",
    motion: {
      red: "#c4513f",
      gold: "#efc56d",
      green: "#8fb07d",
      pink: "#e5a3a0",
      brown: "#b58a63",
      blue: "#6f9fc8",
      pale: "#fffaf0",
      dark: "",
    },
    load: () => [
      loadYoungSerif("normal", { weights: ["400"], ...latin }),
      loadCaveat("normal", { weights: ["700"], ...latin }),
      loadAndika("normal", { weights: ["700"], ...latin }),
    ],
  },
  // A two-ink risograph print on cream stock: pink and teal laid over each other in halftone, never quite in register,
  // with an unprinted margin and a heavy poster face.
  riso: {
    name: "riso",
    dark: false,
    ground: "#f6efdf",
    ink: "#24394b",
    soft: "#5e6f78",
    accent: "#d93a66",
    accent2: "#1f9e9a",
    accent3: "#f9b3bf",
    onAccent: "#fff8ea",
    hotOnVideo: "#ffb0c0",
    display: {
      family: dela,
      weight: 400,
      tracking: "-0.01em",
      wide: 0.74,
    },
    flair: {
      family: dmSerif,
      weight: 400,
      style: "italic",
      scale: 1.2,
    },
    body: { family: dmSans, weight: 700, tracking: "-0.02em" },
    label: { family: dmSans, weight: 800, upper: true, tracking: "0.16em" },
    caption: { family: dmSans, weight: 800, tracking: "-0.015em" },
    icon: "fill",
    motion: {
      red: "#f07c9a",
      gold: "#f9b3bf",
      green: "#8fd0c8",
      pink: "#f9b3bf",
      brown: "#8fd0c8",
      blue: "#4fb5b0",
      pale: "#fffaf0",
      dark: "",
      glow: "#f9b3bf",
    },
    load: () => [
      loadDela("normal", { weights: ["400"], ...latin }),
      loadDmSerif("italic", { weights: ["400"], ...latin }),
      loadDmSans("normal", { weights: ["700", "800"], ...latin }),
    ],
  },
  // Class notes: a page of a spiral notebook, pencil doodles that draw themselves, marker headlines and highlighter.
  sketchbook: {
    name: "sketchbook",
    dark: false,
    ground: "#fbf6e9",
    ink: "#2d3550",
    soft: "#666e88",
    accent: "#d94f38",
    accent2: "#4f8fd0",
    accent3: "#ffe27a",
    onAccent: "#fffdf4",
    hotOnVideo: "#ffe27a",
    display: {
      family: shantell,
      weight: 800,
      tracking: "-0.02em",
      wide: 0.62,
    },
    flair: {
      family: caveatBrush,
      weight: 400,
      scale: 1.16,
      hot: 1.22,
      heavy: "0.055em",
    },
    body: { family: shantell, weight: 700, tracking: "-0.015em" },
    label: { family: shantell, weight: 700, upper: true, tracking: "0.1em" },
    caption: { family: nunito, weight: 800, tracking: "-0.005em" },
    icon: "bold",
    motion: {
      red: "#f08a78",
      gold: "#ffe27a",
      green: "#8cc474",
      pink: "#f6b3c0",
      brown: "#c79a6b",
      blue: "#8fc0ee",
      pale: "#fffdf6",
      dark: "",
    },
    load: () => [
      loadShantell("normal", { weights: ["700", "800"], ...latin }),
      loadCaveatBrush("normal", { weights: ["400"], ...latin }),
      loadNunito("normal", { weights: ["800"], ...latin }),
    ],
  },
  // Soft clay: puffy pastel shapes modelled in soft light, like a stop-motion set, with rounded type.
  clay: {
    name: "clay",
    dark: false,
    ground: "#fbeee3",
    ink: "#4a3b52",
    soft: "#77667a",
    accent: "#d8573c",
    accent2: "#7ccbb4",
    accent3: "#f7cf6b",
    onAccent: "#fffaf4",
    hotOnVideo: "#ffd98a",
    display: {
      family: fredoka,
      weight: 700,
      tracking: "-0.01em",
      wide: 0.58,
    },
    flair: { family: fredoka, weight: 700, scale: 1.04 },
    body: { family: nunito, weight: 900, tracking: "-0.015em" },
    label: { family: nunito, weight: 900, upper: true, tracking: "0.14em" },
    caption: { family: nunito, weight: 800, tracking: "-0.005em" },
    icon: "fill",
    motion: {
      red: "#ef7f63",
      gold: "#f7cf6b",
      green: "#8fcfa9",
      pink: "#f6b3c0",
      brown: "#d39a73",
      blue: "#a9d3ea",
      pale: "#fff6ec",
      dark: "#4a3b52",
      shade: "",
      glow: "",
    },
    load: () => [
      loadFredoka("normal", { weights: ["700"], ...latin }),
      loadNunito("normal", { weights: ["800", "900"], ...latin }),
    ],
  },
};

// How much smaller a headline is set in a wide face, so its lines break where the other looks' do.
export const headline = (font: Font) => Math.min(1, 0.62 / (font.wide ?? 0.62));

export const fontStyle = (font: Font): React.CSSProperties => ({
  fontFamily: font.family,
  fontWeight: font.weight,
  fontStyle: font.style ?? "normal",
  textTransform: font.upper ? "uppercase" : "none",
  letterSpacing: font.tracking ?? "normal",
  fontVariantNumeric: font.lining ? "lining-nums" : undefined,
});
