/**
 * Whether the players (the editor's, the Vorschau's) play a job's proxy
 * themselves, jumping over what is cut, or the server's cut preview. The
 * preview is what they play: a server says `has_proxy` only with direct
 * playback switched on (backend/media.py proxy_playback; an iPhone halts at
 * every jump). A module of its own: the project page's poll asks it in the
 * route's first load (features/project/jobPoll), without the player.
 */

/**
 * The fastest proxy the players play themselves: 24, 25, 29.97 and 30 fps.
 * At 50 and 60 fps cut frames showed at joins (a 90 Hz screen, 1.25x, late
 * timers, the browser's decoder leaping over kept frames), and without the
 * rate there is no frame grid to join on (the frame callbacks as Chromium
 * runs them read a 50 fps file at 2x as 25 fps): the server's cut preview
 * plays then, as for a job without a proxy.
 */
export const PROXY_MAX_FPS = 30.03;

/** What GET /jobs/{id} says of the video's rate and of its proxy's. */
export type Rates = {
  /** The video's: the trim grid, the export's cuts. */
  fps?: number | null;
  /** The proxy's own (every n-th frame of a video faster than
   *  PROXY_MAX_FPS). Missing (a job analysed before, a server from before):
   *  the video's. */
  proxy_fps?: number | null;
};

/** Is the proxy of a video with these rates one the players play? */
export function proxyPlays({ fps, proxy_fps }: Rates): boolean {
  const rate = proxy_fps ?? fps;
  return typeof rate === "number" && rate > 0 && rate <= PROXY_MAX_FPS;
}

/** Do the players play this job's proxy (else: the server's cut preview)? */
export function playsProxy(job: Rates & { has_proxy?: boolean }): boolean {
  return job.has_proxy === true && proxyPlays(job);
}
