import { loadFont } from "@remotion/fonts";
import { Easing, staticFile } from "remotion";

// CleoCuts brand tokens (source of truth: web/src/app/globals.css).
export const C = {
  surface0: "#0b0a10",
  surface1: "#131217",
  surface2: "#1b1a22",
  border: "#23222b",
  borderStrong: "#545267",
  textStrong: "#f5f3fa",
  textBody: "#c4c0d0",
  textMuted: "#8b869a",
  brand: "#8b5cf6",
  brandSolid: "#7c3aed",
  brandHover: "#a78bfa",
  accent: "#ec4899",
  // Voice-command colors: fixed, never swap.
  cmdStart: "#5a9fff",
  cmdCut: "#f26e6e",
  cmdKeep: "#4ecc77",
  cmdFinish: "#b979ff",
  cmdStopGo: "#f5b54d",
} as const;

export const FONT = "CleoSans";
export const CAPTION_FONT = "Bangers";

loadFont({ family: FONT, url: staticFile("fonts/InterDisplay-Bold.ttf"), weight: "700" });
loadFont({ family: CAPTION_FONT, url: staticFile("fonts/Bangers-Regular.ttf") });

const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
/** Brand curve: entrances, short rises, fades in. */
export const OUT = { ...clamp, easing: Easing.bezier(0.16, 1, 0.3, 1) };
/** Something already on screen travels. */
export const MOVE = { ...clamp, easing: Easing.bezier(0.77, 0, 0.175, 1) };
export const LINEAR = clamp;

// Keep key content out of TikTok's own UI: caption/buttons at the bottom,
// action rail on the right.
export const SAFE = { top: 150, bottom: 360, side: 80 } as const;
