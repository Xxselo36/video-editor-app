/**
 * The real caption engine (lib/captions), loaded on demand: the landing
 * draws its captions with the same code as the editor and the export, so
 * pages, fonts, colours and animations are the product's own. Imported
 * module by module (never the barrel) and only when a caption is about to
 * show, so none of it is in the landing's first load. Devanagari brings
 * HarfBuzz with it (fonts.ts), only for Hindi pages.
 */
import type { CaptionRenderer } from "@/lib/captions/cache";
import type { ringBounds, slotBox } from "@/lib/captions/draw";
import type { ensureFonts } from "@/lib/captions/fonts";
import type { resolveStyle } from "@/lib/captions/presets";

export type Engine = {
  CaptionRenderer: typeof CaptionRenderer;
  resolveStyle: typeof resolveStyle;
  ensureFonts: typeof ensureFonts;
  ringBounds: typeof ringBounds;
  slotBox: typeof slotBox;
};

let loading: Promise<Engine> | null = null;

export function loadEngine(): Promise<Engine> {
  if (!loading) {
    loading = Promise.all([
      import("@/lib/captions/cache"),
      import("@/lib/captions/presets"),
      import("@/lib/captions/fonts"),
      import("@/lib/captions/draw"),
    ]).then(([cache, presets, fonts, draw]) => {
      // One browser loader for the page: each face loads (and revalidates) once.
      fonts.setDefaultFontLoader(fonts.browserFontLoader());
      return {
        CaptionRenderer: cache.CaptionRenderer,
        resolveStyle: presets.resolveStyle,
        ensureFonts: fonts.ensureFonts,
        ringBounds: draw.ringBounds,
        slotBox: draw.slotBox,
      };
    });
    loading.catch(() => {
      loading = null;
    });
  }
  return loading;
}
