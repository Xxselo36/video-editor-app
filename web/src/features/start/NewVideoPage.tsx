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
 * - An account the closed beta hasn't approved gets NoAccessPanel instead
 *   of either, and while GET /me is on its way the page's skeleton
 *   (./useStartGate; accounts off: neither).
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
import { AUTH_ENABLED } from "@/lib/auth";
import { getConfig } from "@/lib/config";
import { FRONT_SIZES, FRONT_STILL, still, stillSrcSet } from "./exampleStills";
import { useStartGate } from "./useStartGate";

const LegacyNewVideoPage = dynamic(() => import("./LegacyNewVideoPage").then((m) => m.LegacyNewVideoPage), {
  loading: () => <AppPage width="2xl">{null}</AppPage>,
});

// The shape of "Neues Video" (its card) while its chunk (or /me) loads,
// where the card will be: the title's place only from 960 px (a phone's
// title is in the top bar), the card's height that of .pick
// (start.module.css).
const StartSkeleton = () => (
  <div className="flex max-w-[820px] flex-col gap-4 min-[960px]:gap-7" data-testid="start-loading">
    <div className="hidden h-11 w-44 rounded-lg bg-[var(--surface-1)] motion-safe:animate-pulse min-[960px]:block" />
    <div className="min-h-[max(380px,calc(100svh-var(--app-chrome,150px)))] rounded-2xl border border-[var(--border)] bg-[var(--surface-1)] motion-safe:animate-pulse min-[960px]:min-h-[480px]" />
  </div>
);

// One import() for the screen and for fetching it ahead (below): a second
// one is a chunk of its own to the bundler, fetched for nothing.
const loadStartScreen = () => import("./StartScreen").then((m) => m.StartScreen);
const StartScreen = dynamic(loadStartScreen, {
  ssr: false,
  loading: StartSkeleton,
});

// Its own chunk, and none at all while accounts are off.
const NoAccessPanel = AUTH_ENABLED
  ? dynamic(() => import("./NoAccessPanel").then((m) => m.NoAccessPanel), { ssr: false, loading: StartSkeleton })
  : null;

export function NewVideoPage() {
  const [v2, setV2] = useState(EDITOR_V2);
  // The upload tab pressed on this screen starts it over (components/shell/startKey).
  const startKey = useStartKey();
  const gate = useStartGate();
  useEffect(() => {
    // After mount: the server render has no storage.
    const choice = readChoice();
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setV2(choice);
    // The limits beside the screen's chunk, not after it: its card and the
    // filming tip name them, and a first visit has none stored.
    if (choice) void getConfig();
  }, []);
  // The screen's code while /me is on its way: most accounts get it.
  const waiting = gate === "wait";
  useEffect(() => {
    if (waiting && readChoice()) loadStartScreen().catch(() => {});
  }, [waiting]);

  if (gate === "none" && NoAccessPanel) {
    return (
      <AppPage width={v2 ? "6xl" : "2xl"}>
        <NoAccessPanel key={startKey} />
      </AppPage>
    );
  }
  if (!v2) return waiting ? <AppPage width="2xl">{null}</AppPage> : <LegacyNewVideoPage />;
  // "Neues Video"'s largest element is its front example still: fetched
  // with the page (a preload in its head), not only once the screen's
  // chunk has rendered (on a throttled phone that made the page's largest
  // paint 0.2–0.3 s later, measured).
  preload(still(FRONT_STILL), { as: "image", imageSrcSet: stillSrcSet(FRONT_STILL), imageSizes: FRONT_SIZES, fetchPriority: "high" });
  return <AppPage width="6xl">{waiting ? <StartSkeleton /> : <StartScreen key={startKey} />}</AppPage>;
}
