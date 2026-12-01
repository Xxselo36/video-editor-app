"use client";
/**
 * A legal text is on its page twice, German and English, and only one is
 * shown (globals.css), so a section can't have one id for both: each
 * language's heading has its own (imprint: `melden`, `report`) and both
 * carry the same data-anchor. A link may name either id — the browser and
 * Next.js only scroll to a shown element, so when the hash names the
 * hidden language's heading, this scrolls to its twin in the shown one.
 */
import { useEffect } from "react";

function twinOfHash(): HTMLElement | null {
  let id = "";
  try {
    id = decodeURIComponent(location.hash.slice(1));
  } catch {
    return null; // a malformed hash names nothing
  }
  const target = id ? document.getElementById(id) : null;
  const anchor = target?.dataset.anchor;
  if (!target || !anchor || target.getClientRects().length > 0) return null;
  for (const el of document.querySelectorAll<HTMLElement>("[data-anchor]")) {
    if (el.dataset.anchor === anchor && el.getClientRects().length > 0) return el;
  }
  return null;
}

export function LegalAnchors() {
  useEffect(() => {
    const go = () => twinOfHash()?.scrollIntoView();
    go();
    window.addEventListener("hashchange", go);
    return () => window.removeEventListener("hashchange", go);
  }, []);
  return null;
}
