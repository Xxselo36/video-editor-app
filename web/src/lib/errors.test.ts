// Error text by code (lib/errors, UX5) and counts (lib/i18n/plural).
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { loadLang, translate, type TFn } from "@/i18n";
import { ApiError } from "@/lib/api";
import {
  ACCOUNT_REFUSAL_CODES,
  audioWarningText,
  CAPACITY_CODES,
  cardError,
  cardErrorText,
  cardNoteText,
  CONTENT_REFUSAL_CODES,
  describeError,
  errorFromApi,
  errorKey,
  jobErrorText,
  legacyCardCode,
  REFUSAL_CODES,
  refusesVideo,
  renderFailedNote,
  stageText,
  unexpectedFailure,
} from "@/lib/errors";
import { CLIENT_ERROR_KEYS } from "@/lib/errorKeys";
import { plural, pluralCategory } from "@/lib/i18n/plural";

const tEn: TFn = (key, vars) => translate("en", key, vars);
const tDe: TFn = (key, vars) => translate("de", key, vars);

beforeAll(async () => {
  expect(await loadLang("de")).toBe(true);
});

describe("errorFromApi", () => {
  it("reads the UX5 body: code and params", () => {
    const e = new ApiError(413, "file_too_large", {
      detail: "file_too_large", max_gb: 4, code: "file_too_large", params: { max_gb: 4 },
    });
    expect(errorFromApi(e)).toEqual({ code: "file_too_large", params: { max_gb: 4 } });
  });

  it("reads older bodies: detail and the fields next to it", () => {
    expect(errorFromApi(new ApiError(413, "video_too_long", { detail: "video_too_long", max_minutes: 30 }))).toEqual({
      code: "video_too_long",
      params: { max_minutes: 30 },
    });
    const quota = new ApiError(402, { code: "quota_exceeded", remaining_seconds: 5 }, null);
    expect(errorFromApi(quota)).toEqual({ code: "quota_exceeded", params: { remaining_seconds: 5 } });
  });
});

describe("describeError", () => {
  it("none of a video's exports left: how many there were", () => {
    const e = new ApiError(409, "export_limit", { detail: "export_limit", limit: 3, code: "export_limit", params: { limit: 3 } });
    expect(describeError(e, tDe)).toBe("Alle 3 Exporte für dieses Video sind genutzt.");
    expect(describeError(e, tEn)).toBe("All 3 exports for this video are used.");
    // (an answer without the number: no sentence with a hole in it)
    expect(describeError(new ApiError(409, "export_limit", { detail: "export_limit", code: "export_limit", params: {} }), tEn)).toBe(
      tEn("app.errors.generic"),
    );
  });

  it("too long to export: the longest that goes, as the server says it, never rounded up", () => {
    const e = (max_seconds: unknown) =>
      new ApiError(400, "timeline_too_long", { detail: "timeline_too_long", code: "timeline_too_long", params: { max_seconds } });
    expect(describeError(e(4000), tDe)).toBe("Dein Video ist zu lang für den Export. Es gehen bis zu 1:06:40. Kürze es und exportiere noch einmal.");
    expect(describeError(e(179.98), tEn)).toBe("Your video is too long to export. The limit is 2:59. Shorten it and export again.");
    expect(describeError(e(undefined), tEn)).toBe(tEn("app.errors.generic"));
  });

  it("words a code in the viewer's language, with its numbers", () => {
    const e = new ApiError(400, "video_too_short", {
      detail: "video_too_short", code: "video_too_short", params: { min_seconds: 3 },
    });
    expect(describeError(e, tDe)).toBe(tDe("app.errors.videoTooShort", { min: 3 }));
    expect(describeError(e, tDe)).toContain("3");
    expect(describeError({ code: "file_too_large", params: { max_gb: 2 } }, tEn)).toBe(
      tEn("app.errors.fileTooLarge", { max: 2 }),
    );
  });

  it("says when the minutes of a no-speech failure came back", () => {
    expect(describeError({ code: "no_speech", refunded: true }, tEn)).toBe(tEn("app.errors.noSpeechRefunded"));
    expect(describeError({ code: "no_speech" }, tEn)).toBe(tEn("app.errors.noSpeech"));
  });

  it("maps the browser's own failures", () => {
    expect(describeError(new Error("Network error"), tEn)).toBe(tEn("app.errors.connection"));
    expect(describeError(new Error("Upload stalled — no progress for 60 seconds."), tEn)).toBe(
      tEn("app.errors.connection"),
    );
    expect(describeError(new Error("weird"), tEn)).toBe(tEn("app.errors.generic"));
  });

  it("falls back to the generic message for an unknown code", () => {
    expect(describeError({ code: "from_a_later_release" }, tEn)).toBe(tEn("app.errors.generic"));
    expect(jobErrorText({ error_code: null }, tEn)).toBe(tEn("app.errors.generic"));
  });
});

describe("job cards", () => {
  it("store the code (worded per viewer) and the English sentence (older tabs)", () => {
    const stored = cardError(new ApiError(429, "too_many_active_jobs", { code: "too_many_active_jobs", params: {} }));
    expect(stored).toEqual({
      error: tEn("app.errors.tooManyJobs"),
      errorCode: "too_many_active_jobs",
      errorParams: {},
      refunded: null,
    });
    expect(cardErrorText(stored, tDe)).toBe(tDe("app.errors.tooManyJobs"));
  });

  it("translate the English sentences cards stored before UX5 (findings 8, 11)", () => {
    expect(cardErrorText({ error: tEn("app.errors.expired") }, tDe)).toBe(tDe("app.errors.expired"));
    // Filled-in templates keep their numbers.
    expect(cardErrorText({ error: tEn("app.errors.fileTooLarge", { max: 4 }) }, tDe)).toBe(
      tDe("app.errors.fileTooLarge", { max: 4 }),
    );
    expect(cardErrorText({ error: tEn("app.errors.noSpeechRefunded") }, tDe)).toBe(tDe("app.errors.noSpeechRefunded"));
    expect(legacyCardCode(tEn("app.errors.videoTooLong", { max: 30 }))).toEqual({
      code: "video_too_long",
      params: { max_minutes: 30 },
    });
  });

  it("never show raw stored text: answers, HTML, browser messages", () => {
    expect(cardErrorText({ error: 'Upload failed: {"detail":"storage_unavailable"}' }, tDe)).toBe(
      tDe("app.errors.serverBusy"),
    );
    expect(cardErrorText({ error: "Upload failed: <html><body>502 Bad Gateway</body></html>" }, tDe)).toBe(
      tDe("app.errors.generic"),
    );
    expect(cardErrorText({ error: "Network error" }, tDe)).toBe(tDe("app.errors.connection"));
    expect(
      cardErrorText({ error: "Upload was interrupted (page reloaded or connection lost). Please upload the video again." }, tDe),
    ).toBe(tDe("app.errors.interrupted"));
  });

  it("translate the render-failed note, old or new (finding 13)", () => {
    expect(renderFailedNote()).toEqual({ note: tEn("app.card.renderFailedNote"), noteCode: "render_failed" });
    expect(cardNoteText({ note: tEn("app.card.renderFailedNote") }, tDe)).toBe(tDe("app.card.renderFailedNote"));
    expect(cardNoteText(renderFailedNote(), tDe)).toBe(tDe("app.card.renderFailedNote"));
  });
});

describe("upload refusals on the v2 opt-in (Oct 2026: storage full read as 'busy')", () => {
  const storageFull = new ApiError(507, "server_storage_full", {
    detail: "server_storage_full",
    code: "server_storage_full",
    params: {},
  });
  const tooMany = new ApiError(429, "too_many_uploads", { detail: "too_many_uploads", code: "too_many_uploads", params: {} });

  it("words 507 storage full and 429 too_many_uploads on their own, in every language", () => {
    expect(describeError(storageFull, tEn, { v2: true })).toBe(
      "This video is too large for our servers right now. Try again in a few minutes or shorten it.",
    );
    expect(describeError(storageFull, tDe, { v2: true })).toBe(
      "Dieses Video ist gerade zu groß für unsere Server. Versuch es in ein paar Minuten noch einmal oder kürze es.",
    );
    expect(describeError(tooMany, tEn, { v2: true })).toBe("Too many uploads in a short time. Wait a few minutes.");
    expect(describeError(tooMany, tDe, { v2: true })).toBe("Zu viele Uploads in kurzer Zeit. Warte ein paar Minuten.");
    for (const code of ["server_storage_full", "too_many_uploads"]) {
      expect(describeError({ code }, tDe, { v2: true })).not.toBe(tDe("app.errors.serverBusy"));
    }
  });

  it("keeps 'servers are busy' for a full queue — and everywhere on v1", () => {
    expect(describeError({ code: "server_busy" }, tEn, { v2: true })).toBe(tEn("app.errors.serverBusy"));
    expect(describeError(storageFull, tEn)).toBe(tEn("app.errors.serverBusy"));
    expect(describeError(tooMany, tDe)).toBe(tDe("app.errors.serverBusy"));
    expect(cardErrorText(cardError(storageFull), tDe)).toBe(tDe("app.errors.serverBusy"));
  });
});

describe("final refusals, capacity answers and unexpected failures (launch audit #20, #21)", () => {
  it("a refusal of the video itself is final: another video is the way on", () => {
    for (const code of ["no_audio", "no_video", "video_too_short", "video_too_long", "file_too_large", "unreadable_video", "empty_file"]) {
      expect(refusesVideo(code)).toBe(true);
      expect(CONTENT_REFUSAL_CODES.has(code)).toBe(true);
    }
    // The connection, a full server, today's beta: the same video may go later.
    for (const code of ["connection_lost", "server_no_response", "upload_interrupted", "server_busy", "too_many_uploads",
      "beta_full_today", "server_storage_full", "too_many_active_jobs", "processing_failed", null, undefined]) {
      expect(refusesVideo(code)).toBe(false);
    }
  });

  it("the upload doesn't retry any kind by itself, and keeps their codes", () => {
    expect([...REFUSAL_CODES].sort()).toEqual([...CONTENT_REFUSAL_CODES, ...CAPACITY_CODES, ...ACCOUNT_REFUSAL_CODES].sort());
    expect(CAPACITY_CODES.has("beta_full_today")).toBe(true);
    for (const code of CONTENT_REFUSAL_CODES) expect(CAPACITY_CODES.has(code)).toBe(false);
  });

  it("the closed beta's two: the account isn't approved (whatever the video), its fair use is over for now", () => {
    expect([...ACCOUNT_REFUSAL_CODES]).toEqual(["no_access"]);
    for (const other of [CONTENT_REFUSAL_CODES, CAPACITY_CODES]) expect(other.has("no_access")).toBe(false);
    // Another video doesn't help either of them.
    expect(refusesVideo("no_access")).toBe(false);
    expect(CAPACITY_CODES.has("usage_limit")).toBe(true);
    expect(refusesVideo("usage_limit")).toBe(false);
  });

  it("offers 'Problem melden' only where the message doesn't say what to do", () => {
    for (const code of ["processing_failed", "processing_interrupted", "render_failed", "transcription_unavailable",
      "media_unavailable", "something_new", null]) {
      expect(unexpectedFailure(code)).toBe(true);
    }
    for (const code of [...REFUSAL_CODES, "no_speech", "connection_lost", "upload_interrupted",
      "server_no_response", "app_updated", "auth_required"]) {
      expect(unexpectedFailure(code)).toBe(false);
    }
  });

  it("words the two new codes (empty_file, beta_full_today) in English and German", () => {
    expect(describeError({ code: "empty_file" }, tEn)).toBe("This file is empty. Please choose a video file.");
    expect(describeError({ code: "empty_file" }, tDe)).toBe("Diese Datei ist leer. Wähle eine Videodatei.");
    expect(describeError({ code: "beta_full_today" }, tEn, { v2: true })).toBe("The beta is full for today. Please try again tomorrow.");
    expect(describeError({ code: "beta_full_today" }, tDe)).toBe("Die Beta ist für heute voll. Versuch es morgen noch einmal.");
    // As the upload API answers them.
    const full = new ApiError(503, "beta_full_today", { detail: "beta_full_today", code: "beta_full_today", params: {} });
    expect(cardErrorText(cardError(full), tDe)).toBe("Die Beta ist für heute voll. Versuch es morgen noch einmal.");
  });
});

describe("the closed beta's refusals (403 no_access, 429 usage_limit)", () => {
  // As the backend answers them (backend/access.py check, main.py _cost_gate).
  const noAccess = new ApiError(403, "no_access", { detail: "no_access", code: "no_access", params: {} });
  const limited = (resets_at: string | null, scope = "day") =>
    new ApiError(429, "usage_limit", { detail: "usage_limit", code: "usage_limit", params: { scope, ...(resets_at && { resets_at }) } });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("not approved: the closed beta, in the viewer's language", () => {
    expect(describeError(noAccess, tDe, { v2: true })).toBe(
      "CleoCuts ist gerade eine geschlossene Beta. Nur freigeschaltete Konten können Videos hochladen und exportieren.",
    );
    expect(cardErrorText(cardError(noAccess), tEn)).toBe(
      "CleoCuts is a closed beta right now. Only approved accounts can upload and export videos.",
    );
  });

  it("fair use: says from when on, the time today, else with its day (the viewer's own time)", () => {
    vi.useFakeTimers({ now: new Date(2026, 11, 22, 9, 30) });
    const today = new Date(2026, 11, 22, 15, 40).toISOString();
    const later = new Date(2027, 0, 3, 8, 5).toISOString();
    expect(describeError(limited(today), tDe, { lang: "de" })).toContain("gehen ab 15:40 wieder.");
    expect(describeError(limited(later, "month"), tDe, { lang: "de" })).toMatch(/gehen ab 3\.\sJan\.,?\s0?8:05 wieder\./);
    expect(describeError(limited(today), tEn, { lang: "en" })).toMatch(/work again from 3:40\sPM\./);
    expect(describeError(limited(later, "month"), tEn, { lang: "en" })).toMatch(/work again from Jan\s3,\s8:05\sAM\./);
    // The card keeps the answer's numbers, so it is worded anew each time.
    expect(cardError(limited(today))).toMatchObject({ errorCode: "usage_limit", errorParams: { scope: "day", resets_at: today } });
  });

  it("without a time (no backend answers so): never a sentence with a hole in it", () => {
    for (const e of [limited(null), limited("soon")]) {
      expect(describeError(e, tDe, { lang: "de" })).toBe(tDe("app.errors.generic"));
      expect(describeError(e, tEn)).not.toContain("{time}");
    }
  });
});

describe("the reasons the start screens give (PR1 §0: no dashes on a redesigned screen)", () => {
  // Neues Video's refusals (the pick-time check, D9) and the stopped
  // upload's reason on Untertitel wählen (the strip, any code the upload
  // or POST /jobs answers with, an unknown one as the generic message).
  const codes = [
    ...REFUSAL_CODES,
    ...Object.keys(CLIENT_ERROR_KEYS),
    "auth_required",
    "subscription_required",
    "quota_exceeded",
    "upload_incomplete",
  ];

  it("words every one of them without a dash, in German and English", () => {
    const dashed: string[] = [];
    for (const code of codes) {
      for (const [lang, t] of [["de", tDe], ["en", tEn]] as const) {
        const text = t(errorKey(code, { v2: true }), { min: 3, max: 30 });
        if (/[\u2013\u2014]/.test(text)) dashed.push(`${lang} ${code}: ${text}`);
      }
    }
    expect(dashed).toEqual([]);
  });
});

describe("warnings and stages", () => {
  it("words audio warning codes; older text passes through", () => {
    expect(audioWarningText("audio_quiet", tDe)).toBe(tDe("app.audio.quiet"));
    expect(audioWarningText("Audio is odd.", tDe)).toBe("Audio is odd.");
  });

  it("words stages with their numbers", () => {
    expect(stageText("render.captions", { i: 2, n: 5 }, tEn)).toBe("Adding captions (2/5)");
    expect(stageText("analyze.transcribe", null, tDe)).toBe(tDe("app.stage.analyze.transcribe"));
    expect(stageText(null, null, tEn)).toBeNull();
    expect(stageText("analyze.unknown", null, tEn)).toBeNull();
  });
});

describe("plural", () => {
  const forms = { one: "one", few: "few", many: "many", other: "other" };
  it("follows each language's rules", () => {
    expect(plural("en", 1, forms)).toBe("one");
    expect(plural("en", 21, forms)).toBe("other");
    expect(plural("ru", 21, forms)).toBe("one");
    expect(plural("ru", 3, forms)).toBe("few");
    expect(plural("pl", 5, forms)).toBe("many");
    expect(pluralCategory("ja", 1)).toBe("other");
  });

  it("falls back to other for a form the caller has no text for", () => {
    expect(plural("ru", 3, { one: "one", other: "other" })).toBe("other");
  });
});

describe("lazy languages", () => {
  it("answer in English until loaded, then in the language", async () => {
    expect(translate("fr", "app.errors.generic")).toBe(tEn("app.errors.generic"));
    expect(await loadLang("fr")).toBe(true);
    expect(translate("fr", "app.errors.generic")).not.toBe(tEn("app.errors.generic"));
  });
});
