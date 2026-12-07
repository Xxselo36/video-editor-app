/**
 * "App aufs Handy" (Einstellungen, features/settings/InstallGroup): what a
 * device is offered. Does the page run as the installed app (display mode
 * standalone, fullscreen or minimal-ui; iOS: navigator.standalone), is it
 * an iPhone or iPad (Safari's own steps), is it a phone or a tablet at all
 * (a computer gets nothing). Apart from lib/installPrompt, which every
 * /app screen loads to keep the browser's prompt: Einstellungen, and the
 * Vorschau after an export (isHandheld: share on a phone or tablet,
 * download on a computer).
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

/** An iPad: Safari's way there is Share, then More (Apple's iPad User
 *  Guide, iPadOS 26), not the iPhone's. */
export function isIPad(env: InstallEnv): boolean {
  const ua = env.navigator?.userAgent ?? "";
  return /iPad/.test(ua) || (/Macintosh/.test(ua) && !/iPhone|iPod/.test(ua) && (env.navigator?.maxTouchPoints ?? 0) > 1);
}

/** A phone or a tablet: a touch screen is the main pointer, or a mobile browser says so. */
export function isHandheld(env: InstallEnv): boolean {
  if (matches(env, "(pointer: coarse)")) return true;
  return /Android|Mobi/.test(env.navigator?.userAgent ?? "") || isIOS(env);
}

/** An app's own browser (a link opened in Instagram, TikTok, Facebook,
 *  Snapchat, the Google app, …; on Android any WebView): no "Add to Home
 *  Screen" in its share sheet, no install in its menu. They say so in
 *  their user agent. */
export function isInAppBrowser(env: InstallEnv): boolean {
  const ua = env.navigator?.userAgent ?? "";
  return /FBAN\/|FBAV\/|FB_IAB|Instagram|musical_ly|Bytedance|TikTok|Snapchat|LinkedInApp|Pinterest\/|Line\/|MicroMessenger|GSA\/|; wv\)/.test(ua);
}

/**
 * What Einstellungen offers: nothing (a computer, or already the app), the
 * iPhone or the iPad steps, the browser's install prompt as a button, the
 * browser menu where the prompt never came (Firefox, Samsung Internet,
 * criteria not met), the way out of an app's own browser first, or the
 * note that it is installed now.
 */
export type InstallOffer = "none" | "ios" | "ipad" | "prompt" | "menu" | "inapp" | "installed";

export function installOffer(env: InstallEnv, s: InstallState): InstallOffer {
  if (!isHandheld(env) || isStandalone(env)) return "none";
  if (s.installed) return "installed";
  if (isInAppBrowser(env)) return "inapp";
  if (isIOS(env)) return isIPad(env) ? "ipad" : "ios";
  return s.canPrompt ? "prompt" : "menu";
}
