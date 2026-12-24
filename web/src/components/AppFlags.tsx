"use client";
/**
 * Applies the switches from the URL on every /app page, so opening
 * `/app?editor=v1` keeps this tab on the v1 editor (`?editor=v2` with
 * NEXT_PUBLIC_EDITOR_V2=optin opts it in; sessionStorage) and
 * `?captions=v2` opts this browser in to the v2 export captions of a
 * CLEO_CAPTION_ENGINE=optin backend (localStorage); both are read again
 * where they're used. It also removes the keys older builds left that
 * nothing needs any more (lib/retiredStorage). Renders nothing.
 */
import { useEffect } from "react";
import { readCaptionsV2 } from "@/features/captions-ui/flag";
import { readChoice } from "@/features/editor/v2/flag";
import { dropRetiredKeys } from "@/lib/retiredStorage";

export function AppFlags() {
  useEffect(() => {
    readChoice();
    readCaptionsV2();
    dropRetiredKeys();
  }, []);
  return null;
}
