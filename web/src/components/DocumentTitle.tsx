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
import { useLayoutEffect, useRef } from "react";
import { useT } from "@/i18n";
import type { MessageKey } from "@/i18n/messages/en";
import { screenTitle } from "@/lib/title";

/** The titles of the screens shown, in the order they came: the last
 *  one is the tab's (an editor route's RouteTitle, then a screen inside
 *  it). Mostly one. */
const shown: { title: string }[] = [];
let watcher: MutationObserver | null = null;

function apply(): void {
  const top = shown[shown.length - 1];
  if (top?.title && document.title !== top.title) document.title = top.title;
}

/**
 * document.title while mounted. The route's metadata <title> (English)
 * can still be written after this screen sets its own: when it hydrates
 * after the page, and on every client navigation. A watch on <head> puts
 * the screen's title back each time, until the screen goes. Layout
 * effects: a screen that is left is gone from `shown` within the same
 * commit, before the watch sees the next route's <title>.
 */
export function useDocumentTitle(title: string): void {
  const entry = useRef<{ title: string } | null>(null);
  useLayoutEffect(() => {
    const own = { title: "" };
    entry.current = own;
    shown.push(own);
    if (!watcher) {
      watcher = new MutationObserver(apply);
      watcher.observe(document.head, { subtree: true, childList: true, characterData: true });
    }
    return () => {
      shown.splice(shown.indexOf(own), 1);
      if (shown.length) apply();
      else {
        watcher?.disconnect();
        watcher = null;
      }
    };
  }, []);
  useLayoutEffect(() => {
    entry.current!.title = title;
    apply();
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
