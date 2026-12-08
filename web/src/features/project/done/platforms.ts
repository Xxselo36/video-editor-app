/**
 * The "Teilen auf" row of the screen after an export ("Exportiert", the
 * Vorschau's done state): which platforms it offers, what a tap on one
 * does in each mode, and what the hint under the row then says. Plain
 * TS, so the tests drive it.
 *
 *   share     a phone or tablet whose browser can share this file
 *             (share.ts shareMode): a tile copies the post text, then
 *             opens the share sheet with the file (the user picks the app
 *             there; no web page can hand a file to one app). Five tiles,
 *             the last one "Andere"
 *   download  a phone or tablet that can't share it (no file sharing,
 *             over the cap, a share that failed): a tile copies the text
 *             and downloads the file, the first one of an export only
 *             (not after the big Herunterladen either; a later one only
 *             copies); on an iPhone or iPad only copies (a
 *             download lands in Files, where TikTok, Instagram and YouTube
 *             don't look: the Herunterladen button and its note are there)
 *   desktop   a computer: a tile is a link to the platform's upload page
 *             in a new tab, and the first one of an export downloads the
 *             file too; no clipboard
 *
 * Brand names are constants, never messages.
 */
import type { MessageKey } from "@/i18n/messages/en";
import type { ShareState } from "./useShareFile";

export type Platform = "tiktok" | "instagram" | "youtube" | "whatsapp" | "other";

export type TileMode = "share" | "download" | "desktop";

export type PlatformInfo = {
  id: Platform;
  /** Under the circle. */
  label: string;
  /** In the tile's accessible name ("Share to YouTube Shorts"). */
  ariaName: string;
  /** As the share sheet and the hints name the app. */
  sheetName: string;
  /** Desktop: the upload page (verified redirects 2026-12-05); null for "other". */
  uploadUrl: string | null;
};

/** Copy the post text before the share sheet opens (a tile tap). The
 *  order is verified in the engines' sources, not on a device: false
 *  turns the copy off (the tiles then only share; "Kopieren" stays). */
export const COPY_ON_TILE = true;

export const PLATFORMS: readonly PlatformInfo[] = [
  { id: "tiktok", label: "TikTok", ariaName: "TikTok", sheetName: "TikTok", uploadUrl: "https://www.tiktok.com/upload" },
  { id: "instagram", label: "Instagram", ariaName: "Instagram", sheetName: "Instagram", uploadUrl: "https://www.instagram.com/" },
  { id: "youtube", label: "YouTube", ariaName: "YouTube Shorts", sheetName: "YouTube", uploadUrl: "https://www.youtube.com/upload" },
  { id: "whatsapp", label: "WhatsApp", ariaName: "WhatsApp", sheetName: "WhatsApp", uploadUrl: "https://web.whatsapp.com/" },
  { id: "other", label: "", ariaName: "", sheetName: "", uploadUrl: null },
];

export const platformInfo = (id: Platform): PlatformInfo => PLATFORMS.find((p) => p.id === id)!;

/** What the row does on this device: a computer gets links; a phone or
 *  tablet shares while its browser can share this file, else downloads. */
export function tileMode(handheld: boolean, share: ShareState): TileMode {
  if (!handheld) return "desktop";
  return share === "off" || share === "failed" ? "download" : "share";
}

/** The tiles of a mode: "Andere" only where the share sheet opens. */
export function tilesFor(mode: TileMode): readonly PlatformInfo[] {
  return mode === "share" ? PLATFORMS : PLATFORMS.filter((p) => p.id !== "other");
}

export type Hint = { key: MessageKey; params?: Record<string, string> };

/**
 * The hint under the row after a tile tap. `copied`: the post text went
 * to the clipboard; `first` (download, desktop): this tap downloaded the
 * file, not an earlier one of this export (the big Herunterladen or
 * another tile); `waiting` (download): nothing downloaded it yet and this
 * tap could not either (the media links are not ready), so it only
 * copied; `ios` (download mode): the tile only copies. A phone's tap
 * always says something: a tile that only copies and has no text to
 * copy says so, and where the video is.
 */
export function hintFor(o: {
  mode: TileMode;
  platform: Platform;
  copied?: boolean;
  first?: boolean;
  waiting?: boolean;
  ios?: boolean;
}): Hint | null {
  const name = platformInfo(o.platform).sheetName;
  if (o.mode === "share") {
    if (o.platform === "other") return o.copied ? { key: "app.done.hint.copiedApp" } : null;
    return { key: o.copied ? "app.done.hint.copied" : "app.done.hint.pick", params: { platform: name } };
  }
  if (o.mode === "download") {
    if (o.ios) return { key: o.copied ? "app.done.copied" : "app.done.hint.noText" };
    if (o.first) return { key: o.copied ? "app.done.hint.phoneFallback" : "app.done.hint.downloadThen", params: { platform: name } };
    if (o.copied) return { key: "app.done.copied" };
    return o.waiting ? { key: "app.done.preparing" } : { key: "app.done.hint.downloaded", params: { platform: name } };
  }
  return { key: o.first ? "app.done.hint.desktop" : "app.done.hint.tab", params: { platform: name } };
}

type ClipboardNav = { clipboard?: Partial<Pick<Clipboard, "writeText">> };

/**
 * Copy `text`: writeText is called right away (in the tap: it checks the
 * activation, share() then uses it up), and the promise says whether it
 * worked. False without text, without a clipboard, or when it is
 * refused; never throws.
 */
export function copyText(text: string, nav: ClipboardNav | undefined = globalThis.navigator): Promise<boolean> {
  if (!text) return Promise.resolve(false);
  try {
    const write = nav?.clipboard?.writeText;
    if (typeof write !== "function") return Promise.resolve(false);
    return write.call(nav!.clipboard, text).then(
      () => true,
      () => false,
    );
  } catch {
    return Promise.resolve(false);
  }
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
