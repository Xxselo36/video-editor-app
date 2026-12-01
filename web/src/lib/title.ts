/**
 * The site's name in titles, apart from lib/site.ts: client components
 * (the tab titles, components/DocumentTitle) import this alone — lib/site
 * reads process.env and the messages, which would follow it into their
 * bundles.
 */
export const SITE_NAME = "CleoCuts";

/** A screen's title: "Neues Video" → "Neues Video · CleoCuts" (the same
 *  pattern as the root layout's title template, lib/site.ts). */
export function screenTitle(screen: string): string {
  return `${screen} · ${SITE_NAME}`;
}
