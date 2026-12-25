// Error text by code (lib/errors, UX5) and counts (lib/i18n/plural).
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { LANGS, loadLang, translate, type Lang, type TFn } from "@/i18n";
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
  REFUSAL_CODES,
  refusesVideo,
  renderFailedNote,
  stageText,
  unexpectedFailure,
} from "@/lib/errors";
import { CLIENT_ERROR_KEYS } from "@/lib/errorKeys";
import { plural, pluralCategory } from "@/lib/i18n/plural";
import { legacyCardCode } from "@/lib/legacyCards";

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

  it("too long to export: the longest that goes, in minutes as every limit is, never rounded up", () => {
    const e = (max_seconds: unknown) =>
      new ApiError(400, "timeline_too_long", { detail: "timeline_too_long", code: "timeline_too_long", params: { max_seconds } });
    expect(describeError(e(4000), tDe)).toBe("Dein Video ist zu lang für den Export. Es gehen bis zu 66\u00a0Min. Kürze es und exportiere noch einmal.");
    // A short clip's limit is short: 2.9, not 2 (and not the 3 it isn't).
    expect(describeError(e(179.98), tEn)).toBe("Your video is too long to export. The limit is 2.9\u00a0min. Shorten it and export again.");
    expect(describeError(e(60), tEn)).toContain("The limit is 1\u00a0min.");
    expect(describeError(e(599), tDe, { lang: "de" })).toContain("bis zu 9,9\u00a0Min.");
    expect(describeError(e(659), tDe, { lang: "de" })).toContain("bis zu 10\u00a0Min.");
    expect(describeError(e(undefined), tEn)).toBe(tEn("app.errors.generic"));
  });

  it("an export stopped at a character our captions haven't got: which, and the way on", () => {
    const failed = { error_code: "caption_characters", error_params: { chars: "שלום" } };
    expect(jobErrorText(failed, tDe)).toBe(
      "Unsere Untertitel können „\u2068ש ל ו ם\u2069“ nicht zeigen. Ändere das Wort oder blende es aus.",
    );
    // Its message says what to do: no "Problem melden" beside it.
    expect(unexpectedFailure("caption_characters")).toBe(false);
    expect(jobErrorText({ error_code: "caption_characters", error_params: {} }, tEn)).toBe(tEn("app.errors.generic"));
  });

  it("words a code in the viewer's language, with its numbers", () => {
    const e = new ApiError(400, "video_too_short", {
      detail: "video_too_short", code: "video_too_short", params: { min_seconds: 3 },
    });
    expect(describeError(e, tDe)).toBe(tDe("app.errors.videoTooShort", { min: 3 }));
    expect(describeError(e, tDe)).toContain("3");
    expect(describeError({ code: "file_too_large", params: { max_gb: 2 } }, tEn)).toBe(
      tEn("app.errors.fileTooLargeMax", { max: 2 }),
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
    expect(cardErrorText({ error: tEn("app.errors.fileTooLargeMax", { max: 4 }) }, tDe)).toBe(
      tDe("app.errors.fileTooLargeMax", { max: 4 }),
    );
    expect(cardErrorText({ error: tEn("app.errors.noSpeechRefunded") }, tDe)).toBe(tDe("app.errors.noSpeechRefunded"));
    expect(legacyCardCode(tEn("app.errors.videoTooLongMax", { max: 30 }))).toEqual({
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

  it("too many requests from one address (429): busy, and the same video may go later", () => {
    const e = new ApiError(429, "too_many_requests", { detail: "too_many_requests", code: "too_many_requests", params: {} });
    for (const v2 of [true, false]) expect(describeError(e, tDe, { v2 })).toBe(tDe("app.errors.serverBusy"));
    expect(REFUSAL_CODES.has("too_many_requests")).toBe(true);
    expect(refusesVideo("too_many_requests")).toBe(false);
    expect(unexpectedFailure("too_many_requests")).toBe(false);
  });
});

describe("final refusals, capacity answers and unexpected failures (launch audit #20, #21)", () => {
  it("a refusal of the video itself is final: another video is the way on", () => {
    for (const code of ["no_audio", "no_video", "video_too_short", "video_too_long", "file_too_large", "picture_too_large", "unreadable_video", "empty_file"]) {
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

  it("words empty_file in English and German", () => {
    expect(describeError({ code: "empty_file" }, tEn)).toBe("This file is empty. Please choose a video file.");
    expect(describeError({ code: "empty_file" }, tDe)).toBe("Diese Datei ist leer. Wähle eine Videodatei.");
  });
});

// The server counts the last 24 hours, not the day: "tomorrow" was still full
// at nine in the morning after an evening like that.
describe("full for now (503 beta_full_today, 429 render_limit)", () => {
  const answer = (code: string, resets_at?: string) =>
    new ApiError(503, code, { detail: code, code, params: { ...(resets_at && { resets_at }) } });

  beforeEach(() => {
    vi.useFakeTimers({ now: new Date(2026, 11, 22, 21, 30) });
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("says from when on it goes again, as the server says: the time today, else with its day", () => {
    const tonight = new Date(2026, 11, 22, 23, 5).toISOString();
    const tomorrow = new Date(2026, 11, 23, 21, 5).toISOString();
    const say = (e: ApiError, t = tDe, lang = "de") => describeError(e, t, { lang, v2: true }).replace(/\s/g, " ");
    expect(say(answer("beta_full_today", tonight))).toBe("Die Beta ist gerade voll. Versuch es ab 23:05 noch einmal.");
    expect(say(answer("beta_full_today", tomorrow))).toMatch(/^Die Beta ist gerade voll\. Versuch es ab 23\. Dez\.,? 21:05 noch einmal\.$/);
    expect(say(answer("beta_full_today", tonight), tEn, "en")).toBe("The beta is full right now. Please try again after 11:05 PM.");
    expect(say(answer("render_limit", tonight))).toBe("Zu viele Exporte dieses Videos in kurzer Zeit. Versuch es ab 23:05 noch einmal.");
    // A project's tile keeps the answer and words it anew each time.
    expect(cardError(answer("beta_full_today", tomorrow))).toMatchObject({ errorCode: "beta_full_today", errorParams: { resets_at: tomorrow } });
  });

  it("a minute has to be over: at 23:05 it still is full until 23:05:31", () => {
    expect(describeError(answer("beta_full_today", new Date(2026, 11, 22, 23, 5, 31).toISOString()), tDe, { lang: "de" })).toContain(" ab 23:06 ");
  });

  it("without the time (an answer from before): later, never tomorrow", () => {
    for (const code of ["beta_full_today", "render_limit"]) {
      expect(describeError(answer(code), tDe)).toMatch(/Versuch es später noch einmal\.$/);
      expect(describeError({ code }, tEn, { v2: true })).toMatch(/Please try again later\.$/);
    }
    expect(cardErrorText(cardError(answer("beta_full_today")), tDe)).toBe("Die Beta ist gerade voll. Versuch es später noch einmal.");
  });

  it("in no language does it name today or tomorrow", async () => {
    const day = { de: /heute|morgen/, en: /today|tomorrow/, es: /hoy|mañana/, fr: /aujourd|demain/, hi: /आज|कल/, id: /hari ini|besok/, it: /oggi|domani/,
      ja: /本日|今日|明日/, ko: /오늘|내일/, nl: /vandaag|morgen/, pl: /dziś|dzisiaj|jutro/, pt: /hoje|amanhã/, ru: /сегодня|завтра/, tr: /bugün|yarın/ };
    const time = "15:40";
    vi.resetModules(); // (a test below needs a language nobody has loaded)
    const { loadLang, translate } = await import("@/i18n");
    for (const lang of Object.keys(LANGS) as Lang[]) {
      await loadLang(lang);
      for (const key of ["app.errors.betaFullToday", "app.errors.betaFullUntil", "app.errors.renderLimit", "app.errors.renderLimitUntil"] as const) {
        const text = translate(lang, key, { time });
        expect(text, `${lang} ${key}`).not.toMatch(day[lang]);
        expect(text.includes(time), `${lang} ${key}`).toBe(key.endsWith("Until"));
      }
    }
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
    expect(audioWarningText("video_incomplete", tDe)).toMatch(/^Die Datei ist nicht vollständig, das Ende fehlt\./);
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

// (Last: it loads every language, which “lazy languages” above must not find.)
describe("a video over a limit: its own length or size, and what goes instead", () => {
  const de = (e: object) => describeError(e, tDe, { v2: true, lang: "de" });
  const en = (e: object) => describeError(e, tEn, { v2: true, lang: "en" });

  it("too long where 1080p at 30 fps may be longer", () => {
    const e = { code: "video_too_long", params: { max_minutes: 30, length_seconds: 2520, light_minutes: 60 } };
    expect(de(e)).toBe("Dieses Video ist 42\u00a0Min. lang. Bis 60\u00a0Min. gehen nur in 1080p mit 30\u00a0fps, sonst bis\u00a030. Kürze es oder teil es auf.");
    expect(en(e)).toBe("This video is 42\u00a0min long. Up to 60\u00a0min only works in 1080p at 30\u00a0fps, otherwise up to\u00a030. Shorten or split it.");
  });

  it("too long for the one limit, or for the longer of two", () => {
    const e = { code: "video_too_long", params: { max_minutes: 60, length_seconds: 72 * 60 } };
    expect(de(e)).toBe("Dieses Video ist 72\u00a0Min. lang. Es gehen bis zu\u00a060. Kürze es oder teil es auf.");
    expect(en(e)).toBe("This video is 72\u00a0min long. The limit is\u00a060. Shorten or split it.");
  });

  it("never names a length that reads like the limit itself", () => {
    const at = (length_seconds: number) => de({ code: "video_too_long", params: { max_minutes: 30, length_seconds } });
    expect(at(30 * 60 + 20)).toContain("ist 30,4\u00a0Min. lang");
    expect(at(30 * 60 + 40)).toContain("ist 31\u00a0Min. lang");
    expect(at(30 * 60 + 2)).toContain("ist 30,1\u00a0Min. lang");
  });

  it("too large, with the 1080p hint only where it helps", () => {
    const params = { max_gb: 10, size_bytes: 14.2e9 };
    const why = "Dieses Video ist 14,2\u00a0GB groß. Es gehen bis zu 10\u00a0GB. Kürze es oder exportiere es kleiner.";
    expect(de({ code: "file_too_large", params })).toBe(why);
    expect(de({ code: "file_too_large", params: { ...params, hour_fits: true } })).toBe(`${why} In 1080p mit 30\u00a0fps passt eine ganze Stunde.`);
    expect(en({ code: "file_too_large", params: { ...params, size_bytes: 10.04e9 } })).toBe(
      "This video is 10.1\u00a0GB. The limit is 10\u00a0GB. Shorten it or export it smaller.",
    );
  });

  it("too many pixels: the resolution, or where one frame is small enough the frame rate that goes", () => {
    expect(de({ code: "picture_too_large", params: {} })).toBe(tDe("app.errors.pictureTooLarge"));
    const e = { code: "picture_too_large", params: { max_fps: 240 } };
    expect(de(e)).toBe(
      "Dieses Video hat für seine Auflösung zu viele Bilder pro Sekunde. Exportiere es mit höchstens 240\u00a0fps oder in einer kleineren Auflösung.",
    );
    expect(en(e)).toBe("This video has too many frames per second for its resolution. Export it with at most 240\u00a0fps or in a lower resolution.");
    // A failed upload's card says it as well.
    expect(cardErrorText(cardError(e), tDe)).toBe(de(e));
  });

  it("only the limit is known (a job's failure, a card from before): the sentence that names it alone", () => {
    expect(de({ code: "video_too_long", params: { max_minutes: 30 } })).toBe(tDe("app.errors.videoTooLongMax", { max: 30 }));
    expect(de({ code: "file_too_large", params: { max_gb: 0.5 } })).toBe(tDe("app.errors.fileTooLargeMax", { max: "0,5" }));
  });

  it("every language: whole sentences, every number in them, none twice in a row", async () => {
    for (const lang of Object.keys(LANGS) as Lang[]) {
      expect(await loadLang(lang)).toBe(true);
      const t: TFn = (key, vars) => translate(lang, key, vars);
      const say = (code: string, params: object) => describeError({ code, params: params as never }, t, { v2: true, lang });
      const said = [
        [say("video_too_long", { max_minutes: 30, length_seconds: 2520, light_minutes: 60 }), ["42", "60", "1080p", "30"]],
        [say("video_too_long", { max_minutes: 60, length_seconds: 4320 }), ["72", "60"]],
        [say("file_too_large", { max_gb: 10, size_bytes: 14e9, hour_fits: true }), ["14", "10", "1080p"]],
        [say("picture_too_large", { max_fps: 120 }), ["120"]],
      ] as const;
      for (const [text, numbers] of said) {
        for (const n of numbers) expect(text, `${lang}: ${text}`).toContain(n);
        expect(text, `${lang}: ${text}`).toMatch(lang === "ja" ? /。$/ : lang === "hi" ? /।$/ : /[^.]\.$/);
        expect(text, `${lang}: ${text}`).not.toMatch(/[{}]| {2}/);
      }
    }
  });
});
