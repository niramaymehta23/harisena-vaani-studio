import { useLook } from "../theme";
import type { LookName } from "../types";
import { clay } from "./clay";
import { folk } from "./folk";
import type { Manner } from "./kit";
import { riso } from "./riso";
import { sketchbook } from "./sketchbook";
import { watercolour } from "./watercolour";

// The first four looks, drawn inside the shared parts. The others are each drawn in a file of their own here.
export type SharedLook = "paper" | "engraving" | "editorial" | "pixel";

export const MANNERS: Record<Exclude<LookName, SharedLook>, Manner> = {
  folk,
  watercolour,
  riso,
  sketchbook,
  clay,
};

// How the clip's look draws its parts, or undefined for a look the shared parts draw themselves.
export const useManner = (): Manner | undefined =>
  (MANNERS as Partial<Record<LookName, Manner>>)[useLook().name];
