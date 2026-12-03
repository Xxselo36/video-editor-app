// "App aufs Handy" (lib/installOffer): the installed app, an iPhone or
// iPad, a phone or a tablet at all; which offer a device gets.
import { describe, expect, it } from "vitest";
import { installOffer, isHandheld, isInAppBrowser, isIOS, isIPad, isStandalone, type InstallEnv } from "./installOffer";

const UA = {
  iphone: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1",
  ipad: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15",
  mac: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15",
  android: "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
  androidTablet: "Mozilla/5.0 (Linux; Android 14; SM-X710) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
  desktop: "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
  ipadOld: "Mozilla/5.0 (iPad; CPU OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1",
  // Apps' own browsers, as they say so in their user agent.
  instagramIos: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Instagram 356.0.0.24.89 (iPhone15,4; iOS 18_5; de_DE; de; scale=3.00; 1179x2556)",
  facebookIos: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 [FBAN/FBIOS;FBAV/480.0.0.40.104;FBBV/123;FBDV/iPhone15,4;FBMD/iPhone;FBSN/iOS;FBSV/18.5;FBSS/3;FBLC/de_DE]",
  tiktokAndroid: "Mozilla/5.0 (Linux; Android 14; Pixel 7 Build/AP2A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0.0.0 Mobile Safari/537.36 musical_ly_2023709030 JsSdk/1.0 NetType/WIFI BytedanceWebview/d8a21c6",
  webviewAndroid: "Mozilla/5.0 (Linux; Android 14; Pixel 7 Build/AP2A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0.0.0 Mobile Safari/537.36",
  chromeIos: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/131.0.6778.73 Mobile/15E148 Safari/604.1",
};

/** A window as the checks read it: the media queries that match, the navigator. */
function env(ua: string, opts: { match?: string[]; touch?: number; standalone?: boolean } = {}): InstallEnv {
  const match = new Set(opts.match ?? []);
  return {
    matchMedia: (q) => ({ matches: match.has(q) }),
    navigator: { userAgent: ua, maxTouchPoints: opts.touch ?? 0, standalone: opts.standalone },
  };
}

describe("standalone, iOS, handheld", () => {
  it("standalone: display mode standalone, fullscreen or minimal-ui, or iOS navigator.standalone", () => {
    expect(isStandalone(env(UA.android))).toBe(false);
    expect(isStandalone(env(UA.android, { match: ["(display-mode: browser)"] }))).toBe(false);
    for (const mode of ["standalone", "fullscreen", "minimal-ui"]) {
      expect(isStandalone(env(UA.android, { match: [`(display-mode: ${mode})`] })), mode).toBe(true);
    }
    expect(isStandalone(env(UA.iphone, { standalone: true }))).toBe(true);
    expect(isStandalone(env(UA.iphone, { standalone: false }))).toBe(false);
    // A matchMedia that throws (old browsers): not standalone.
    expect(isStandalone({ matchMedia: () => { throw new Error("x"); }, navigator: { userAgent: UA.android } })).toBe(false);
  });

  it("iOS: an iPhone, or an iPad that says Macintosh but has a touch screen; not a Mac", () => {
    expect(isIOS(env(UA.iphone))).toBe(true);
    expect(isIOS(env(UA.ipad, { touch: 5 }))).toBe(true);
    expect(isIOS(env(UA.mac))).toBe(false);
    expect(isIOS(env(UA.android))).toBe(false);
  });

  it("handheld: a coarse main pointer or a mobile browser; not a desktop", () => {
    expect(isHandheld(env(UA.desktop))).toBe(false);
    expect(isHandheld(env(UA.desktop, { match: ["(pointer: coarse)"] }))).toBe(true);
    expect(isHandheld(env(UA.android))).toBe(true);
    expect(isHandheld(env(UA.androidTablet))).toBe(true);
    expect(isHandheld(env(UA.iphone))).toBe(true);
    expect(isHandheld(env(UA.ipad, { touch: 5 }))).toBe(true);
    expect(isHandheld(env(UA.mac))).toBe(false);
  });
});

describe("the offer", () => {
  const none = { canPrompt: false, installed: false };
  const prompt = { canPrompt: true, installed: false };

  it("a computer gets none; the installed app gets none", () => {
    expect(installOffer(env(UA.desktop), prompt)).toBe("none");
    expect(installOffer(env(UA.mac), none)).toBe("none");
    expect(installOffer(env(UA.android, { match: ["(display-mode: standalone)"] }), prompt)).toBe("none");
    expect(installOffer(env(UA.iphone, { standalone: true }), none)).toBe("none");
  });

  // (Review C3: the iPad has its own first step — Share, then More —
  // since Apple's iPadOS 26 guide; it got the iPhone's before.)
  it("iPhone / iPad: Safari's steps, the iPad's own; Android: the button once the prompt came, else the menu", () => {
    expect(installOffer(env(UA.iphone), none)).toBe("ios");
    expect(installOffer(env(UA.chromeIos), none)).toBe("ios");
    expect(installOffer(env(UA.ipad, { touch: 5 }), none)).toBe("ipad");
    expect(installOffer(env(UA.ipadOld), none)).toBe("ipad");
    expect(installOffer(env(UA.android), prompt)).toBe("prompt");
    expect(installOffer(env(UA.android), none)).toBe("menu");
    expect(installOffer(env(UA.android), { canPrompt: false, installed: true })).toBe("installed");
  });

  it("an app's own browser (Instagram, Facebook, TikTok, any Android WebView): open the page in the browser first, never Safari's steps or the menu", () => {
    for (const ua of [UA.instagramIos, UA.facebookIos, UA.tiktokAndroid, UA.webviewAndroid]) {
      expect(isInAppBrowser(env(ua)), ua).toBe(true);
      expect(installOffer(env(ua), none), ua).toBe("inapp");
    }
    for (const ua of [UA.iphone, UA.chromeIos, UA.android, UA.ipad, UA.desktop]) expect(isInAppBrowser(env(ua)), ua).toBe(false);
  });

  it("iPad: an iPad, or iPadOS saying Macintosh with a touch screen; not an iPhone, not a Mac", () => {
    expect(isIPad(env(UA.ipadOld))).toBe(true);
    expect(isIPad(env(UA.ipad, { touch: 5 }))).toBe(true);
    expect(isIPad(env(UA.iphone, { touch: 5 }))).toBe(false);
    expect(isIPad(env(UA.mac))).toBe(false);
  });
});
