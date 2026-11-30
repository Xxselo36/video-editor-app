/**
 * Browser notifications for long-running renders.
 *
 * Uses the native Notification API — works when the tab is in the
 * background or another tab is active, on both desktop and mobile
 * browsers that support it (Chrome, Safari 16+, Firefox).
 *
 * Only actually fires when the page is NOT visible (Page Visibility
 * API). If the user is looking at the tab, no notification — the
 * on-page 'Ready' screen already tells them.
 */

// A page notification failed to show here (its constructor threw).
let broken = false;

/** Can this browser show a page notification at all? Not without the API
 *  (iOS Safari in a tab), not Chromium on a phone — Chrome on Android
 *  grants the permission but shows notifications only through a service
 *  worker (`new Notification` throws), which this app has none of — and
 *  not where one already failed. (userAgentData: only Chromium has it.) */
function pageNotifications(): boolean {
  if (broken || typeof Notification === "undefined") return false;
  const ua = typeof navigator !== "undefined" ? (navigator as { userAgentData?: { mobile?: boolean } }).userAgentData : undefined;
  return ua?.mobile !== true;
}

/** Ask for permission when an upload starts: silent if already granted or
 *  denied, and never where no page notification can be shown (no prompt
 *  for a promise it can't keep). */
export async function requestNotificationPermission(): Promise<void> {
  if (!pageNotifications()) return;
  if (Notification.permission !== "default") return;
  try {
    await Notification.requestPermission();
  } catch {
    /* older browsers / user dismiss — non-fatal */
  }
}

/** A page notification can be shown here, and it is allowed. */
export function notificationsGranted(): boolean {
  return pageNotifications() && Notification.permission === "granted";
}

/** Show a notification only if the page isn't visible right now. `tag`:
 *  one per subject — a later one with the same tag replaces it. */
export function notifyIfHidden(title: string, body: string, tag = "cleocuts-render"): void {
  if (typeof Notification === "undefined") return;
  if (Notification.permission !== "granted") return;
  if (typeof document !== "undefined" && document.visibilityState === "visible") {
    // User is looking at the tab already — no notification needed
    return;
  }
  try {
    const n = new Notification(title, {
      body,
      icon: "/favicon.ico",
      badge: "/favicon.ico",
      tag,
    });
    n.onclick = () => {
      window.focus();
      n.close();
    };
  } catch {
    // Some environments (in-app browsers, Chrome on Android) throw — non-fatal;
    // no hidden-tab polling for notifications here any more.
    broken = true;
  }
}
