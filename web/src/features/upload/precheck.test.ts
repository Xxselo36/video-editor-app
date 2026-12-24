// The pick-time check (D9): what the server would refuse is refused before
// any byte goes up, with the server's own code and params.
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Me } from "@/lib/account";

/** GET /me asked again (no answer unless a test gives one). */
const refreshMe = vi.fn<() => Promise<Me | null>>();
vi.mock("@/lib/account", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/account")>()),
  refreshMe: () => refreshMe(),
}));
beforeEach(() => {
  refreshMe.mockReset().mockResolvedValue(null);
});

const LIMITS = { max_upload_bytes: 10e9, max_seconds: 30 * 60, min_seconds: 3 };
/** What GET /config answers now (precheckUpload). */
const LIMITS_NOW: Record<string, unknown> = { ...LIMITS };
vi.mock("@/lib/config", () => ({ getConfig: async () => ({ limits: LIMITS_NOW }) }));

const MB = 1e6;
const base = { size: 50 * MB, type: "video/mp4", duration: 60, limits: LIMITS, account: null };
/** Billing enforced: with a plan (or none), so much of it left. */
const billed = (plan: string | null, leftSeconds: number | null) => ({ granted: plan !== null, leftSeconds, plans: true });
/** The closed beta (nothing to buy). */
const beta = (leftSeconds: number | null, resetsAt: string | null = "2027-01-03T10:00:00Z") => ({
  granted: true,
  leftSeconds,
  resetsAt,
  plans: false,
});

describe("uploadRefusal", () => {
  it("an audio file has no video", async () => {
    const { uploadRefusal } = await import("./precheck");
    expect(uploadRefusal({ ...base, type: "audio/mpeg" })).toEqual({ code: "no_video", params: {} });
  });

  it("no picture or no sound track in its header: said before gigabytes go up, as the server would after", async () => {
    const { uploadRefusal } = await import("./precheck");
    expect(uploadRefusal({ ...base, tracks: { video: 0, sound: 1 } })).toEqual({ code: "no_video", params: {} }); // a voice memo named .MOV
    expect(uploadRefusal({ ...base, tracks: { video: 1, sound: 0 } })).toEqual({ code: "no_audio", params: {} });
    // Before its length: a time-lapse of 2 s isn't just too short.
    expect(uploadRefusal({ ...base, duration: 2, tracks: { video: 1, sound: 0 } })).toEqual({ code: "no_audio", params: {} });
    expect(uploadRefusal({ ...base, tracks: { video: 1, sound: 1 } })).toBeNull();
    // A header this page can't read (WebM, MKV): the server looks.
    expect(uploadRefusal({ ...base, tracks: null })).toBeNull();
  });

  it("the size and length limits, with their params and what the video itself is", async () => {
    const { uploadRefusal } = await import("./precheck");
    expect(uploadRefusal({ ...base, size: 11e9 })).toEqual({ code: "file_too_large", params: { max_gb: 10, size_bytes: 11e9 } });
    expect(uploadRefusal({ ...base, duration: 31 * 60 })).toEqual({
      code: "video_too_long",
      params: { max_minutes: 30, length_seconds: 31 * 60 },
    });
    expect(uploadRefusal({ ...base, duration: 1 })).toEqual({ code: "video_too_short", params: { min_seconds: 3 } });
    expect(uploadRefusal(base)).toBeNull();
  });

  it("the length cap of the video's format (GET /config limits.light): the picture read at the pick decides", async () => {
    const { uploadRefusal } = await import("./precheck");
    const light = { ...LIMITS, light: { max_seconds: 60 * 60, max_short_side: 1080, max_fps: 30 } };
    const phone = { width: 1080, height: 1920, fps: 30 };
    const long = { ...base, duration: 45 * 60, limits: light };
    expect(uploadRefusal({ ...long, picture: phone })).toBeNull();
    expect(uploadRefusal({ ...long, duration: 61 * 60, picture: phone })).toEqual({
      code: "video_too_long",
      params: { max_minutes: 60, length_seconds: 61 * 60 },
    });
    // 60 fps, 4K, or no picture (the header unread): the heavy cap, and that
    // 1080p at 30 fps would have an hour.
    const heavy = { code: "video_too_long", params: { max_minutes: 30, length_seconds: 45 * 60, light_minutes: 60 } };
    expect(uploadRefusal({ ...long, picture: { ...phone, fps: 60 } })).toEqual(heavy);
    expect(uploadRefusal({ ...long, picture: { width: 2160, height: 3840, fps: 30 } })).toEqual(heavy);
    expect(uploadRefusal({ ...long, picture: null })).toEqual(heavy);
    expect(uploadRefusal({ ...long })).toEqual(heavy);
    // A backend without the rule: one cap for all, as before.
    expect(uploadRefusal({ ...long, limits: LIMITS, picture: phone })).toEqual({
      code: "video_too_long",
      params: { max_minutes: 30, length_seconds: 45 * 60 },
    });
  });

  it("too large in 4K: that an hour of 1080p at 30 fps fits, where an hour is allowed", async () => {
    const { uploadRefusal } = await import("./precheck");
    const limits = { ...LIMITS, light: { max_seconds: 60 * 60, max_short_side: 1080, max_fps: 30 } };
    const big = { ...base, size: 14.2e9, duration: 17 * 60, limits };
    expect(uploadRefusal({ ...big, picture: { width: 2160, height: 3840, fps: 60 } })).toEqual({
      code: "file_too_large",
      params: { max_gb: 10, size_bytes: 14.2e9, hour_fits: true },
    });
    const plain = { code: "file_too_large", params: { max_gb: 10, size_bytes: 14.2e9 } };
    // Such a video already, or a picture the browser couldn't read.
    expect(uploadRefusal({ ...big, picture: { width: 1080, height: 1920, fps: 30 } })).toEqual(plain);
    expect(uploadRefusal({ ...big, picture: null })).toEqual(plain);
  });

  it("billing enforced without a plan: the plan dialog", async () => {
    const { uploadRefusal } = await import("./precheck");
    expect(uploadRefusal({ ...base, account: billed(null, null) })).toEqual({ paywall: { code: "subscription_required" } });
  });

  it("too few minutes left: the plan dialog with both numbers", async () => {
    const { uploadRefusal } = await import("./precheck");
    expect(uploadRefusal({ ...base, duration: 90.2, account: billed("starter", 80.4) })).toEqual({
      paywall: { code: "quota_exceeded", remainingSeconds: 80, neededSeconds: 91, resetsAt: null },
    });
    expect(uploadRefusal({ ...base, duration: 80, account: billed("starter", 80) })).toBeNull();
    // Nothing left: refused whatever the length (as the server does).
    expect(uploadRefusal({ ...base, duration: null, account: billed("starter", 0) })).toEqual({
      paywall: { code: "quota_exceeded", remainingSeconds: 0, neededSeconds: null, resetsAt: null },
    });
  });

  it("too few of the beta's minutes: said on the card, with the server's own numbers and when new ones come", async () => {
    const { uploadRefusal } = await import("./precheck");
    expect(uploadRefusal({ ...base, duration: 719.6, account: beta(240) })).toEqual({
      code: "quota_exceeded",
      params: { remaining_seconds: 240, needed_seconds: 720, resets_at: "2027-01-03T10:00:00Z" },
    });
    // The last month of the grant: no new ones.
    expect(uploadRefusal({ ...base, duration: 241, account: beta(240, null) })).toMatchObject({ params: { resets_at: null } });
    expect(uploadRefusal({ ...base, duration: 240, account: beta(240) })).toBeNull();
    // A length the browser can't read: refused only with none left.
    expect(uploadRefusal({ ...base, duration: null, account: beta(1) })).toBeNull();
    expect(uploadRefusal({ ...base, duration: null, account: beta(0) })).toEqual({
      code: "quota_exceeded",
      params: { remaining_seconds: 0, needed_seconds: null, resets_at: "2027-01-03T10:00:00Z" },
    });
    // The limits of every video come first.
    expect(uploadRefusal({ ...base, duration: 31 * 60, account: beta(240) })).toMatchObject({ code: "video_too_long" });
  });

  it("every video uses at least the deployment's minimum: a short one is held to it, as the server does", async () => {
    const { uploadRefusal } = await import("./precheck");
    const limits = { ...LIMITS, min_charge_seconds: 60 };
    const short = (leftSeconds: number) => uploadRefusal({ ...base, duration: 12, limits, account: beta(leftSeconds) });
    expect(short(60)).toBeNull();
    expect(short(59)).toEqual({
      code: "quota_exceeded",
      params: { remaining_seconds: 59, needed_seconds: 60, resets_at: "2027-01-03T10:00:00Z" },
    });
    // With a plan: the dialog, with the same number.
    expect(uploadRefusal({ ...base, duration: 12, limits, account: billed("starter", 30) })).toEqual({
      paywall: { code: "quota_exceeded", remainingSeconds: 30, neededSeconds: 60, resetsAt: null },
    });
    // A longer one: its own length.
    expect(uploadRefusal({ ...base, duration: 60.2, limits, account: beta(60) })).toMatchObject({ params: { needed_seconds: 61 } });
    // A length the browser can't read needs the minimum as well.
    expect(uploadRefusal({ ...base, duration: null, limits, account: beta(60) })).toBeNull();
    expect(uploadRefusal({ ...base, duration: null, limits, account: beta(59) })).toMatchObject({ params: { needed_seconds: 60 } });
    // Minutes not known, or nothing holds the account: no refusal.
    expect(uploadRefusal({ ...base, duration: 12, limits, account: beta(null) })).toBeNull();
    expect(uploadRefusal({ ...base, duration: 12, limits, account: null })).toBeNull();
    // Switched off, or a backend from before the rule: just its length.
    for (const min_charge_seconds of [0, undefined]) {
      expect(uploadRefusal({ ...base, duration: 12, limits: { ...LIMITS, min_charge_seconds }, account: beta(12) })).toBeNull();
    }
  });

  it("nothing holds the account, a length the browser can't read, minutes not known: no refusal", async () => {
    const { uploadRefusal } = await import("./precheck");
    expect(uploadRefusal({ ...base, duration: 3600, limits: { ...LIMITS, max_seconds: null }, account: null })).toBeNull();
    expect(uploadRefusal({ ...base, duration: null, account: billed("pro", 600) })).toBeNull();
    expect(uploadRefusal({ ...base, account: billed("pro", null) })).toBeNull();
    expect(uploadRefusal({ ...base, account: beta(null) })).toBeNull();
  });
});

const file = (size: number, type = "video/mp4") => ({ size, type }) as File;
const probe = (duration: number | null) => ({ width: 1080, height: 1920, duration });

describe("precheckUpload", () => {
  const me = (over: Partial<Me>): Me => ({
    auth_enabled: true,
    billing: { enabled: true, enforce: true },
    plan: "starter",
    minutes: { limit: 60, used: 59, remaining: 1, remaining_seconds: 60 },
    ...over,
  });

  it("checks the deployment's limits and the probe's length", async () => {
    const { precheckUpload } = await import("./precheck");
    await expect(precheckUpload(file(11e9), probe(60), null, false)).resolves.toMatchObject({ code: "file_too_large" });
    await expect(precheckUpload(file(MB), probe(31 * 60), null, false)).resolves.toMatchObject({ code: "video_too_long" });
    await expect(precheckUpload(file(MB), null, null, false)).resolves.toBeNull();
  });

  it("passes the probe's picture on: a light cap for a 1080p30 video when the deployment has one", async () => {
    const { precheckUpload } = await import("./precheck");
    const phone = { ...probe(45 * 60), picture: { width: 1080, height: 1920, fps: 30 } };
    await expect(precheckUpload(file(MB), phone, null, false)).resolves.toEqual({
      code: "video_too_long",
      params: { max_minutes: 30, length_seconds: 45 * 60 },
    });
    LIMITS_NOW.light = { max_seconds: 60 * 60, max_short_side: 1080, max_fps: 30 };
    try {
      await expect(precheckUpload(file(MB), phone, null, false)).resolves.toBeNull();
      await expect(precheckUpload(file(MB), { ...phone, picture: null }, null, false)).resolves.toMatchObject({ code: "video_too_long" });
    } finally {
      delete LIMITS_NOW.light;
    }
  });

  it("asks the account's plan and minutes only with billing on", async () => {
    const { precheckUpload } = await import("./precheck");
    await expect(precheckUpload(file(MB), probe(120), me({}), true)).resolves.toEqual({
      paywall: { code: "quota_exceeded", remainingSeconds: 60, neededSeconds: 120, resetsAt: null },
    });
    await expect(precheckUpload(file(MB), probe(120), me({}), false)).resolves.toBeNull();
    await expect(precheckUpload(file(MB), probe(30), me({ plan: null, minutes: null }), true)).resolves.toEqual({
      paywall: { code: "subscription_required" },
    });
    // Minutes rounded to 0.1 when the exact seconds are missing.
    await expect(
      precheckUpload(file(MB), probe(30), me({ minutes: { limit: 60, used: 59.5, remaining: 0.5 } }), true),
    ).resolves.toBeNull();
    // An account with billing off (or none): nothing to check.
    await expect(precheckUpload(file(MB), probe(120), me({ billing: { enabled: false, enforce: false } }), true)).resolves.toBeNull();
    // On, but not enforced: nobody is refused, with no plan and none left either.
    const free = { billing: { enabled: true, enforce: false }, plan: null, minutes: { limit: 60, used: 60, remaining: 0 } };
    await expect(precheckUpload(file(MB), probe(120), me(free), true)).resolves.toBeNull();
  });
});

// GET /me as the phase 2 backend answers it (backend/access.py me_fields;
// lib/access.test.ts has every kind of account).
describe("precheckUpload: the closed beta", () => {
  type Gate = "on" | "shadow" | "off";
  const MONTH = { period_start: "2026-12-03T10:00:00Z", period_end: "2027-01-03T10:00:00Z" };
  const OFF = { enabled: false, enforce: false };
  const ENFORCED = { enabled: true, enforce: true };
  const video = (minutes: number | null) => [file(MB), minutes === null ? null : probe(minutes * 60)] as const;
  const account = (over: Partial<Me>): Me => ({ auth_enabled: true, billing: OFF, plan: null, minutes: null, admin: false, ...over });
  const minutes = (left: number): Me["minutes"] => ({
    limit: 300,
    used: 300 - left,
    remaining: left,
    remaining_seconds: left * 60,
    ...MONTH,
    unlimited: false,
  });
  const onBeta = (left: number, { gate = "on", until = "2027-12-03T10:00:00Z", ...over }: Partial<Me> & { gate?: Gate; until?: string } = {}) =>
    account({
      access: { gate, can_process: true, sources: ["beta"], owner: false, beta: { active: true, until, minutes_per_month: 300 } },
      minutes: gate === "off" ? null : minutes(left),
      ...over,
    });
  const owner = (billing = OFF) =>
    account({
      admin: true,
      billing,
      access: { gate: "on", can_process: true, sources: ["owner"], owner: true, beta: null },
      minutes: { limit: null, used: 900, remaining: null, ...MONTH, unlimited: true },
    });
  const nobody = (gate: Gate, billing = OFF) =>
    account({ billing, access: { gate, can_process: gate !== "on", sources: [], owner: false, beta: null } });
  const TWELVE_MIN = {
    code: "quota_exceeded",
    params: { remaining_seconds: 240, needed_seconds: 720, resets_at: "2027-01-03T10:00:00Z" },
  };

  it("fewer beta minutes than the video is long: a refusal for the card, with billing off", async () => {
    const { precheckUpload } = await import("./precheck");
    await expect(precheckUpload(...video(12), onBeta(4), false)).resolves.toEqual(TWELVE_MIN);
    await expect(precheckUpload(...video(4), onBeta(4), false)).resolves.toBeNull();
    // None left: whatever the length, known or not.
    await expect(precheckUpload(...video(null), onBeta(0), false)).resolves.toMatchObject({ params: { needed_seconds: null } });
    await expect(precheckUpload(...video(null), onBeta(4), false)).resolves.toBeNull();
    // The grant's last month: it ends with the grant.
    await expect(precheckUpload(...video(12), onBeta(4, { until: MONTH.period_end }), false)).resolves.toMatchObject({
      code: "quota_exceeded",
      params: { resets_at: null },
    });
  });

  it("the gate in shadow or off refuses nobody, and so does the card", async () => {
    const { precheckUpload } = await import("./precheck");
    for (const gate of ["shadow", "off"] as const) {
      await expect(precheckUpload(...video(12), onBeta(0, { gate }), false), gate).resolves.toBeNull();
      await expect(precheckUpload(...video(12), nobody(gate), false), gate).resolves.toBeNull();
    }
  });

  it("the owner has no minutes to run out of, with billing enforced too; the size and length limits stay", async () => {
    const { precheckUpload } = await import("./precheck");
    for (const billing of [OFF, ENFORCED]) {
      await expect(precheckUpload(...video(29), owner(billing), billing.enabled)).resolves.toBeNull();
      await expect(precheckUpload(...video(31), owner(billing), billing.enabled)).resolves.toMatchObject({ code: "video_too_long" });
      await expect(precheckUpload(file(11e9), probe(60), owner(billing), billing.enabled)).resolves.toMatchObject({ code: "file_too_large" });
    }
  });

  it("billing enforced: the beta's minutes count without a plan; only an account with neither needs one", async () => {
    const { precheckUpload } = await import("./precheck");
    for (const gate of ["on", "off"] as const) {
      const me = { ...onBeta(4, { gate, billing: ENFORCED }), minutes: minutes(4) };
      await expect(precheckUpload(...video(3), me, true), gate).resolves.toBeNull();
      // Plans are sold: the dialog leads to them.
      await expect(precheckUpload(...video(12), me, true), gate).resolves.toEqual({
        paywall: { code: "quota_exceeded", remainingSeconds: 240, neededSeconds: 720, resetsAt: "2027-01-03T10:00:00Z" },
      });
      await expect(precheckUpload(...video(3), nobody(gate, ENFORCED), true), gate).resolves.toEqual({
        paywall: { code: "subscription_required" },
      });
    }
  });

  it("a no to the account is asked again first: what the page knew may be old", async () => {
    const { precheckUpload } = await import("./precheck");
    // New minutes came since; or more were used, elsewhere: the newest count.
    refreshMe.mockResolvedValueOnce(onBeta(300));
    await expect(precheckUpload(...video(12), onBeta(0), false)).resolves.toBeNull();
    refreshMe.mockResolvedValueOnce(onBeta(2));
    await expect(precheckUpload(...video(12), onBeta(4), false)).resolves.toMatchObject({ params: { remaining_seconds: 120 } });
    // Approved since, or a plan bought in another tab.
    refreshMe.mockResolvedValueOnce(onBeta(300));
    await expect(precheckUpload(...video(1), nobody("on"), false)).resolves.toBeNull();
    refreshMe.mockResolvedValueOnce(account({ billing: ENFORCED, plan: "pro", minutes: minutes(300) }));
    await expect(precheckUpload(...video(12), nobody("off", ENFORCED), true)).resolves.toBeNull();
    expect(refreshMe).toHaveBeenCalledTimes(4);
  });

  it("no answer in time (or a failed one): the last one stands", async () => {
    const { precheckUpload } = await import("./precheck");
    await expect(precheckUpload(...video(12), onBeta(4), false)).resolves.toEqual(TWELVE_MIN);
    vi.useFakeTimers();
    try {
      refreshMe.mockReturnValueOnce(new Promise(() => {}));
      const no = precheckUpload(...video(12), onBeta(4), false);
      await vi.advanceTimersByTimeAsync(3_000);
      await expect(no).resolves.toEqual(TWELVE_MIN);
    } finally {
      vi.useRealTimers();
    }
  });

  it("nothing is asked for a video that may go up, nor for one over the limits", async () => {
    const { precheckUpload } = await import("./precheck");
    await expect(precheckUpload(...video(4), onBeta(4), false)).resolves.toBeNull();
    await expect(precheckUpload(...video(31), onBeta(4), false)).resolves.toMatchObject({ code: "video_too_long" });
    expect(refreshMe).not.toHaveBeenCalled();
  });

  it("not approved: the closed beta's own no, only on the server's can_process false", async () => {
    const { precheckUpload } = await import("./precheck");
    await expect(precheckUpload(...video(1), nobody("on"), false)).resolves.toEqual({ code: "no_access", params: {} });
    // No answer about its access: the server decides.
    await expect(precheckUpload(...video(1), null, false)).resolves.toBeNull();
    await expect(precheckUpload(...video(1), account({}), false)).resolves.toBeNull();
    await expect(precheckUpload(...video(1), account({ access: { gate: "on", sources: [] } }), false)).resolves.toBeNull();
  });
});
