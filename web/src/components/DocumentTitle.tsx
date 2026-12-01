"use client";
/**
 * The browser tab's title in the UI language. The server renders each
 * route's <title> from its static metadata, in English (one HTML for
 * everyone); on the client the title follows the language the screen is
 * shown in, from the same message as its heading: PageTitle (the app's
 * screens), NotFoundView, the landing — and RouteTitle for a route whose
 * screen has no heading (the editor): "Neues Video · CleoCuts". Tab
 * titles show in the tab switcher, the history, bookmarks and the share
 * sheet.
 */
import { useEffect } from "react";
import { useT } from "@/i18n";
import type { MessageKey } from "@/i18n/messages/en";
import { screenTitle } from "@/lib/title";

/** document.title while mounted, again whenever `title` changes. The
 *  deepest screen's runs last, so its title wins over its route's. */
export function useDocumentTitle(title: string): void {
  useEffect(() => {
    document.title = title;
  }, [title]);
}

/** A route's tab title from a message key, for a route whose screen has
 *  no heading of its own (the editor). Renders nothing; place it before
 *  the route's feature. A Client Component of its own in the route's
 *  first load: use it there only. */
export function RouteTitle({ k }: { k: MessageKey }) {
  const t = useT();
  useDocumentTitle(screenTitle(t(k)));
  return null;
}
