/**
 * UX11: what the Vorschau, the editor's export sheet and the screen after
 * an export say about a video's exports: pure, so the wording rules are
 * unit-tested (exportsInfo.test.ts).
 *
 * The rule (owner, Dec 2026): a video can be exported so many times (3),
 * then never again, and no export costs anything; one that failed or was
 * cancelled doesn't count. The server counts (backend/exports.py) and says
 * what is left: exports_left of exports_limit. No numbers, no line: no
 * limit holds for the owner or while accounts are off.
 */
import type { TFn } from "@/i18n";
import { fmtCount } from "@/lib/i18n/plural";
import { editingOver } from "@/features/jobs/days";
import { dayText } from "@/features/jobs/deadlines";
import type { ExportFields } from "@/features/jobs/types";
import { qualityLabel, type Quality } from "./quality/quality";

export type ExportsLeft = { left: number; total: number };

/** The video's exports still to come, null where no limit holds. */
export function exportsLeftOf(job: Pick<ExportFields, "exports_limit" | "exports_left">): ExportsLeft | null {
  const { exports_limit: total, exports_left: left } = job;
  if (typeof total !== "number" || typeof left !== "number") return null;
  return { left: Math.max(0, left), total };
}

export type ExportLine = {
  /** "left": so many; "last": this one is the last; "none": all used. */
  kind: "left" | "last" | "none";
  text: string;
  /** What to do about it, a sentence of its own. */
  hint: string | null;
};

/** The line where one exports: under Exportieren, in the export sheet. */
export function exportLine(job: ExportFields, t: TFn, lang: string): ExportLine | null {
  const e = exportsLeftOf(job);
  if (!e) return null;
  if (e.left === 0) return { kind: "none", text: usedUpText(e, t, lang), hint: t("app.export.noneText") };
  if (e.left === 1) return { kind: "last", text: t("app.export.last"), hint: t("app.export.lastHint") };
  return { kind: "left", text: leftText(e, t, lang), hint: null };
}

const leftText = (e: ExportsLeft, t: TFn, lang: string) =>
  t("app.export.left", { left: fmtCount(e.left, lang), total: fmtCount(e.total, lang) });

const usedUpText = (e: ExportsLeft, t: TFn, lang: string) => t("app.export.none", { total: fmtCount(e.total, lang) });

/**
 * A line around its figures, to set them off: ["", "Noch 2 von 3",
 * " Exporten"], ["Exports restants : ", "2 sur 3", ""]. They run from
 * the first figure to the last with what is written onto it ("3回"), and
 * take the word in front along when it is the only one ("Noch", "Nog").
 */
export function aroundFigures(text: string): [before: string, figures: string, after: string] {
  const m = /^(\S+\s(?=\d))?(\D*)(\d(?:.*\d)?\S*)(.*)$/u.exec(text);
  return m ? [m[2], (m[1] ?? "") + m[3], m[4]] : [text, "", ""];
}

export type EditAgain = {
  /** false: the server reopens it no more, the note says why. */
  possible: boolean;
  /** Under "Weiter bearbeiten"; null: nothing to say. */
  note: string | null;
};

/** "Weiter bearbeiten" on the screen after an export: until its time to
 *  edit is over (from the date alone, whatever is left), and only with an
 *  export left: nobody edits for nothing. */
export function editAgain(
  job: ExportFields,
  { editUntil, now }: { editUntil?: number | null; now: number },
  t: TFn,
  lang: string,
): EditAgain {
  if (typeof editUntil === "number" && editingOver({ editUntil }, now)) {
    return { possible: false, note: t("app.done.editEnded", { date: dayText(editUntil, lang) }) };
  }
  const e = exportsLeftOf(job);
  if (!e) return { possible: true, note: null };
  return e.left === 0 ? { possible: false, note: usedUpText(e, t, lang) } : { possible: true, note: leftText(e, t, lang) };
}

/** "9:16 · 12 MB" for a download; the primary keeps the job's aspect. */
export function downloadLabel(
  format: string,
  bytes: number | null,
  aspect: string | null,
  t: TFn,
  lang: string,
  /** The export's quality (the main file's row only; null: unknown). */
  quality: Quality | null = null,
): string {
  const a = format === "primary" ? aspect : format;
  const parts: string[] = [];
  if (a && a !== "original") parts.push(a);
  else if (format === "primary") parts.push(t("app.done.video"));
  else parts.push(format);
  if (quality && format === "primary") parts.push(t(qualityLabel(quality)));
  if (bytes && bytes > 0) parts.push(sizeText(bytes, lang));
  return parts.join(" · ");
}

/** A file's size in the visitor's language: "12 MB", "1,4 MB", "2,0 Go". */
export function sizeText(bytes: number, lang: string): string {
  const mb = bytes / (1024 * 1024);
  const say = (value: number, unit: string, digits: 0 | 1) =>
    new Intl.NumberFormat(lang, { style: "unit", unit, minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value);
  if (mb >= 1024) return say(mb / 1024, "gigabyte", 1);
  if (mb >= 1) return say(mb, "megabyte", mb >= 10 ? 0 : 1);
  return say(Math.max(1, bytes / 1024), "kilobyte", 0);
}

// ── the survey "Did you have to edit this video anywhere else?" ─────
// From the 2nd export seen in this tab on, until it is answered there
// (review A5). Counted in page memory only: nothing about the survey is
// stored on the device — a product question is not the service the user
// asked for (§ 25 TDDDG) — so a reload or another tab starts over.
// lib/retiredStorage removes the log older builds kept.

const survey = { seen: new Set<string>(), answered: false };

/** Note an export seen in a Done view; whether the survey is due. */
export function noteExport(exportId: string): boolean {
  survey.seen.add(exportId);
  return survey.seen.size >= 2 && !survey.answered;
}

/** Answered (yes or no): not asked again in this tab. */
export function surveyAnswered(): void {
  survey.answered = true;
}

// ── the "Cleo cut" tip (review E3) ─────────────────────────────────

export const TIP_KEY = "cleocuts.tip.cleoCut.v1";

export function tipDismissed(): boolean {
  try {
    return localStorage.getItem(TIP_KEY) === "1";
  } catch {
    return false;
  }
}

export function dismissTip(): void {
  try {
    localStorage.setItem(TIP_KEY, "1");
  } catch {
    /* ignore */
  }
}
