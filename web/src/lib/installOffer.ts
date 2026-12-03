/**
 * "App aufs Handy" (Einstellungen, features/settings/InstallGroup): what a
 * device is offered. Does the page run as the installed app (display mode
 * standalone, fullscreen or minimal-ui; iOS: navigator.standalone), is it
 * an iPhone or iPad (Safari's own steps), is it a phone or a tablet at all
 * (a computer gets nothing). Apart from lib/installPrompt, which every
 * /app screen loads to keep the browser's prompt: only Einstellungen needs
 * this.
 */
import type { InstallState } from "./installPrompt";

/** What the checks below read of a window (a test passes its own). */
export type InstallEnv = {
  matchMedia?: (query: string) => { matches: boolean };
  navigator?: { userAgent?: string; maxTouchPoints?: number; standalone?: boolean };
};

const matches = (env: InstallEnv, query: string): boolean => {
  try {
    return env.matchMedia?.(query).matches ?? false;
  } catch {
    return false;
  }
};

/** Running as the installed app: from the home screen, not in a browser tab. */
export function isStandalone(env: InstallEnv): boolean {
  if (env.navigator?.standalone === true) return true;
  return ["standalone", "fullscreen", "minimal-ui"].some((mode) => matches(env, `(display-mode: ${mode})`));
}

/** An iPhone or an iPad (iPadOS says "Macintosh", but has a touch screen). */
export function isIOS(env: InstallEnv): boolean {
  const ua = env.navigator?.userAgent ?? "";
  return /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && (env.navigator?.maxTouchPoints ?? 0) > 1);
}

/** A phone or a tablet: a touch screen is the main pointer, or a mobile browser says so. */
export function isHandheld(env: InstallEnv): boolean {
  if (matches(env, "(pointer: coarse)")) return true;
  return /Android|Mobi/.test(env.navigator?.userAgent ?? "") || isIOS(env);
}

/**
 * What Einstellungen offers: nothing (a computer, or already the app), the
 * iPhone / iPad steps, the browser's install prompt as a button, the
 * browser menu where the prompt never came (Firefox, Samsung Internet,
 * criteria not met), or the note that it is installed now.
 */
export type InstallOffer = "none" | "ios" | "prompt" | "menu" | "installed";

export function installOffer(env: InstallEnv, s: InstallState): InstallOffer {
  if (!isHandheld(env) || isStandalone(env)) return "none";
  if (s.installed) return "installed";
  if (isIOS(env)) return "ios";
  return s.canPrompt ? "prompt" : "menu";
}
