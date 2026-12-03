"use client";
/**
 * /app/new: the start of a video.
 *
 * - Browsers on the v2 editor (features/editor/v2/flag.ts: the default,
 *   or ?editor=v2 with NEXT_PUBLIC_EDITOR_V2=optin) get "Neues Video",
 *   then "Untertitel wählen" (StartScreen): its own chunk, like the
 *   caption engine and the upload code it loads (/app/new's first load
 *   stays in budget for everyone).
 * - Everyone else keeps the v1 flow exactly as before: workflow picker →
 *   file → settings (LegacyNewVideoPage), a chunk of its own as well
 *   (prerendered where it is the build's default).
 *
 * The page is prerendered with the build's default (EDITOR_V2); the
 * browser's own choice (localStorage, ?editor=) is read after mount, so
 * the first paint always matches the server's.
 */
import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import { preload } from "react-dom";
import { AppPage } from "@/components/AppPage";
import { useStartKey } from "@/components/shell/startKey";
import { EDITOR_V2, readChoice } from "@/features/editor/v2/flag";
import { FRONT_SIZES, FRONT_STILL, still, stillSrcSet } from "./exampleStills";

const LegacyNewVideoPage = dynamic(() => import("./LegacyNewVideoPage").then((m) => m.LegacyNewVideoPage), {
  loading: () => <AppPage width="2xl">{null}</AppPage>,
});

const StartScreen = dynamic(() => import("./StartScreen").then((m) => m.StartScreen), {
  ssr: false,
  // The shape of "Neues Video" (its card) while the chunk loads, where the
  // card will be: the title's place only from 960 px (a phone's title is
  // in the top bar), the card's height that of .pick (start.module.css).
  loading: () => (
    <div className="flex max-w-[820px] flex-col gap-4 min-[960px]:gap-7" data-testid="start-loading">
      <div className="hidden h-11 w-44 rounded-lg bg-[var(--surface-1)] motion-safe:animate-pulse min-[960px]:block" />
      <div className="min-h-[max(380px,calc(100svh-var(--app-chrome,150px)))] rounded-2xl border border-[var(--border)] bg-[var(--surface-1)] motion-safe:animate-pulse min-[960px]:min-h-[480px]" />
    </div>
  ),
});

export function NewVideoPage() {
  const [v2, setV2] = useState(EDITOR_V2);
  // The upload tab pressed on this screen starts it over (components/shell/startKey).
  const startKey = useStartKey();
  useEffect(() => {
    // After mount: the server render has no storage.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setV2(readChoice());
  }, []);
  if (!v2) return <LegacyNewVideoPage />;
  // "Neues Video"'s largest element is its front example still: fetched
  // with the page (a preload in its head), not only once the screen's
  // chunk has rendered (on a throttled phone that made the page's largest
  // paint 0.2–0.3 s later, measured).
  preload(still(FRONT_STILL), { as: "image", imageSrcSet: stillSrcSet(FRONT_STILL), imageSizes: FRONT_SIZES, fetchPriority: "high" });
  return (
    <AppPage width="6xl">
      <StartScreen key={startKey} />
    </AppPage>
  );
}
