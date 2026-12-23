/**
 * The failure of a job card from before UX5, back to its code. Such a card
 * has only the English sentence of its failure (or what the upload code
 * stored as it was); lib/errors words the code. Apart from lib/errors: the
 * jobs store reads a device's old lists with this, on every page that knows
 * the projects, and those pages' first load needs no error's words.
 */
import { translate } from "@/i18n";
import type { MessageKey } from "@/i18n/messages/en";
import { CLIENT_ERROR_KEYS, ERROR_KEYS } from "@/lib/errorKeys";
import type { CodedError, ErrorParams } from "@/lib/errors";

const CODE_RE = /^[a-z][a-z0-9_]*$/;

const escapeRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** An English message template as a regex ("{max}" → a group; any space
 *  matches any: a template may have a no-break space where an older
 *  sentence has a plain one). */
function templateRe(tmpl: string): { re: RegExp; names: string[] } {
  const names: string[] = [];
  const src = tmpl
    .split(/\{(\w+)\}/)
    .map((part, i) => {
      if (i % 2) {
        names.push(part);
        return "(.+?)";
      }
      return escapeRe(part).replace(/\s/g, "\\s");
    })
    .join("");
  return { re: new RegExp(`^${src}$`), names };
}

// The sentences cards stored before UX5 (tEn of these keys) → code.
const LEGACY_CARD_TEXTS: [MessageKey, string, Partial<CodedError>?][] = [
  ...Object.entries(ERROR_KEYS).map(([code, key]) => [key, code] as [MessageKey, string]),
  ...Object.entries(CLIENT_ERROR_KEYS).map(([code, key]) => [key, code] as [MessageKey, string]),
  ["app.errors.noSpeechRefunded", "no_speech", { refunded: true }],
  ["app.errors.connection", "connection_lost"],
  ["app.errors.generic", "processing_failed"],
];
const PARAM_NAME: Record<string, string> = { file_too_large: "max_gb", video_too_long: "max_minutes", video_too_short: "min_seconds" };

/** The code of a card's stored English text (cards from before UX5).
 *  Unknown text — a raw server answer, an HTML page, a browser message —
 *  is a generic failure: it is never shown as it is. */
export function legacyCardCode(text: string): CodedError {
  const s = text.trim();
  if (CODE_RE.test(s)) return { code: s };
  for (const [key, code, extra] of LEGACY_CARD_TEXTS) {
    const { re, names } = templateRe(translate("en", key));
    const m = re.exec(s);
    if (!m) continue;
    const params: ErrorParams = {};
    names.forEach((n, i) => {
      const v = Number(m[i + 1]);
      params[n === "max" || n === "min" ? (PARAM_NAME[code] ?? n) : n] = isFinite(v) ? v : m[i + 1];
    });
    return { code, params, ...extra };
  }
  // What the upload code stored as it was: "Upload failed: <answer>".
  const answer = /^Upload failed:\s*(\{[\s\S]*\})\s*$/.exec(s);
  if (answer) {
    try {
      const body = JSON.parse(answer[1]) as { detail?: unknown; code?: unknown };
      const c = typeof body.code === "string" ? body.code : typeof body.detail === "string" ? body.detail : null;
      if (c && CODE_RE.test(c)) return { code: c };
    } catch {
      /* not JSON */
    }
  }
  const l = s.toLowerCase();
  if (l.includes("interrupted")) return { code: "upload_interrupted" };
  if (/network|failed to fetch|stalled|aborted|connection/.test(l)) return { code: "connection_lost" };
  return { code: "processing_failed" };
}
