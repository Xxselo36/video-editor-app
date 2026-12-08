/**
 * A chunk of the page that failed to load before Turbopack's runtime
 * waited for it must still fail the screen (lib/chunkReload: one reload,
 * then the error page), never leave it on its server-rendered skeleton.
 *
 * The page's HTML lists its chunks as <script async src> tags. To load
 * one, Turbopack's browser runtime (next 16.2) looks for such a tag first
 * and, when it finds one, only adds an "error" listener to it. A chunk
 * that has already answered 404 by then (a broken deploy; on a slow phone
 * or CI runner the 404 comes back before the runtime has arrived and
 * run) has fired its error event already: the listener never runs, the
 * load never settles, hydration waits for ever — the page stays on its
 * skeleton, in English (CI, Dec 2026: /app/new after a chunk reload).
 *
 * CHUNK_RETRY_SCRIPT, inline in the root layout's <head> (it runs while
 * the HTML is parsed, before any of those scripts can have answered):
 * a chunk script that fails is taken out of the document. The runtime
 * then finds no tag and adds a script of its own, whose failure it sees
 * (a ChunkLoadError for the error boundaries) — and one that only failed
 * on a flaky network loads the second time.
 */

/** Chunks of the build (Turbopack's and the page's own script tags). */
export const CHUNK_PATH = "/_next/static/chunks/";

export const CHUNK_RETRY_SCRIPT = `(function(){try{addEventListener("error",function(e){var s=e.target;if(s&&s.tagName==="SCRIPT"&&s.parentNode&&String(s.src||"").indexOf(${JSON.stringify(
  CHUNK_PATH,
)})>=0)s.parentNode.removeChild(s)},true)}catch(e){}})();`;
