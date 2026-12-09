"use client";
/**
 * Client code every page needs, loaded once with the root layout: the
 * i18n runtime with the English messages (@/i18n) and next/link's
 * helpers. Every segment (pages, layouts, the error and not-found
 * boundaries) then finds them already loaded and shares this one copy.
 *
 * Why a component of its own: Turbopack merges a shared module smaller
 * than its minimum chunk size (50 kB) with other small modules, picking
 * the partners separately for every segment, so sibling segments (the
 * landing, /app's layout, the error and not-found boundaries) each got
 * their own copy. In December 2026 that shipped the English messages
 * twice (+16 kB gz on every route) and next/link's helpers four times.
 * The bundle budget (scripts/bundle-budget.mjs, CI) guards it.
 *
 * The same for the error boundaries' own code (app/error.tsx,
 * app/app/error.tsx: each a segment of its own, both in every /app
 * route's first load): the site shell of their error page and
 * lib/chunkReload came twice there. Here they come once, and the reload
 * after a chunk that didn't load needs no other chunk (Dec 2026: the
 * second copies put /app/preview over its budget).
 *
 * Side benefit: the visitor's language starts loading as soon as the
 * root layout's code runs (i18n/index.tsx loads it when it is evaluated).
 */
import Link from "next/link";
import "@/i18n";
import { SiteShell } from "@/components/site/SiteShell";
import { reloadForNewVersion, reloadsFor, whenNoUpload } from "@/lib/chunkReload";

// Referenced so the bundler keeps them in this chunk group; nothing here
// renders or runs them.
void [Link, SiteShell, reloadsFor, reloadForNewVersion, whenNoUpload];

export function SharedClientCode() {
  return null;
}
