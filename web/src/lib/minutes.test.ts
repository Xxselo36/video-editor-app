// What a video uses of the minutes, and too few of them for it, in words
// (lib/minutes), as each of the three builds says it: the closed beta
// (accounts on, no plans for sale), plans for sale, and accounts off, where
// nobody's minutes are counted.
// The switches are build-time, so each mode loads the modules anew.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { TFn } from "@/i18n";
import type { Me, TooFewMinutes } from "@/lib/account";
import { DEFAULT_LIMITS, type Limits } from "@/lib/config";

type Mode = "off" | "closed" | "plans";

let minutes: typeof import("@/lib/minutes");
let errors: typeof import("@/lib/errors");
let noteAnswer: typeof import("@/lib/serverClock").noteAnswer;
let tDe: TFn;
let tEn: TFn;

async function load(mode: Mode) {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY", "");
  vi.stubEnv("NEXT_PUBLIC_AUTH_TEST", mode === "off" ? "" : "1");
  vi.stubEnv("NEXT_PUBLIC_BILLING_ENABLED", mode === "plans" ? "1" : "");
  const i18n = await import("@/i18n");
  await i18n.loadLang("de");
  tDe = (key, vars) => i18n.translate("de", key, vars);
  tEn = (key, vars) => i18n.translate("en", key, vars);
  minutes = await import("@/lib/minutes");
  errors = await import("@/lib/errors");
  ({ noteAnswer } = await import("@/lib/serverClock"));
}

beforeEach(() => {
  // A time in the viewer's own zone, whichever the test runs in.
  vi.useFakeTimers({ now: new Date(2026, 11, 22, 9, 30) });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
});

const jan3 = new Date(2027, 0, 3, 14, 5).toISOString();
const beta: Me = {
  auth_enabled: true,
  billing: { enabled: false, enforce: false },
  access: {
    gate: "on",
    can_process: true,
    sources: ["beta"],
    owner: false,
    beta: { active: true, until: "2027-12-03T14:05:00Z", minutes_per_month: 300 },
  },
};
const short = (left: number | null, needed: number | null, resetsAt: string | null = jan3): TooFewMinutes => ({
  remainingSeconds: left,
  neededSeconds: needed,
  resetsAt,
});

describe("chargedSeconds: what an upload uses of the minutes (backend accounts.charged_seconds)", () => {
  const L = DEFAULT_LIMITS;
  const MINUTE: Limits = { ...L, min_charge_seconds: 60 };
  beforeEach(() => load("closed"));

  it("whole seconds rounded up, at least the minimum", () => {
    expect(minutes.chargedSeconds(435.2, MINUTE)).toBe(436);
    expect(minutes.chargedSeconds(60, MINUTE)).toBe(60);
    expect(minutes.chargedSeconds(60.1, MINUTE)).toBe(61);
    expect(minutes.chargedSeconds(36, MINUTE)).toBe(60);
    // A length nobody could read costs at least that, too.
    expect(minutes.chargedSeconds(null, MINUTE)).toBe(60);
  });

  it("just the length without the rule: switched off (0), or a server from before it", () => {
    for (const limits of [L, { ...L, min_charge_seconds: 0 }, { ...L, min_charge_seconds: null }, { ...L, min_charge_seconds: "60" }]) {
      expect(minutes.minimumCharge(limits as unknown as Limits)).toBe(0);
      expect(minutes.chargedSeconds(36.4, limits as unknown as Limits)).toBe(37);
      expect(minutes.chargedSeconds(null, limits as unknown as Limits)).toBe(0);
    }
  });

  it("another minimum than a minute: whole seconds, as the server rounds it", () => {
    expect(minutes.minimumCharge({ ...L, min_charge_seconds: 89.5 })).toBe(90);
    expect(minutes.chargedSeconds(61, { ...L, min_charge_seconds: 89.5 })).toBe(90);
  });
});

describe("tooFewText in the closed beta", () => {
  beforeEach(() => load("closed"));

  it("how long the video is, what is left, when new minutes come", () => {
    expect(minutes.tooFewText(short(240, 720), beta, tDe, "de")).toBe(
      "Dieses Video ist 12\u00a0Min. lang, du hast noch 4\u00a0Beta-Minuten. Am 3.\u00a0Jan. bekommst du wieder 300.",
    );
    expect(minutes.tooFewText(short(240, 720), beta, tEn, "en")).toBe(
      "This video is 12\u00a0min long and you have 4\u00a0beta minutes left. You get 300 new ones on Jan\u00a03.",
    );
  });

  it("needs rounds up and left rounds down; one minute is one", () => {
    expect(minutes.tooFewText(short(65, 66), beta, tDe, "de")).toMatch(/^Dieses Video ist 1,1\u00a0Min\. lang, du hast noch 1\u00a0Beta-Minute\. /);
    expect(minutes.tooFewText(short(60, 61), beta, tEn, "en")).toMatch(/^This video is 1\.1\u00a0min long and you have 1\u00a0beta minute left\. /);
  });

  it("none left, and a length the browser can't read", () => {
    expect(minutes.tooFewText(short(0, 600), beta, tDe, "de")).toBe(
      "Deine Beta-Minuten sind aufgebraucht. Am 3.\u00a0Jan. bekommst du wieder 300.",
    );
    // Under a tenth of a minute reads "0": used up.
    expect(minutes.tooFewText(short(5, 600), beta, tEn, "en")).toBe("You have used up your beta minutes. You get 300 new ones on Jan\u00a03.");
    expect(minutes.tooFewText(short(240, null), beta, tEn, "en")).toBe(
      "This video is longer than the minutes you have left this period. You get 300 new ones on Jan\u00a03.",
    );
  });

  it("a short video that needs the minimum of every one: that, not a length it doesn't have", async () => {
    const config = await import("@/lib/config");
    const limits = { ...config.DEFAULT_LIMITS, min_charge_seconds: 60 };
    const stored = JSON.stringify({ ...config.DEFAULT_CONFIG, limits });
    vi.stubGlobal("window", {});
    vi.stubGlobal("localStorage", { getItem: (k: string) => (k === "cleocuts.config.v1" ? stored : null) });
    try {
      expect(minutes.tooFewText(short(12, 60), beta, tDe, "de")).toBe(
        "Jedes Video zählt mindestens 1\u00a0Min., so viel hast du nicht mehr. Am 3.\u00a0Jan. bekommst du wieder 300.",
      );
      expect(minutes.tooFewText(short(12, 60, null), beta, tEn, "en")).toBe("Every video counts as at least 1\u00a0min, more than you have left.");
      // Longer than that: its own length, as before.
      expect(minutes.tooFewText(short(60, 61), beta, tEn, "en")).toMatch(/^This video is 1\.1\u00a0min long and you have 1\u00a0beta minute left\. /);
      // None left at all: used up, whatever the video.
      expect(minutes.tooFewText(short(0, 60), beta, tDe, "de")).toMatch(/^Deine Beta-Minuten sind aufgebraucht\. /);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("the grant's last month: nothing new comes, so no day is named", () => {
    expect(minutes.tooFewText(short(240, 720, null), beta, tDe, "de")).toBe("Dieses Video ist 12\u00a0Min. lang, du hast noch 4\u00a0Beta-Minuten.");
  });

  it("a given plan hears of its period, not of the beta's minutes", () => {
    const comp: Me = { ...beta, access: { ...beta.access, sources: ["plan"], beta: null } };
    expect(minutes.tooFewText(short(240, 720), comp, tEn, "en")).toBe(tEn("app.paywall.quotaBody", { left: "4", needed: "12" }));
  });

  it("a failed upload or job says the same (quota_exceeded, describeError), and no way to a plan", () => {
    const e = { code: "quota_exceeded", params: { remaining_seconds: 240, needed_seconds: 720, resets_at: jan3 } };
    // (/me not known here: how many new ones come isn't either.)
    expect(errors.describeError(e, tDe, { lang: "de" })).toBe("Dieses Video ist 12\u00a0Min. lang, du hast noch 4\u00a0Beta-Minuten.");
    expect(errors.describeError({ code: "quota_exceeded" }, tEn)).toBe(tEn("app.paywall.quotaBodyUnknown"));
    for (const t of [tDe, tEn]) expect(errors.describeError(e, t)).not.toContain(t("app.errors.quotaExceeded"));
  });

  it("in every language, whichever month new ones come: one full stop where a sentence ends", async () => {
    // (A short month may bring its own dot: "3 janv.".)
    const i18n = await import("@/i18n");
    const wrong: string[] = [];
    for (const lang of Object.keys(i18n.LANGS) as (keyof typeof i18n.LANGS)[]) {
      await i18n.loadLang(lang);
      const t: TFn = (key, vars) => i18n.translate(lang, key, vars);
      for (let month = 0; month < 12; month++) {
        const text = minutes.tooFewText(short(240, 720, new Date(2027, month, 3, 14, 5).toISOString()), beta, t, lang);
        if (/\.\.|[{}]|。 | {2}/.test(text) || !/[.।。]$/.test(text)) wrong.push(`${lang}: ${text}`);
      }
    }
    expect(wrong).toEqual([]);
  });

  it("no dash in any of it (the start screens)", () => {
    for (const [lang, t] of [["de", tDe], ["en", tEn]] as const) {
      for (const s of [short(240, 720), short(60, 61), short(0, 600), short(240, null)]) {
        expect(minutes.tooFewText(s, beta, t, lang)).not.toMatch(/[–—]/);
      }
    }
  });
});

describe("where plans are for sale, and with accounts off", () => {
  it.each(["plans", "off"] as const)("%s: the period's minutes, as before; the code's own sentence on a card", async (mode) => {
    await load(mode);
    const me: Me = { auth_enabled: true, billing: { enabled: true, enforce: true }, plan: "pro" };
    expect(minutes.tooFewText(short(240, 720), me, tEn, "en")).toBe("You have 4 min left this period — this video needs 12 min.");
    expect(minutes.tooFewText(short(240, 720), null, tEn, "en")).toBe("You have 4 min left this period — this video needs 12 min.");
    expect(minutes.tooFewText(short(null, null), me, tEn, "en")).toBe(tEn("app.paywall.quotaBodyUnknown"));
    expect(errors.describeError({ code: "quota_exceeded" }, tEn)).toBe(tEn("app.errors.quotaExceeded"));
  });
});

describe("fmtDay and fmtWhen", () => {
  beforeEach(() => load("off"));

  it("a day without its year; a time today without its day; never cut at a line's end; nothing without one", () => {
    expect(minutes.fmtDay(jan3, "de")).toBe("3.\u00a0Jan.");
    expect(minutes.fmtDay(jan3, "en")).toBe("Jan\u00a03");
    // Unix seconds, as other parts of the API send them.
    expect(minutes.fmtDay(Date.parse(jan3) / 1000, "en")).toBe("Jan\u00a03");
    expect(minutes.fmtWhen(new Date(2026, 11, 22, 15, 40).toISOString(), "de")).toBe("15:40");
    expect(minutes.fmtWhen(jan3, "de")).toMatch(/^3\.\u00a0Jan\.,?\u00a014:05$/);
    // Today is the server's (it is the one that says "not now"): a device a
    // day ahead reads the time alone, too.
    vi.setSystemTime(new Date(2026, 11, 23, 9, 30));
    expect(minutes.fmtWhen(new Date(2026, 11, 22, 15, 40).toISOString(), "de")).toMatch(/^22\.\u00a0Dez/);
    vi.stubGlobal("window", {});
    noteAnswer(new Response("{}", { headers: { Date: new Date(2026, 11, 22, 9, 30).toUTCString() } }), { cache: "no-store" }, Date.now());
    expect(minutes.fmtWhen(new Date(2026, 11, 22, 15, 40).toISOString(), "de")).toBe("15:40");
    vi.unstubAllGlobals();
    for (const none of [null, undefined, "", "soon"]) {
      expect(minutes.fmtDay(none, "de")).toBe("");
      expect(minutes.fmtWhen(none, "de")).toBe("");
    }
  });
});
