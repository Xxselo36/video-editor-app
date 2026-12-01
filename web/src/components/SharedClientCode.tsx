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
 * Side benefit: the visitor's language starts loading as soon as the
 * root layout's code runs (i18n/index.tsx loads it when it is evaluated).
 */
import Link from "next/link";
import "@/i18n";

// Referenced so the bundler keeps next/link in this chunk group; nothing
// here renders a link.
void Link;

export function SharedClientCode() {
  return null;
}
