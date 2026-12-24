// The jobs store's pure part (UX12): project states, the merge of this
// device's list with the server's, and the migration of the lists of
// before UX12.
import { describe, expect, it } from "vitest";
import { legacyCardCode } from "@/lib/legacyCards";
import {
  analysisEta,
  MAX_WORK_RATE,
  workRate,
  buildProject,
  emptyListAction,
  capLocal,
  daysLeft,
  displayName,
  MAX_LOCAL,
  mergeLocal,
  mergeProjects,
  middleEllipsis,
  migrateLegacy,
  MISSING,
  parseLocal,
  relativeTime,
  remoteFrom,
  stateOf,
  timelineSeconds,
  type LocalJob,
  type Remote,
} from "./projects";

const NOW = 1_800_000_000_000;
const row = (o: Record<string, unknown>) => remoteFrom({ id: "j1", status: "processing", progress: 10, message: "", ...o });
const local = (id: string, extra: Partial<LocalJob> = {}): LocalJob => ({ jobId: id, timestamp: NOW - 1000, filename: `${id}.mp4`, ...extra });

describe("stateOf", () => {
  it("names every status", () => {
    const s = (o: Record<string, unknown>, hint = false) => stateOf(local("j1"), row(o), { now: NOW, exportHint: hint });
    expect(s({ status: "pending" })).toBe("processing");
    expect(s({ stage: "analyze.transcribe" })).toBe("processing");
    expect(s({ stage: "render.encode" })).toBe("exporting");
    // Waiting for a render slot: an export when it was in review before.
    expect(s({ stage: "queued" })).toBe("processing");
    expect(s({ stage: "queued" }, true)).toBe("exporting");
    expect(s({ stage: "queued", has_output: true })).toBe("exporting");
    expect(s({ status: "awaiting_review" })).toBe("ready");
    expect(s({ status: "awaiting_review", has_output: true })).toBe("edited");
    expect(s({ status: "done", has_output: true })).toBe("exported");
    expect(s({ status: "error", error_code: "no_speech" })).toBe("failed");
    expect(s({ status: "done", expires_at: (NOW - 1000) / 1000 })).toBe("expired");
    expect(stateOf(local("j1"), MISSING, { now: NOW })).toBe("expired");
    expect(stateOf(local("j1"), undefined, { now: NOW })).toBe("unknown");
  });

  it("an upload record is an upload, failed with its code", () => {
    expect(stateOf(local("upl-1", { upload: { pct: 40 } }), undefined, { now: NOW })).toBe("uploading");
    expect(stateOf(local("upl-1", { upload: { errorCode: "connection_lost" } }), undefined, { now: NOW })).toBe("upload_failed");
  });

  it("a failed render back in review carries the note", () => {
    const r = row({ status: "awaiting_review", error_code: "render_failed" });
    expect(r.renderFailed).toBe(true);
    expect(row({ status: "awaiting_review" }).renderFailed).toBe(false);
  });
});

describe("the storage rule's dates", () => {
  const H = 3_600_000;
  const DAY = 24 * H;
  const s = (ms: number) => ms / 1000;
  const stateAt = (o: Record<string, unknown>, now = NOW) => stateOf(local("j1"), row(o), { now });

  it("come through in ms; left out (the rule off) stays undefined, null stays null", () => {
    const r = row({ status: "awaiting_review", expires_at: s(NOW + DAY), edit_until: s(NOW + DAY), keep_until: null });
    expect(r).toMatchObject({ editUntil: NOW + DAY, keepUntil: null });
    const p = buildProject("j1", local("j1"), r, { now: NOW });
    expect(p).toMatchObject({ editUntil: NOW + DAY, keepUntil: null });
    const off = row({ status: "awaiting_review", expires_at: s(NOW + DAY) });
    expect([off.editUntil, off.keepUntil]).toEqual([undefined, undefined]);
    expect(buildProject("j1", local("j1"), off, { now: NOW }).editUntil).toBeUndefined();
    expect(buildProject("j1", local("j1"), undefined, { now: NOW }).editUntil).toBeUndefined();
  });

  it("opened again and its time to edit over: it is its finished video", () => {
    const open = { status: "awaiting_review", has_output: true, keep_until: s(NOW + 60 * DAY), expires_at: s(NOW + 60 * DAY) };
    expect(stateAt({ ...open, edit_until: s(NOW + H) })).toBe("edited");
    expect(stateAt({ ...open, edit_until: s(NOW - DAY) })).toBe("exported");
    // (also where that video is missing: the server keeps the project)
    expect(stateAt({ ...open, has_output: false, edit_until: s(NOW + H) })).toBe("ready");
    expect(stateAt({ ...open, has_output: false, edit_until: s(NOW - DAY) })).toBe("exported");
  });

  it("never exported and its time to edit over: gone", () => {
    const never = { status: "awaiting_review", keep_until: null };
    expect(stateAt({ ...never, edit_until: s(NOW + H), expires_at: s(NOW + H) })).toBe("ready");
    expect(stateAt({ ...never, edit_until: s(NOW - DAY), expires_at: s(NOW - DAY) })).toBe("expired");
  });

  it("editing goes on until the named day is over, not to the minute", () => {
    const now = new Date(2026, 11, 22, 14).getTime();
    const today = s(new Date(2026, 11, 22, 9).getTime());
    const yesterday = s(new Date(2026, 11, 21, 23, 59).getTime());
    const never = (at: number) => ({ status: "awaiting_review", keep_until: null, edit_until: at, expires_at: at });
    expect(stateAt(never(today), now)).toBe("ready");
    expect(stateAt(never(yesterday), now)).toBe("expired");
    const keep = s(now + 60 * DAY);
    const open = (at: number) => ({ status: "awaiting_review", has_output: true, keep_until: keep, expires_at: keep, edit_until: at });
    expect(stateAt(open(today), now)).toBe("edited");
    expect(stateAt(open(yesterday), now)).toBe("exported");
  });

  it("its length is its finished video's: none where the server doesn't know it, never the open timeline's", () => {
    const length = (o: Record<string, unknown>) =>
      buildProject("j1", local("j1"), row({ has_output: true, duration: 3600, keep_until: s(NOW + 60 * DAY), ...o }), { now: NOW }).length;
    const over = { edit_until: s(NOW - DAY) };
    const open = { edit_until: s(NOW + DAY) };
    expect(length({ status: "done", output_seconds: 900, ...over })).toBe(900);
    // Its editing ended and the cut's length went with it: not the recording's.
    expect(length({ status: "done", output_seconds: null, ...over })).toBeNull();
    // Opened again before that: its open timeline may be another cut.
    expect(length({ status: "awaiting_review", output_seconds: 1200, ...over })).toBeNull();
    // Everything else as ever.
    expect(length({ status: "awaiting_review", output_seconds: 1200, ...open })).toBe(1200);
    expect(length({ status: "done", output_seconds: null, ...open })).toBe(3600);
    expect(length({ status: "done", output_seconds: null })).toBe(3600);
  });

  it("a finished video stays until its day is over, not to the minute", () => {
    const now = new Date(2026, 11, 22, 14).getTime();
    const done = (at: number) => ({ status: "done", has_output: true, edit_until: s(now - 60 * DAY), keep_until: s(at), expires_at: s(at) });
    expect(stateAt(done(new Date(2026, 11, 22, 9).getTime()), now)).toBe("exported");
    expect(stateAt(done(new Date(2026, 11, 21, 23, 59).getTime()), now)).toBe("expired");
    // (with the rule off, to the minute as ever)
    expect(stateAt({ status: "done", has_output: true, expires_at: s(now - H) }, now)).toBe("expired");
  });
});

describe("the ⋯ menu's download link", () => {
  it("has the export's generation from the server's row, 0 until it says", () => {
    expect(row({ status: "done", has_output: true, renders_ok: 3 }).rendersOk).toBe(3);
    expect(row({ status: "done", has_output: true }).rendersOk).toBe(0);
    expect(buildProject("j1", local("j1"), row({ status: "done", has_output: true, renders_ok: 2 }), { now: NOW }).rendersOk).toBe(2);
    expect(buildProject("j1", local("j1"), undefined, { now: NOW }).rendersOk).toBe(0);
  });

  it("and the project's own token", () => {
    const done = row({ status: "done", has_output: true, download_token: "u.1.a" });
    expect(buildProject("j1", local("j1"), done, { now: NOW }).downloadToken).toBe("u.1.a");
    expect(buildProject("j1", local("j1"), undefined, { now: NOW }).downloadToken).toBeNull();
  });
});

describe("the source's picture (the time its analysis takes)", () => {
  it("is this device's reading at the pick (LocalJob); none from the server, none when the stored one is junk", () => {
    const picture = { width: 2160, height: 3840, fps: 59.94 };
    const busy = row({ status: "processing", duration: 300 });
    expect(buildProject("j1", local("j1", { picture }), busy, { now: NOW }).picture).toEqual(picture);
    expect(buildProject("j1", local("j1"), busy, { now: NOW }).picture).toBeNull();
    expect(buildProject("j1", undefined, busy, { now: NOW }).picture).toBeNull();
    for (const junk of [{ width: 2160, height: 3840 }, { width: "2160", height: 3840, fps: 60 }, { width: -1, height: 3840, fps: 60 }, "4k", 7]) {
      expect(buildProject("j1", local("j1", { picture: junk as never }), busy, { now: NOW }).picture).toBeNull();
    }
    // A stored list keeps it (parseLocal leaves unknown fields be).
    const [back] = parseLocal(JSON.stringify([local("j1", { picture })]));
    expect(buildProject("j1", back, busy, { now: NOW }).picture).toEqual(picture);
  });
});

describe("mergeProjects", () => {
  it("joins this device's list and the account's, newest first; the server's title wins", () => {
    const remotes = new Map<string, Remote>([
      ["a", row({ id: "a", status: "done", has_output: true, title: "Folge 12", created_at: (NOW - 5000) / 1000 })],
      ["b", row({ id: "b", status: "awaiting_review", filename: "other.mov", created_at: (NOW - 500) / 1000 })],
      ["gone", MISSING],
    ]);
    const list = mergeProjects([local("a", { timestamp: NOW - 5000 }), local("gone", { timestamp: NOW - 9000 })], remotes, ["a", "b"], { now: NOW });
    expect(list.map((p) => [p.id, p.state, p.name, p.local])).toEqual([
      ["b", "ready", "other.mov", false],
      ["a", "exported", "Folge 12", true],
      ["gone", "expired", "gone.mp4", true],
    ]);
  });
});

describe("the stored list", () => {
  it("parses defensively and caps (uploads are kept)", () => {
    expect(parseLocal("not json")).toEqual([]);
    expect(parseLocal('{"a":1}')).toEqual([]);
    expect(parseLocal('[{"jobId":"a","timestamp":2},{"jobId":"a","timestamp":3},{"x":1},null]')).toEqual([
      { jobId: "a", timestamp: 2, filename: "" },
    ]);
    const many = Array.from({ length: MAX_LOCAL + 5 }, (_, i) => local(`j${i}`, { timestamp: i + 10 }));
    const capped = capLocal([...many, local("upl-old", { timestamp: 0, upload: {} })]);
    expect(capped).toHaveLength(MAX_LOCAL);
    expect(capped.some((j) => j.jobId === "upl-old")).toBe(true);
    expect(capped[0].jobId).toBe(`j${MAX_LOCAL + 4}`);
  });

  it("mergeLocal adds what's missing, keeps what's there", () => {
    const base = [local("a", { name: "Mine" })];
    expect(mergeLocal(base, [local("a"), local("b")]).map((j) => [j.jobId, j.name ?? null])).toEqual([
      ["a", "Mine"],
      ["b", null],
    ]);
  });
});

describe("migrateLegacy", () => {
  const cards = [
    { jobId: "rev1", phase: "reviewing", timestamp: 3, filename: "echt.mp4", presetId: "tiktok", presetLabel: "TikTok / Reels", captionPreset: "clipper", error: "x" },
    { jobId: "ren1", phase: "rendering", timestamp: 4, filename: "render.mp4", presetId: null, presetLabel: null },
    { jobId: "upl-1", phase: "uploading", timestamp: 5, filename: "big.mov", uploadPct: 42, fileSize: 9 },
    {
      jobId: "upl-2",
      phase: "uploading",
      timestamp: 6,
      filename: "toolong.mp4",
      error: "This video is longer than 30 minutes. Please trim it or split it into parts.",
    },
    { jobId: "upl-3", phase: "uploading", timestamp: 7, filename: "a.mp4", errorCode: "no_audio" },
    { nope: true },
  ];
  const library = [
    { jobId: "done1", timestamp: 1, filename: "fertig.mp4", presetId: null, presetLabel: "Custom", outputs: ["primary"], socialCaption: "x" },
    { jobId: "rev1", timestamp: 9, filename: "", outputs: [] },
  ];

  it("keeps ids, names and upload records — never statuses or sentences", () => {
    const m = migrateLegacy(JSON.stringify(cards), JSON.stringify(library), legacyCardCode);
    const byId = Object.fromEntries(m.jobs.map((j) => [j.jobId, j]));
    expect(Object.keys(byId).sort()).toEqual(["done1", "ren1", "rev1", "upl-1", "upl-2", "upl-3"]);
    expect(byId.rev1).toEqual({ jobId: "rev1", timestamp: 3, filename: "echt.mp4", presetId: "tiktok", presetLabel: "TikTok / Reels" });
    expect(byId.done1).toEqual({ jobId: "done1", timestamp: 1, filename: "fertig.mp4", presetId: null, presetLabel: "Custom" });
    // An upload from an earlier page load can't be running: failed.
    expect(byId["upl-1"].upload).toEqual({ pct: 42, errorCode: "upload_interrupted", errorParams: null });
    expect(byId["upl-1"].fileSize).toBe(9);
    expect(byId["upl-2"].upload?.errorCode).toBe("video_too_long");
    expect(byId["upl-2"].upload?.errorParams).toEqual({ max_minutes: 30 });
    expect(byId["upl-3"].upload?.errorCode).toBe("no_audio");
    expect(JSON.stringify(m.jobs)).not.toMatch(/phase|error"|outputs|socialCaption|captionPreset/);
    expect(m.exporting).toEqual(["ren1"]);
  });

  it("survives broken or missing lists", () => {
    expect(migrateLegacy(null, null, legacyCardCode)).toEqual({ jobs: [], exporting: [] });
    expect(migrateLegacy("{", "[1,2]", legacyCardCode)).toEqual({ jobs: [], exporting: [] });
  });
});

describe("emptyListAction", () => {
  it("leaves for the start screen only when the account's list loaded empty", () => {
    expect(emptyListAction({ ready: true, serverLoaded: true, count: 0 })).toBe("redirect");
    // A transient error (offline, 5xx): say so with a retry instead.
    expect(emptyListAction({ ready: true, serverLoaded: false, count: 0 })).toBe("retry");
    expect(emptyListAction({ ready: false, serverLoaded: false, count: 0 })).toBe("wait");
    expect(emptyListAction({ ready: true, serverLoaded: false, count: 2 })).toBe("show");
  });
});

describe("page helpers", () => {
  it("shortens names", () => {
    expect(middleEllipsis("short.mp4")).toBe("short.mp4");
    const long = middleEllipsis("Mein_Video_Podcast_Folge_12_mit_einem_sehr_langen_Namen.mp4");
    expect(long).toHaveLength(34);
    expect(long.endsWith("Namen.mp4")).toBe(true);
    expect(long).toContain("…");
  });

  it("days left and the analysis estimate", () => {
    expect(daysLeft(null, NOW)).toBeNull();
    expect(daysLeft(NOW + 2.5 * 86_400_000, NOW)).toBe(3);
    expect(daysLeft(NOW - 1, NOW)).toBe(0);
    expect(analysisEta(null)).toBeNull();
    expect(analysisEta(0)).toBeNull();
    // 25 s plus a quarter of the video's length (1080p30, every smaller
    // format, or a picture not known here): what production says today.
    expect(analysisEta(5)).toBe(26);
    expect(analysisEta(60)).toBe(40);
    expect(analysisEta(180)).toBe(70);
    expect(analysisEta(1800)).toBe(475);
    expect(analysisEta(1800, null)).toBe(475);
    expect(analysisEta(1800, { width: 1080, height: 1920, fps: 30 })).toBe(475);
  });

  it("the analysis estimate fits production: a little longer than each run, never 3–4× off", () => {
    // Video length -> seconds until ready (Dec 2026). "Los": from the
    // tap, with a short wait in line and the upload's tail; "start": from
    // the analysis' start (what the estimate counts from).
    const alone = [
      { video: 30, took: 31, from: "Los" },
      { video: 60, took: 38, from: "Los" },
      { video: 180, took: 47, from: "start" },
    ];
    for (const run of alone) {
      const eta = analysisEta(run.video)!;
      expect(eta, `${run.video} s`).toBeGreaterThanOrEqual(run.took);
      expect(eta, `${run.video} s`).toBeLessThanOrEqual(1.5 * run.took);
    }
    // Three at once, from "Los": a 10-minute video is still covered.
    expect(analysisEta(601)!).toBeGreaterThanOrEqual(161);
  });

  it("the estimate of a heavier format fits every cost-test run of it, short clips too", () => {
    // iPhone 4K, filmed upright (stored 3840 × 2160, turned 90°).
    const uhd30 = { width: 2160, height: 3840, fps: 30 };
    const uhd60 = { width: 2160, height: 3840, fps: 59.94 };
    // The cost tests on Modal (.github/scripts/cost_test.py): video
    // length -> seconds from the analysis' start to ready, the span the
    // estimate counts. 4K30 SDR H.264 (Nov 30), 4K30 HDR (Oct 19, Dec 17),
    // 4K60 HDR (Dec 17).
    const costTests = [
      { video: 65.4, picture: uhd30, took: 115 },
      { video: 124.2, picture: uhd30, took: 125 },
      { video: 601.2, picture: uhd30, took: 626 },
      { video: 124.2, picture: uhd60, took: 393 },
      { video: 303, picture: uhd60, took: 666 },
    ];
    for (const run of costTests) {
      const eta = analysisEta(run.video, run.picture)!;
      const label = `${run.video} s at ${run.picture.width}×${run.picture.height}@${run.picture.fps}`;
      expect(eta / run.took, label).toBeGreaterThanOrEqual(0.75);
      expect(eta / run.took, label).toBeLessThanOrEqual(1.35);
    }
    // A short 4K clip is mostly the per-second work, not a big fixed part
    // (the 4K30 HDR runs cost about a second per second of video at 2 and
    // at 10 minutes): 30 s of 4K30 about a minute, of 4K60 two.
    expect(analysisEta(30, uhd30)).toBe(70);
    expect(analysisEta(30, { width: 2160, height: 3840, fps: 60 })).toBe(120);
  });

  it("long 1080p jobs: a quarter of the video's length plus 25 s (about 8 min for 30 min, 16 min for an hour)", () => {
    const p1080 = { width: 1920, height: 1080, fps: 29.97 };
    expect(analysisEta(600, p1080)).toBe(175);
    expect(analysisEta(1800, p1080)).toBe(475);
    expect(analysisEta(2700, p1080)).toBe(700);
    expect(analysisEta(3600, p1080)).toBe(925);
    expect(analysisEta(7200, p1080)).toBe(1825);
    // Formats smaller than 1080p30 aren't quicker than it.
    expect(analysisEta(3600, { width: 720, height: 1280, fps: 30 })).toBe(925);
    expect(analysisEta(3600, { width: 1080, height: 1080, fps: 25 })).toBe(925);
  });

  it("4K60 jobs: 2 s per second of video plus 60 s (5 min: 11 min, 30 min: 61 min)", () => {
    const uhd60 = { width: 3840, height: 2160, fps: 60 };
    expect(analysisEta(124.2, uhd60)).toBe(308);
    expect(analysisEta(300, uhd60)).toBe(660);
    expect(analysisEta(600, uhd60)).toBe(1260);
    expect(analysisEta(1800, uhd60)).toBe(3660);
    // The NTSC rate of an iPhone (59.94) a hair under it.
    expect(analysisEta(1800, { width: 2160, height: 3840, fps: 59.94 })).toBe(3656);
    // Between: 4K30 and 1080p60 by their pixels per second.
    expect(analysisEta(600, { width: 3840, height: 2160, fps: 30 })).toBe(640);
    expect(analysisEta(600, { width: 1920, height: 1080, fps: 60 })).toBe(330);
  });

  it("never shorter for a longer video or a heavier format", () => {
    const formats = [
      null,
      { width: 1920, height: 1080, fps: 30 },
      { width: 2560, height: 1440, fps: 30 },
      { width: 1920, height: 1080, fps: 60 },
      { width: 3840, height: 2160, fps: 30 },
      { width: 3840, height: 2160, fps: 60 },
      { width: 3840, height: 2160, fps: 120 },
    ];
    for (let d = 1; d <= 7200; d += 7) {
      const etas = formats.map((f) => analysisEta(d, f)!);
      expect([...etas].sort((a, b) => a - b), `${d} s`).toEqual(etas);
      for (const f of formats) expect(analysisEta(d + 7, f)!, `${d} s`).toBeGreaterThanOrEqual(analysisEta(d, f)!);
    }
  });

  it("workRate: the source's pixels per second against 1080p30, 1 when not known, at most MAX_WORK_RATE", () => {
    expect(workRate({ width: 1920, height: 1080, fps: 30 })).toBe(1);
    expect(workRate({ width: 1280, height: 720, fps: 30 })).toBe(1);
    expect(workRate({ width: 1920, height: 1080, fps: 60 })).toBe(2);
    expect(workRate({ width: 3840, height: 2160, fps: 30 })).toBe(4);
    expect(workRate({ width: 2160, height: 3840, fps: 60 })).toBe(8);
    expect(workRate({ width: 7680, height: 4320, fps: 60 })).toBe(MAX_WORK_RATE);
    expect(workRate(null)).toBe(1);
    expect(workRate(undefined)).toBe(1);
    for (const junk of [{ width: 0, height: 1080, fps: 30 }, { width: 1920, height: 1080, fps: Number.NaN }, { width: "3840", height: 2160, fps: 60 }]) {
      expect(workRate(junk as never)).toBe(1);
    }
  });

  it("displayName drops a video file's extension, never a title's dots", () => {
    expect(displayName("Morgenroutine.mov")).toBe("Morgenroutine");
    expect(displayName("IMG_4711.MOV")).toBe("IMG_4711");
    expect(displayName("clip.final.mp4")).toBe("clip.final");
    expect(displayName("Folge 2.10")).toBe("Folge 2.10");
    expect(displayName("Mein Podcast")).toBe("Mein Podcast");
    expect(displayName("notes.txt")).toBe("notes.txt");
    expect(displayName(".mp4")).toBe(".mp4");
    expect(displayName("")).toBe("");
  });

  it("timelineSeconds sums the clips at their speed", () => {
    expect(timelineSeconds()).toBe(0);
    expect(timelineSeconds([])).toBe(0);
    expect(timelineSeconds([{ start: 0, end: 10, speed: 1 }, { start: 20, end: 30, speed: 2 }])).toBe(15);
    // No speed (or a broken one): normal speed.
    expect(timelineSeconds([{ start: 1, end: 4 }, { start: 5, end: 6, speed: 0 }])).toBe(4);
    expect(timelineSeconds([{ start: 3, end: 2 }])).toBe(0);
    expect(timelineSeconds([{ start: 0, end: 3, speed: 1.5 }])).toBeCloseTo(2);
  });
});

describe("what a row shows", () => {
  it("the length of the cut video, else of the source", () => {
    const at = (o: Record<string, unknown>) =>
      mergeProjects([local("a")], new Map([["a", row({ id: "a", status: "awaiting_review", ...o })]]), null, { now: NOW })[0];
    expect(at({ duration: 134, output_seconds: 104.2 }).length).toBe(104.2);
    // A row from before the server kept it (or one still being analysed).
    expect(at({ duration: 134 }).length).toBe(134);
    expect(at({ duration: 134, output_seconds: 0 }).length).toBe(134);
    expect(at({}).length).toBeNull();
    // Not asked yet: nothing.
    expect(mergeProjects([local("a")], new Map(), null, { now: NOW })[0].length).toBeNull();
  });

  it("whether the analysis made a poster", () => {
    expect(row({ has_poster: true }).hasPoster).toBe(true);
    expect(row({}).hasPoster).toBe(false);
    const p = mergeProjects([local("a")], new Map([["a", row({ id: "a", has_poster: true })]]), null, { now: NOW })[0];
    expect(p.hasPoster).toBe(true);
  });

  it("relativeTime: short, in the language; just now under a minute", () => {
    const ago = (s: number, lang = "de") => relativeTime(NOW - s * 1000, lang, NOW, "gerade eben");
    expect(ago(0)).toBe("gerade eben");
    expect(ago(59)).toBe("gerade eben");
    expect(ago(5 * 60)).toBe("vor 5 Min.");
    expect(ago(2 * 3600)).toBe("vor 2 Std.");
    expect(ago(86_400)).toBe("gestern");
    expect(ago(3 * 86_400)).toBe("vor 3 Tagen");
    expect(ago(5 * 60, "en")).toBe("5 min. ago");
  });

  describe("relativeTime from 24 hours on: the viewer's own days, not blocks of 24 hours", () => {
    const at = (month: number, day: number, h = 12, min = 0) => new Date(2026, month - 1, day, h, min).getTime();
    // (Some of the browser's words come with no-break spaces.)
    const say = (then: number, now: number, lang = "de") => relativeTime(then, lang, now, "gerade eben").replace(/\u00a0/g, " ");

    it("yesterday is the day before, however long ago", () => {
      // Tuesday 23:46, a project from Monday 10:46 (37 hours); Wednesday
      // 08:00, one from Monday 22:00 (34 hours).
      expect(say(at(12, 21, 10, 46), at(12, 22, 23, 46))).toBe("gestern");
      expect(say(at(12, 21, 22), at(12, 23, 8))).toBe("vorgestern");
      expect(say(at(12, 21, 22), at(12, 23, 8), "en")).toBe("2 days ago");
      // Under 24 hours it stays hours, also past midnight.
      expect(say(at(12, 22, 23, 50), at(12, 23, 8))).toBe("vor 8 Std.");
    });

    it("every hour of a week, and of the nights the clocks change: the word names the day it was", () => {
      const midnight = (ms: number) => new Date(ms).setHours(0, 0, 0, 0);
      const words = [null, "gestern", "vorgestern"];
      for (const from of [at(12, 20, 0), new Date(2027, 2, 27).getTime(), new Date(2027, 9, 30).getTime()]) {
        for (let h = 0; h < 7 * 24; h += 1) {
          const now = from + h * 3_600_000;
          for (let back = 24; back <= 96; back++) {
            const then = now - back * 3_600_000;
            const days = Math.round((midnight(now) - midnight(then)) / 86_400_000);
            const right = days === 0 ? "heute" : (words[days] ?? `vor ${days} Tagen`);
            expect(say(then, now), `${new Date(then)} on ${new Date(now)}`).toBe(right);
          }
        }
      }
    });

    it("a month only once a whole one has gone by: never last month on the 31st for the 1st", () => {
      expect(say(at(12, 1), at(12, 31, 18))).toBe("vor 30 Tagen");
      expect(say(at(12, 1), at(12, 31, 18), "en")).toBe("30 days ago");
      const feb1 = new Date(2027, 1, 1, 12).getTime();
      expect(say(at(12, 31), feb1)).toBe("vor 1 Monat");
      expect(say(at(12, 19), feb1)).toBe("vor 1 Monat");
      expect(say(at(11, 30), feb1)).toBe("vor 2 Monaten");
      expect(say(at(12, 19), feb1, "en")).toBe("1 mo. ago");
      expect(say(new Date(2027, 0, 31, 12).getTime(), new Date(2027, 1, 28, 12).getTime())).toBe("vor 28 Tagen");
    });

    it("a moment still to come (a clock a little apart) is just now, never \"in 2 min.\"", () => {
      expect(say(at(12, 23, 12, 2), at(12, 23))).toBe("gerade eben");
      expect(say(at(12, 24), at(12, 23))).toBe("gerade eben");
    });
  });

  it("when it was put up: at the pick, but not after the server had it (this device's clock ran ahead)", () => {
    const made = (timestamp: number, created_at: number | null) =>
      buildProject("j1", local("j1", { timestamp }), row({ created_at: created_at && created_at / 1000 }), { now: NOW }).createdAt;
    expect(made(NOW - 90_000, NOW - 5_000)).toBe(NOW - 90_000); // the upload took a while
    expect(made(NOW + 86_400_000, NOW - 5_000)).toBe(NOW - 5_000);
    expect(made(NOW - 90_000, null)).toBe(NOW - 90_000);
    expect(made(0, NOW - 5_000)).toBe(NOW - 5_000); // (an old entry without a time)
    expect(buildProject("j1", undefined, row({ created_at: (NOW - 5_000) / 1000 }), { now: NOW }).createdAt).toBe(NOW - 5_000);
  });
});
