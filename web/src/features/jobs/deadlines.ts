/**
 * Until when a project can be edited, and how long its finished video
 * stays (the storage rule, backend/jobs.py storage_dates): the one place
 * that picks what a screen says about it.
 *
 *   deadlineOf    a row of Projekte, a card of the old projects page: the
 *                 one line that matters next
 *   deadlinesOf   at the video (the Vorschau, the finished video): until
 *                 when it can be edited, and until when it stays
 *
 * The two dates are the server's (edit_until, keep_until), never counted
 * here. Without them (undefined: the rule is off, or a server from before
 * it) there is nothing to say; those pages keep what they said then, from
 * expires_at.
 *
 * Days are the viewer's own: a date is named by the day it falls on where
 * they are, and "in 2 days" counts the midnights until then, not 24 hours
 * each (a day has 23 or 25 of them when the clocks change). The server
 * deletes nothing before that day is over everywhere.
 */
import type { TFn } from "@/i18n";
import { fmtCount, plural } from "@/lib/i18n/plural";
import { daysUntil, editingOver } from "./days";
import type { Project } from "./projects";

export type Deadline =
  /** It can be edited until the day `at` falls on. */
  | { kind: "edit"; at: number }
  /** The last days to edit it (0: today). */
  | { kind: "editDays"; days: number }
  /** It is deleted in so many days (0: today); `never`: with nothing exported. */
  | { kind: "gone"; days: number; never: boolean }
  /** Its finished video stays until the day `at` falls on. */
  | { kind: "video"; at: number };

/** What the dates are picked from (times in ms). */
export type Dated = Pick<Project, "state" | "editUntil" | "keepUntil" | "hasOutput">;

/** From this many days on a line says how many are left, in orange. */
export const SOON_DAYS = 7;

/** Nothing about dates while something runs, stopped or failed: the status
 *  line says what there is to say. */
const DATED: ReadonlySet<Project["state"]> = new Set(["ready", "edited", "exported"]);

/**
 * What to say at the video, editing first. `exportsLeft` 0 (all used):
 * nobody edits for nothing, so that date goes. A finished video that is
 * missing (`hasOutput` false) gets no date to download it by.
 */
export function deadlinesOf(p: Dated, now: number, exportsLeft: number | null = null): Deadline[] {
  if (p.editUntil === undefined || !DATED.has(p.state)) return [];
  const out: Deadline[] = [];
  const editable = exportsLeft !== 0 && !editingOver(p, now);
  if (editable && p.editUntil !== null) {
    const days = daysUntil(p.editUntil, now);
    if (days > SOON_DAYS) out.push({ kind: "edit", at: p.editUntil });
    else out.push(p.keepUntil == null ? { kind: "gone", days, never: true } : { kind: "editDays", days });
  }
  if (typeof p.keepUntil === "number") {
    const days = daysUntil(p.keepUntil, now);
    if (days > SOON_DAYS) {
      if (p.hasOutput) out.push({ kind: "video", at: p.keepUntil });
    } else if (days >= 0 && (p.hasOutput || !editable)) out.push({ kind: "gone", days, never: false });
  }
  return out;
}

/** The one line of a list: what is deleted soon first, else until when it
 *  can be edited, else until when its video can be downloaded. */
export function deadlineOf(p: Dated, now: number, exportsLeft: number | null = null): Deadline | null {
  const all = deadlinesOf(p, now, exportsLeft);
  return all.find((d) => d.kind === "gone") ?? all[0] ?? null;
}

/** Only a few days left: in orange. */
export function isSoon(d: Deadline): boolean {
  return d.kind === "editDays" || d.kind === "gone";
}

/** The day in the viewer's language and time ("21. Januar"), kept on one
 *  line (no-break spaces). */
export function dayText(ms: number, lang: string): string {
  return new Intl.DateTimeFormat(lang, { day: "numeric", month: "long" }).format(new Date(ms)).replace(/\s/g, "\u00a0");
}

/** Its words, a sentence each; `where`: a list says what can be done until
 *  then ("Herunterladen bis …"), the video what it is ("Fertiges Video bis …"). */
export function deadlineText(d: Deadline, t: TFn, lang: string, where: "list" | "video" = "list"): string[] {
  switch (d.kind) {
    case "edit":
      return [t("app.projects.date.edit", { date: dayText(d.at, lang) })];
    case "editDays":
      return [
        d.days === 0
          ? t("app.projects.date.editToday")
          : t(plural(lang, d.days, { one: "app.projects.date.editDaysOne", other: "app.projects.date.editDaysOther" }), {
              n: fmtCount(d.days, lang),
            }),
      ];
    case "gone": {
      const when =
        d.days === 0
          ? t("app.projects.date.goneToday")
          : t(plural(lang, d.days, { one: "app.projects.date.goneOne", other: "app.projects.date.goneOther" }), {
              n: fmtCount(d.days, lang),
            });
      return d.never ? [when, t("app.projects.date.notExported")] : [when];
    }
    case "video":
      return [t(where === "list" ? "app.projects.date.download" : "app.done.videoUntil", { date: dayText(d.at, lang) })];
  }
}
