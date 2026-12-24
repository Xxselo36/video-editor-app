"use client";
/**
 * NEXT_PUBLIC_EDITOR_V2 (UX7): the review phase renders the v2 shell
 * instead of the v1 ReviewScreen.
 *   unset or "1"
 *           v2 for everyone (the default); `?editor=v1` switches this
 *           tab back.
 *   "optin" v1 for everyone; `?editor=v2` switches this tab to v2.
 *   "off"   v1: nothing changes, `?editor=` does nothing.
 * Any other value counts as "off".
 * The choice holds for the tab it was made in (sessionStorage): every other
 * one, and the next visit, has the build's own.
 */
import { useState } from "react";

// Literal reference: only `process.env.NEXT_PUBLIC_X` gets inlined.
const MODE = process.env.NEXT_PUBLIC_EDITOR_V2;
export const EDITOR_V2 = MODE === "1" || !MODE;
/** v2 only for tabs that opted in with `?editor=v2`. */
export const EDITOR_V2_OPTIN = MODE === "optin";
const KEY = "cleocuts.editor.version.v1";

/** This tab's choice. */
export function readChoice(): boolean {
  if (!(EDITOR_V2 || EDITOR_V2_OPTIN) || typeof window === "undefined") return EDITOR_V2;
  try {
    const q = new URLSearchParams(window.location.search).get("editor");
    if (q === "v1" || q === "v2") sessionStorage.setItem(KEY, q);
    const choice = q ?? sessionStorage.getItem(KEY);
    return EDITOR_V2 ? choice !== "v1" : choice === "v2";
  } catch {
    return EDITOR_V2;
  }
}

/** Whether this tab uses the v2 editor (read once per mount). */
export function useEditorV2(): boolean {
  const [on] = useState(readChoice);
  return on;
}
