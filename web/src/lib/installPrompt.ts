/**
 * "App aufs Handy" (Einstellungen, features/settings): what the offer to
 * put CleoCuts on the phone needs to know.
 *
 * Chromium browsers hand a page their install prompt once, in a
 * `beforeinstallprompt` event, when they decide the site can be installed
 * (manifest.ts: name, icons, start_url, display) — often before
 * Einstellungen is open. This module keeps that event from the moment the
 * /app layout's code runs (a listener at module level, loaded by
 * components/InstallPromptCapture; CSP allows no inline script) until
 * "App installieren" calls its prompt(); `appinstalled` ends the offer,
 * however the app was installed. The browser's own install hints stay as
 * they are (no preventDefault). Safari sends no such event: Einstellungen
 * shows the Share, "Add to Home Screen" steps there.
 *
 * What a device is offered (the installed app, an iPhone, a phone at all)
 * is lib/installOffer's: Einstellungen' own code, not every screen's.
 */

export type InstallChoice = "accepted" | "dismissed";

/** Chromium's BeforeInstallPromptEvent (not in TypeScript's DOM lib). */
type PromptEvent = Event & {
  prompt(): Promise<unknown>;
  userChoice: Promise<{ outcome: InstallChoice }>;
};

export type InstallState = {
  /** The browser handed us its install prompt (Chromium), not used yet. */
  canPrompt: boolean;
  /** Installed while this page was open (`appinstalled`, or the prompt accepted). */
  installed: boolean;
};

const NONE: InstallState = { canPrompt: false, installed: false };

let deferred: PromptEvent | null = null;
let installed = false;
let state: InstallState = NONE;
const subs = new Set<() => void>();
let target: EventTarget | null = null;

function publish(): void {
  state = { canPrompt: deferred !== null, installed };
  subs.forEach((f) => f());
}

function onPrompt(e: Event): void {
  if (typeof (e as Partial<PromptEvent>).prompt !== "function") return;
  deferred = e as PromptEvent;
  publish();
}

function onInstalled(): void {
  deferred = null;
  installed = true;
  publish();
}

/** Keep `win`'s install prompt from now on (once per window). */
export function captureInstallPrompt(win: EventTarget): void {
  if (target === win) return;
  target?.removeEventListener("beforeinstallprompt", onPrompt);
  target?.removeEventListener("appinstalled", onInstalled);
  target = win;
  win.addEventListener("beforeinstallprompt", onPrompt);
  win.addEventListener("appinstalled", onInstalled);
}

// As early as this module runs (the /app layout's code), so an event that
// comes before Einstellungen is open isn't missed.
if (typeof window !== "undefined") captureInstallPrompt(window);

export function subscribeInstall(cb: () => void): () => void {
  subs.add(cb);
  return () => {
    subs.delete(cb);
  };
}

export function getInstallState(): InstallState {
  return state;
}

/**
 * "App installieren": the browser's install prompt, within the tap that
 * asks for it. An event can prompt once: afterwards it is gone, whatever
 * the answer ("dismissed": the browser's menu still installs).
 */
export async function promptInstall(): Promise<InstallChoice | "unavailable"> {
  const e = deferred;
  if (!e) return "unavailable";
  deferred = null;
  publish();
  try {
    await e.prompt();
    const { outcome } = await e.userChoice;
    if (outcome === "accepted") {
      installed = true;
      publish();
    }
    return outcome;
  } catch {
    return "unavailable";
  }
}

/** For tests: forget the prompt and the listeners. */
export function _resetInstallForTests(): void {
  target?.removeEventListener("beforeinstallprompt", onPrompt);
  target?.removeEventListener("appinstalled", onInstalled);
  target = null;
  deferred = null;
  installed = false;
  state = NONE;
  subs.clear();
}
