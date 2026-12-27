import { describe, expect, it, vi } from "vitest";
import { appLink, downloadNow, hintFor, PLATFORMS, platformInfo } from "./platforms";

describe("the platforms of the row", () => {
  it("TikTok, Instagram, YouTube, WhatsApp, with their upload pages; YouTube named Shorts to a screen reader; no Andere", () => {
    expect(PLATFORMS.map((p) => p.id)).toEqual(["tiktok", "instagram", "youtube", "whatsapp"]);
    expect(PLATFORMS.map((p) => p.uploadUrl)).toEqual([
      "https://www.tiktok.com/upload",
      "https://www.instagram.com/",
      "https://www.youtube.com/upload",
      "https://web.whatsapp.com/",
    ]);
    const yt = platformInfo("youtube");
    expect([yt.label, yt.ariaName, yt.sheetName]).toEqual(["YouTube", "YouTube Shorts", "YouTube"]);
  });
});

describe("appLink: a phone's links", () => {
  it("the apps' own; WhatsApp's takes the text along", () => {
    expect(PLATFORMS.map((p) => appLink(p, " "))).toEqual([
      "https://www.tiktok.com/",
      "https://www.instagram.com/",
      "https://www.youtube.com/upload",
      "https://api.whatsapp.com/send",
    ]);
    expect(appLink(platformInfo("whatsapp"), "Größer & #fyp")).toBe("https://api.whatsapp.com/send?text=Gr%C3%B6%C3%9Fer%20%26%20%23fyp");
    expect(appLink(platformInfo("tiktok"), "x")).toBe("https://www.tiktok.com/");
  });
});

describe("hintFor: what the row says after a click", () => {
  it("the first click downloads and opens the tab, a later one only opens it", () => {
    expect(hintFor({ platform: "tiktok", first: true })).toEqual({ key: "app.done.hint.desktop", params: { platform: "TikTok" } });
    expect(hintFor({ platform: "youtube", first: false })).toEqual({ key: "app.done.hint.tab", params: { platform: "YouTube" } });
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
