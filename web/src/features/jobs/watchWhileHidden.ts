"use client";
/**
 * A page that polls only its own project, paused while the tab is hidden
 * (the project page, the editor's export): while `active` (its project
 * runs) and the tab is hidden with notifications allowed, the jobs
 * store's poll watches the projects instead, so "your video is ready"
 * comes from there (jobsStore setRemote). The store is loaded only then
 * (keeps it out of those pages' first load).
 */
import { useEffect } from "react";
import { notificationsGranted } from "@/lib/notify";

export function useWatchWhileHidden(active: boolean): void {
  useEffect(() => {
    if (!active || typeof document === "undefined") return;
    let live = true;
    let loading = false;
    let release: (() => void) | null = null;
    const want = () => live && document.hidden && notificationsGranted();
    const sync = () => {
      if (want()) {
        if (release || loading) return;
        loading = true;
        void import("./jobsStore").then(
          (m) => {
            loading = false;
            if (want() && !release) release = m.watchProjects();
          },
          () => {
            loading = false;
          },
        );
      } else if (release) {
        release();
        release = null;
      }
    };
    sync();
    document.addEventListener("visibilitychange", sync);
    return () => {
      live = false;
      document.removeEventListener("visibilitychange", sync);
      release?.();
      release = null;
    };
  }, [active]);
}
