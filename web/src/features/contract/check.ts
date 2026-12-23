/**
 * What the page checks itself before it sends a form (the server checks the
 * same and has the last word: backend/declarations.py read_form). Refused is
 * only what somebody can put right there and then.
 */

/** Written like an address: one @, no space, a dot in what follows it. */
export const isEmail = (text: string): boolean => /^[^\s@]+@[^\s@.]+(\.[^\s@.]+)+$/.test(text);

/** The last day a contract can be wished to end ("2031-12-23"): the server
 *  takes none further away than five years. */
export function lastDay(today: string): string {
  const [year, month, day] = today.split("-");
  return `${Number(year) + 5}-${month}-${String(Math.min(Number(day), 28)).padStart(2, "0")}`;
}

/** What is wrong with a wished day, null: nothing. An empty or a half typed
 *  date is "". */
export function dayProblem(day: string, today: string): "early" | "late" | null {
  if (!/^\d{4}-\d\d-\d\d$/.test(day)) return /^\d{5,}-/.test(day) ? "late" : "early";
  return day < today ? "early" : day > lastDay(today) ? "late" : null;
}
