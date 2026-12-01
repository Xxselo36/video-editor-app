"use client";
/**
 * /de in German from the server render on: the URL decides, not the
 * visitor's stored or browser language. The German messages are
 * imported here — by this route alone, so no other route's bundle
 * carries them — and registered before anything renders: the server
 * render and the hydration have them, and no English shows first.
 */
import { registerLang, RouteLang } from "@/i18n";
import { de } from "@/i18n/messages/de";

registerLang("de", de);

export function German({ children }: { children: React.ReactNode }) {
  return <RouteLang lang="de">{children}</RouteLang>;
}
