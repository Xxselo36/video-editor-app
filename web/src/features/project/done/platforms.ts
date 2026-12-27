/**
 * "Posten", the last step after an export: which platforms it offers and
 * what the hint under the row says. Plain TS, so the tests drive it.
 *
 * On a computer a tile is a link to the platform's upload page in a new
 * tab, and the first one of an export downloads the file too. On a phone
 * or tablet it opens the app (owner, Dec 27): a web page can't hand the
 * file over, but by then it is saved (step 1) and the text copied (step
 * 2). The links are the apps' own (their apple-app-site-association,
 * read 2026-12-27: TikTok takes its start page, not /upload); without
 * the app the website opens.
 *
 * Brand names are constants, never messages.
 */
import type { MessageKey } from "@/i18n/messages/en";

export type Platform = "tiktok" | "instagram" | "youtube" | "whatsapp";

export type PlatformInfo = {
  id: Platform;
  /** Under the circle. */
  label: string;
  /** In the tile's accessible name ("Share to YouTube Shorts"). */
  ariaName: string;
  /** As the hints name the app. */
  sheetName: string;
  /** The upload page (verified redirects 2026-12-05). */
  uploadUrl: string;
  /** A link the phone's app takes (universal link, Android app link). */
  appUrl: string;
};

export const PLATFORMS: readonly PlatformInfo[] = [
  { id: "tiktok", label: "TikTok", ariaName: "TikTok", sheetName: "TikTok", uploadUrl: "https://www.tiktok.com/upload", appUrl: "https://www.tiktok.com/" },
  { id: "instagram", label: "Instagram", ariaName: "Instagram", sheetName: "Instagram", uploadUrl: "https://www.instagram.com/", appUrl: "https://www.instagram.com/" },
  { id: "youtube", label: "YouTube", ariaName: "YouTube Shorts", sheetName: "YouTube", uploadUrl: "https://www.youtube.com/upload", appUrl: "https://www.youtube.com/upload" },
  { id: "whatsapp", label: "WhatsApp", ariaName: "WhatsApp", sheetName: "WhatsApp", uploadUrl: "https://web.whatsapp.com/", appUrl: "https://api.whatsapp.com/send" },
];

export const platformInfo = (id: Platform): PlatformInfo => PLATFORMS.find((p) => p.id === id)!;

/** A tile's link on a phone. WhatsApp's takes the post text along (it
 *  asks for the chat); the other apps take none. */
export function appLink(p: PlatformInfo, text: string): string {
  return p.id === "whatsapp" && text.trim() ? `${p.appUrl}?text=${encodeURIComponent(text)}` : p.appUrl;
}

export type Hint = { key: MessageKey; params?: Record<string, string> };

/** The hint under the row after a click: `first`, this click downloaded
 *  the file (not an earlier one of this export, nor the big
 *  Herunterladen), and the tab opens; else only the tab. */
export function hintFor(o: { platform: Platform; first: boolean }): Hint {
  const name = platformInfo(o.platform).sheetName;
  return { key: o.first ? "app.done.hint.desktop" : "app.done.hint.tab", params: { platform: name } };
}

type DownloadDoc = Pick<Document, "createElement"> & { body: Pick<HTMLElement, "appendChild"> };

/** Download `href` now, inside the tap: a hidden <a download> clicked
 *  and gone again. `name` undefined: the server's name. */
export function downloadNow(href: string, name: string | undefined, doc: DownloadDoc = document): void {
  const a = doc.createElement("a");
  a.href = href;
  a.download = name ?? "";
  a.hidden = true;
  doc.body.appendChild(a);
  a.click();
  a.remove();
}
