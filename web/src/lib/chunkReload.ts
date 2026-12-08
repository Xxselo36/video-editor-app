/**
 * A new version went live while this page was open: the chunks of the
 * build in the browser are gone from the server (a deploy replaces them;
 * new names, the old ones answer 404). The page then fails the first time
 * it needs one it hasn't loaded yet — Projekte's own chunk right after
 * "Los geht's", say (Dec 2026, on an iPhone: "Etwas ist schiefgelaufen",
 * and "Seite neu laden" showed Projekte as it should be). Next only
 * notices a new build on navigations that ask the server; one served from
 * its prefetch cache renders with the old build and needs its chunks.
 *
 * The error boundaries (app/error.tsx, app/app/error.tsx) reload the page
 * instead of showing the error: the new version loads, with the URL the
 * user was going to. Once per 30 s: a chunk that fails again right after
 * a reload (offline, a broken deploy) shows the error page, no loop.
 */

/** Turbopack's (and webpack's) failed chunk, and the browsers' own words
 *  for a dynamic import() that could not load. */
export function isChunkLoadError(e: unknown): boolean {
  if (!e || typeof e !== "object") return false;
  const { name, message } = e as { name?: unknown; message?: unknown };
  if (name === "ChunkLoadError") return true;
  return (
    typeof message === "string" &&
    /Failed to load chunk|Loading (CSS )?chunk [\w/.-]+ failed|Importing a module script failed|Failed to fetch dynamically imported module|error loading dynamically imported module/i.test(
      message,
    )
  );
}

/** sessionStorage: when this tab last reloaded for a chunk (ms). */
export const CHUNK_RELOAD_KEY = "cleocuts.chunkReload.v1";
/** No second reload within this long of the last one. */
export const CHUNK_RELOAD_GAP_MS = 30_000;

function lastReload(): number | null {
  try {
    const v = Number(sessionStorage.getItem(CHUNK_RELOAD_KEY));
    return Number.isFinite(v) && v > 0 ? v : null;
  } catch {
    return null;
  }
}

/** Should the boundary that caught `error` reload the page? A chunk that
 *  didn't load, and no such reload in this tab in the last 30 s. False
 *  where sessionStorage can't keep the mark (no guard against a loop). */
export function reloadsFor(error: unknown, now = Date.now()): boolean {
  if (typeof window === "undefined" || !isChunkLoadError(error)) return false;
  try {
    sessionStorage.getItem(CHUNK_RELOAD_KEY);
  } catch {
    return false;
  }
  const last = lastReload();
  return last === null || now - last >= CHUNK_RELOAD_GAP_MS || now < last;
}

/** Note the reload (the guard), then reload: the new version's page for
 *  this URL. */
export function reloadForNewVersion(now = Date.now()): void {
  try {
    sessionStorage.setItem(CHUNK_RELOAD_KEY, String(now));
  } catch {
    return;
  }
  window.location.reload();
}

/** Resolves once no upload runs in this page (uploadManager marks <html>
 *  with data-uploading meanwhile): a reload would cut it off. */
export function whenNoUpload(): Promise<void> {
  const root = document.documentElement;
  if (!root.hasAttribute("data-uploading")) return Promise.resolve();
  return new Promise((resolve) => {
    const mo = new MutationObserver(() => {
      if (root.hasAttribute("data-uploading")) return;
      mo.disconnect();
      resolve();
    });
    mo.observe(root, { attributes: true, attributeFilter: ["data-uploading"] });
  });
}
