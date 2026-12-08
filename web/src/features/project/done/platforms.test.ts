import { describe, expect, it, vi } from "vitest";
import { copyText, downloadNow, hintFor, PLATFORMS, platformInfo, tileMode, tilesFor, type Platform } from "./platforms";

describe("the platforms of the row", () => {
  it("TikTok, Instagram, YouTube, WhatsApp, Other, with their upload pages; YouTube named Shorts to a screen reader", () => {
    expect(PLATFORMS.map((p) => p.id)).toEqual(["tiktok", "instagram", "youtube", "whatsapp", "other"]);
    expect(PLATFORMS.map((p) => p.uploadUrl)).toEqual([
      "https://www.tiktok.com/upload",
      "https://www.instagram.com/",
      "https://www.youtube.com/upload",
      "https://web.whatsapp.com/",
      null,
    ]);
    const yt = platformInfo("youtube");
    expect([yt.label, yt.ariaName, yt.sheetName]).toEqual(["YouTube", "YouTube Shorts", "YouTube"]);
  });

  it("the mode: a computer gets links; a phone shares while it can, else downloads", () => {
    for (const s of ["off", "idle", "preparing", "ready", "failed"] as const) expect(tileMode(false, s)).toBe("desktop");
    expect(tileMode(true, "off")).toBe("download");
    expect(tileMode(true, "failed")).toBe("download");
    for (const s of ["idle", "preparing", "ready"] as const) expect(tileMode(true, s)).toBe("share");
  });

  it("Other only where the share sheet opens", () => {
    expect(tilesFor("share").map((p) => p.id)).toEqual(["tiktok", "instagram", "youtube", "whatsapp", "other"]);
    for (const m of ["download", "desktop"] as const) expect(tilesFor(m).map((p) => p.id)).toEqual(["tiktok", "instagram", "youtube", "whatsapp"]);
  });
});

describe("hintFor: what the row says after a tap", () => {
  const tt = (o: Partial<Parameters<typeof hintFor>[0]> & { platform?: Platform }) => hintFor({ mode: "share", platform: "tiktok", ...o });
  it("share: copied, or only the app to pick; Other says an app, or nothing when nothing was copied", () => {
    expect(tt({ copied: true })).toEqual({ key: "app.done.hint.copied", params: { platform: "TikTok" } });
    expect(tt({ copied: false })).toEqual({ key: "app.done.hint.pick", params: { platform: "TikTok" } });
    expect(tt({ platform: "youtube", copied: true })).toEqual({ key: "app.done.hint.copied", params: { platform: "YouTube" } });
    expect(tt({ platform: "other", copied: true })).toEqual({ key: "app.done.hint.copiedApp" });
    expect(tt({ platform: "other", copied: false })).toBeNull();
  });
  it("download, the first tap of the export: copied and downloading, or downloading", () => {
    expect(tt({ mode: "download", platform: "instagram", copied: true, first: true })).toEqual({
      key: "app.done.hint.phoneFallback",
      params: { platform: "Instagram" },
    });
    expect(tt({ mode: "download", platform: "whatsapp", copied: false, first: true })).toEqual({
      key: "app.done.hint.downloadThen",
      params: { platform: "WhatsApp" },
    });
  });
  it("download, a later tap (the video came already): copied, or where the video is; never 'downloading'", () => {
    expect(tt({ mode: "download", platform: "instagram", copied: true, first: false })).toEqual({ key: "app.done.copied" });
    expect(tt({ mode: "download", platform: "whatsapp", copied: false, first: false })).toEqual({
      key: "app.done.hint.downloaded",
      params: { platform: "WhatsApp" },
    });
  });
  it("download before the media links are ready: nothing downloaded, so never 'downloading' nor 'already in your downloads'", () => {
    expect(tt({ mode: "download", platform: "instagram", copied: true, first: false, waiting: true })).toEqual({ key: "app.done.copied" });
    expect(tt({ mode: "download", platform: "whatsapp", copied: false, first: false, waiting: true })).toEqual({ key: "app.done.preparing" });
  });
  it("download on an iPhone or iPad: the tile only copies (a download lands in Files, which the apps don't read); without text it says so", () => {
    for (const first of [true, false]) {
      expect(tt({ mode: "download", ios: true, copied: true, first })).toEqual({ key: "app.done.copied" });
      expect(tt({ mode: "download", ios: true, copied: false, first })).toEqual({ key: "app.done.hint.noText" });
    }
  });
  it("a phone's tap always says something, except Other with nothing copied (the share sheet itself opens)", () => {
    for (const mode of ["share", "download"] as const)
      for (const platform of ["tiktok", "instagram", "youtube", "whatsapp"] as const)
        for (const copied of [true, false])
          for (const ios of [true, false])
            for (const first of [true, false])
              for (const waiting of [true, false]) expect(hintFor({ mode, platform, copied, ios, first, waiting })).not.toBeNull();
  });
  it("desktop: the first tap downloads and opens the tab, a later one only opens it", () => {
    expect(tt({ mode: "desktop", first: true })).toEqual({ key: "app.done.hint.desktop", params: { platform: "TikTok" } });
    expect(tt({ mode: "desktop", first: false })).toEqual({ key: "app.done.hint.tab", params: { platform: "TikTok" } });
  });
});

describe("copyText", () => {
  it("writes in the tap itself: before a share() that follows in the same handler", async () => {
    const order: string[] = [];
    const nav = {
      clipboard: {
        writeText: vi.fn(() => {
          order.push("copy");
          return Promise.resolve();
        }),
      },
    };
    const copied = copyText("Mein Text", nav);
    order.push("share");
    expect(order).toEqual(["copy", "share"]);
    expect(nav.clipboard.writeText).toHaveBeenCalledWith("Mein Text");
    await expect(copied).resolves.toBe(true);
  });
  it("false without a clipboard or when refused; never throws; no text, no write", async () => {
    await expect(copyText("x", {})).resolves.toBe(false);
    await expect(copyText("x", undefined)).resolves.toBe(false);
    await expect(copyText("x", { clipboard: { writeText: () => Promise.reject(new Error("denied")) } })).resolves.toBe(false);
    const throwing = {
      clipboard: {
        writeText: () => {
          throw new Error("sync");
        },
      },
    };
    await expect(copyText("x", throwing)).resolves.toBe(false);
    const writeText = vi.fn(() => Promise.resolve());
    await expect(copyText("", { clipboard: { writeText } })).resolves.toBe(false);
    expect(writeText).not.toHaveBeenCalled();
  });
});

describe("downloadNow", () => {
  it("a hidden <a download> with the link and the name, clicked once, gone again", () => {
    const click = vi.fn();
    const remove = vi.fn();
    const a = { click, remove } as unknown as HTMLAnchorElement;
    const appendChild = vi.fn();
    const doc = { createElement: vi.fn(() => a), body: { appendChild } } as unknown as Parameters<typeof downloadNow>[2];
    downloadNow("https://api.example/jobs/1/download?format=primary", "video.mp4", doc);
    expect(appendChild).toHaveBeenCalledWith(a);
    expect(a.href).toBe("https://api.example/jobs/1/download?format=primary");
    expect(a.download).toBe("video.mp4");
    expect(a.hidden).toBe(true);
    expect(click).toHaveBeenCalledTimes(1);
    expect(remove).toHaveBeenCalledTimes(1);
    downloadNow("/x", undefined, doc);
    expect(a.download).toBe("");
  });
});
